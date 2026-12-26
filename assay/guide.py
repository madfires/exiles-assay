"""Shows how to look for similar items in the game's own market, one step per page, with a cursor that points at the right place.
It sits over the game like the popup, never takes the keyboard, and presses nothing itself."""
import re
import sys
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QPushButton, QWidget

from . import theme as T
from .similar import ENOUGH

W, PAD = 500, 22
WIDE = W - 2 * PAD
SHORT = re.compile(r"^(Adds # to # |#%? (to |increased )?)")
LOOP = 3.6                 # seconds for one round of the cursor


def ease(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def number(v):
    return f"{v:g}"


class Guide(QWidget):
    changed, moved = Signal(dict), Signal(int, int)

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(T.QSS)
        self.name, self.recipe, self.line, self.pages, self.at, self.drag, self.d = "", None, "", [], 0, None, []
        self.short, self.animate, self.started, self.art = False, True, 0.0, {}
        self.ticker = QTimer(self, interval=33, timeout=self.update)
        self.back, self.next, self.steps = (self._button(t, f) for t, f in (("Back", lambda: self.turn(-1)), ("Next", lambda: self.turn(1)), ("Show the steps", lambda: self._short(False))))
        self.shut = self._button("×", self.hide)
        self.shut.setProperty("quiet", True)
        self.shut.setFont(T.font(20))
        self.shut.setToolTip(T.tip("Closes the guide. Learning mode stays on."))
        self.never = QCheckBox("Don't show the steps again", self)
        self.never.setFont(T.font(14))
        self.never.setFocusPolicy(Qt.NoFocus)
        self.never.setToolTip(T.tip("Find similar then shows only what to enter. The Learning page of the app brings the steps back."))
        self.never.toggled.connect(lambda on: self.changed.emit({"guide": not on}))

    def _button(self, text, do):
        b = QPushButton(text, self)
        b.setFont(T.font(14))
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda _=0: do())
        return b

    # -- what it says ----------------------------------------------------------
    def open(self, name, recipe, steps=True, line=""):
        """steps: every step on its own page. Without them, only what to enter."""
        self.name, self.recipe, self.line = name, recipe, line
        self.never.blockSignals(True)
        self.never.setChecked(not steps)
        self.never.blockSignals(False)
        self._short(not steps)

    def _short(self, short):
        self.short, self.at = short, 0
        self.pages = [self._all()] if short else self._steps()
        self._show()

    def note(self, line):
        """What the copied listings say about the item by now."""
        self.line = line
        if self.isVisible():
            self._layout()
            self.update()

    def turn(self, by):
        if by > 0 and self.at == len(self.pages) - 1:
            return self.hide()
        self.at = max(0, self.at + by)
        self._show()

    def _rows(self, t):
        return [("row", f"{x['name']}", f"min {number(x['least'])}") for x in t]

    def _first(self):
        x = self.recipe
        if x["base"]:
            return [("row", "Search Items", x["base"]), ("row", "Item Rarity", "Normal")] + ([("row", "Item Level", f"min {x['ilvl']}")] if x["ilvl"] else []) + ([("row", "Augmentable Sockets", f"min {x['sockets']}")] if x["sockets"] else [])
        return [("row", "Item Category", x["type"]), ("row", "Item Rarity", x["rarity"])] + ([] if x["corrupted"] else [("row", "Corrupted, under Miscellaneous", "No")]) + ([("row", "Level, under Requirements", f"max {x['level']}")] if x["level"] else [])

    def _looser(self):
        """What changes from the first search to the next ones, in words."""
        out = []
        for i, t in enumerate(self.recipe["tries"][1:]):
            say = ", ".join(f"{SHORT.sub('', x['name'])} {number(x['least'])}" for x in t)
            out.append(("text", f"{'Fewer than ' + str(ENOUGH) + ' results' if not i else 'Still too few'}? Use only: {say}."))
        return out

    def _all(self):
        """Everything on one page, for those who know the steps."""
        t = (self.recipe["tries"] or [[]])[0]
        return dict(title="Find similar items", rows=self._first() + self._rows(t) + ([("text", "Remove every other stat, and empty the maximum of each stat.")] if t else []) + self._looser() + [("text", f"Then copy the {ENOUGH} cheapest results, one by one, with Ctrl+C.")])

    def _steps(self):
        x, t = self.recipe, (self.recipe["tries"] or [[]])[0]
        gear, stat = [a for a in t if a["where"] == "Equipment Filters"], [a for a in t if a["where"] == "Stat Filters"]
        if x["base"]:
            say = "Open the market in the game, type the name, then open Type Filters:"
        else:
            say = "Alt+Shift+click your item in the game. The market opens with some of it filled in. Check these, or set them yourself:"
        out = [dict(title="Open the market", art="market_type", to=[(218, 63)] if x["base"] else [(75, 107), (268, 140)], rows=[("text", say)] + self._first())]
        if gear:
            at = {"Armour": (360, 143), "Evasion": (36, 175), "Energy Shield": (360, 175), "Physical DPS": (36, 111), "Elemental DPS": (360, 111)}
            p = at.get(gear[0]["name"], (36, 175))
            out.append(dict(title="Set its " + ("damage" if "DPS" in gear[0]["name"] else "defence"), art="market_gear", to=[p, (p[0] + 197, p[1])],
                            rows=[("text", "Under Equipment Filters, keep only this. The number is for 20% quality, as the market counts it:")] + self._rows(gear)))
        if stat:
            out.append(dict(title="Set the stats that count", art="market_stats", to=[(433, 107), (675, 68), (766, 68)],
                            rows=[("text", "At the bottom, under Stats, keep or add only these:")] + self._rows(stat)
                            + [("text", "Empty the box on the right of each. It is a maximum, and hides better items that may be cheaper.")]
                            + ([("text", "For damage with two numbers, the minimum is their average.")] if any(a["two"] for a in stat) else [])))
        elif gear:
            out[-1]["rows"].append(("text", "Remove every stat at the bottom, under Stats."))
        out.append(dict(title="Search", art="market_stats", to=[(443, 226)],
                        rows=[("text", f"Press Search. You want {ENOUGH} results or more.")] + (self._looser() or [("text", "Too few? Lower the item level first.")])))
        out.append(dict(title=f"Copy the {ENOUGH} cheapest", art="market_result", to=[(634, 160), (634, 400)], keys="Ctrl+C",
                        rows=[("text", "Hover a listing and press Ctrl+C, then the next one. The cheapest are on top. Do not skip them, or the app thinks yours is worth more."),
                              ("text", f"The popup says what your {self.name} is worth by now. Three that are similar enough change the price, ten make it surer.")]))
        return out

    # -- layout ------------------------------------------------------------------
    def _show(self):
        self.started = time.monotonic()
        self._layout()
        self.show()
        self._raise()
        self.ticker.start() if self.animate and "art" in self.pages[self.at] else self.ticker.stop()
        self.update()

    def _raise(self):
        if sys.platform == "win32" and QGuiApplication.platformName() == "windows":      # above the game, without taking the keyboard
            import ctypes
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(self.winId())), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def _wrap(self, text, f, width):
        m, out, line = QFontMetrics(f), [], ""
        for w in text.split():
            t = (line + " " + w).strip()
            if line and m.horizontalAdvance(t) > width:
                out.append(line)
                line = w
            else:
                line = t
        return out + [line]

    def _picture(self, name):
        k = self.devicePixelRatioF()
        if (name, k) not in self.art:
            p = QPixmap(str(T.ASSETS / "art" / f"{name}.jpg"))
            whole = p.width()
            p = p.scaledToWidth(round(WIDE * k), Qt.SmoothTransformation)
            p.setDevicePixelRatio(k)
            self.art[name, k] = p, WIDE / max(1, whole)
        return self.art[name, k]

    def _layout(self):
        p, d, y = self.pages[self.at], [], 20
        d.append(("t", PAD, y + 24, p["title"], T.font(26, display=True), T.METAL["treasure"]))
        if not self.short:
            say = f"{self.at + 1} of {len(self.pages)}"
            d.append(("t", W - PAD - 34 - QFontMetrics(T.font(14)).horizontalAdvance(say), y + 22, say, T.font(14), T.ASH))
        y += 38
        self.box = None
        if "art" in p:
            pic, k = self._picture(p["art"])
            self.box = QRectF(PAD, y, WIDE, pic.height() / pic.devicePixelRatio())
            y += self.box.height() + 12
        body, bold = T.font(15), T.font(15, 700)
        for r in p["rows"]:
            if r[0] == "text":
                y += 4
                for ln in self._wrap(r[1], body, WIDE):
                    y += 19
                    d.append(("t", PAD, y, ln, body, T.BONE))
                y += 4
            else:
                y += 24
                m = QFontMetrics(bold)
                right = m.horizontalAdvance(r[2])
                d.append(("d", PAD + 5, y - 5))
                d.append(("t", PAD + 18, y, m.elidedText(r[1], Qt.ElideRight, WIDE - right - 34), body, T.BONE))
                d.append(("t", W - PAD - right, y, r[2], bold, T.METAL["treasure"]))
        if self.line and (self.short or self.at == len(self.pages) - 1):
            y += 8
            for ln in self._wrap(self.line, T.font(15, 500), WIDE):
                y += 19
                d.append(("t", PAD, y, ln, T.font(15, 500), T.METAL["craft"]))
        y += 18
        self.never.setVisible(not self.short)
        self.never.adjustSize()
        self.never.move(PAD, int(y) + 4)
        self.back.setVisible(not self.short and self.at > 0)
        self.next.setVisible(not self.short)
        self.next.setText("Done" if self.at == len(self.pages) - 1 else "Next")
        self.steps.setVisible(self.short)
        x = W - PAD
        for b in (self.next, self.back, self.steps):
            if b.isVisibleTo(self):
                b.ensurePolished()
                b.adjustSize()
                x -= b.sizeHint().width()
                b.setGeometry(x, int(y), b.sizeHint().width(), 30)
                x -= 8
        self.shut.setGeometry(W - 38, 16, 26, 26)
        self.d = d
        self.setFixedSize(W, int(y) + 46)

    # -- painting -----------------------------------------------------------------
    def cursor(self, t):
        """(x, y in the picture, how far a click has come or None) after t seconds of a round."""
        to = self.pages[self.at]["to"]
        start, part = (to[0][0] + 90, to[0][1] + (60 if to[0][1] < 170 else -60)), LOOP / len(to)
        i = min(len(to) - 1, int(t / part))
        a, b, s = to[i - 1] if i else start, to[i], (t - i * part) / part
        go = ease(s / .55)
        return a[0] + (b[0] - a[0]) * go, a[1] + (b[1] - a[1]) * go, (s - .6) / .3 if .6 <= s <= .9 else None

    def paintEvent(self, _):
        if not self.pages:
            return
        p, q = self.pages[self.at], QPainter(self)
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        T.slab(q, QRectF(3, 3, W - 6, self.height() - 6), alpha=.97)
        T.frame(q, QRectF(9, 9, W - 18, self.height() - 18), T.METAL["treasure"], .34)
        for c in self.d:
            if c[0] == "d":
                T.diamond(q, c[1], c[2], 3.5, T.METAL["treasure"])
            else:
                q.setFont(c[4])
                q.setPen(QColor(c[5]))
                q.drawText(int(c[1]), int(c[2]), c[3])
        if not self.box:
            return
        pic, k = self._picture(p["art"])
        q.drawPixmap(self.box.topLeft(), pic)
        q.setPen(QColor(T.IRON))
        q.setBrush(Qt.NoBrush)
        q.drawRect(self.box)
        q.setClipRect(self.box)
        t = (time.monotonic() - self.started) % LOOP if self.animate else LOOP * .7
        x, y, click = self.cursor(t)
        at = self.box.topLeft() + QPointF(x * k, y * k)
        gold = QColor(T.METAL["treasure"])
        if click is not None:
            gold.setAlphaF(1 - .8 * click)
            q.setPen(gold)
            for r in (7, 12):
                q.drawEllipse(at, r + 10 * click, r + 10 * click)
        if p.get("keys") and click is not None:
            f = T.font(15, 700)
            wide = QFontMetrics(f).horizontalAdvance(p["keys"]) + 18
            tag = QRectF(at.x() + 16, at.y() + 14, wide, 24)
            q.fillRect(tag, QColor(T.PEAT))
            q.setPen(QColor(T.METAL["treasure"]))
            q.drawRect(tag)
            q.setFont(f)
            q.drawText(tag, Qt.AlignCenter, p["keys"])
        q.setPen(QColor(0, 0, 0))
        q.setBrush(QColor("#f3ead6"))
        q.drawPolygon(QPolygonF([at + QPointF(a, b) for a, b in ((0, 0), (0, 17), (4.2, 13.2), (7, 19.5), (9.8, 18.2), (7, 12), (12.5, 12))]))

    # -- moving -------------------------------------------------------------------
    def hideEvent(self, _):
        self.ticker.stop()

    def place(self, pos, near=None):
        """Where it was dragged to, or the lower right corner, where it covers neither the search nor the first results."""
        areas = [m.availableGeometry() for m in QGuiApplication.screens()]
        if pos and any(a.adjusted(-W + 60, -10, -60, -60).contains(*pos) for a in areas):
            return self.move(*pos)
        a = (near and QGuiApplication.screenAt(near) or QGuiApplication.primaryScreen()).availableGeometry()
        self.move(a.right() - W - 24, a.bottom() - 520)

    def mousePressEvent(self, e):
        self.drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.drag:
            self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, _):
        if self.drag:
            self.drag = None
            self.moved.emit(self.x(), self.y())
