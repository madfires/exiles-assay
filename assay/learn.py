"""Your own price book. Only results you confirmed change a price: an item sold, was bought, or did not sell.
Asking prices never do. Copying items, priced or not, and copying trade pages changes nothing.

How it learns. For every kind of item the book holds one belief about how far the app is off, as a factor on the app's price.
Similar items share that factor, the less similar the less, and other items are not touched. Each result is a clue about it:
  sold         within a day: worth at least the price, probably more, so a cheap sale lowers nothing. Slower: worth about the price.
  did not sell it was worth less, and the longer it was up the surer that is. A dear price nobody took never raises one.
  bought       and prices recorded without a time: it was worth about that.
  lowered      every price it stood at before counts as "did not sell" for the hours it was up.
In the terms of statistics: a Gaussian process on the log error, with waiting times as the likelihood, solved with Laplace's
method. How much similar items share was measured on trade pages, how fast buyers are is a guess. See HANDOFF.md."""
from __future__ import annotations
import json
import math
import time
from pathlib import Path

from . import VERSION, lessons
from .engine import bend
from .item import parse

KINDS = ("sold", "bought", "nosale")       # the only results that count
PER_SLOT, PER_KIND = 300, 60
HALF_LIFE = 14 * 86400
POWER, NEAR, TOUCH = 4, 4.0, .5            # errors shared by two items: similarity ** 4, less when their prices differ much. Under half alike: none
OWN = .1                                   # what even a twin does not share
WIDE, NARROW = 1.3, .6                     # how far off the app is, as a log factor: without and with three close listings. Measured 1.6 and .6
SURE = .25                                 # how exact a recorded price is
RATE, PICKY = .03, 2.0                     # GUESS: buyers per hour at a fair price (half are gone in a day). At twice the price a quarter as many
LUCK = 24.0                                # GUESS: hours. A faster sale than this may be luck and counts as if it took a day
UNTIMED = 48.0                             # GUESS: hours, for "did not sell" without a time


def overlap(x, y):
    """1 for the same entries at the same strength, 0 for nothing in common."""
    keys = set(x) | set(y)
    return sum(min(x.get(k, 0), y.get(k, 0)) for k in keys) / max(.01, sum(max(x.get(k, 0), y.get(k, 0)) for k in keys))


def alike(a, b):
    """Affixes and finished stats count half each, and items far apart in price have little to teach each other."""
    return (overlap(a["x"], b["x"]) + overlap(a["st"], b["st"])) / 2 * math.exp(-abs(math.log(max(a["plain"], 1) / max(b["plain"], 1))) / NEAR)


def shared(a, b):
    return (NARROW if a["close"] >= 3 else WIDE) * (NARROW if b["close"] >= 3 else WIDE) * alike(a, b) ** POWER


def clue(row, c):
    """First and second derivative of the log likelihood of a result, if the item is worth plain * e^c."""
    if not row["tries"]:
        return (math.log(row["price"] / row["plain"]) - c) / SURE ** 2, -1 / SURE ** 2
    g = h = 0.0
    for ask, up, sold in row["tries"]:                      # asked, hours it surely stood there, then sold within so many hours or None
        rate = RATE * math.exp(max(-20, min(12, PICKY * (c - math.log(ask / row["plain"])))))
        up = up if sold is None else min(up, LUCK)          # someone paid it in the end: however slow, it was worth about that
        g -= PICKY * rate * up
        h -= PICKY ** 2 * rate * up
        v = rate * max(sold, LUCK) if sold is not None else 99
        if v < 30:
            d = v * math.exp(-v) / max(1e-12, -math.expm1(-v))
            g += PICKY * d
            h += PICKY ** 2 * d * (1 - v - d)
    return g, min(h, -1e-9)


def cholesky(A):
    L = [[0.0] * len(A) for _ in A]
    for i, row in enumerate(A):
        for j in range(i + 1):
            s = row[j] - sum(a * b for a, b in zip(L[i][:j], L[j]))
            L[i][j] = math.sqrt(max(s, 1e-9)) if i == j else s / L[j][j]
    return L


def forward(L, b):
    y = []
    for r, x in zip(L, b):
        y.append((x - sum(a * c for a, c in zip(r, y))) / r[len(y)])
    return y


