"""Multi copy, on a made-up clipboard: the tests never touch the real one."""
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QPushButton

from assay import theme
from assay.app import Controller
from assay.stack import ALT, CLEAR, CTRL, GAP, Stack, V, title

ITEM = "Item Class: Rings\nRarity: Rare\n%s\nRuby Ring\n--------\nItem Level: 80\n--------\n+30 to maximum Life\n"


class Fake:
    def __init__(self):
        self.text, self.owner, self.n, self.busy, self.other = "before", "them", 1, False, False
        self.down, self.tapped = set(), set()

    def lock(self):
        return not self.other

    def unlock(self):
        pass

    def open(self):
        return not self.busy

    def close(self):
        pass

    def sequence(self):
        return self.n

    def mine(self):
        return self.owner == "us"

    def read(self):
        return self.text

    def write(self, text):
        self.text, self.owner, self.n = text, "us", self.n + 2
        return True

    def clear(self):
        return self.write("")

    def key(self, k):
        hit = k in self.down or k in self.tapped
        self.tapped.discard(k)
        return k in self.down, hit

    def copy(self, text):
        self.text, self.owner, self.n = text, "them", self.n + 1


class Multi(unittest.TestCase):
    def setUp(self):
        self.b = Fake()
        self.s = Stack(self.b)
        self.s.start()

    def copy(self, text, at):
        self.b.copy(text)
        return self.s.collect(at)

    def paste(self, at):
        self.b.down = {CTRL, V}
        hit = self.s.tick(at)
        self.b.down = set()
        self.s.tick(at + .05)
        return hit

    def test_copies_are_held_until_one_paste(self):
        self.assertEqual(self.s.collect(0), "")                       # what was there before is not taken
        self.assertEqual([self.copy(x, i) for i, x in enumerate(("a\r\n", "b", "c"))], ["a\n", "b", "c"])
        self.assertEqual(self.b.text, GAP.join("abc"))
        self.assertEqual(self.s.collect(3), "")                       # its own stack is no new copy
        self.assertTrue(self.paste(5))
        self.assertEqual((self.s.items, self.b.text), ([], GAP.join("abc")))       # the program may still be reading it
        self.s.tick(5 + CLEAR + .1)
        self.assertEqual((self.b.text, self.s.busy), ("", False))
        self.assertEqual(self.s.collect(8), "")
        self.copy("d", 9)
        self.assertEqual((self.b.text, self.s.items), ("d", ["d"]))

    def test_a_copy_right_after_the_paste_is_safe(self):
        self.copy("a", 0)
        self.paste(1)
        self.copy("b", 1.5)
        self.s.tick(9)
        self.assertEqual((self.b.text, self.s.items), ("b", ["b"]))

    def test_only_ctrl_v_counts(self):
        self.copy("a", 0)
        for keys in ({V}, {CTRL}, {CTRL, ALT, V}):
            self.b.down = keys
            self.assertFalse(self.s.tick(1))
            self.b.down = set()
            self.s.tick(1.1)
        self.b.down, self.b.tapped = {CTRL}, {V}                      # pressed and released between two looks
        self.assertTrue(self.s.tick(2))

    def test_an_old_v_is_no_paste(self):
        """V was pressed long ago, now Ctrl is down because of the copy."""
        self.b.tapped, self.b.down = {V}, {CTRL}
        self.copy("a", 0)
        self.assertFalse(self.s.tick(.01))
        self.assertEqual(self.s.items, ["a"])

    def test_a_locked_clipboard_is_tried_again(self):
        self.b.busy = True
        self.assertIsNone(self.copy("a", 0))
        self.b.busy = False
        self.assertEqual(self.s.collect(.1), "a")

    def test_double_copy_is_held_once(self):
        for x, t in (("a", 0), ("b", 1), ("b", 1.3)):
            self.assertEqual(self.copy(x, t), x)
        self.assertEqual((self.s.items, self.b.text), (["a", "b"], GAP.join("ab")))
        self.copy("b", 5)
        self.assertEqual(len(self.s.items), 3)

    def test_items_only(self):
        self.s.items_only = True
        self.copy(ITEM % "Doom Loop", 0)
        self.assertEqual(self.copy("a chat line", 1), "a chat line")  # the app may still read it, a trade page for one
        self.assertEqual((len(self.s.items), self.b.text), (1, "a chat line"))
        self.assertFalse(self.paste(2))                               # that pasted the chat line, not the stack
        self.copy(ITEM % "Dire Loop", 3)
        self.assertEqual(self.b.text.count("Item Class:"), 2)

    def test_remove(self):
        for i, x in enumerate("abc"):
            self.copy(x, i)
        self.s.drop(1)
        self.assertEqual((self.b.text, self.s.items), (GAP.join("ac"), ["a", "c"]))
        self.copy("d", 5)
        self.assertEqual(self.b.text, GAP.join("acd"))
        self.s.drop()
        self.assertEqual((self.b.text, self.s.items, self.s.busy), ("", [], False))

    def test_not_next_to_the_script(self):
        s = Stack(self.b)
        self.b.other = True
        self.assertIn("CopyStack", s.start())
        self.assertFalse(s.on)

    def test_titles(self):
        self.assertEqual(title(ITEM % "Doom Loop"), "Doom Loop, Ruby Ring")
        self.assertEqual(title("\n  hello  \nyou"), "hello")
        self.assertEqual(len(title("x" * 500)), 79)


class InTheApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        theme.load_fonts()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        c = self.c = Controller(self.qt, home=Path(self.dir.name), network=False)
        c.clock.stop()
        c.clip.dataChanged.disconnect()
        c.sounds.play = c.sounds.warm = lambda *_, **__: None
        self.b = c.stack.board = Fake()

    def tearDown(self):
        self.c.set_stack(False)
        self.c.overlay.hide()
        self.c.window.close()
        self.dir.cleanup()

    def copy(self, text):
        self.b.copy(text)
        for _ in range(3):                                            # Windows also reports the app's own writing
            self.c._clip(0, time.monotonic())

    def test_each_item_is_priced_once(self):
        c = self.c
        self.assertFalse(c.stack.on)
        c.window.go(7)
        c.set_stack(True)
        for n in ("Doom Loop", "Dire Loop", "Dusk Loop"):
            self.copy(ITEM % n)
        self.assertEqual([x["name"] for x in c.ledger], ["Doom Loop", "Dire Loop", "Dusk Loop"])
        self.assertEqual(self.b.text.count("Item Class:"), 3)
        self.assertIn("holds 3", c.window.status.text())
        self.assertIn("3 copies", c.window.k_state.text())
        self.assertTrue(c.watch.isActive())
        c.window.k_rows.itemAt(0).widget().findChild(QPushButton).click()       # the newest is on top
        self.assertEqual([title(x) for x in c.stack.items], ["Doom Loop, Ruby Ring", "Dire Loop, Ruby Ring"])
        c.set_stack(False)
        self.assertEqual(self.b.text.count("Item Class:"), 2)         # still there to paste
        self.assertFalse(c.watch.isActive())

    def test_the_reason_shows(self):
        self.b.other = True
        self.c.set_stack(True)
        self.assertIn("CopyStack", self.c.window.k_state.text())
        self.assertEqual(self.c.window.k_btn.text(), "Turn on")


if __name__ == "__main__":
    unittest.main()
