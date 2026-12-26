"""Stone, iron and four metals. Every verdict owns one metal, and that metal is the only strong colour on screen."""
from pathlib import Path

from PySide6.QtCore import QDir, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

ASSETS = Path(__file__).resolve().parent.parent / "assets"
QDir.addSearchPath("art", str(ASSETS / "art"))      # the style sheet says art:tick.png. With the full path, a folder like "Tom's games" or "é" broke every rule after it
PEAT, STONE, IRON, BONE, ASH, BLOOD = "#1d1914", "#2b251d", "#6f6048", "#ddd2ba", "#a3967e", "#b5483a"
METAL = {"vendor": "#a2a7a8", "market": "#d98d58", "treasure": "#e8b84a", "craft": "#7fc2aa", "skip": "#a3967e"}
RARITY = {"Normal": "#ddd2ba", "Magic": "#8f9ff0", "Rare": "#eadf7a", "Unique": "#d07c43"}
NAMES = {"vendor": "Vendor", "market": "Market", "treasure": "Investigate", "craft": "Craft", "skip": "Not appraised"}
LETTER = {"S": METAL["treasure"], "A": METAL["market"], "B": METAL["craft"], "C": BONE, "D": ASH}
_pix, _fam = {}, {}


def load_fonts():
    for key, f in (("display", "GrenzeGotisch.ttf"), ("text", "AlegreyaSans-Regular.ttf"), ("m", "AlegreyaSans-Medium.ttf"), ("b", "AlegreyaSans-Bold.ttf")):
        i = QFontDatabase.addApplicationFont(str(ASSETS / "fonts" / f))
        fam = QFontDatabase.applicationFontFamilies(i)
        _fam[key] = fam[0] if fam else ("Georgia" if key == "display" else "Segoe UI")


def font(px, weight=400, display=False):
    f = QFont(_fam.get("display" if display else "text", "Segoe UI"))
    f.setPixelSize(int(px))
    f.setWeight(QFont.Weight(500 if display and weight == 400 else weight))
    for tag in ("lnum", "tnum") if not display else ("lnum",):
        f.setFeature(QFont.Tag(tag), 1)
    return f


def plain(px, weight=400, display=False):
    """The easier to read fonts of the app window, both part of Windows. Without them it falls back to the popup's own."""
    f = font(px, weight, display)
    f.setFamilies(["Cambria" if display else "Corbel", f.family()])
    return f