def backward(L, b):
    n, x = len(L), [0.0] * len(L)
    for i in range(n - 1, -1, -1):
        x[i] = (b[i] - sum(L[j][i] * x[j] for j in range(i + 1, n))) / L[i][i]
    return x


class Belief:
    """What the results of one kind of item say together."""

    def __init__(self, rows, now):
        self.rows, n = rows, len(rows)
        K = [[0.0] * n for _ in rows]
        for i, a in enumerate(rows):
            for j in range(i):
                K[i][j] = K[j][i] = shared(a, rows[j])
            K[i][i] = shared(a, a) * (1 + OWN)
        weight, f = [.5 ** (max(0, now - r["ts"]) / HALF_LIFE) for r in rows], [0.0] * n
        for _ in range(60):                                 # Newton's method. The likelihoods have one peak, so it cannot end in a wrong one
            d = [clue(r, c) for r, c in zip(rows, f)]
            W = [-w * h for w, (_, h) in zip(weight, d)]
            self.q = q = [math.sqrt(w) for w in W]
            self.L = L = cholesky([[(i == j) + q[i] * K[i][j] * q[j] for j in range(n)] for i in range(n)])
            b = [w * c + k * g for w, c, k, (g, _) in zip(W, f, weight, d)]
            t = backward(L, forward(L, [x * sum(k * y for k, y in zip(r, b)) for x, r in zip(q, K)]))
            self.a = [y - x * z for y, x, z in zip(b, q, t)]
            new = [sum(k * y for k, y in zip(r, self.a)) for r in K]
            move = max(abs(x - y) for x, y in zip(new, f))
            f = [y + min(1, 1 / max(move, 1e-9)) * (x - y) for x, y in zip(new, f)]
            if move < 1e-3:
                break

    def look(self, me):
        """(log factor, share of the doubt that is left, most similar row, how similar)"""
        top, best = max(((alike(me, r), i) for i, r in enumerate(self.rows)))
        if top < TOUCH:
            return 0.0, 1.0, None, top
        k = [shared(me, r) for r in self.rows]
        v = forward(self.L, [x * y for x, y in zip(self.q, k)])
        return sum(a * b for a, b in zip(k, self.a)), max(.05, 1 - sum(x * x for x in v) / shared(me, me)), self.rows[best], top


