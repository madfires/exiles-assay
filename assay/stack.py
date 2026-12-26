"""Multi copy: everything copied is held together on the clipboard until one Ctrl+V. After the user's own CopyStack script.

The board does the Windows calls, the stack only decides. While it is on, the stack reads the clipboard for the whole app, once per copy."""
from __future__ import annotations
import ctypes as ct
import re
import sys
from ctypes import wintypes as w

from .item import looks_like_item

GAP = "\r\n\r\n"           # between two copies
CLEAR = 2.0                # seconds after the paste until the clipboard is emptied: the program you paste into may read it late
TWICE = 1.0                # the same text again within this many seconds is held once: a double copy means My shop
TEXT, FILES, CTRL, ALT, V = 13, 15, 17, 18, 86


class Board:
    """The Windows clipboard, held through a hidden window of its own, so our writes can be told from everyone else's."""
    def __init__(self):
        u, k = self.u, self.k = ct.WinDLL("user32"), ct.WinDLL("kernel32", use_last_error=True)
        for f, args, res in ((u.CreateWindowExW, None, w.HWND), (u.OpenClipboard, [w.HWND], w.BOOL), (u.GetClipboardOwner, [], w.HWND), (u.GetClipboardData, [w.UINT], w.HANDLE),
                             (u.SetClipboardData, [w.UINT, w.HANDLE], w.HANDLE), (u.GetClipboardSequenceNumber, [], w.DWORD), (u.GetAsyncKeyState, [ct.c_int], ct.c_short),
                             (k.GlobalAlloc, [w.UINT, ct.c_size_t], w.HANDLE), (k.GlobalLock, [w.HANDLE], ct.c_void_p), (k.GlobalUnlock, [w.HANDLE], w.BOOL), (k.GlobalFree, [w.HANDLE], w.HANDLE),
                             (k.CreateMutexW, [ct.c_void_p, w.BOOL, w.LPCWSTR], w.HANDLE), (k.CloseHandle, [w.HANDLE], w.BOOL)):
            f.restype = res
            if args is not None:
                f.argtypes = args
        self.sequence, self.close, self.clear = u.GetClipboardSequenceNumber, u.CloseClipboard, u.EmptyClipboard
        self.owner = u.CreateWindowExW(0, "STATIC", "Exile's Assay multi copy", 0, 0, 0, 0, 0, None, None, None, None)
        if not self.owner:
            raise ct.WinError()
        self.mutex = None

    def lock(self):
        """False while the CopyStack script runs. It asks for the same name, so it does not start next to us either."""
        self.mutex = self.k.CreateMutexW(None, False, "Local\\PoE2CopyStack")
        if self.mutex and ct.get_last_error() == 183:
            self.unlock()
            return False
        return True

    def unlock(self):
        if self.mutex:
            self.k.CloseHandle(self.mutex)
        self.mutex = None

    def open(self):
        return bool(self.u.OpenClipboard(self.owner))

    def mine(self):
        return self.u.GetClipboardOwner() == self.owner

    def read(self):
        """The text, "" when there is none, None when it cannot be read yet. The clipboard must be open."""
        if not self.u.IsClipboardFormatAvailable(TEXT) or self.u.IsClipboardFormatAvailable(FILES):
            return ""
        h = self.u.GetClipboardData(TEXT)
        p = self.k.GlobalLock(h) if h else None
        if not p:
            return None
        try:
            return ct.wstring_at(p)
        finally:
            self.k.GlobalUnlock(h)

    def write(self, text):
        data = (text + "\0").encode("utf-16-le", "surrogatepass")
        h = self.k.GlobalAlloc(2, len(data))
        p = self.k.GlobalLock(h) if h else None
        if p:
            ct.memmove(p, data, len(data))
            self.k.GlobalUnlock(h)
            if self.u.EmptyClipboard() and self.u.SetClipboardData(TEXT, h):
                return True
        if h:
            self.k.GlobalFree(h)
        return False

    def key(self, code):
        """(down now, down now or pressed since the last look)"""
        s = self.u.GetAsyncKeyState(code)
        return bool(s & 0x8000), bool(s & 0x8001)


