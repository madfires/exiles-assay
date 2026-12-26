"""The bench: last item, ledger, tier list, market and settings."""
import re
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from . import APP, VERSION, shop, stack, theme as T

SLOTS = ["all", "crossbow", "ring", "amulet", "belt", "helmet", "body", "gloves", "boots", "shield", "focus", "quiver", "bow", "weapon", "onehand", "caster", "sceptre"]

RAIL = 186
SMALL = .9                 # everything in this window is drawn at this size. The popup over the game is not


def F(px, weight=400, display=False):
    return T.plain(max(12, round(px * SMALL)), weight, display)


class Text(QLabel):
    """A label that always claims the height its wrapped text needs."""
    def fit(self):
        if self.wordWrap() and self.width() > 20:
            self.setMinimumHeight(max(0, self.heightForWidth(self.width())))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def setText(self, t):
        super().setText(t)
        self.fit()


def nice(t):
    return re.sub(r"^(\d+%? to )", r"+\1", t[0].upper() + t[1:])


def hit(find, *texts, inside=False):
    """Every word typed begins a word of the texts, in any order: "ring" is not in Hungering, but "sword" is in Longsword. inside: anywhere in a word."""
    all_ = " ".join(texts).lower()
    return all(w in all_ if inside else re.search(r"(?:(?<![a-z0-9])|(?<=long)|(?<=great)|(?<=quarter)|(?<=cross)|(?<=war))" + re.escape(w), all_) for w in find.lower().split())


def empty(layout):
    """Takes every row out. Hidden first, because Qt deletes them a moment later."""
    while layout.count():
        x = layout.takeAt(0).widget()
        if x:
            x.hide()
            x.deleteLater()


def wording(text):
    """An item's own words and its class, as one reads them: without the affix headers and the ranges behind the rolls of a Ctrl+Alt+C copy."""
    return re.sub(r"(?<=\d)\([\d.]+-[\d.]+\)", "", " ".join(l for l in text.split("\n") if not l.startswith(("{", "Requires", "---"))))


class Finder(QLineEdit):
    """A search box. It waits until the typing pauses, and Esc empties it."""
    find = Signal()

    def __init__(self, hint):
        super().__init__()
        self.setFont(F(16))
        self.setPlaceholderText(hint)
        self.setClearButtonEnabled(True)
        self.wait = QTimer(self, singleShot=True, interval=160, timeout=self.find.emit)
        self.textChanged.connect(lambda _: self.wait.start())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.text():
            self.clear()
        else:
            super().keyPressEvent(e)


class Elided(QLabel):
    def __init__(self, text, px):
        super().__init__()
        self.full = text
        self.setFont(F(px))
        self.setStyleSheet(f"color:{T.ASH};")
        self.setMinimumWidth(60)

    def resizeEvent(self, _):
        self.setText(QFontMetrics(self.font()).elidedText(self.full, Qt.ElideRight, self.width() - 2))


def label(text="", px=15, colour=None, weight=400, display=False, wrap=False, dim=False):
    w = Text(text)
    w.setFont(F(px, weight, display))
    if colour or dim:
        w.setStyleSheet(f"color:{colour or T.ASH};")
    w.setWordWrap(wrap)
    w.setTextInteractionFlags(Qt.NoTextInteraction)
    return w


TIPS = {                    # what a button does, by its text. The same word on two pages gets its own tip there
    "Search trade": "Opens the trade site in your browser with a search for items like this one. Copy the whole results page (Ctrl+A, Ctrl+C) and the app compares the prices.",
    "Record price": "Tell the app what you sold or bought this for, or the price it did not sell at. Prices of similar items learn from it.",
    "Evaluate": "Prices the item text in the box, just like copying the item in the game.",
    "Clear ledger": "Empties this list for good. Your prices and My shop stay.",
    "Sold": "It sold at this price. Similar items learn from it: a sale within a day means it was worth at least that much.",
    "Didn't sell": "You give up on this price. Similar items go down, more so the longer it was up.",
    "Undo": "Puts the item back up for sale and takes back what the app learned from it.",
    "Set price": "Tell the app what a typical item of this row sells for.",
    "Refresh prices": "Gets the latest exchange rates and unique prices. It also happens by itself once an hour.",
    "Forget all of it": "Removes every listing learning mode kept. Prices go back to what they were without them. Your sales stay.",
    "Save price": "Keeps this price in your price book, on the Market page. You can remove it there.",
}


def button(text, fn=None, quiet=False, tip=None):
    b = QPushButton(text)
    if tip or text in TIPS:
        b.setToolTip(T.tip(tip or TIPS[text]))
    b.setFont(F(15))
    b.setCursor(Qt.PointingHandCursor)
    if quiet:
        b.setProperty("quiet", True)
    if fn:
        b.clicked.connect(lambda *_: fn())
    return b


def ago(ts):
    s = max(0, time.time() - ts)
    return "just now" if s < 60 else f"{s / 60:.0f} min ago" if s < 3600 else f"{s / 3600:.0f} h ago" if s < 86400 else f"{s / 86400:.0f} d ago"


LEARNING = (
    ("What changes a price", (
        ("Your own results", "Always. Mark an item as sold or not sold in My shop or on the popup, or record a price. This counts most, because it really happened. Only similar items of the same kind move."),
        ("Listings you copy", "Only in learning mode. Outside it, copying never changes a price."))),
    ("How to use learning mode", (
        ("The short way", "When the app is unsure about an item that may be valuable, the popup has a button Find similar. It turns learning mode on and shows what to enter in the game's market. Last item in the app has the same button."),
        ("1. Turn it on", "Here or in the tray menu. It is off after every start of the app."),
        ("2. Copy your item", "Copy the item you want to price, without a price on it or from your shop. The count is then for that item, whatever listings you copy next."),
        ("3. Copy listings", "Copy items that have a price on them, or a whole trade page with Ctrl+A, Ctrl+C. Take the cheapest first: if you skip them, the app thinks the item costs more than it does."),
        ("4. Read the popup", "On every listing it shows what your item is worth by now, or how many listings are missing. They need not be the same: it says so when one is too different. Nothing you copied is lost when you copy something else."))),
    ("What it does with them", (
        ("Uniques", "Three listings of the same unique are needed. The third cheapest becomes the price, up or down, so one mistake or joke does not decide. It does not compare rolls."),
        ("Rares", "Three similar listings on the same kind of base are needed, copied one by one or as a page. The app looks at how far off it was on them, what the closest ones ask, and whether better items are cheaper or weaker ones dearer. A price can go up or down."),
        ("A whole page", "Counts most. Sort it by price, lowest first, without a minimum price, with at least ten items on it."),
        ("White items", "Three listings of the same base are needed. Those with the same or a better item level step (75, 80, 81, 82), sockets and quality are the most it is worth, lesser ones the least."),
        ("Blue items", "Compared by the affixes crafters pay for. The third cheapest at least as good is the most it is worth. Three with the same skill levels can raise the price, plainer ones too: yours is worth at least what those cost. So do not copy only dear ones."),
        ("Items it knows already", "The app comes with listings of many kinds of items. There your copies add to those, so a few of them move a price little, and only three close or three better and cheaper ones count in full. Where the app knows nothing, your copies decide. Once its own listings are over a week old, yours count more."),
        ("Your own items", "Skipped, because what you ask says nothing about what others pay."))),
    ("What harms it", (
        ("Overpriced listings", "Do not copy only dear ones. For a unique, and for a white or blue item the app has no prices for, three dear copies become its price. For rares the app is careful with dear ones, but they can still pull a price up. If you see cheaper ones, copy those."),
        ("Spamming copies", "Copying the same listing again adds nothing: at the same price it counts once. Three different listings are better than ten copies of one."),
        ("Odd listings", "Leave out obvious mistakes and jokes. One of them moves a price only so far, but several do harm."))),
    ("How it compares rares", (
        ("Stats", "It looks at the stats buyers pay for: damage per second, defence, life, resistances, skill levels and so on. The more a stat is worth, the more a difference in it counts. Weak rolls, such as 12 life, are left out. Last item lists the ones it used."),
        ("More stats", "More is not always worth more, so a listing counts less the more its stats differ from your item, in either direction. If three better items are cheap, the plainer one is not worth more than the third cheapest."),
        ("Corrupted listings", "They cannot be improved, so they do not count for items that still can."))),
    ("Good to know", (
        ("Asking is not selling", "Listings show what sellers want. Your own sales outrank them for similar rares."),
        ("How long it lasts", "Until you remove it, also after an update of the app. Copies older than a week only count where you have fewer than three newer ones. Each league has its own. It holds 3000 listings, then the oldest go."),
        ("Taking it back", "Remove any page or day of copies below."))),
)


