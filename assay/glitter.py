"""The card's light show: glitter that grows with what the item is worth. Everything is a function of the seconds since the card
appeared, so nothing has to be stepped or remembered between two pictures."""
import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF, QRadialGradient

from .theme import chipped

LOW, TOP, BURST = 5.0, 10.0, 2.4      # exalted where it starts, divine where it is at its fullest, seconds of the first burst
STAYS = .4                            # from this worth on (about 40 exalted) it goes on for as long as the card is open


def worth(ex, rate, low=LOW):
    """0 to 1. Nothing below `low` exalted, 1 from TOP divine on, in between by how many times more it is."""
    if ex < low:
        return 0.0
    return min(1.0, .12 + .88 * math.log(ex / low) / math.log(max(2.0, TOP * rate / low)))


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def pop(t):
    """0 to 1 with a small overshoot, for the seal."""
    t = max(0.0, min(1.0, t)) - 1
    return 1 + 2.7 * t ** 3 + 1.7 * t ** 2


_sprites = {}


def sprite(kind, colour):
    """A soft dot or a four-pointed star, white in the middle, drawn once per colour."""
    k = (kind, colour)
    if k not in _sprites:
        p = QPixmap(48, 48)
        p.fill(Qt.transparent)
        q = QPainter(p)
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(Qt.NoPen)
        c, glow = QColor(colour), QRadialGradient(QPointF(24, 24), 23 if kind == "dot" else 14)
        glow.setColorAt(0, QColor(255, 250, 232, 255))
        glow.setColorAt(.22, QColor(c.lighter(130).red(), c.lighter(130).green(), c.lighter(130).blue(), 190))
        glow.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
        q.setBrush(glow)
        q.drawEllipse(QRectF(0, 0, 48, 48))
        if kind == "star":
            q.setBrush(QColor(255, 251, 236, 245))
            q.drawPolygon(QPolygonF([QPointF(24 + r * math.cos(i * math.pi / 4), 24 + r * math.sin(i * math.pi / 4)) for i in range(8) for r in [23 if i % 2 == 0 else 3]]))
        q.end()
        _sprites[k] = p
    return _sprites[k]