def pix(name, size=None, ratio=1.0):
    k = (name, size, ratio)
    if k not in _pix:
        p = QPixmap(str(ASSETS / "art" / f"{name}.png"))
        if size:
            p = p.scaled(int(size * ratio), int(size * ratio), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.setDevicePixelRatio(ratio)
        _pix[k] = p
    return _pix[k]


def chipped(r: QRectF, c=9):
    """A rectangle with its corners knocked off unevenly, like cut slate."""
    p = QPainterPath()
    x, y, w, h = r.x(), r.y(), r.width(), r.height()
    pts = [(c * 1.3, 0), (w - c, 0), (w - c * .35, c * .4), (w, c * 1.1), (w, h - c * .8), (w - c * 1.2, h), (c * .7, h), (c * .2, h - c * .5), (0, h - c * 1.4), (0, c * .9)]
    p.moveTo(x + pts[0][0], y + pts[0][1])
    for a, b in pts[1:]:
        p.lineTo(x + a, y + b)
    p.closeSubpath()
    return p


def diamond(q, x, y, s, colour, hollow=False):
    q.setPen(QPen(QColor(colour), 1) if hollow else Qt.NoPen)
    q.setBrush(Qt.NoBrush if hollow else QColor(colour))
    q.drawPolygon([QPointF(x - s, y), QPointF(x, y - s), QPointF(x + s, y), QPointF(x, y + s)])


def rule(q, x0, x1, y, colour=IRON, mid=True):
    """An engraved line: dark cut, light edge, thinning out at the ends, a diamond in the middle."""
    y = int(y) + .5
    for dy, c, a in ((0, QColor(0, 0, 0), 170), (1, QColor(colour), 210)):
        g = QLinearGradient(x0, 0, x1, 0)
        for at, k in ((0, 0), (.12, 1), (.88, 1), (1, 0)):
            g.setColorAt(at, QColor(c.red(), c.green(), c.blue(), int(a * k)))
        q.setPen(QPen(QBrush(g), 1))
        q.drawLine(QPointF(x0, y + dy), QPointF(x1, y + dy))
    if mid:
        x = (x0 + x1) / 2
        diamond(q, x, y + .5, 4.5, PEAT)
        diamond(q, x, y + .5, 3.2, colour)
        for d in (-9, 9):
            diamond(q, x + d, y + .5, 1.5, colour)


def corners(q, r: QRectF, colour=IRON, s=13):
    """A bracket, an inner hook and a stud in every corner of r."""
    for sx, sy, x, y in ((1, 1, r.left(), r.top()), (-1, 1, r.right(), r.top()), (1, -1, r.left(), r.bottom()), (-1, -1, r.right(), r.bottom())):
        at = lambda a, b: QPointF(x + sx * a, y + sy * b)
        q.setBrush(Qt.NoBrush)
        q.setPen(QPen(QColor(colour), 1.1))
        q.drawPolyline([at(s * 1.7, 0), at(s * .55, 0), at(0, s * .55), at(0, s * 1.7)])
        q.drawPolyline([at(s * 1.05, s * .3), at(s * .62, s * .3), at(s * .3, s * .62), at(s * .3, s * 1.05)])
        p = at(s * .72, s * .72)
        diamond(q, p.x(), p.y(), 1.7, colour)


def frame(q, r: QRectF, colour=IRON, alpha=1.0, s=8):
    """A hairline inside a panel, broken at the corners by brackets."""
    q.save()
    q.setOpacity(alpha)
    q.setPen(QPen(QColor(colour), .8))
    k = s * 1.7
    for a, b in ((r.topLeft() + QPointF(k, 0), r.topRight() - QPointF(k, 0)), (r.bottomLeft() + QPointF(k, 0), r.bottomRight() - QPointF(k, 0)),
                 (r.topLeft() + QPointF(0, k), r.bottomLeft() - QPointF(0, k)), (r.topRight() + QPointF(0, k), r.bottomRight() - QPointF(0, k))):
        q.drawLine(a, b)
    corners(q, r, colour, s)
    q.restore()


def trust_colour(p):
    return METAL["craft"] if p >= .75 else METAL["treasure"] if p >= .5 else METAL["market"] if p >= .3 else BLOOD


def meter(q, x, y, p, n=10, w=3, gap=1.6, h=9, filled=1.0):
    """The accuracy: n cut marks, filled up to p. Returns where it ends. filled: how far the filling has come."""
    c = trust_colour(p)
    q.setPen(Qt.NoPen)
    for i in range(n):
        a, full = QPointF(x + i * (w + gap), y), max(0.0, min(1.0, p * filled * n - i))
        for part, col in ((1.0, QColor(255, 240, 210, 34)), (full, QColor(c))):
            if part > .05:
                top = h * (1 - part)
                q.setBrush(col)
                q.drawPolygon([a + QPointF(0, top + .8), a + QPointF(w, top), a + QPointF(w, h - .8), a + QPointF(0, h)])
    return x + n * (w + gap)


def slab(q: QPainter, r: QRectF, tile="slab", edge=IRON, alpha=1.0, corner=9):
    path = chipped(r, corner)
    q.save()
    q.setOpacity(alpha)
    q.fillPath(path, QBrush(pix(tile)))
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(255, 236, 200, 20))
    g.setColorAt(.25, QColor(0, 0, 0, 0))
    g.setColorAt(1, QColor(0, 0, 0, 70))
    q.fillPath(path, g)
    q.setOpacity(1)
    q.setPen(QPen(QColor(0, 0, 0, 190), 3))
    q.drawPath(path)
    q.setPen(QPen(QColor(edge), 1.2))
    q.drawPath(path)
    q.restore()


