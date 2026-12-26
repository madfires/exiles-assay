"""The card that sits over the game. It never takes keyboard focus."""
import sys
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QPushButton, QWidget

from . import theme as T
from .glitter import Glitter, ease, pop, worth

W, PAD, SEAL = 396, 18, 84
FILL, FRAME = .9, 33          # seconds the accuracy meter takes to fill, milliseconds between two pictures


TIPS = dict(
    trade="Opens the trade site in your browser with a search for items like this one.",
    similar="Shows what to search for in the game's market, and turns learning mode on. The listings you then copy with Ctrl+C price this item.",
    record="You put this up for sale: enter your price and the app remembers it in My shop. Prices change only once you mark it as sold or not sold.",
    offer="This is your own item: the app remembers it in My shop at the price on it. Prices change only once you mark it as sold or not sold.",
    sold="It sold at this price. Similar items learn from it: a sale within a day means it was worth at least that much.",
    unsold="You give up on this price. Similar items go down, more so the longer it was up.",
    undo="Takes it out of My shop again, for example when it is someone else's item.",
    details="Opens the app on this item, with everything behind its price.",
)


class Overlay(QWidget):
    trade, record, details, moved = Signal(object), Signal(object), Signal(object), Signal(int, int)
    sold, unsold, undo, similar = Signal(object), Signal(object), Signal(object), Signal(object)

    def __init__(self, engine):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.seal, self.d = None, []
        self.engine, self.r, self.rows, self.alpha, self.drag, self.pinned = engine, None, [], .95, None, False
        self.seconds = {"vendor": 2.5, "market": 9, "treasure": 25, "craft": 25, "skip": 2}
        self.timer = QTimer(self, singleShot=True, timeout=self.hide)
        self.animate, self.started, self.glitter, self.layers, self.showing = True, 0.0, None, None, None
        self.ticker = QTimer(self, interval=FRAME, timerType=Qt.PreciseTimer, timeout=self._tick)
        self.b = {}
        for k, t, s in (("similar", "Find similar", self.similar), ("trade", "Search trade", self.trade), ("record", "Memorize", self.record), ("sold", "Sold", self.sold), ("unsold", "Didn't sell", self.unsold), ("undo", "Not mine", self.undo), ("details", "Details", self.details)):
            b = QPushButton(t, self)
            b.setFont(T.font(14))
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=0, s=s: s.emit(self.r))
            b.setToolTip(T.tip(TIPS[k]))
            self.b[k] = b
        self.shut = QPushButton("×", self)
        self.shut.setProperty("quiet", True)
        self.shut.setToolTip(T.tip("Closes this card. The item stays in the ledger."))
        self.shut.setFont(T.font(20))
        self.shut.setFocusPolicy(Qt.NoFocus)
        self.shut.clicked.connect(self.hide)
        self.setStyleSheet(T.QSS)
        self.setAttribute(Qt.WA_AlwaysShowToolTips)

    def show_result(self, r, seconds=None):
        self.r, self.seal = r, r.verdict
        self.setToolTip("" if r.trust is None else T.tip(f"{r.trust * 100:.0f} of 100 prices like this one were within 2x of the going asking price."))
        same = self.isVisible() and self.showing == (r.item, r.price)       # only a line about the shop changed: no new show
        self.showing = (r.item, r.price)
        self._layout()
        if self.animate and not same:
            self.started = time.monotonic()
        self._light()
        self.show()
        self._raise()
        s = self.seconds.get(r.verdict, 9) if seconds is None else seconds
        if s and (self._up(r) or getattr(r, "offer", None) or r.maybe or r.cheap == "unclear"):
            s = max(s, 9)                 # time to press a button
        self.timer.start(int(s * 1000)) if s else self.timer.stop()
        self.update()

    # -- moving light --------------------------------------------------------
    def _light(self):
        r = self.r
        level = 0.0 if not self.animate or r is None or r.cheap or r.verdict in ("vendor", "skip") else worth(r.price, self.engine.rates["ex"], self.engine.set["beep_ex"])
        self.glitter = Glitter(level, T.METAL[self.seal], self._box().adjusted(4, 4, -4, -4), (2 + SEAL / 2, 2 + SEAL / 2, SEAL / 2), seed=int(r.price * 10) if r else 1)
        self.layers = None
        if self.animate:
            self.ticker.start()
        else:
            self.ticker.stop()

    def _tick(self):
        t = time.monotonic() - self.started
        if not self.isVisible() or t > 1.4 and self.glitter.over(t):
            self.ticker.stop()
        self.update()

    def hideEvent(self, _):
        self.ticker.stop()

    @staticmethod
    def _up(r):
        return (getattr(r, "deal", None) or {}).get("status") == "up"

    def show_notice(self, title, texts, seconds=7):
        """A short message in place of an item."""
        L, right, y = SEAL // 3 + PAD, W - PAD, 26
        tx, self.r, self.seal = L + SEAL - 20, None, "market"
        self.d = [("t", tx, y + 24, title, T.font(26, display=True), T.METAL["market"])]
        y += 32
        for t in texts:
            for ln in self._wrap(t, T.font(14), right - tx, 5):
                y += 18
                self.d.append(("t", tx, y, ln, T.font(14), T.BONE))
            y += 5
        for b in self.b.values():
            b.hide()
        self.shut.setGeometry(W - 34, 16, 26, 26)
        self.setFixedSize(W + 4, max(int(y) + 24, SEAL + 24))
        self.showing, self.started = None, time.monotonic()
        self._light()
        self.show()
        self._raise()
        self.timer.start(int(seconds * 1000))
        self.update()

    def _raise(self):
        if sys.platform == "win32":      # stay above borderless games without stealing focus
            import ctypes
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(self.winId())), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
        else:
            self.raise_()

    # -- measuring ---------------------------------------------------------
    def _wrap(self, text, f, width, most=3):
        m, out, line = QFontMetrics(f), [], ""
        for w in text.split():
            t = (line + " " + w).strip()
            if m.horizontalAdvance(t) > width and line:
                out.append(line)
                line = w
            else:
                line = t
        out.append(line)
        if len(out) > most:
            out = out[:most]
            out[-1] = m.elidedText(out[-1] + " …", Qt.ElideRight, width)
        return out

    def _layout(self):
        """Builds a list of draw calls, then sizes the window to fit."""
        r, e = self.r, self.engine
        metal = T.METAL[r.verdict]
        L, d = SEAL // 3 + PAD, []
        tx = L + SEAL - 20
        right = W - PAD
        y = 26
        price = e.say(r) if r.price else {"craft": "Craft base", "market": "Check it", "vendor": "Vendor", "skip": "Not gear"}.get(r.verdict, "")
        d.append(("t", tx, y + 26, price, T.font(33, display=True), metal))
        if r.price and not r.cheap:
            pw = QFontMetrics(T.font(33, display=True)).horizontalAdvance(price)
            d.append(("t", tx + pw + 12, y + 25, f"{e.money(r.low)} to {e.money(r.high)}", T.font(13), T.ASH))
        y += 34
        head = r.headline
        for ln in self._wrap(head, T.font(16, 700), right - tx, 2):
            y += 18
            d.append(("t", tx, y, ln, T.font(16, 700), T.BONE))
        y = max(y + 8, SEAL + 14)
        up = self._up(r)
        offer = getattr(r, "offer", None)                   # it has a price and is not in My shop: one click puts it there
        small = r.verdict in ("vendor", "skip") and not up and not r.maybe and r.cheap != "unclear"
        name = r.item.name if r.item.name == r.item.base or not r.item.base else f"{r.item.name}, {r.item.base}"
        y += 14
        room = right - L
        if r.trust is not None:
            say, m = f"{r.trust * 100:.0f}%", QFontMetrics(T.font(13, 700))
            if QFontMetrics(T.font(14)).horizontalAdvance(name) + 64 + m.horizontalAdvance(say + " accurate") < room:
                say += " accurate"
            wide = m.horizontalAdvance(say)
            d.append(("m", right - wide - 52, y - 9, r.trust))
            d.append(("%", right, y, say, T.font(13, 700), T.trust_colour(r.trust)))
            room -= wide + 62
        d.append(("e", L, y, name, T.font(14), T.RARITY.get(r.item.rarity, T.BONE), room))
        for extra in filter(None, (getattr(r, "deal_line", ""), getattr(r, "sure_line", ""), getattr(r, "ask_line", ""), getattr(r, "learn_line", ""))):
            for ln in self._wrap(extra, T.font(14, 500), right - L, 2):
                y += 19
                d.append(("t", L, y, ln, T.font(14, 500), T.METAL["craft"]))
        y += 6
        if not small:
            d.append(("l", L, y + 2, right))
            val = {id(f): x for f, x, _ in r.contributions}
            for f in sorted(r.affixes, key=lambda f: -val.get(id(f), 0))[:7]:
                y += 21
                x = val.get(id(f), 1)
                good = x >= 1.7 or f.fam.startswith("w_") and f.q >= .6
                d.append(("n", L, y - 10, f.tier, f.tiers, metal if good else T.ASH))
                d.append(("e", L + 34, y, f.text, T.font(14, 500 if good else 400), T.BONE if good else T.ASH, right - L - 34 - 44))
                if x >= 1.3:
                    d.append(("r", right, y, f"×{x:.1f}", T.font(14, 700), metal if good else T.ASH))
            for u in r.unknown[:2]:
                y += 21
                d.append(("e", L + 34, y, u + " (unrated)", T.font(14), T.ASH, right - L - 34))
            notes = [x for x in r.reasons if x != (r.combo or {}).get("why")][:2] or r.reasons[:1]
            c = r.craft
            if c and c["flag"] and c["steps"]:
                y += 16
                d.append(("l", L, y, right))
                if c["finished"]:
                    y += 20
                    d.append(("t", L, y, f"When it works: about {e.money(c['finished'])}", T.font(15, 700), T.METAL["craft"]))
                    d.append(("r", right, y, f"about {max(1, round(c['odds'] * 100))}% per try", T.font(13), T.ASH))
                if c.get("resale") and c["finished"]:
                    y += 18
                    d.append(("t", L, y, f"Sells as it is: about {e.money(c['resale'])}", T.font(14, 500), T.BONE))
                for s in [s for s in c["steps"] if not s.startswith(("Optional", "Desecration"))][:3]:
                    for ln in self._wrap(s, T.font(13), right - L, 4):
                        y += 17
                        d.append(("t", L, y, ln, T.font(13), T.BONE))
                    y += 3
            else:
                y += 4
                for n in notes:
                    for ln in self._wrap(n, T.font(13), right - L, 3):
                        y += 17
                        d.append(("t", L, y, ln, T.font(13), T.ASH))
            y += 14
        elif r.verdict == "skip":
            for ln in self._wrap(r.reasons[0], T.font(13), right - L, 2):
                y += 17
                d.append(("t", L, y, ln, T.font(13), T.ASH))
        x, y = L, y + 6 * bool(small and offer)
        find = not small and not up and bool(getattr(r, "similar", False))
        fresh = up and getattr(r, "fresh", False)          # a double copy put it there a moment ago
        for k, b in self.b.items():
            on = not small and not (k == "record" and (up or r.item.rarity in ("Unique", "Normal") or not r.affixes)) and (up and not fresh if k in ("sold", "unsold") else fresh if k == "undo" else True) or k == "record" and bool(offer)
            if k == "record":
                b.setText("Add to My shop" if offer else "Memorize")
                b.setToolTip(T.tip(TIPS["offer" if offer else "record"]))
                on = on and (bool(offer) or not find)       # no room for four. Without a price on it, it is not in your shop yet
            if k == "similar":
                on = find
            b.setVisible(on)
            if on:
                b.ensurePolished()
                b.adjustSize()
                b.setGeometry(x, int(y), b.sizeHint().width(), 30)
                x += b.width() + 8
        y += 44 if not small or offer else 14
        self.shut.setGeometry(W - 34, 16, 26, 26)
        self.d = d
        self.setFixedSize(W + 4, int(y) + 6)

    # -- painting ----------------------------------------------------------
    def _box(self):
        return QRectF(SEAL / 3, 12, W - SEAL / 3 - 2, self.height() - 18)

    def _layer(self, draw):
        """Everything that stands still is drawn once, and then only copied for every picture."""
        k = self.devicePixelRatioF()
        p = QPixmap(round(self.width() * k), round(self.height() * k))
        p.setDevicePixelRatio(k)
        p.fill(Qt.transparent)
        q = QPainter(p)
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        draw(q)
        q.end()
        return p

    def _back(self, q):
        box = self._box()
        T.slab(q, box, alpha=self.alpha)
        T.frame(q, box.adjusted(5, 5, -5, -5), T.METAL[self.seal], .34)

    def _front(self, q):
        for c in self.d:
            if c[0] == "n":
                T.notches(q, *c[1:])
            elif c[0] == "l":
                T.rule(q, c[1], c[3], c[2])
            elif c[0] not in "m%":
                self._text(q, c)

    @staticmethod
    def _text(q, c, text=None, pen=None):
        q.setFont(c[4])
        q.setPen(pen or QColor(c[5]))
        m = QFontMetrics(c[4])
        t = m.elidedText(c[3], Qt.ElideRight, int(c[6])) if c[0] == "e" else text or c[3]
        q.drawText(int(c[1] - (m.horizontalAdvance(t) if c[0] in "r%" else 0)), int(c[2]), t)

    def paintEvent(self, _):
        if not self.seal:
            return
        look = (self.seal, self.alpha, self.size(), self.devicePixelRatioF(), id(self.d))
        if not self.layers or self.layers[0] != look:
            self.layers = look, self._layer(self._back), self._layer(self._front)
        t = time.monotonic() - self.started if self.animate else 1e6
        q = QPainter(self)
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        q.drawPixmap(0, 0, self.layers[1])
        if self.glitter:
            self.glitter.draw(q, t)
        q.setOpacity(.4 + .6 * ease(t / .18))
        q.drawPixmap(0, 0, self.layers[2])
        q.setOpacity(1)
        full = ease(t / FILL)
        for c in self.d:
            if c[0] == "m":
                T.meter(q, *c[1:], filled=full)
            elif c[0] == "%":                       # counts up with the meter
                n, rest = c[3].split("%", 1)
                self._text(q, c, f"{int(n) * full:.0f}%{rest}")
        if self.glitter and self.d and self.r:
            c = self.d[0]                           # the price
            g = self.glitter.glint(t, c[1], QFontMetrics(c[4]).horizontalAdvance(c[3]))
            if g:
                self._text(q, c, pen=QPen(QBrush(g), 1))
        p, z = T.pix(f"seal_{self.seal}", SEAL, self.devicePixelRatioF()), .72 + .28 * pop(t / .32)
        if z == 1:
            q.drawPixmap(2, 2, p)
        else:
            q.translate(2 + SEAL / 2, 2 + SEAL / 2)
            q.scale(z, z)
            q.drawPixmap(-SEAL // 2, -SEAL // 2, p)

    # -- moving and hovering -------------------------------------------------
    def mousePressEvent(self, e):
        self.drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.drag:
            self.move(e.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, _):
        if self.drag:
            self.drag = None
            self.moved.emit(self.x(), self.y())

    def place(self, x, y):
        areas = [m.availableGeometry() for m in QGuiApplication.screens()]
        if areas and not any(a.adjusted(-W + 60, -10, -60, -60).contains(QPoint(x, y)) for a in areas):
            p = QGuiApplication.primaryScreen().availableGeometry()
            x, y = p.center().x() - W // 2, p.top() + 50
        self.move(x, y)

    def enterEvent(self, _):
        self.timer.stop()

    def leaveEvent(self, _):
        if self.isVisible():
            self.timer.start(4000)