class Glitter:
    def __init__(self, level, colour, box, seal, seed=1):
        """box: the card. seal: (x, y, radius) of the round seal the burst comes from."""
        self.level, self.colour, self.box, self.seal, rnd = level, colour, box, seal, random.Random(seed)
        self.bits = []
        for i in range(int(8 + 132 * level ** 1.7) if level else 0):
            where = "seal" if i % 5 < 2 else "edge" if i % 5 < 4 else "rise"
            self.bits.append(dict(where=where, u=rnd.random(), v=rnd.random(), late=rnd.random(), life=rnd.uniform(.7, 1.3) if where != "rise" else rnd.uniform(1.6, 2.6),
                                  size=rnd.uniform(4, 9) * (.7 + 1.0 * level), star=rnd.random() < .25 + .4 * level, spin=rnd.uniform(-1, 1)))

    def over(self, t):
        return not self.level or self.level < STAYS and t > BURST

    def draw(self, q, t):
        """Under the text, on top of the slab."""
        if self.over(t):
            return
        L, b, (sx, sy, sr) = self.level, self.box, self.seal
        calm = 0 if L < STAYS else .3 + .45 * L                      # how strong it stays after the burst
        q.save()
        q.setCompositionMode(QPainter.CompositionMode_Plus)
        if L >= .6:
            self._rays(q, t, L)
            self._rim(q, t, L)
        for x in self.bits:
            s = t - x["late"] * (BURST - 1.3)
            if s < 0:
                continue
            turn, p = divmod(s / x["life"], 1.0)
            if turn and (calm == 0 or x["late"] > .35 + .6 * L):       # fewer of them after the burst
                continue
            light = math.sin(math.pi * p) ** 1.5 * (1 if turn == 0 else calm)
            u, v = (x["u"] + .381966 * turn) % 1, (x["v"] + .618034 * turn) % 1          # elsewhere every time
            if x["where"] == "seal":
                a, r = 2 * math.pi * u, sr * (.75 + .25 * v) + (26 if turn == 0 else 9) * ease(p)
                px, py = sx + r * math.cos(a), sy + r * math.sin(a)
            elif x["where"] == "edge":
                d = u * 2 * (b.width() + b.height())
                px, py = ((b.left() + d, b.top()) if d < b.width() else (b.right(), b.top() + d - b.width()) if d < b.width() + b.height() else
                          (b.right() - (d - b.width() - b.height()), b.bottom()) if d < 2 * b.width() + b.height() else (b.left(), b.bottom() - (d - 2 * b.width() - b.height())))
                px, py = px + 6 * (v - .5), py + 6 * (v - .5) - 5 * p
            else:
                px, py = b.left() + 12 + u * (b.width() - 24) + 8 * math.sin(3 * p + 6 * v), b.bottom() - 6 - (40 + 90 * v * (.4 + L)) * p
                light *= .55
            z = x["size"] * (.6 + .4 * light) * (1.7 if x["star"] else 1)
            q.setOpacity(min(1.0, light))
            q.save()
            q.translate(px, py)
            if x["star"]:
                q.rotate(25 * x["spin"] * p)
            q.drawPixmap(QRectF(-z / 2, -z / 2, z, z), sprite("star" if x["star"] else "dot", self.colour), QRectF(0, 0, 48, 48))
            q.restore()
        q.restore()

    def _rays(self, q, t, L):
        """Slow beams behind the seal, for what is worth a divine or more."""
        x, y, r = self.seal
        c, reach = QColor(self.colour), r * (1.5 + .9 * L)
        g = QRadialGradient(QPointF(x, y), reach)
        g.setColorAt(.3, QColor(c.red(), c.green(), c.blue(), int(120 * L)))
        g.setColorAt(1, QColor(c.red(), c.green(), c.blue(), 0))
        q.save()
        q.setClipPath(chipped(self.box))            # light falls on the card only
        q.setPen(Qt.NoPen)
        q.setBrush(g)
        q.setOpacity(ease(t / .5) * (.75 + .25 * math.sin(1.7 * t)))
        q.translate(x, y)
        q.rotate(9 * t)
        q.translate(-x, -y)
        for i in range(9):
            a, w = 2 * math.pi * i / 9, .09 + .05 * (i % 3)
            q.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + reach * math.cos(a - w), y + reach * math.sin(a - w)), QPointF(x + reach * math.cos(a + w), y + reach * math.sin(a + w))]))
        q.restore()

    def _rim(self, q, t, L):
        """The edge of the card glows and breathes."""
        c = QColor(self.colour)
        q.save()
        q.setClipPath(chipped(self.box))
        q.setBrush(Qt.NoBrush)
        q.setOpacity(ease(t / .6) * (.7 + .3 * math.sin(2.1 * t)) * (L - .45) / .55)
        for wide, a in ((22, 16), (13, 26), (6, 46), (2, 90)):
            q.setPen(QPen(QColor(c.red(), c.green(), c.blue(), a), wide))
            q.drawPath(chipped(self.box))
        q.restore()

    def glint(self, t, x, width):
        """The light that runs over the price: a gradient to draw the text with, or None."""
        if not self.level:
            return None
        t -= .3
        if self.level >= STAYS:
            t %= 4.2 - 1.6 * self.level
        if not 0 <= t <= .8:
            return None
        m, c = x - 40 + (width + 80) * t / .8, QColor(255, 253, 244, 0)
        g = QLinearGradient(QPointF(m - 34, 0), QPointF(m + 34, 12))
        g.setColorAt(0, c)
        g.setColorAt(.5, QColor(255, 253, 244, 235))
        g.setColorAt(1, c)
        return g