def notches(q, x, y, tier, tiers, colour):
    """Five cut marks. More filled marks means a better tier."""
    n = 0 if not tier else max(1, round(5 * (1 - (tier - 1) / max(1, tiers - 1)))) if tiers > 1 else 5
    for i in range(5):
        q.setPen(Qt.NoPen)
        q.setBrush(QColor(colour) if i < n else QColor(255, 240, 210, 34))
        a = QPointF(x + i * 5, y)
        q.drawPolygon([a, a + QPointF(3, -1), a + QPointF(3, 9), a + QPointF(0, 10)])


def tip(text):
    """A tooltip that wraps. Plain text would be one long line."""
    return f"<qt>{text}</qt>"


QSS = f"""
* {{ color: {BONE}; }}
QToolTip {{ background: {STONE}; color: {BONE}; border: 1px solid {IRON}; padding: 5px; }}
QLabel[dim="true"] {{ color: {ASH}; }}
QPushButton {{ background: rgba(255,238,205,16); border: 1px solid {IRON}; border-radius: 2px; padding: 6px 14px; }}
QPushButton:hover {{ background: rgba(255,238,205,34); border-color: {ASH}; }}
QPushButton:pressed {{ background: rgba(0,0,0,90); }}
QPushButton:focus {{ border: 1px solid {BONE}; }}
QPushButton:disabled {{ color: #6d6453; border-color: #453c2e; }}
QPushButton[quiet="true"] {{ background: transparent; border: none; padding: 4px 6px; color: {ASH}; }}
QPushButton[quiet="true"]:hover {{ color: {BONE}; text-decoration: underline; }}
QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit {{ background: rgba(0,0,0,95); border: 1px solid #5b4e3b; border-radius: 2px; padding: 5px 8px; selection-background-color: {IRON}; }}
QLineEdit:focus, QComboBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{ border-color: {BONE}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url(art:arrow.png); width: 12px; height: 8px; margin-right: 10px; }}
QComboBox QAbstractItemView {{ background: {STONE}; border: 1px solid {IRON}; selection-background-color: {IRON}; outline: none; }}
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; }}
QCheckBox {{ spacing: 9px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {ASH}; background: rgba(0,0,0,95); }}
QCheckBox::indicator:checked {{ image: url(art:tick.png); background: {METAL['treasure']}; border-color: {METAL['treasure']}; }}
QCheckBox:focus {{ color: white; }}
QSlider::groove:horizontal {{ height: 3px; background: #4b4031; }}
QSlider::sub-page:horizontal {{ background: {ASH}; }}
QSlider::handle:horizontal {{ width: 11px; height: 17px; margin: -7px 0; background: {BONE}; border-radius: 2px; }}
QScrollArea, QScrollArea > QWidget > QWidget, QListWidget, QTableWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #5b4e3b; min-height: 36px; margin: 1px 2px; }}
QScrollBar::handle:vertical:hover {{ background: {ASH}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
QDialog, QMessageBox {{ background: {STONE}; }}
QMenu {{ background: {STONE}; border: 1px solid {IRON}; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {IRON}; }}
"""
FINE = QSS + f"""
QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 rgba(255,238,205,30), stop:.5 rgba(255,238,205,12), stop:1 rgba(0,0,0,50)); border: 1px solid {IRON}; border-top-color: #8d7a5c; padding: 4px 11px; }}
QPushButton:hover {{ background: rgba(255,238,205,40); border-color: {ASH}; }}
QPushButton[quiet="true"] {{ padding: 3px 5px; }}
QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit {{ padding: 3px 7px; border: 1px solid #5b4e3b; border-bottom-color: #8d7a5c; }}
QCheckBox::indicator {{ width: 13px; height: 13px; }}
QSlider::groove:horizontal {{ height: 2px; }}
QSlider::handle:horizontal {{ width: 9px; height: 15px; margin: -7px 0; border: 1px solid {PEAT}; }}
QScrollBar:vertical {{ width: 9px; }}
"""