class Slab(QFrame):
    def __init__(self, tile="slab", edge=T.IRON):
        super().__init__()
        self.tile, self.edge = tile, edge

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        T.slab(q, r, self.tile, self.edge, corner=7)
        T.frame(q, r.adjusted(4, 4, -4, -4), self.edge, .45, 6)



class Heading(QWidget):
    """A title with an engraved line running out of it."""
    def __init__(self, text, px=21):
        super().__init__()
        self.text, self.f = text, F(px, display=True)
        self.m = QFontMetrics(self.f)
        self.setFixedHeight(self.m.height() + 4)
        self.setMinimumWidth(self.m.horizontalAdvance(text) + 60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        q.setFont(self.f)
        q.setPen(QColor(T.BONE))
        base = self.m.ascent() + 2
        q.drawText(QPointF(0, base), self.text)
        x, y = self.m.horizontalAdvance(self.text) + 14, base - self.m.xHeight() / 2
        T.diamond(q, x, y + .5, 3.6, T.IRON, True)
        T.diamond(q, x, y + .5, 1.4, T.METAL["treasure"])
        T.rule(q, x + 8, self.width() - 2, y, mid=False)


class Ornament(QWidget):
    def __init__(self, margin=20):
        super().__init__()
        self.margin = margin
        self.setFixedHeight(16)

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        T.rule(q, self.margin, self.width() - self.margin, 7)


class Meter(QWidget):
    """How accurate the price is: a cut scale with a pointer, and what the number means."""
    def __init__(self):
        super().__init__()
        self.p, self.note = None, ""
        self.setFixedHeight(40)

    def set(self, p, note):
        self.p, self.note = p, note
        self.setVisible(p is not None)
        self.update()

    def paintEvent(self, _):
        if self.p is None:
            return
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        c, w = QColor(T.trust_colour(self.p)), 230
        q.setPen(QPen(QColor(T.IRON), 1))
        q.setBrush(QColor(0, 0, 0, 90))
        q.drawRect(QRectF(.5, 8.5, w, 10))
        q.setPen(Qt.NoPen)
        n = 46
        for i in range(n):                    # fine cuts, every tenth part a little apart
            on = (i + .5) / n <= self.p
            q.setBrush(c if on else QColor(255, 240, 210, 24))
            q.drawRect(QRectF(3 + i * (w - 5) / n, 11, 3, 5))
        q.setPen(QPen(QColor(T.IRON), 1))
        for i in range(11):
            x = .5 + i * w / 10
            q.drawLine(QPointF(x, 19), QPointF(x, 23 if i % 5 else 26))
        x = w * self.p
        T.diamond(q, x, 8.5, 5.5, T.PEAT)
        T.diamond(q, x, 8.5, 4, c)
        q.setFont(F(20, display=True))
        q.setPen(c)
        say = f"{self.p * 100:.0f}% accurate"
        q.drawText(QPointF(w + 14, 20), say)
        x = w + 26 + QFontMetrics(q.font()).horizontalAdvance(say)
        q.setFont(F(13))
        q.setPen(QColor(T.ASH))
        q.drawText(QPointF(x, 19), QFontMetrics(q.font()).elidedText(self.note, Qt.ElideRight, int(self.width() - x)))


class Nav(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(37)
        self.setFont(F(21, display=True))

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        if on:
            r = QRectF(self.rect()).adjusted(9, 2, 14, -2)
            T.slab(q, r, "slab", T.IRON, corner=6)
            q.setPen(QPen(QColor(T.IRON), .8))
            q.drawLine(QPointF(r.left() + 12, r.bottom() - 4), QPointF(self.width(), r.bottom() - 4))
        y = self.height() / 2
        T.diamond(q, 21, y, 4, T.METAL["treasure"] if on else T.IRON, not on)
        if on:
            T.diamond(q, 21, y, 6.5, T.IRON, True)
        q.setFont(self.font())
        q.setPen(QColor(T.BONE if on or self.underMouse() or self.hasFocus() else T.ASH))
        q.drawText(self.rect().adjusted(34, 0, 0, 0), Qt.AlignVCenter, self.text())


class AffixRows(QWidget):
    """Every affix with its tier marks and what it does to the price."""
    def __init__(self):
        super().__init__()
        self.r = None

    def set(self, r):
        self.r = r
        n = len(r.contributions) + len(r.unknown) + sum(f.fam.startswith("w_") and all(f is not c[0] for c in r.contributions) for f in r.affixes) if r else 0
        self.setFixedHeight(max(30, n * 28))
        self.update()

    def paintEvent(self, _):
        if not self.r:
            return
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        metal, y, w = T.METAL[self.r.verdict], 0, self.width()
        rows = list(self.r.contributions)
        rows += [(f, None, "dps") for f in self.r.affixes if all(f is not c[0] for c in rows)]
        for f, x, ev in rows:
            good = x is None or x >= 1.7
            T.notches(q, 2, y + 8, f.tier, f.tiers, metal if good else T.ASH)
            q.setFont(F(15, 500))
            q.setPen(QColor(T.BONE if good else T.ASH))
            m = QFontMetrics(q.font())
            q.drawText(QPointF(38, y + 17), m.elidedText(f.text, Qt.ElideRight, w - 270))
            q.setFont(F(14))
            q.setPen(QColor(T.ASH))
            side = {"P": "prefix", "S": "suffix"}.get(f.side, "")
            tier = f"Tier {f.tier} {side}" if f.tier else side
            tier += {"d": ", desecrated", "f": ", fractured", "b": ", bloodmark", "e": ", essence"}.get(f.src, "")
            q.drawText(QPointF(w - 225, y + 17), tier)
            if x is not None:
                q.setFont(F(15, 700))
                q.setPen(QColor(metal if x >= 1.3 else T.BLOOD if x < .9 else T.ASH))
                t = f"×{x:.2f}" if x < 10 else f"×{x:.0f}"
                q.drawText(QPointF(w - 6 - QFontMetrics(q.font()).horizontalAdvance(t), y + 17), t)
            else:
                q.drawText(QPointF(w - 6 - QFontMetrics(q.font()).horizontalAdvance("in DPS"), y + 17), "in DPS")
            T.rule(q, 0, w, y + 25, "#4b4031", False)
            y += 28
        for u in self.r.unknown:
            q.setFont(F(15))
            q.setPen(QColor(T.ASH))
            q.drawText(QPointF(38, y + 17), u)
            q.drawText(QPointF(w - 225, y + 17), "not in the value table")
            y += 28


class Spark(QWidget):
    """Exalted per divine, as recorded on each refresh."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(120)
        self.h = []

    def paintEvent(self, _):
        q = QPainter(self)
        q.setRenderHint(QPainter.Antialiasing)
        q.setFont(F(14))
        if len(self.h) < 2:
            return
        r = QRectF(self.rect()).adjusted(4, 12, -64, -22)
        t0, t1 = self.h[0][0], self.h[-1][0]
        v = [x[1] for x in self.h]
        lo, hi = min(v), max(v)
        hi = hi if hi > lo else lo + 1
        pts = [QPointF(r.x() + r.width() * (t - t0) / max(1, t1 - t0), r.bottom() - r.height() * (e - lo) / (hi - lo)) for t, e, *_ in self.h]
        p = QPainterPath(pts[0])
        for a in pts[1:]:
            p.lineTo(a)
        q.setPen(QPen(QColor(T.METAL["treasure"]), 2))
        q.drawPath(p)
        q.setBrush(QColor(T.METAL["treasure"]))
        q.drawEllipse(pts[-1], 3.5, 3.5)
        q.setPen(QColor(T.BONE))
        q.drawText(pts[-1] + QPointF(9, 5), f"{v[-1]:.0f} ex")
        q.setPen(QColor(T.ASH))
        q.drawText(QPointF(4, self.height() - 4), ago(t0))


class LedgerRow(QStyledItemDelegate):
    def sizeHint(self, *_):
        return QSize(100, 40)

    def paint(self, q, o, i):
        v, price, name, head, when = i.data(Qt.UserRole + 1)
        r = QRectF(o.rect)
        q.save()
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if o.state & (QStyle.State_MouseOver | QStyle.State_HasFocus):
            q.fillRect(r, QColor(255, 236, 200, 16))
        T.rule(q, r.left(), r.right(), r.bottom() - 2, "#4b4031", False)
        q.drawPixmap(QPointF(r.x() + 4, r.y() + 5), T.pix(f"seal_{v}", 30, q.device().devicePixelRatioF()))
        y, w = r.y() + 25, r.width()

        def put(x, t, f, c, wide):
            q.setFont(f)
            q.setPen(QColor(c))
            q.drawText(QPointF(r.x() + x, y), QFontMetrics(f).elidedText(t, Qt.ElideRight, int(wide)))
        put(46, price, F(20, display=True), T.METAL[v], 108)
        c = w - 46 - 106 - 100
        put(152, name, F(16, 500), T.BONE if v != "vendor" else T.ASH, c * .4 - 16)
        put(152 + c * .4, head, F(15), T.ASH, c * .6 - 12)
        put(w - 90, when, F(14), T.ASH, 90)
        q.restore()


class PriceDialog(QDialog):
    def __init__(self, parent, title, engine, suggested=None, kind=None):
        super().__init__(parent)
        name = "Memorize item" if kind == "shop" else "Record price"
        self.setWindowTitle(name)
        self.setMinimumWidth(420)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 20)
        v.setSpacing(12)
        v.addWidget(label(name, 24, display=True))
        v.addWidget(label(title, 15, wrap=True, dim=True))
        h = QHBoxLayout()
        self.kind = QComboBox()
        for t, k in ((("I am selling it for", "shop"),) if kind else ()) + (("Sold for", "sold"), ("Bought for", "bought"), ("Did not sell at", "nosale")):
            self.kind.addItem(t, k)
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 100000)
        self.amount.setDecimals(1)
        self.unit = QComboBox()
        for t, k in (("exalted", 1.0), ("chaos", engine.chaos), ("divine", engine.rates["ex"])):
            self.unit.addItem(t, k)
        if suggested:
            i = 2 if suggested >= .8 * engine.rates["ex"] else 1 if suggested >= 2.5 * engine.chaos else 0
            self.unit.setCurrentIndex(i)
            self.amount.setValue(round(suggested / self.unit.currentData(), 1))
        for w in (self.kind, self.amount, self.unit):
            w.setFont(F(16))
            h.addWidget(w)
        v.addLayout(h)
        v.addWidget(label("The app remembers the item and its price. It learns once you mark it as sold or not sold, here on the popup or under My shop." if kind == "shop" else "Prices that were really paid count most. The app keeps this as a reference for similar items and re-ranks the tier list from it.", 14, wrap=True, dim=True))
        b = QHBoxLayout()
        b.addStretch()
        b.addWidget(button("Cancel", self.reject))
        ok = button("Save price", self.accept)
        ok.setDefault(True)
        b.addWidget(ok)
        v.addLayout(b)
        self.amount.setFocus()
        self.amount.selectAll()

    def value(self):
        return self.amount.value() * self.unit.currentData(), self.kind.currentData()


class Window(QWidget):
    evaluate, trade_item, record_item, trade_combo, record_combo = Signal(str), Signal(object), Signal(object), Signal(object), Signal(object)
    refresh, changed, test_sound, forget, reset_overlay = Signal(), Signal(dict), Signal(str), Signal(float), Signal()

    def __init__(self, ctl):
        super().__init__()
        self.c = ctl
        self.setWindowTitle(APP)
        self.setStyleSheet(T.FINE)
        self.resize(960, 660)
        self.setMinimumSize(820, 540)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        rail = QVBoxLayout()
        rail.setContentsMargins(0, 18, 0, 16)
        rail.setSpacing(2)
        t = label(APP, 29, display=True)
        t.setAlignment(Qt.AlignHCenter)
        rail.addWidget(t)
        rail.addWidget(Ornament())
        rail.addSpacing(6)
        self.pages, self.group = QStackedWidget(), QButtonGroup(self)
        for i, (name, build) in enumerate((("Last item", self._item), ("Ledger", self._ledger), ("Tier list", self._tiers), ("Market", self._market), ("Settings", self._settings))):
            b = Nav(name)
            self.group.addButton(b, i)
            rail.addWidget(b)
            self.pages.addWidget(build())
        b = Nav("My shop")                  # page 5, shown below the ledger
        self.group.addButton(b, 5)
        rail.insertWidget(rail.indexOf(self.group.button(1)) + 1, b)
        self.pages.addWidget(self._shop())
        b = Nav("Learning")                 # page 6, shown below the market
        self.group.addButton(b, 6)
        rail.insertWidget(rail.indexOf(self.group.button(3)) + 1, b)
        self.pages.addWidget(self._learn())
        b = Nav("Multi copy")               # page 7, shown below learning
        self.group.addButton(b, 7)
        rail.insertWidget(rail.indexOf(self.group.button(6)) + 1, b)
        self.pages.addWidget(self._stack())
        for i, t in enumerate(("The item you copied last, with everything behind its price.", "Every item you checked, the newest first.", "Which combinations of affixes are worth the most, by item type.",
                               "Exchange rates, unique prices and the prices you recorded.", "Sounds, the popup and the league.", "What you have up for sale. Mark it as sold or not sold here.", "How the app learns, and the switch for learning mode.", "Copy several things, then paste them all at once.")):
            self.group.button(i).setToolTip(T.tip(t))
        self.group.idClicked.connect(self.go)
        rail.addStretch()
        self.status = label("", 14, wrap=True, dim=True)
        self.status.setContentsMargins(20, 2, 14, 4)
        rail.addWidget(Ornament())
        rail.addWidget(self.status)
        self.u_new = button("", self.c.open_update, tip="Opens the download page on GitHub. The app installs nothing by itself. To keep your settings, ledger and prices, copy the user folder of this version into the new one.")
        self.u_new.hide()
        h = QHBoxLayout()
        h.setContentsMargins(18, 2, 18, 4)
        h.addWidget(self.u_new)
        rail.addLayout(h)
        made = label("Made by madfires", 13, dim=True)
        h = QHBoxLayout()
        h.setContentsMargins(20, 0, 18, 6)
        h.addWidget(made)
        h.addStretch()
        if self.c.updates.repo:
            self.u_git = label(f'<a href="{self.c.updates.link}" style="color:{T.METAL["treasure"]}; text-decoration:none">GitHub</a>', 13)
            self.u_git.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
            self.u_git.setToolTip(T.tip("Opens the app's page on GitHub in your browser."))
            self.u_git.linkActivated.connect(lambda _: self.c.open_github())
            h.addWidget(self.u_git)
        rail.addLayout(h)
        side = QWidget()
        side.setFixedWidth(RAIL)
        side.setLayout(rail)
        root.addWidget(side)
        root.addWidget(self.pages, 1)
        self.finders = {1: self.l_find, 2: self.t_find, 3: self.m_find, 5: self.s_find}
        QShortcut(QKeySequence.Find, self, activated=self._search)
        self.go(0)
        self.fill_update()

    def fill_update(self, said=""):
        """The button in the side bar while a newer version is out, and the line on the Settings page."""
        u = self.c.updates
        self.u_new.setText(f"Get version {u.new}")
        self.u_new.setVisible(bool(u.new))
        if u.repo:
            self.u_said.setText(said or (f"Version {u.new} is out. You have {VERSION}." if u.new else f"You have {VERSION}, the newest version. Checked {ago(u.state['at'])}." if u.state["at"] else f"You have version {VERSION}."))

    def _search(self):
        """Ctrl+F: the search box of the tab that is open, or of the ledger."""
        if self.pages.currentIndex() not in self.finders:
            self.go(1)
        f = self.finders[self.pages.currentIndex()]
        f.setFocus()
        f.selectAll()

    def paintEvent(self, _):
        q = QPainter(self)
        q.fillRect(self.rect(), QBrush(T.pix("stone")))
        q.setRenderHint(QPainter.Antialiasing)
        h = self.height()
        q.fillRect(0, 0, RAIL, h, QColor(0, 0, 0, 82))
        for x, c in ((RAIL - 3.5, QColor(T.IRON)), (RAIL - .5, QColor(0, 0, 0, 200)), (RAIL + .5, QColor(T.IRON))):
            q.setPen(QPen(c, 1))
            q.drawLine(QPointF(x, 0), QPointF(x, h))
        for y in (h * .5, 14, h - 14):
            T.diamond(q, RAIL - 1.5, y, 7, T.PEAT)
            T.diamond(q, RAIL - 1.5, y, 5.5, T.IRON, True)
            T.diamond(q, RAIL - 1.5, y, 2.4, T.METAL["treasure"])
        T.frame(q, QRectF(6, 6, RAIL - 15, h - 12), T.IRON, .5, 9)
        T.frame(q, QRectF(RAIL + 7, 6, self.width() - RAIL - 14, h - 12), T.IRON, .6, 11)

    def go(self, i):
        self.group.button(i).setChecked(True)
        self.pages.setCurrentIndex(i)
        {1: self.fill_ledger, 2: self.fill_tiers, 3: self.fill_market, 4: self.fill_preview, 5: self.fill_shop, 6: self.fill_learning, 7: self.fill_stack}.get(i, lambda: None)()

    @staticmethod
    def _page():
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(28, 22, 26, 22)
        v.setSpacing(11)
        return w, v

    @staticmethod
    def _scroll(inner):
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        s.setWidget(inner)
        return s

    # -- last item ---------------------------------------------------------
    def _item(self):
        w, v = self._page()
        self.empty = QWidget()
        e = QVBoxLayout(self.empty)
        e.setContentsMargins(0, 0, 0, 0)
        e.setSpacing(10)
        e.addWidget(label("Hover an item in the game and press Ctrl+C", 30, display=True))
        e.addWidget(label("The result appears over the game, and here in full. If you want exact affix tiers, use Ctrl+Alt+C.", 16, dim=True, wrap=True))
        g = QHBoxLayout()
        g.setSpacing(12)
        for k, d in (("vendor", "A click. Sell it to a vendor."), ("market", "A beep. List it for a few exalts."), ("treasure", "A chime. Look closer: chaos or divine value."), ("craft", "An anvil. Weak now, strong when finished. WIP.")):
            box = Slab()
            b = QVBoxLayout(box)
            b.setContentsMargins(15, 15, 15, 15)
            s = QLabel()
            s.setPixmap(T.pix(f"seal_{k}", 70, self.devicePixelRatioF()))
            b.addWidget(s)
            b.addWidget(label(T.NAMES[k], 23, T.METAL[k], display=True))
            b.addWidget(label(d, 15, wrap=True), 1)
            b.addWidget(button("Play sound", lambda k=k: self.test_sound.emit(k)), 0, Qt.AlignLeft)
            g.addWidget(box, 1)
        e.addSpacing(8)
        e.addLayout(g)
        v.addWidget(self.empty)
        self.full = QWidget()
        f = QVBoxLayout(self.full)
        f.setContentsMargins(0, 0, 0, 0)
        f.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(18)
        self.i_seal = QLabel()
        top.addWidget(self.i_seal, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.i_price, self.i_range, self.i_head, self.i_name = label("", 44, display=True), label("", 15, dim=True), label("", 19, weight=700, wrap=True), label("", 16)
        for x in (self.i_price, self.i_range, self.i_head, self.i_name):
            col.addWidget(x)
        top.addLayout(col, 1)
        f.addLayout(top)
        self.i_trust = Meter()
        f.addWidget(self.i_trust)
        acts = QHBoxLayout()
        acts.addWidget(button("Find similar", lambda: self.c.find_similar() or self.status.setText("Only gear with known affixes that count can be searched for."), tip="Shows what to search for in the game's market, and turns learning mode on for this item."))
        acts.addWidget(button("Search trade", lambda: self.trade_item.emit(self.c.last)))
        acts.addWidget(button("Record price", lambda: self.record_item.emit(self.c.last)))
        acts.addStretch()
        self.i_ms = label("", 14, dim=True)
        acts.addWidget(self.i_ms)
        f.addLayout(acts)
        f.addWidget(Ornament(0))
        self.i_rows = AffixRows()
        f.addWidget(self.i_rows)
        self.i_why = label("", 16, wrap=True)
        f.addWidget(self.i_why)
        self.i_craft = Slab(edge=T.METAL["craft"])
        cv = QVBoxLayout(self.i_craft)
        cv.setContentsMargins(20, 16, 20, 16)
        self.i_ct, self.i_cs = label("", 21, T.METAL["craft"], display=True, wrap=True), label("", 15, wrap=True)
        cv.addWidget(self.i_ct)
        cv.addWidget(self.i_cs)
        f.addWidget(self.i_craft)
        f.addStretch()
        v.addWidget(self.full, 1)
        self.full.hide()
        v.addStretch()
        h = QHBoxLayout()
        self.paste = QPlainTextEdit()
        self.paste.setPlaceholderText("Or paste an item's text here")
        self.paste.setFixedHeight(52)
        self.paste.setFont(F(14))
        h.addWidget(self.paste, 1)
        h.addWidget(button("Evaluate", lambda: self.evaluate.emit(self.paste.toPlainText())))
        v.addLayout(h)
        return self._scroll(w)

    def show_item(self, r):
        e = self.c.engine
        self.empty.hide()
        self.full.show()
        metal = T.METAL[r.verdict]
        self.i_seal.setPixmap(T.pix(f"seal_{r.verdict}", 104, self.devicePixelRatioF()))
        self.i_price.setText(e.say(r) if r.price else T.NAMES[r.verdict])
        self.i_price.setStyleSheet(f"color:{metal};")
        src = {"model": "Estimated from the value table", "reference": "Pulled towards prices in your book", "lessons": "Taken from similar listings you copied in learning mode", "listings": "Compared with collected listings", "market": "Cached market price"}[r.source]
        likely = f"Likely {e.money(r.low)} to {e.money(r.high)}, tier {r.letter}."
        why = {"safe": "Over 99% of what was worth 10 ex never got this label.", "unclear": "Best guess" + (f", {e.money(r.low)} to {e.money(r.high)}." if r.price >= 2.5 else ", little to go by."),
               "open": f"Best guess from other item types. {likely}"}.get(r.cheap, likely)
        self.i_range.setText(f"{src}. {why}" if r.price else T.NAMES[r.verdict] if r.verdict != "skip" else "")
        self.i_trust.set(r.trust if r.price else None, "Prices like this were that often within 2x of the going asking price.")
        self.i_head.setText(r.headline)
        self.i_name.setText(r.item.name + (f", {r.base}" if r.base and r.base != r.item.name else "") + (f", item level {r.item.ilvl}" if r.item.ilvl else ""))
        self.i_name.setStyleSheet(f"color:{T.RARITY.get(r.item.rarity, T.BONE)};")
        self.i_rows.set(r)
        why = [x for x in (getattr(r, "deal_line", ""), getattr(r, "sure_line", ""), getattr(r, "ask_line", ""), getattr(r, "learn_line", "")) if x] + list(r.reasons)
        if r.reference:
            x = r.reference
            why.append(f"Closest in your price book: {x['title']}, {({'sold': 'sold for', 'bought': 'bought for', 'nosale': 'did not sell at'})[x['kind']]} {e.money(x['price'])}, {ago(x['ts'])}.")
        self.i_why.setText("\n".join(why))
        self.i_ms.setText(f"Evaluated in {r.ms:.1f} ms")
        c = r.craft
        show = bool(c and c["steps"] and (c["flag"] or c["finished"] > 2 * max(r.price, 1)))
        self.i_craft.setVisible(show)
        if show:
            self.i_ct.setText(f"Worth crafting: {c['target']}" + (f", about {e.money(c['finished'])} when it works" if c["finished"] else ""))
            sell = f"Sells as it is for about {e.money(c['resale'])}.\n" if c.get("resale") and c["finished"] else ""
            keep = sell + "Keep: " + ", ".join(f.text for f in c["keep"]) + "\n" if c["keep"] else sell
            odds = f"\nRoughly {max(1, round(c['odds'] * 100))}% per try. A try works when the item ends up worth more than before plus the cost. The game does not publish its odds, so this is an estimate." if c["finished"] else ""
            self.i_cs.setText(keep + "\n".join(f"{i}. {s}" for i, s in enumerate(c["steps"], 1)) + odds)

    # -- ledger --------------------------------------------------------------
    def _ledger(self):
        w, v = self._page()
        v.addWidget(Heading("Ledger", 30))
        self.l_sum = label("", 16, dim=True, wrap=True)
        v.addWidget(self.l_sum)
        self.l_find = Finder("Search by name, affix or verdict, for example: ring fire res")
        self.l_find.find.connect(self._sift)
        v.addWidget(self.l_find)
        self.l_list = QListWidget()
        self.l_list.setIconSize(QSize(34, 34))
        self.l_list.setFont(F(16))
        self.l_list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.l_list.setMouseTracking(True)
        self.l_list.setItemDelegate(LedgerRow(self.l_list))
        self.l_list.itemActivated.connect(self._open_row)
        self.l_list.itemClicked.connect(self._open_row)
        v.addWidget(self.l_list, 1)
        h = QHBoxLayout()
        h.addStretch()
        h.addWidget(button("Clear ledger", self.c.clear_ledger))
        v.addLayout(h)
        return w

    def fill_ledger(self):
        e, rows = self.c.engine, self.c.ledger
        self.l_list.clear()
        keep = [r for r in rows if r["verdict"] in ("market", "treasure", "craft")]
        self.l_all = (f"{len(rows)} items checked. {len(keep)} worth keeping, with a combined estimate of {e.money(sum(r['price'] for r in keep))}." if rows else "Nothing checked yet. Copy an item in the game and it will be listed here.")
        for r in reversed(rows):
            it = QListWidgetItem(f"{T.NAMES[r['verdict']]}, {r['name']}, {r['headline']}")
            it.setData(Qt.UserRole, r["text"])
            it.setData(Qt.UserRole + 2, wording(r["text"]))
            it.setData(Qt.UserRole + 1, (r["verdict"], r.get("say") or e.money(r["price"]) if r["price"] else T.NAMES[r["verdict"]], r["name"], r["headline"], ago(r["ts"])))
            self.l_list.addItem(it)
        self._sift()

    def _sift(self):
        """Shows the rows of the ledger that match the search box."""
        find, n = self.l_find.text(), 0
        for i in range(self.l_list.count()):
            it = self.l_list.item(i)
            on = hit(find, it.text(), it.data(Qt.UserRole + 2))
            it.setHidden(not on)
            n += on
        self.l_sum.setText(self.l_all if not find.strip() else f"{n} of {self.l_list.count()} items match." if n else "No item matches. Try fewer words.")

    def _open_row(self, it):
        self.c.revisit(it.data(Qt.UserRole))
        self.go(0)

    # -- your own shop -------------------------------------------------------
    def _shop(self):
        w, v = self._page()
        v.addWidget(Heading("My shop", 30))
        self.s_sum = label("", 16, dim=True, wrap=True)
        v.addWidget(self.s_sum)
        self.s_find = Finder("Search by name, base or affix")
        self.s_find.find.connect(self.fill_shop)
        v.addWidget(self.s_find)
        self.s_rows = QVBoxLayout()
        self.s_rows.setSpacing(4)
        v.addLayout(self.s_rows)
        v.addStretch()
        return self._scroll(w)

    def fill_shop(self):
        e, rows = self.c.engine, self.c.shop
        empty(self.s_rows)
        sold, unsold, up, near = shop.summary(rows)
        self.s_sum.setText(f"{up} for sale, {sold} sold, {unsold} did not sell." + (f" The app was within 2x on {near} of the {sold} sold." if sold else "") if rows else
                           "Empty. Copy a priced item in your shop tab twice quickly, or press Memorize on the popup. When it sells, or when you give up on the price, mark it here. The app learns from both.")
        find = self.s_find.text().strip()
        self.s_find.setVisible(bool(rows))
        rows = [r for r in rows if hit(find, r["name"], r["base"], wording(r.get("text", "")))]
        if find:
            self.s_sum.setText(f"{len(rows)} of {len(self.c.shop)} items match." if rows else "No item matches. Try fewer words.")
        for title, part in (("For sale", [r for r in rows if r["status"] == "up"]), ("Finished", [r for r in rows if r["status"] != "up"][-30:])):
            if part:
                self.s_rows.addWidget(Heading(title))
            for d in reversed(part):
                bx = QWidget()
                h = QHBoxLayout(bx)
                h.setContentsMargins(0, 2, 0, 2)
                t = QVBoxLayout()
                t.setSpacing(0)
                t.addWidget(label(f"{d['name']}, {d['base']}", 16, wrap=True))
                t.addWidget(label(shop.line(d, e.money, d["app"]) + f" The app said {e.money(d['app'])}." + (f" Last seen there {ago(d['seen'])}." if d["status"] == "up" and d.get("seen") else ""), 14, wrap=True, dim=True))
                h.addLayout(t, 1)
                if d["status"] == "up":
                    h.addWidget(button("Sold", lambda d=d: self.c.settle(d, "sold")))
                    h.addWidget(button("Didn't sell", lambda d=d: self.c.settle(d, "unsold")))
                else:
                    h.addWidget(button("Undo", lambda d=d: self.c.reopen(d), True))
                h.addWidget(button("Remove", lambda d=d: self.c.forget_deal(d), True, "Takes the item off this list, for example when it is not yours. What the app already learned from it stays: press Undo first to take that back too."))
                self.s_rows.addWidget(bx)

    # -- tier list ------------------------------------------------------------
    def _tiers(self):
        w, v = self._page()
        h = QHBoxLayout()
        h.addWidget(Heading("Tier list", 30))
        self.t_slot = QComboBox()
        self.t_slot.setFont(F(16))
        self.t_slot.setMinimumWidth(190)
        for s in SLOTS:
            self.t_slot.addItem("All slots" if s == "all" else self.c.engine.v["slots"][s]["title"], s)
        self.t_slot.currentIndexChanged.connect(self.fill_tiers)
        h.addWidget(self.t_slot)
        v.addLayout(h)
        self.t_find = Finder("Search by combo or affix, for example: spirit")
        self.t_find.find.connect(self.fill_tiers)
        v.addWidget(self.t_find)
        self.t_note = label("", 15, wrap=True, dim=True)
        v.addWidget(self.t_note)
        self.t_box = QWidget()
        self.t_lay = QVBoxLayout(self.t_box)
        self.t_lay.setContentsMargins(0, 0, 8, 0)
        self.t_lay.setSpacing(8)
        v.addWidget(self._scroll(self.t_box), 1)
        return w

    def fill_tiers(self, *_):
        empty(self.t_lay)
        e, slot = self.c.engine, self.t_slot.currentData()
        find = self.t_find.text().strip()
        rows = [r for r in e.tier_list() if slot in ("all", r["combo"]["slot"]) and
                hit(find, r["combo"]["name"], r["combo"]["why"], e.v["slots"][r["combo"]["slot"]]["title"], *(f.text for f in r["affixes"]))]
        cut = {"S": f"1 divine and up ({e.rates['ex']:.0f} ex)", "A": f"{e.money(e.chime_ex)} and up. The chime starts here.", "B": f"1 chaos and up ({e.chaos:.0f} ex)", "C": f"{e.set['beep_ex']:.0f} ex and up. The beep starts here.", "D": "Vendor, unless the rolls are perfect"}
        worth = [x for x in e.affix_list(slot) if x[1] >= 1.15 and hit(find, x[0])] if slot != "all" else []
        self.t_note.setText("Nothing matches. Try fewer words" + (", or All slots." if slot != "all" else ".") if find and not rows and not worth else "Prices are for a typical good roll of each combo, at today's exchange rate. They move when rates refresh and when you record a price.")
        for l in "SABCD":
            band = [r for r in rows if r["letter"] == l]
            if not band:
                continue
            bx = QWidget()
            bx.setFixedHeight(50)
            g = QHBoxLayout(bx)
            g.setContentsMargins(0, 8, 0, 0)
            g.addWidget(label(l, 40, T.LETTER[l], display=True), 0, Qt.AlignBottom)
            c = label(cut[l], 15, dim=True)
            c.setContentsMargins(6, 0, 0, 9)
            g.addWidget(c, 1, Qt.AlignBottom)
            self.t_lay.addWidget(bx)
            for r in band:
                self.t_lay.addWidget(self._combo(r, l))
        if worth:
            self.t_lay.addWidget(Heading("What each affix is worth here"))
            self.t_lay.addWidget(label("Average price multiplier. 'Sold' values are adjusted to items that sold for 1 to 5 divine, 'listed' values come from live listings, the rest are estimates.", 15, dim=True, wrap=True))
            bx = Slab()
            g = QGridLayout(bx)
            g.setContentsMargins(20, 14, 20, 14)
            g.setHorizontalSpacing(26)
            items = worth
            half = (len(items) + 1) // 2
            bx.setFixedHeight(half * 24 + 32)
            for i, (n, m, ev, side) in enumerate(items):
                col = 0 if i < half else 3
                g.addWidget(label(n, 15), i % half, col)
                g.addWidget(label(f"×{m:g}", 15, T.METAL["treasure"] if m >= 4 else T.METAL["market"] if m >= 2 else T.ASH, 700), i % half, col + 1, Qt.AlignRight)
                g.addWidget(label({"m": "listed", "s": "sold"}.get(ev, "estimate"), 14, dim=True), i % half, col + 2)
            g.setColumnStretch(0, 1)
            g.setColumnStretch(3, 1)
            self.t_lay.addWidget(bx)
        self.t_lay.addStretch()
        kids = [self.t_lay.itemAt(i).widget() for i in range(self.t_lay.count()) if self.t_lay.itemAt(i).widget()]
        self.t_box.setMinimumHeight(sum(max(k.minimumHeight(), k.sizeHint().height()) if k.minimumHeight() != k.maximumHeight() else k.minimumHeight() for k in kids) + 8 * len(kids) + 12)

    def _combo(self, r, l):
        e, c = self.c.engine, r["combo"]
        b = Slab()
        h = QHBoxLayout(b)
        h.setContentsMargins(20, 11, 14, 11)
        h.setSpacing(14)
        p = label(e.money(r["ex"]), 23, T.LETTER[l], display=True)
        p.setFixedWidth(94)
        h.addWidget(p)
        m = QVBoxLayout()
        m.setSpacing(1)
        b.setFixedHeight(80)
        m.addWidget(label(f"{c['name']}  <span style='color:{T.ASH};font-weight:400'>{e.v['slots'][c['slot']]['title'].lower()}</span>", 16, weight=700))
        ex = ", ".join(nice(f.text) for f in r["affixes"])
        m.addWidget(Elided(ex, 14))
        ref = r["reference"]
        ev = "Affix values from sold items and live listings" if r["measured"] >= .6 else "Affix values partly measured" if r["measured"] > .15 else "Estimate, no listing data yet"
        m.addWidget(label(f"Reference: {e.money(ref['price'])}, {ago(ref['ts'])}" if ref else ev, 14, T.METAL["craft"] if ref else T.ASH))
        h.addLayout(m, 1)
        h.addWidget(button("Search trade", lambda: self.trade_combo.emit(r), True))
        h.addWidget(button("Set price", lambda: self.record_combo.emit(r), True))
        b.setToolTip(f"{c['why']}<br><br>{ex}")
        return b

    # -- market ----------------------------------------------------------------
    def _market(self):
        w, v = self._page()
        h = QHBoxLayout()
        h.addWidget(Heading("Market", 30))
        self.m_btn = button("Refresh prices", self.refresh.emit)
        h.addWidget(self.m_btn)
        v.addLayout(h)
        self.m_rate = label("", 25, T.METAL["treasure"], display=True)
        self.m_info = label("", 15, wrap=True, dim=True)
        self.m_err = label("", 15, T.BLOOD, wrap=True)
        for x in (self.m_rate, self.m_info, self.m_err):
            v.addWidget(x)
        self.m_spark = Spark()
        v.addWidget(self.m_spark)
        v.addWidget(Heading("Cached uniques"))
        self.m_find = Finder("Find a unique by name or base")
        self.m_find.find.connect(self._uniques)
        v.addWidget(self.m_find)
        self.m_u = label("", 15, wrap=True)
        v.addWidget(self.m_u)
        v.addWidget(Heading("Your price book"))
        self.b_find = Finder("Search your price book")
        self.b_find.find.connect(self._fill_book)
        v.addWidget(self.b_find)
        self.m_book = QVBoxLayout()
        self.m_book.setSpacing(2)
        v.addLayout(self.m_book)
        v.addStretch()
        return self._scroll(w)

    def fill_market(self):
        e, m = self.c.engine, self.c.market
        self.m_rate.setText(f"1 divine is {e.rates['ex']:.0f} exalted, or {e.rates['chaos']:.1f} chaos")
        n = sum(len(x) for x in m.state["uniques"].values())
        self.m_info.setText(f"{n} unique prices cached for {m.league}, updated {ago(m.state['at'])}. Prices refresh once an hour while the app is open." if m.state["at"] else "No live prices yet. These rates are the built-in ones from 21 December 2026.")
        self.m_err.setText(self.c.market_error)
        self.m_err.setVisible(bool(self.c.market_error))
        self.m_btn.setEnabled(not self.c.refreshing)
        self.m_btn.setText("Refreshing" if self.c.refreshing else "Refresh prices")
        self.m_spark.h = m.state["history"]
        self.m_spark.setVisible(len(self.m_spark.h) > 1)
        self.m_spark.update()
        self._uniques()
        self._fill_book()

    # -- learning --------------------------------------------------------------
    def _learn(self):
        w, v = self._page()
        h = QHBoxLayout()
        h.addWidget(Heading("Learning", 30))
        self.m_learn = button("", lambda: self.c.set_learning(not self.c.learning), tip="While it is on, priced listings you copy change the prices of like items. It turns itself off when the app closes. What it learned stays.")
        h.addWidget(self.m_learn)
        v.addLayout(h)
        h = QHBoxLayout()
        h.setSpacing(18)
        h.addWidget(button("Show the guide", self._replay, tip="Every step again, for the item you copied last."))
        self.m_guide, self.m_offer = QCheckBox("Show the steps"), QCheckBox("Offer Find similar on the popup")
        for x, k in ((self.m_guide, "guide"), (self.m_offer, "similar")):
            x.setFont(F(15))
            x.toggled.connect(lambda on, k=k: on != self.c.settings[k] and self.changed.emit({k: on}))
            h.addWidget(x)
        h.addStretch()
        v.addLayout(h)
        self.m_state = label("", 16, wrap=True)
        v.addWidget(self.m_state)
        self.m_mine = label("", 15, wrap=True, colour=T.METAL["treasure"])
        v.addWidget(self.m_mine)
        for title, rows in LEARNING:
            v.addWidget(Heading(title))
            for a, b in rows:
                h = QHBoxLayout()
                h.setSpacing(18)
                x = label(a, 16, T.METAL["treasure"])
                x.setFixedWidth(160)
                h.addWidget(x, 0, Qt.AlignTop)
                h.addWidget(label(b, 15, wrap=True), 1)
                v.addLayout(h)
        v.addWidget(Heading("What it kept"))
        self.m_none = label("Nothing yet.", 15, dim=True, wrap=True)
        v.addWidget(self.m_none)
        self.m_lessons = QVBoxLayout()
        self.m_lessons.setSpacing(2)
        v.addLayout(self.m_lessons)
        self.m_forget = button("Forget all of it", self.c.forget_lesson)
        v.addWidget(self.m_forget, 0, Qt.AlignLeft)
        v.addStretch()
        return self._scroll(w)

    def _replay(self):
        if not self.c.find_similar(steps=True):
            self.status.setText("Copy a rare or blue item in the game first. The guide then shows what to enter for it.")

    def fill_learning(self):
        self.m_guide.setChecked(self.c.settings["guide"])
        self.m_offer.setChecked(self.c.settings["similar"])
        on = self.c.learning
        self.m_learn.setText("Turn off" if on else "Turn on")
        self.m_state.setText("Learning mode is on. Copy priced listings, and the popup says what became of each." if on else "Learning mode is off. Listings you copy change no price. Turn it on first, then copy.")
        self.m_state.setStyleSheet(f"color:{T.METAL['craft'] if on else T.ASH};")
        mine = [x for x, _ in self.c.progress()]
        self.m_mine.setText("\n".join(mine))
        self.m_mine.setVisible(bool(mine))
        empty(self.m_lessons)
        self.m_none.setVisible(not self.c.lessons.batches)
        for b in reversed(self.c.lessons.batches[-25:]):
            bx = QWidget()
            h = QHBoxLayout(bx)
            h.setContentsMargins(0, 2, 0, 2)
            h.addWidget(label(f"{b['title']}, {len(b['rows'])} listing{'' if len(b['rows']) == 1 else 's'}{'' if b['page'] else ', can only lower prices'}, {ago(b['ts'])}", 15), 1)
            h.addWidget(button("Remove", lambda i=b["id"]: self.c.forget_lesson(i), True, "Forgets these listings. They no longer change any price."))
            self.m_lessons.addWidget(bx)
        self.m_forget.setVisible(len(self.c.lessons.batches) > 1)

    # -- multi copy ------------------------------------------------------------
    def _stack(self):
        w, v = self._page()
        h = QHBoxLayout()
        h.addWidget(Heading("Multi copy", 30))
        self.k_btn = button("", lambda: self.c.set_stack(not self.c.stack.on), tip="While it is on, every copy is added to the ones before it, in every program. It is off again when the app starts.")
        h.addWidget(self.k_btn)
        v.addLayout(h)
        self.k_state = label("", 16, wrap=True)
        v.addWidget(self.k_state)
        v.addWidget(label("Copy as many things as you like, then press Ctrl+V once. They are pasted together with an empty line between them, and the next copy starts a new stack. "
                          "The clipboard is emptied two seconds after the paste. Items you copy are still priced one by one.", 15, dim=True, wrap=True))
        x = QCheckBox("Hold PoE 2 items only, no other text")
        x.setFont(F(16))
        x.setChecked(bool(self.c.settings["stack_items"]))
        x.toggled.connect(lambda on: self.changed.emit({"stack_items": on}))
        v.addWidget(x)
        v.addWidget(Heading("On the clipboard"))
        self.k_none = label("Nothing yet.", 15, dim=True)
        v.addWidget(self.k_none)
        self.k_rows = QVBoxLayout()
        self.k_rows.setSpacing(2)
        v.addLayout(self.k_rows)
        self.k_drop = button("Remove all", self.c.drop_copy, tip="Empties the stack and the clipboard without pasting.")
        v.addWidget(self.k_drop, 0, Qt.AlignLeft)
        v.addStretch()
        return self._scroll(w)

    def fill_stack(self):
        s = self.c.stack
        n = len(s.items)
        self.k_btn.setText("Turn off" if s.on else "Turn on")
        self.k_state.setText(f"Multi copy is on. {n} cop{'y' if n == 1 else 'ies'} ready to paste." if n else "Multi copy is on. Start copying." if s.on else "Multi copy is off.")
        self.k_state.setStyleSheet(f"color:{T.METAL['craft'] if s.on else T.ASH};")
        empty(self.k_rows)
        self.k_none.setVisible(not n)
        self.k_drop.setVisible(n > 1)
        if n > 30:
            self.k_rows.addWidget(label(f"The latest 30 of {n} are shown.", 15, dim=True))
        for i in range(n - 1, max(-1, n - 31), -1):
            bx = QWidget()
            h = QHBoxLayout(bx)
            h.setContentsMargins(0, 2, 0, 2)
            x = Elided(f"{i + 1}.  {stack.title(s.items[i])}", 15)
            x.setTextFormat(Qt.PlainText)               # it can be any text, also a web page's code
            h.addWidget(x, 1)
            h.addWidget(button("Remove", lambda i=i: self.c.drop_copy(i), True, "Takes this copy out. The others stay on the clipboard."))
            self.k_rows.addWidget(bx)

    def _fill_book(self):
        empty(self.m_book)
        e, find = self.c.engine, self.b_find.text().strip()
        self.b_find.setVisible(bool(self.c.book.rows))
        rows = [r for r in self.c.book.rows if hit(find, r["title"], r.get("base", ""), *r.get("text", ()), {"sold": "sold", "bought": "bought", "nosale": "did not sell"}[r["kind"]])]
        rows, n = rows[-25:], len(rows)
        if n > 25:
            self.m_book.addWidget(label(f"{n} prices. The latest 25 are shown.", 15, dim=True))
        if find and not rows:
            self.m_book.addWidget(label("No price matches. Try fewer words.", 15, dim=True))
        elif not rows:
            self.m_book.addWidget(label("Empty. Outside learning mode, prices change only when you mark an item under My shop as sold or not sold, or record what you paid or got for one.", 15, dim=True, wrap=True))
        for r in reversed(rows):
            bx = QWidget()
            h = QHBoxLayout(bx)
            h.setContentsMargins(0, 2, 0, 2)
            h.addWidget(label(f"{ {'sold': 'Sold for', 'bought': 'Bought for', 'nosale': 'Did not sell at'}[r['kind']]} {e.money(r['price'])}", 15, T.METAL["craft"]))
            h.addWidget(label(f"{r['title']}, {ago(r['ts'])}", 15, dim=True), 1)
            h.addWidget(button("Remove", lambda ts=r["ts"]: self.forget.emit(ts), True, "Takes this price out of your book. Similar items no longer learn from it."))
            self.m_book.addWidget(bx)

    def _uniques(self, *_):
        e, t = self.c.engine, self.m_find.text().strip()
        rows = [r for v in e.uniques.values() for r in v if hit(t, r["name"], r["base"], inside=True)]
        rows.sort(key=lambda r: -r["div"])
        self.m_u.setText("\n".join(f"{e.money(r['div'] * e.rates['ex'])}    {r['name']}, {r['base']}{' (' + r['variant'] + ')' if r.get('variant') else ''}{', corrupted' if r['corrupted'] else ''}    {r['count']} listed" for r in rows[:14 if t else 10])
                          or ("No cached unique matches." if e.uniques else "Unique prices arrive with the first refresh."))

    def fill_preview(self):
        n, v = self.c.preview()
        say = ", ".join(f"{v.get(k, 0)} {w}{'' if v.get(k, 0) == 1 else 's'}" for k, w in (("vendor", "click"), ("market", "beep"), ("treasure", "chime"), ("craft", "anvil")))
        self.s_prev.setText(f"Your last {n} items with these settings: {say}."
                            if n else "Check some items first, then this line shows how they would sound.")

    # -- settings ----------------------------------------------------------------
    def _settings(self):
        w, v = self._page()
        s = self.c.settings
        v.addWidget(Heading("Settings", 30))

        def section(t):
            v.addWidget(Heading(t))
            f = QFormLayout()
            f.setHorizontalSpacing(24)
            f.setVerticalSpacing(8)
            f.setLabelAlignment(Qt.AlignLeft)
            v.addLayout(f)
            return f

        def row(f, t, x, note=None):
            x.setFont(F(16))
            a = label(t, 16)
            a.setFixedWidth(226)
            a.setContentsMargins(0, 3, 0, 0)
            f.addRow(a, x)
            if note:
                f.addRow(label("", 13), label(note, 14, dim=True, wrap=True))

        def spin(key, lo, hi, dec, suffix):
            x = QDoubleSpinBox()
            x.setRange(lo, hi)
            x.setDecimals(dec)
            x.setSuffix(suffix)
            x.setValue(s[key])
            x.setMaximumWidth(165)
            x.valueChanged.connect(lambda val: self.changed.emit({key: val}))
            return x

        def slider(key, lo, hi):
            x = QSlider(Qt.Horizontal)
            x.setRange(lo, hi)
            x.setValue(int(s[key]))
            x.setMaximumWidth(260)
            x.valueChanged.connect(lambda val: self.changed.emit({key: val}))
            return x

        def check(key, text):
            x = QCheckBox(text)
            x.setFont(F(16))
            x.setChecked(bool(s[key]))
            x.toggled.connect(lambda val: self.changed.emit({key: val}))
            return x
        f = section("When each sound plays")
        row(f, "Beep from", spin("beep_ex", 1, 500, 0, " exalted"))
        row(f, "Chime from", spin("chime_chaos", 1, 500, 0, " chaos"), "Measured in chaos, so it keeps its meaning as exalts inflate.")
        row(f, "Anvil (WIP), finished value from", spin("craft_min_div", .1, 50, 1, " divine"))
        row(f, "Anvil (WIP), bases that sell from", spin("base_min_ex", 1, 2000, 0, " exalted"), "Bare bases and extra sockets, sold as they are.")
        h = QHBoxLayout()
        h.setSpacing(12)
        h.addWidget(label("Only sure hits", 15, dim=True))
        h.addWidget(slider("sensitivity", 0, 100))
        h.addWidget(label("Everything possible", 15, dim=True))
        h.addStretch()
        a = label("Sensitivity", 16)
        a.setFixedWidth(226)
        f.addRow(a, h)
        self.s_prev = label("", 15, wrap=True, colour=T.METAL["market"])
        f.addRow(label("", 13), self.s_prev)
        f.addRow(check("beep_unrated", "Beep on affixes the app cannot rate"))
        self.s_timer = QTimer(self, singleShot=True, interval=150, timeout=self.fill_preview)
        self.changed.connect(lambda _: self.s_timer.start())
        f = section("Sound")
        row(f, "Volume", slider("volume", 0, 100))
        h = QHBoxLayout()
        for k in ("vendor", "market", "treasure", "craft"):
            h.addWidget(button("Play " + {"vendor": "click", "market": "beep", "treasure": "chime", "craft": "anvil (WIP)"}[k], lambda k=k: self.test_sound.emit(k)))
        h.addStretch()
        f.addRow(label(""), h)
        h.setSpacing(8)
        f = section("Overlay")
        f.addRow(check("overlay", "Show the card over the game"))
        f.addRow(check("vendor_card", "Show it for vendor items too"))
        f.addRow(check("double_copy", "Copying a priced item twice quickly puts it in My shop"))
        f.addRow(check("animate", "Glitter and moving light, more of it the more an item is worth"))
        row(f, "Stays for good items", spin("hold", 3, 120, 0, " seconds"))
        row(f, "Opacity", slider("opacity", 40, 100))
        f.addRow(button("Reset position", self.reset_overlay.emit), label("Drag the card anywhere. The game must run in Windowed Fullscreen.", 14, dim=True, wrap=True))
        f = section("Market data")
        x = QComboBox()
        x.setEditable(True)
        x.addItems(["Conquerors of Wraeclast", "HC Conquerors of Wraeclast", "Standard", "Hardcore"])
        x.setCurrentText(s["league"])
        x.setMaximumWidth(300)
        x.lineEdit().editingFinished.connect(lambda: self.changed.emit({"league": x.currentText().strip()}))
        x.activated.connect(lambda _: self.changed.emit({"league": x.currentText().strip()}))
        row(f, "League", x)
        f.addRow(check("auto_refresh", "Refresh rates and uniques every hour"))
        if self.c.updates.repo:
            f = section("Updates")
            f.addRow(check("updates", "Tell me when a new version is out"))
            h = QHBoxLayout()
            h.setSpacing(8)
            h.addWidget(button("Check now", lambda: self.c.look_for_update(True), tip="Asks GitHub for the number of the newest version."))
            h.addWidget(button("GitHub page", self.c.open_github, tip="Opens the app's page on GitHub in your browser."))
            h.addStretch()
            self.u_said = label("", 15, wrap=True)
            f.addRow(self.u_said)
            f.addRow(h)
            f.addRow(label("Once a day the app asks GitHub for the newest version number. It downloads and installs nothing, and sends nothing about you or your items.", 14, dim=True, wrap=True))
        v.addStretch()
        v.addWidget(label("Affix data from Path of Building PoE2 0.27, base tiers from NeverSink's filter of 19 December, affix values from poe2way.com listing samples and poe2fun.com sale history, base prices from poexile.tools and poe2way.com, live prices from poe.ninja. Not affiliated with or endorsed by Grinding Gear Games.", 13, dim=True, wrap=True))
        return self._scroll(w)
