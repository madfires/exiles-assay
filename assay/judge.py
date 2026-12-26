"""What the collected listings say together about a rare: its price, and how likely it is worth 10 exalted or more.

Three kinds of listings bear on an item. Better ones: it is worth no more than those ask. Weaker ones: it is worth no less than what
those are worth. Closely similar ones: how far was the affix table off there? evidence() turns them into 50 numbers, Engine.traits()
adds 11 about the item alone (what the base gives, how good the affixes are), and small decision trees fitted on the listings weigh those.
Built by exiles-assay-dev/model/make_trees.py. There are four sets of trees, each fitted without a quarter of the listings. The app
takes their average. A test on the listings sets `only`, so that no listing is priced by trees that have seen it."""
from __future__ import annotations
import hashlib
import json
import math
from functools import lru_cache

from .affixes import DATA
from .lessons import SLACK, STEEP, TIGHT

NONE = 9.0                 # stands for "no such listing"
FAR, MOST = .5, 40         # listings that differ more than this say nothing, and the closest 40 say enough
WIDTHS, NARROW = (.06, .14, .28), (.1, .2)
TEN, FIVE = math.log(10.94), math.log(5)
FOLDS = 4


def fold(key):
    return int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % FOLDS


def compare(want, rows, heft=None):
    """(better, how many, weaker, how many, close): better [(ask, gap)], cheapest first. weaker [(-worth, gap)], dearest first.
    close [(gap, ask, table, worth, better or not)], closest first. All prices are logarithms. rows: Reference.rows"""
    heft = heft or {k: 3.0 for k in STEEP}
    W = [(k, v, v * (1 - (1 - SLACK) * TIGHT if k in STEEP else SLACK), heft.get(k, 1.0)) for k, v in want.items()]
    base, up, down, close, nd = sum(w[3] for w in W), [], [], [], 0
    for have, ask, table, worth in rows:
        d, s, better, weaker, n = 0.0, base, True, True, 0
        for k, v, need, g in W:
            u = have.get(k)
            if u is None:
                d += g
                better = False
                continue
            n += 1
            if u > v:
                d += g * (u - v) / u
                if v < .98 * u:
                    weaker = False
            elif u < v:
                d += g * (v - u) / v
                if u < need:
                    better = False
        if n < len(have):
            weaker = False
            for k in have:
                if k not in want:
                    g = heft.get(k, 1.0)
                    d += g
                    s += g
        gap = d / s if s else 1.0
        if better:
            up.append((ask, gap))
        if weaker:
            nd += 1
            if worth is not None:
                down.append((-worth, gap))
        if gap < FAR:
            close.append((gap, ask, table, ask if worth is None else worth, better))
    up.sort()
    down.sort()
    close.sort()
    return up, len(up), down, nd, close[:MOST]


def evidence(want, rows, table, price, odds, signs, spread, heft=None):
    """The 50 numbers. table, price: what the affix table says, and that after the older rules in reference.py. signs: its signs()."""
    t = math.log(max(1, table))
    up, nu, down, nd, close = compare(want, rows, heft)
    x = [t, math.log(max(1, price)), odds or 0.0] + signs[3:]
    for k in range(3):
        x += [up[k][0] - t, up[k][1]] if nu > k else [NONE, 1.0]
    x += [-down[k][0] - t if len(down) > k else -NONE for k in range(3)]
    x += [down[0][1] if down else 1.0, math.log1p(nu), math.log1p(nd)]
    for h in WIDTHS:
        n = off = worth = asks = 0.0
        for gap, ask, tab, w, _ in close:
            k = math.exp(-(gap / h) ** 2 / 2)
            n += k
            off += k * (w - tab)
            worth += k * (w - t)
            asks += k * (ask - t)
        x += [n, off / (n + .3), worth / (n + .3), asks / (n + .3)]
    x += [close[0][0] if close else 1.0, spread, float(len(want))]
    x += [up[k][0] - t if nu > k else NONE for k in (4, 6)]
    for h in NARROW:
        n = rich = poor = low = 0.0
        for gap, ask, _, w, _ in close:
            k = math.exp(-(gap / h) ** 2 / 2)
            n += k
            rich += k * (w >= TEN)
            poor += k * (w < FIVE)
            low += k * (ask < FIVE)
        x += [(rich + .12) / (n + .3), (poor + .18) / (n + .3), (low + .18) / (n + .3)]
    first = next((c for c in close if c[4]), None)
    x += [first[1] - t, first[0]] if first else [NONE, 1.0]
    return x + [up[2][0] - up[0][0] if nu > 2 else NONE, min((g for _, g in up[:4]), default=1.0)]


def firm(t):
    """Tuples instead of lists: nothing for Python's memory cleaner to walk through again and again."""
    return tuple(map(firm, t)) if type(t) is list else t


@lru_cache(1)
def stored():
    """(for the price, for the chance of 10 exalted, for the price in learning mode, for the chance there)"""
    d = json.loads((DATA / "trees.json").read_text(encoding="utf-8"))
    return firm(d["price"]), firm(d["ten"]), firm(d.get("learn", [])), firm(d.get("learn_ten", []))


def grow(trees, x):
    """The sum of a set of trees: (start, tree, ...). A tree is a number or (which of x, limit, tree below it, tree from it on)."""
    s = trees[0]
    for t in trees[1:]:
        while type(t) is tuple:
            t = t[2] if x[t[0]] < t[1] else t[3]
        s += t
    return s


class Judge:
    def __init__(self, price, ten):
        self.price, self.ten, self.only = price, ten, None

    @classmethod
    def load(cls):
        try:
            return cls(*stored()[:2])
        except (OSError, ValueError, KeyError):
            return None

    def look(self, x):
        """(price in exalted, how likely it is worth 10 exalted or more)"""
        use = range(len(self.price)) if self.only is None else (self.only,)
        p, s = sum(grow(self.price[i], x) for i in use) / len(use), sum(grow(self.ten[i], x) for i in use) / len(use)
        return math.exp(max(0.0, p)), 1 / (1 + math.exp(-max(-30, min(30, s))))