class Stack:
    def __init__(self, board=None):
        self.board, self.on, self.items_only = board, False, False
        self._reset()

    def _reset(self):
        self.items, self.seen, self.last, self.v = [], None, ("", -9.0), False
        self.ready = None          # the clipboard's number while it holds the whole stack
        self.cleanup = None        # (when, number) after a paste

    def start(self):
        """Turns it on. Returns what is in the way, or "". What is on the clipboard already is not taken."""
        if self.on:
            return ""
        if sys.platform != "win32" and not self.board:
            return "Multi copy works on Windows only."
        self.board = self.board or Board()
        if not self.board.lock():
            return "Your CopyStack script is running. Close its window first, then turn this on."
        self._reset()
        self.seen, self.on = self.board.sequence(), True
        return ""

    def stop(self):
        """Turns it off. The clipboard keeps what it holds, so it can still be pasted."""
        if self.on:
            self.board.unlock()
        self.on = False
        self._reset()

    @property
    def busy(self):
        return self.on and (self.ready is not None or self.cleanup is not None)

    def _settle(self):
        """Some formats raise the number as the clipboard closes. Only ours may count as seen, or a new copy would be lost."""
        now = self.board.sequence()
        if now != self.seen and self.board.mine():
            self.seen = now

    def collect(self, now):
        """Takes a new copy. Returns its text, "" when nothing is new or it is our own, None when another program still holds the clipboard."""
        b = self.board
        if b.sequence() == self.seen:
            return ""
        if not b.open():
            return None
        try:
            if b.mine():
                self.seen = b.sequence()
                if self.ready is not None:
                    self.ready = self.seen
                return ""
            waiting = self.ready is not None
            self.ready = self.cleanup = None
            raw = b.read()
            if raw is None:
                return None
            self.seen = b.sequence()
            value = raw.rstrip("\r\n")
            text = raw.replace("\r\n", "\n")
            if not value or self.items_only and not looks_like_item(text):
                return text
            again = bool(self.items) and self.last[0] == value and now - self.last[1] <= TWICE
            items = self.items if again else [*self.items, value]
            ok = len(items) == 1 or b.write(GAP.join(items))        # in one go: nobody sees half a stack
            self.seen = b.sequence()
        finally:
            b.close()
        self._settle()
        if ok:
            self.items, self.last, self.ready = items, (value, now), self.seen
            if not waiting:
                self.v = b.key(V)[0]        # forgets a V pressed before this copy, while nobody looked
        return text

    def tick(self, now):
        """Looks for Ctrl+V, and empties the clipboard a moment after it. True when the stack changed."""
        b, changed = self.board, False
        down, hit = b.key(V)
        if hit and not self.v and b.key(CTRL)[0] and not b.key(ALT)[0] and self.ready is not None and b.sequence() == self.ready:
            self.cleanup, self.ready, self.items, self.last, changed = (now + CLEAR, self.ready), None, [], ("", -9.0), True
        self.v = down
        if self.cleanup and now >= self.cleanup[0] and b.open():
            try:
                if b.sequence() != self.cleanup[1] or b.clear():
                    if b.sequence() != self.cleanup[1] and b.mine():
                        self.seen = b.sequence()
                    self.cleanup = None
            finally:
                b.close()
            self._settle()
        return changed

    def drop(self, i=None):
        """Takes one copy out, or all of them. The clipboard follows, unless it holds something else by now. False when it was locked."""
        b, items = self.board, [] if i is None else self.items[:i] + self.items[i + 1:]
        if self.ready is not None and b.sequence() == self.ready:
            if not b.open():
                return False
            try:
                if not (b.write(GAP.join(items)) if items else b.clear()):
                    return False
                self.seen = b.sequence()
            finally:
                b.close()
            self._settle()
            self.ready = self.seen if items else None
        self.items, self.last = items, ("", -9.0)
        return True


def title(text):
    """One line for the list: an item's name and base, or the first line of anything else."""
    rows = [x.strip() for x in text.split("\n") if x.strip()]
    if looks_like_item(text):
        head = re.split(r"\n-{4,}", text.replace("\r", ""))[0].split("\n")
        rows = [", ".join(x.strip() for x in head if x.strip() and not x.startswith(("Item Class:", "Rarity:", "You cannot use")))] + rows
    t = next((x for x in rows if x), "")
    return t if len(t) <= 80 else t[:78] + "\u2026"