class Book:
    def __init__(self, path: Path):
        self.path, self.rows, self.beliefs = Path(path), [], {}
        try:
            old = json.loads(self.path.read_text(encoding="utf-8"))
            self.rows = [r for r in old if r["kind"] in KINDS]
            if len(self.rows) < len(old):           # asking prices an older version learned from: kept in a file of their own, no longer used
                self.path.with_name("prices-unused.json").write_text(json.dumps([r for r in old if r["kind"] not in KINDS]), encoding="utf-8")
                self.save()
        except OSError:
            pass
        except ValueError:
            lessons.aside(self.path)

    @staticmethod
    def features(engine, slot, found):
        out = {}
        for f in found:
            m = engine.mult(slot, f.fam)[0] or 1.0
            x = (f.value / 30 if f.fam == "ms" else bend(f.q, max(m, 1.01))) * max(.15, abs(math.log(max(m, .3))))
            out[f.fam] = round(out.get(f.fam, 0) + x, 3)
        return out

    @staticmethod
    def _group(base, engine, item):
        return lessons.kind(engine, base) + ("|Magic" if item is not None and item.rarity == "Magic" else "")

    def _view(self, engine, slot, base, found, item, plain, close=0):
        """What the belief compares of an item."""
        return dict(x=self.features(engine, slot, found), st=lessons.stats(engine, base, found, item), plain=max(.05, plain), close=close)

    def _measure(self, engine, slot, base, found, item, plain=None):
        close = 0
        if plain is None:
            k = engine._shell(item, base, slot)[0] * (.55 if item.rarity == "Magic" else 1) if item is not None else 1
            plain = engine.live(engine.price(slot, base, found, item)[0] * k)
            if engine.reference and (item is None or item.rarity == "Rare"):
                near, _, plain, _ = engine._listed(item, base, found, plain)       # as the engine does
                close = near["close"] if near else 0
        elif engine.reference and (item is None or item.rarity == "Rare"):
            close = (engine.reference.look(engine, base, found, item, plain) or {}).get("close", 0)
        return dict(self._view(engine, slot, base, found, item, plain, close), group=self._group(base, engine, item), v=VERSION)

    def add(self, engine, slot, base, title, found, price_ex, kind="sold", model_ex=None, item=None, tries=None, text=""):
        """tries: [(asked, hours it surely stood there, hours within which it then sold or None)], oldest first. text: the item as copied."""
        if price_ex <= 0:
            raise ValueError("The price must be above zero.")
        lines = [f.text for f in found]
        row = dict(self._measure(engine, slot, base, found, item, model_ex), ts=time.time(), slot=slot, base=base, title=title, price=price_ex, kind=kind, rate=engine.rates["ex"],
                   text=lines, item=text, key=f"{title}|{base}|{'|'.join(sorted(lines))}", tries=tries or ([(price_ex, UNTIMED, None)] if kind == "nosale" else []))
        self.rows, keep, n = [r for r in self.rows if r.get("key") != row["key"]] + [row], [], {}      # the same item again replaces its old result
        for r in reversed(self.rows):
            n[r["slot"]] = n.get(r["slot"], 0) + 1
            if n[r["slot"]] <= PER_SLOT:
                keep.append(r)
        self.rows = keep[::-1]
        self.save()
        return row

    def renew(self, engine, sales=()):
        """A new version prices items differently, so what a result says about the app has to be worked out again.
        Otherwise an error that is fixed would be corrected twice. sales: {ts: (text, tries)} of the shop, for results of older versions."""
        changed = False
        for r in self.rows:
            if r.get("v") == VERSION and "group" in r:
                continue
            try:
                if "tries" not in r:
                    r["item"], r["tries"] = dict(sales).get(r["ts"], ("", [(r["price"], UNTIMED, None)] if r["kind"] == "nosale" else []))
                it = parse(r.get("item") or f"Item Class: Gear\nRarity: Rare\n{r['title']}\n{r['base']}\n--------\nItem Level: 80\n--------\n" + "\n".join(r["text"]))
                r.update(self._measure(engine, r["slot"], r["base"], engine.db.identify(it, r["base"])[0], it))
                k = engine.follow(r["price"], r["rate"]) / r["price"]                # a divine may cost more exalts by now
                r.update(price=r["price"] * k, tries=[(a * k, up, sold) for a, up, sold in r["tries"]], rate=engine.rates["ex"])
                changed = True
            except Exception:                               # it stays in the list and teaches nothing until it can be read
                r.pop("group", None)
        if changed:
            self.save()

    def remove(self, ts):
        self.rows = [r for r in self.rows if r["ts"] != ts]
        self.save()

    def save(self):
        self.beliefs = {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.rows), encoding="utf-8")
        tmp.replace(self.path)

    def adjust(self, engine, slot, base, found, item, ex, sigma, close=0):
        """(price, sigma, closest result or None)"""
        group = self._group(base, engine, item)
        if group not in self.beliefs:
            rows = [r for r in self.rows if r.get("group") == group][-PER_KIND:]
            self.beliefs[group] = Belief(rows, time.time()) if rows else None
        if not self.beliefs[group]:
            return ex, sigma, None
        c, left, best, top = self.beliefs[group].look(self._view(engine, slot, base, found, item, ex, close))
        if not best:
            return ex, sigma, None
        return ex * math.exp(c), sigma * max(.55, math.sqrt(left)), dict(best, similarity=top) if top >= .7 else None

    def listings(self, engine, comps):
        """comps: (slot, base, title, found, exalted, item) from a page of listings. Rows to compare with, never stored."""
        rows = [dict(slot=slot, x=self.features(engine, slot, found), price=ask, r=math.log(ask / max(.05, engine.live(engine.price(slot, base, found, item)[0]))))
                for slot, base, _, found, ask, item in comps if ask > 0]
        mid = sorted(r["r"] for r in rows)[len(rows) // 2] if rows else 0
        return [r for r in rows if abs(r["r"] - mid) < 3]          # price fixers and joke prices

    def comparables(self, engine, slot, found, rows, n=8):
        """The asking prices of the listings closest to this item: (low, middle, high, count) or None."""
        x = self.features(engine, slot, found)
        near = sorted(((overlap(x, r["x"]), r["price"]) for r in rows if r["slot"] == slot), reverse=True)[:n]
        p = sorted(v for s, v in near if s >= .4)
        return (p[len(p) // 4], p[len(p) // 2], p[(3 * len(p)) // 4], len(p)) if len(p) >= 3 else None
