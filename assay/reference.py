"""The listings the user collected by hand, as a yardstick inside the app: only stats and asking prices, no names or sellers.

An item is worth no more than the third cheapest listing that is at least as good in every stat that matters. When three or more
listings are also close to it, 30% either way, that is its price. Without close ones a price can only come down: any listing beats
a bad item, so being beaten by dear ones says nothing. Built by exiles-assay-dev/model/make_reference.py for one values.json."""
from __future__ import annotations
import hashlib
import json
import math
import time
from statistics import NormalDist

from . import lessons
from .blue import Blue
from .affixes import DATA

CLOSE, SLACK, NEED = .7, .9, 3
RAISE = .7                 # close listings raise a price only part of the way. All the way made more junk chime
WORTH = 10                 # exalted. How sure the app is that an item is worth this much
LIFT = .6                  # this sure, and a lower price goes up to WORTH. Claims of 50 to 60% came true about half the time
NEAR = .12                 # how fast listings count less for that as their stats differ
GUESS = .9                 # as sure as it gets without a listing to compare with. Such claims came true 73 to 100% of the time
QUICK = .8                 # listings at 80% of their worth or less were half as old as the others


def digest():
    return hashlib.sha1((DATA / "values.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


class Reference:
    """kinds: {kind: [[ask, {stat: value}, key, what the table says, what the other listings say], ...]}, cheapest first. The last two
    can be left out. odds: the weights of sure(), [[average, spread, weight], ...] and the last one alone. need: listings for a price."""

    def __init__(self, kinds, rate, odds=None, need=NEED):
        self.rate, self.odds, self.need, self.blue = rate, odds, need, None
        self.at = None                        # when the newest of these listings was collected
        self.hunch = self.trusted = None      # weights of guess() and trust(), see exiles-assay-dev/model/trust.py
        rows = {k: sorted(v, key=lambda r: r[0]) for k, v in kinds.items()}
        self.kinds = {k: [r[:3] for r in v] for k, v in rows.items()}
        self.full = {k: [(r[1], math.log(max(1, r[0])), math.log(max(1, r[3])), math.log(max(1, r[4])) if r[4] else None) for r in v if len(r) > 3] for k, v in rows.items()}      # for judge.py
        self.filled = any(self.full.values())      # are there collected listings at all, of whatever kind of item
        self.near = {k: [(tuple(r[1].items()), r[1], math.log(max(1, r[3])), math.log(max(1, r[4]))) for r in v if len(r) > 3 and r[4]] for k, v in rows.items()}

    @classmethod
    def load(cls):
        try:
            d = json.loads((DATA / "reference.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        r = cls(d["kinds"], d["rate"], d.get("odds"))
        r.hunch, r.trusted, r.at = d.get("hunch"), d.get("trust"), d.get("at")
        if "blue" in d:
            r.blue = Blue(d["blue"]["kinds"], d["blue"]["searches"], d["rate"])
        return r

    def fresh(self, now=None):
        """Are these listings about as new as what is copied today? Else the copies know the market better."""
        return not self.at or (now or time.time()) - self.at <= lessons.DAYS * 86400

    def better(self, kind, want):
        """The listings at least as good, cheapest first."""
        needs = lessons.least(want, SLACK)
        return [r for r in self.kinds.get(kind, ()) if lessons.has(r[1], needs)]

    def ceiling(self, kind, want, key=None, among=None):
        """The third cheapest listing at least as good, or None."""
        n, needs = 0, lessons.least(want, SLACK)
        for ask, have, k in self.kinds.get(kind, ()) if among is None else among:
            if lessons.has(have, needs) and (key is None or k != key):
                n += 1
                if n == self.need:
                    return ask
        return None

    def look(self, e, base, found, item, ex, key=None):
        """dict(price, close) where the listings say something about this item, or None. key: a listing to leave out."""
        want, kind = lessons.stats(e, base, found, item), lessons.kind(e, base)
        if not want or kind not in self.kinds:
            return None
        top, needs = self.ceiling(kind, want, key), lessons.least(want, CLOSE)
        n, has = 0, lessons.has
        for _, h, k in self.kinds[kind]:
            if has(h, needs) and lessons.as_good(want, h, CLOSE) and (key is None or k != key):
                n += 1
        beyond = top is None
        if beyond and n >= NEED:                 # better than nearly all of them: worth no less than a slightly weaker one
            top = next((t for t in (self.ceiling(kind, {x: v * k for x, v in want.items()}, key) for k in (.95, .9, .85)) if t is not None), None)
        if top is None:
            return None
        top = e.follow(top, self.rate)
        if n >= NEED and top > ex > 0:
            top = ex * (top / ex) ** RAISE
        return dict(price=max(ex, top) if beyond else top if n >= NEED else min(ex, top), close=n)

    # -- worth 10 exalted or more? -----------------------------------------------------------
    def signs(self, e, base, found, item, table, listed=0):
        """What sure() weighs, and if there was any listing to compare with. table: the price before the listings,
        listed: what look() said, when it is known already."""
        want, kind = lessons.stats(e, base, found, item), lessons.kind(e, base)
        ten, one = math.log(WORTH), math.log(self.rate_now(e)) / math.log(150)
        now = lambda v: v + one * min(v, math.log(150))                  # Engine.follow, on logarithms
        tab = math.log(max(1, table))
        if listed == 0:
            listed = self.look(e, base, found, item, table) if want else None
        price = math.log(max(1, listed["price"])) if listed else tab
        close, top, cheap = 0, 0.0, 0
        if want:
            needs, asks = lessons.least(want, CLOSE), []
            close = listed["close"] if listed else sum(lessons.has(h, needs) and lessons.as_good(want, h, CLOSE) for _, h, _ in self.kinds.get(kind, ()))
            needs = lessons.least(want, SLACK)
            for ask, h, _ in self.kinds.get(kind, ()):
                if lessons.has(h, needs):
                    asks.append(math.log(max(1, ask)))
                    if len(asks) == self.need:
                        break
            top = now(asks[-1]) - ten if listed and asks else 0.0
            cheap = sum(now(a) < ten for a in asks[:2])
        # listings with nearly the same stats: how far off the table was there, and how many were worth it
        n = off = rich = 0.0
        heft = lessons.heft(e, e.slot_of(base))
        size = {k: heft.get(k, 1.0) for k in want}
        for stats, h, t, w in self.near.get(kind, ()) if want else ():
            d = s = 0.0
            for x, v in stats:
                z = want.get(x)
                g = size.get(x) or heft.get(x, 1.0)
                s += g
                d += g if z is None else g * abs(v - z) / (v if v > z else z)
            for x, g in size.items():
                if x not in h:
                    s += g
                    d += g
            if d < 3.5 * NEAR * s:
                k = math.exp(-(d / s / NEAR) ** 2 / 2)
                w = now(w)
                n += k
                off += k * (w - now(t))
                rich += k * (w >= ten)
        mean, share = tab + off / (n + .3), (rich + .12) / (n + .3)
        c = min(close, 3) / 3
        return [tab, price, float(bool(listed)), mean, share, min(close, 10), c * (price - ten), c * (mean - ten), top, cheap, math.log1p(n) * (share - .5), max(0.0, price - ten)], bool(listed) or close > 0 or n > .5

    def rows(self, e, kind):
        """[(stats, ask, table, worth or None)] in logarithms, at today's rate."""
        got = self.full.get(kind, ())
        one = math.log(self.rate_now(e)) / math.log(150)
        if abs(one) < 1e-4:
            return got
        now = lambda v: v + one * min(v, math.log(150))
        return [(h, now(a), now(t), None if w is None else now(w)) for h, a, t, w in got]

    def rate_now(self, e):
        return e.rates["ex"] / self.rate

    def sure(self, e, base, found, item, table, listed=0, signs=None):
        """How likely it is worth 10 exalted or more, 0.01 to 0.99, or None."""
        if not self.odds:
            return None
        x, seen = signs or self.signs(e, base, found, item, table, listed)
        s = self.odds[-1] + sum((v - m) / d * w for v, (m, d, w) in zip(x, self.odds))
        most = .99 if seen else max(GUESS, min(.99, NormalDist(math.log(WORTH), 1.2).cdf(math.log(max(1, table)))))      # 100 ex by the table alone: 97%
        return max(.01, min(most, 1 / (1 + math.exp(-max(-30, min(30, s))))))


def logit(p):
    return math.log(p / (1 - p))


def guess(weights, odds):
    """The best single price for an item nobody is sure about, from how likely it is worth 10 exalted. 1% is 1 ex, 10% is 3 to 4, 30% about 8."""
    return math.exp(weights[0] + weights[1] * max(-4.0, logit(odds)))


def evidence(r):
    """What the accuracy depends on, for a rare: close listings, how far they moved the price, how open the 10 ex question is, the price."""
    x, p = r.listed or {}, math.log(max(1, r.price))
    close = max((r.learned or {}).get("close", 0), x.get("close", 0))
    t = r.ten if r.ten is not None else .5
    return [float(close >= 3), float(1 <= close < 3), float(not x), math.log1p(min(close, 30)), min(2.0, abs(math.log(max(1, x["price"]) / max(1, x["was"])))) if x else 0.0,
            t * (1 - t) * 4, float(p < math.log(2.5)), min(p, 7.0), float(bool(r.unknown))]


def trust(weights, r):
    """How likely the shown price is within 2x of the going one, 0.05 to 0.97. None where nobody measured it: uniques and bare bases."""
    if not weights:
        return None
    if r.item.rarity == "Magic":
        if r.cheap != "open" and (r.listed or {}).get("close", 0) < 3 and r.price < 2.5 and not r.unseen:
            return None                       # plain blue junk: only the good ones were ever looked up
        return weights["open" if r.cheap == "open" else "blue" if (r.listed or {}).get("close", 0) >= 3 else "table"]
    if r.cheap == "safe":
        return min(.97, weights["safe"])            # measured as a group. Most junk has no listing to compare with, and the weights below hold that against it
    s = weights["rare"][-1] + sum((v - m) / d * w for v, (m, d, w) in zip(evidence(r), weights["rare"]))
    return max(.05, min(.97, 1 / (1 + math.exp(-max(-30, min(30, s))))))


def moved(p, by):
    """The certainty after a confirmed sale or learning mode moved the price. by: how far, in units of the price's spread."""
    n = NormalDist()
    return max(.01, min(.99, n.cdf(n.inv_cdf(p) + by)))
