"""Learning mode: what the listings you copy while it is on say about closely similar items. Off unless you turn it on.

What an item is worth is unknown, but every copied listing is a clue. How far was the app off on listings much like this one? What do
the closest ones ask? Is a better item cheaper, or a weaker one dearer? settle() weighs these clues, with small decision trees
fitted on the collected trade pages by exiles-assay-dev/model/make_learning.py, which also says how much it helps on searches it never saw.
Some things hold whatever the weights say: three listings are needed, on the same kind of base. An item is worth no more than the third
cheapest that is at least as good. The trees were also shown copies of only the dearest listings, so they know that sellers ask too much. One
odd listing moves a price only so far, copies that are no whole page raise it 6 times at most, and only three better ones can take it down to 1 ex.
A unique is compared with listings of the same unique only, so there the third cheapest is its price, up or down.
White items go the same way: the same base, item level step, sockets and quality. A blue item is compared by what crafters pay for, see
blue.py: the third cheapest at least as good is the most it is worth, and three alike set its price.
What the app knows already is not thrown away. Copies of a kind of blue item it has prices for join the collected listings. A white base it
has a price for is raised to the cheapest copy at most, and a rare it has close listings of moves only part of the way, unless the copies
are close too. All of that ends DAYS after the collected listings were saved: then the copies know better."""
from __future__ import annotations
import collections
import hashlib
import json
import math
import shutil
import time
from dataclasses import asdict
from pathlib import Path
from .item import Head, Item, Line

CLOSE, SLACK, NEED = .8, .9, 3
TINY = 1.12                # a roll that multiplies the price by less than this is not compared
STILL = .03                # a smaller change than this is none
TIGHT, STEEP = .35, ("dps", "physdps", "defence")      # a third of the usual slack
DAYS = 7                   # GUESS: older copies count only where newer ones are too few
MOST = 3000                # listings kept
PART, LOOSE = .3, .15      # copies that are weak evidence move a price this share of the way. Not even the closest within LOOSE is weak, see Lessons.part()
WEIGHTS = [.239, .432, .335, .161, -.442, .557]      # by model/copies.py, for signs()
UP, FLOOR = .6, 2.0        # how much of a raise is taken. The lowest price that clues alone can give
MOST_UP = 6.0              # the most that copies raise a price when they are no whole page. The trees are careful with dear ones by themselves
ONE, TWO = 3.0, 2.0        # the cheapest better listing counts at most this far below: the app's price, the second cheapest
WIDE, TIGHTER, FAR = .22, .12, .35      # how fast a listing counts less as its stats differ, and where it stops
FAST = "w_as", "reload"    # crossbows only: at the same DPS a faster one costs more. On other weapons it foresaw no price better
FLAT, RES = ("phys", "fired", "coldd", "lightd"), ("fire", "cold", "light", "chaos", "allres")


def heft(e, slot):
    """{stat: how much a difference in it counts when two items are compared}, by what its best roll is worth. Life on gloves is not the
    same as a skill level."""
    got = e.hefts.get(slot)
    if got is None:
        one = lambda x: max(.35, min(2.5, math.log(max(1.01, x or 1)) / math.log(2.5)))
        m = {k: one(v[0]) for k, v in e.v["slots"][slot]["mods"].items()}
        res = max(m.get(k, .35) for k in RES)
        got = e.hefts[slot] = dict(m, res0=res, res1=.8 * res, res2=.6 * res, dps=3.0, physdps=3.0, defence=2.5, minion=1.0, flat=max([m[k] for k in FLAT if k in m] or [1.0]))
    return got


def stats(e, base, found, item=None):
    """{stat: value} of everything a buyer of this item would look at."""
    slot = e.slot_of(base)
    s, out, res = e.v["slots"][slot], collections.Counter(), []
    rare = {fam for x in e.fixes(slot, base, found) if x["x"] > 1 for fams, *_ in x["need"] for fam in fams}      # little by themselves, a lot together: curse with exposure
    for f in found:
        if slot == "crossbow" and f.fam in FAST:
            out[f.fam] += f.value
            continue
        if f.fam not in rare and not f.fam.startswith(("w_", "minion")) and f.fam != "ms" and f.fam not in FLAT and math.exp(e._affix(slot, base, f, s.get("top", {}))[0]) < TINY:
            continue                                        # 12 life on gloves: nobody misses it on another item. Minion stats sell together
        if f.fam in RES:
            res.append(f.value * (3 if f.fam == "allres" else 1))
            if f.fam == "chaos":
                out["chaos"] = f.value                      # scarcer than the others, so it also counts by itself
        elif f.fam in FLAT:
            out["flat"] += 1
            if f.fam == "phys":
                out["phys"] = f.value
        elif f.fam.startswith("minion_") and f.fam != "minion_lv" and slot in ("ring", "amulet"):
            out["minion"] += f.q                            # each is little by itself, together they make a summoner's item
        elif s.get("curve") and f.fam.startswith("w_"):
            continue                                        # inside the DPS below
        elif f.fam == "ms" or (f.fam in rare or (e.mult(slot, f.fam, base)[0] or 1) >= 1.5) and not (s.get("def") and f.fam in ("flat_def", "pct_def", "hyb_base")):
            out[f.fam] += f.value
    for i, v in enumerate(sorted(res, reverse=True)[:3]):
        out[f"res{i}"] = v
    if e.peak(base, found):
        out["peak"] = 1                                     # +50 Spirit is not a slightly better +49: a listing without it is no match
    if s.get("curve"):
        ph, el = e.damage(base, found, item)
        out["dps"] = ph + sum(el.values())
        if ph > .5 * out["dps"]:
            out["physdps"] = ph                             # physical builds do not buy elemental damage
    elif s.get("def"):
        out["defence"] = e.defence(base, found, item)
    return out


def least(want, share):
    """[(stat, what a listing needs to be as good)]. The last few percent of damage and defence cost the most, so less slack there."""
    return [(k, v * (1 - (1 - share) * TIGHT if k in STEEP else share)) for k, v in want.items()]


def has(have, needs):
    for k, v in needs:
        if k not in have or have[k] < v:
            return False
    return True


def as_good(have, want, share):
    return has(have, least(want, share))


def gap(a, b, heft=None):
    """How different two items are, 0 to 1. heft: what each stat counts, see heft()."""
    heft = heft or {k: 3.0 for k in STEEP}
    d = s = 0.0
    for x in a.keys() | b.keys():
        g, u, v = heft.get(x, 1.0), a.get(x), b.get(x)
        s += g
        d += g if u is None or v is None else g * abs(u - v) / max(u, v)
    return d / s if s else 1.0


def clues(want, rows, heft=None):
    """[(log ask, log of what the app says, gap, better, weaker, close)] of the listings that say something about an item with these stats."""
    out, better, near = [], least(want, SLACK), least(want, CLOSE)
    for r in rows:
        h = r["stats"]
        c = (math.log(max(1, r["ask"])), math.log(max(1, r["app"])), gap(want, h, heft), has(h, better), as_good(want, h, SLACK), has(h, near) and as_good(want, h, CLOSE))
        if c[2] < FAR or c[3] or c[4]:
            out.append(c)
    return out


def signs(ex, near):
    """What settle() weighs. ex: the log of the app's price."""
    asks, below = sorted(c[0] for c in near if c[3]), sorted((c[0] for c in near if c[4]), reverse=True)
    n = off = tight = 0.0
    for ask, app, d, *_ in near:
        k = math.exp(-(d / WIDE) ** 2 / 2)
        n += k
        off += k * (ask - app)
        tight += math.exp(-(d / .1) ** 2 / 2)
    first = min(0, asks[0] - ex) if asks else 0.0
    first = max(first, min(0, asks[1] - ex) - math.log(TWO) if len(asks) > 1 else -math.log(ONE))
    k = sorted((c[0], math.exp(-(c[2] / TIGHTER) ** 2 / 2)) for c in near if c[2] < FAR)
    total, run, mid = sum(w for _, w in k), 0.0, ex
    for ask, w in k:
        run += w
        if run >= .4 * total:
            mid = ask
            break
    return [off / (n + 1.5), first, max(0, below[len(below) // 2] - ex) * len(below) / (len(below) + 3) if len(below) >= 3 else 0.0,
            tight / (tight + .5), len(asks) / (len(asks) + 3), (mid - ex) * total / (total + 1)]


def proven(price, near):
    """Three better listings ask no more than this, so it is no guess."""
    asks = sorted(c[0] for c in near if c[3])
    return len(asks) >= NEED and math.log(max(1, price)) >= asks[NEED - 1] - 1e-6


def weigh(ex, near, page=False, weights=None):
    """The price these clues give by signs() alone, on a logarithm. ex: a logarithm too"""
    s = signs(ex, near)
    by = sum(a * b for a, b in zip(s, weights or WEIGHTS))
    if by < 0 and min(s[0], s[1], s[5]) >= 0:
        by = 0.0                                            # nothing near asks less and no better one is cheaper: no reason to go down
    if not page:
        by = min(by, math.log(3) / UP)
    p, asks = max(ex + (UP * by if by > 0 else by), min(ex, math.log(FLOOR))), sorted(c[0] for c in near if c[3])
    if len(asks) >= NEED:
        p = (p + asks[NEED - 1]) / 2 if page and sum(c[5] for c in near) >= NEED else min(p, asks[NEED - 1])
    return max(0.0, p)


def facts(e, near, page=False, weights=None):
    """The 33 numbers the trees of learning mode go by, see model/make_learning.py. e: the log of the app's price."""
    better, asks = sorted(c[0] for c in near if c[3]), sorted(c[0] for c in near)
    weak = sorted((c[0] for c in near if c[4]), reverse=True)
    x = [e] + signs(e, near) + [len(near), len(better), len(weak), sum(c[5] for c in near), float(page)]
    x += [better[k] - e if len(better) > k else 9.0 for k in range(3)] + [weak[k] - e if len(weak) > k else -9.0 for k in range(3)]
    x += [asks[0] - e, asks[len(asks) // 4] - e, asks[len(asks) // 2] - e, min(c[2] for c in near)]
    for h in (.07, .15, .3):
        n = off = ask = 0.0
        for c in near:
            k = math.exp(-(c[2] / h) ** 2 / 2)
            n += k
            off += k * (c[0] - c[1])
            ask += k * (c[0] - e)
        x += [n, off / (n + .5), ask / (n + .5)]
    return x + [sum(c[1] for c in near) / len(near) - e, weigh(e, near, page, weights) - e]


def settle(ex, near, page=False, by=None):
    """The price in exalted that these clues give an item the app puts at ex. page: they hold a whole results page, cheapest first.
    by: how far the trees move it, if that is known already. Whatever they say, the rules below hold."""
    e = math.log(max(1, ex))
    if by is None:
        from .judge import grow, stored
        trees = stored()[2]
        if not trees:
            return math.exp(weigh(e, near, page))
        by = grow(trees, facts(e, near, page))
    asks = sorted(c[0] for c in near if c[3])
    if by > 0 and max(c[0] for c in near) <= e or by < 0 and asks[:1] >= [e] and min(c[0] for c in near) >= e:
        by = 0.0                                            # none of them asks more, or none less: no reason to go there
    p = max(e + (by if page else min(by, math.log(MOST_UP))), min(e, min(c[0] for c in near)))      # never below the cheapest one copied
    if len(asks) >= NEED:
        p = min(p, asks[NEED - 1])                          # worth no more than the third cheapest that is at least as good
    p = max(p, min([e, math.log(FLOOR)] + asks[NEED - 1:NEED]))      # clues alone never take it down to 1 exalted, three better ones do
    return math.exp(max(0.0, p))


def logit(p):
    p = max(.01, min(.99, p))
    return math.log(p / (1 - p))


def key(item, base):
    return f"{item.name}|{base}|{'|'.join(sorted(l.text for l in item.lines))}"


def aside(path):
    """A file that cannot be read is about to be replaced. Keeps it, in case something in it can be saved."""
    try:
        if path.stat().st_size:
            shutil.copy(path, path.with_suffix(".broken.json"))
    except OSError:
        pass


def pack(item):
    """An item as plain data for the file, so that a later version can work out anew what it is like."""
    d = {k: v for k, v in asdict(item).items() if v and k not in ("cls", "listed")}
    for k in ("lines", "implicits", "extras", "heads"):
        for x in d.get(k, ()):
            if isinstance(x, dict):
                x["flags"] = sorted(x["flags"])
    return d


def unpack(d):
    back = lambda k, x: (Head if k == "heads" else Line)(**{**x, "flags": set(x["flags"])}) if isinstance(x, dict) else x
    item = Item(**{k: [back(k, x) for x in v] if k in ("lines", "implicits", "extras", "heads") else v for k, v in d.items()})
    item.implicits = [next((l for l in item.lines if l == x), x) for x in item.implicits]      # identify() knows the base's own lines by being the same object
    return item


def sound(b):
    """Is this a batch as save() writes them?"""
    return isinstance(b["page"], bool) and isinstance(b["ts"], (int, float)) and bool(b["rows"]) and all({"key", "kind", "stats", "ask"} <= r.keys() for r in b["rows"])


def fixed(item):
    """Corrupted or mirrored: it can never be improved, so it sells for less and says nothing about an item that can."""
    return bool(item.corrupted or item.mirrored)


def words(have, found):
    """The stats that are compared, for people: 'life 110, resistances 34 and 34'."""
    names, n = {f.fam: f.text for f in found}, lambda v: f"{v:.0f}"
    res = [n(have[k]) for k in ("res0", "res1", "res2") if k in have]
    out = [t.format(n(have[k])) for k, t in (("dps", "{} damage per second"), ("physdps", "{} of it physical"), ("defence", "{} defence"), ("flat", "{} kinds of flat damage")) if k in have]
    out += ["resistances " + " and ".join(res)] if res else []
    skip = {"peak", "dps", "physdps", "defence", "flat", "res0", "res1", "res2", "chaos", "phys"}
    return ", ".join(out + ["minion stats" if k == "minion" else names.get(k, k) for k in have if k not in skip])


def unique_kind(item, base):
    return f"unique|{item.name.lower()}|{base.lower()}|{'corrupted' if item.corrupted else ''}"


def grade(item, big=False):
    """What sets one plain base apart from another: [item level step, more sockets than usual, quality over 20%]. big: two sockets are
    usual. Trade pages show no sockets, but such an item is called Exceptional there. That can also be its quality."""
    fine = (item.quality or 0) > 20
    more = item.sockets > 1 + big if item.sockets else item.name.startswith("Exceptional ") and not fine
    return [sum((item.ilvl or 0) >= x for x in (75, 80, 81, 82)), int(more), int(fine)]


def big(e, base):
    return e.slot_of(base) == "body" or bool({"twohand", "two_hand_weapon"} & set(e.db.bases[base]["g"]))


def crafting(e, base, found, item):
    """(kind, stats) of a blue or white item, to compare it with others."""
    if item.rarity == "Normal":
        return f"white|{base.lower()}", {}
    from . import blue
    return f"blue|{blue.kind(e, base)}", blue.stats(e, base, found)


def kind(e, base):
    slot = e.slot_of(base)
    return f"{slot}|{e.weapon_class(base) if slot in ('weapon', 'onehand', 'caster') else ''}|{e.db.bases[base]['l'] < 65}"


class Lessons:
    """batches: [dict(id, ts, title, page, rows=[dict(key, kind, stats, ask)])]"""

    def __init__(self, path: Path, version=""):
        """version: 'app version|league'. Other leagues stay in the file, but have other prices, so they do not count here."""
        self.path, self.version, self.batches, self.others, self.days = Path(path), version, [], [], 0
        self.near, self.share = ((), False), 1.0            # of the last look(), for chance()
        self.league = version.partition("|")[2]
        self._texts, self._half = {}, (None, [])            # batches as they stand in the file, and the one renew() is at
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            for b in d["batches"]:
                b.setdefault("version", d["version"])       # up to 1.26.0 the file had one version for all
                if sound(b):
                    (self.batches if b["version"].partition("|")[2] == self.league else self.others).append(b)
        except OSError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError):
            aside(self.path)

    def renew(self, e, seconds=None):
        """After an update: what this version makes of listings copied before. Those kept without their item (up to 1.26.0) stay as they are.
        A full list takes half a minute. seconds: stop after that long. True when there is more to do. Until then the old view counts."""
        end = time.perf_counter() + seconds if seconds else math.inf
        for b in sorted((b for b in self.batches if b["version"] != self.version), key=lambda b: -b["ts"]):
            if self._half[0] is not b["rows"]:
                self._half = b["rows"], []
            rows = self._half[1]
            for r in b["rows"][len(rows):]:
                if time.perf_counter() > end:
                    return True
                rows.append(self._anew(e, r))
            b.update(rows=rows, version=self.version)
            self._half = None, []
            self.save()
        return False

    def _anew(self, e, r):
        try:
            if "item" in r:
                item = unpack(r["item"])
                found = e.db.identify(item, r["base"])[0]
                return dict((self._row if item.rarity == "Rare" else self._craft_row)(e, r["base"], found, item, r["ask"]), key=r["key"])
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            pass                                            # better an old view of it than none
        return r

    def _old(self, b, now):
        return now - b["ts"] > DAYS * 86400

    def save(self):
        """Only batches that changed are put into words again. Rows are never changed in place, a changed batch has a new list of them."""
        texts = {}
        for b in self.others + self.batches:
            had = self._texts.get(id(b["rows"]))
            texts[id(b["rows"])] = had if had and had[0] is b["rows"] and had[1:3] == (b["ts"], b["version"]) else (b["rows"], b["ts"], b["version"], json.dumps(b))
        self._texts = texts
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(f'{{"version": {json.dumps(self.version)}, "batches": [{", ".join(t[3] for t in texts.values())}]}}', encoding="utf-8")
        tmp.replace(self.path)

    def _row(self, e, base, found, item, ask):
        """app: what the app says without any copies, so that it can learn how far off it is."""
        return dict(key=key(item, base), kind=kind(e, base), stats=stats(e, base, found, item), ask=ask, fixed=fixed(item), app=round(e.plain(item, base, found), 2), base=base, item=pack(item))

    def _craft_row(self, e, base, found, item, ask, n=0):
        """Blue and white items are often exactly alike. The price tells two listings apart, on a page their place too."""
        k, s = crafting(e, base, found, item)
        return dict(key=f"{key(item, base)}|~{item.ilvl}~{ask:.2f}~{n}", kind=k, stats=s, ask=ask, fixed=fixed(item), grade=grade(item, big(e, base)), level=e.db.bases[base]["l"], base=base, item=pack(item))

    def _put(self, batch):
        """An item copied again counts once, at its latest price."""
        batch.setdefault("version", self.version)
        new = {r["key"] for r in batch["rows"]}
        for b in self.batches:
            if any(r["key"] in new for r in b["rows"]):
                b["rows"] = [r for r in b["rows"] if r["key"] not in new]
        self.batches = [b for b in self.batches if b["rows"]] + [batch]
        while len(self.batches) > 1 and sum(len(b["rows"]) for b in self.batches) > MOST:
            self.batches.pop(0)
        self.save()

    @staticmethod
    def _unique_row(item, base, ask):
        """Rolls of a unique are often the same, so the item level and the price tell two listings apart."""
        return dict(key=f"{key(item, base)}|~{item.ilvl}~{ask:.2f}", kind=unique_kind(item, base), stats={}, ask=ask)

    def add_uniques(self, found, title, now=None):
        """found: (item, base, exalted) of a copied page. Returns the number of listings kept."""
        rows = list({r["key"]: r for r in (self._unique_row(*x) for x in found if x[2] > 0)}.values())
        if rows:
            self._put(dict(id=hashlib.sha1("".join(r["key"] for r in rows).encode()).hexdigest()[:12], ts=now or time.time(), title=title, page=True, rows=rows))
        return len(rows)

    def add_page(self, e, comps, title, now=None):
        """comps: (slot, base, name, found, exalted, item) in the order of the page. Returns the number of listings kept."""
        rows, had = [], collections.Counter()
        for _, base, _, found, ask, item in comps:
            if ask > 0 and item.rarity == "Rare":
                rows.append(self._row(e, base, found, item, ask))
            elif ask > 0 and item.rarity in ("Magic", "Normal"):
                same = key(item, base), item.ilvl, round(ask, 2)
                rows.append(self._craft_row(e, base, found, item, ask, had[same]))
                had[same] += 1
        if not rows:
            return 0
        steps = [b["ask"] >= .85 * a["ask"] for a, b in zip(rows, rows[1:])]
        full = len(rows) >= 10 and sum(steps) >= .9 * len(steps)             # cheapest first, or it says nothing about cheaper ones
        self._put(dict(id=hashlib.sha1("".join(r["key"] for r in rows).encode()).hexdigest()[:12], ts=now or time.time(), title=title, page=full, rows=rows))
        return len(rows)

    def add_item(self, e, base, found, item, ask, now=None):
        """The key of the listing, and whether it is new."""
        now = now or time.time()
        row = self._unique_row(item, base, ask) if item.rarity == "Unique" else (self._row if item.rarity == "Rare" else self._craft_row)(e, base, found, item, ask)
        if any(r["key"] == row["key"] and abs(r["ask"] - ask) <= .01 * ask for b in self.batches for r in b["rows"]):
            return row["key"], False                         # the same copy again
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        old = next((b for b in self.batches if b["id"] == day), None)
        rows = [r for r in old["rows"] if r["key"] != row["key"]] if old else []
        self.batches = [b for b in self.batches if b is not old]
        self._put(dict(id=day, ts=now, title="Items copied one by one", page=False, rows=rows + [row], version=old["version"] if old else self.version))
        return row["key"], True

    def remove(self, batch_id=None):
        """One batch, or all of them."""
        self.batches = [b for b in self.batches if batch_id is not None and b["id"] != batch_id]
        self.save()

    def drop(self, k):
        """Forgets one listing, because it turned out to be the user's own."""
        mine = lambda r: r["key"] == k or r["key"].startswith(k + "|~")
        if any(mine(r) for b in self.batches for r in b["rows"]):
            for b in self.batches:
                b["rows"] = [r for r in b["rows"] if not mine(r)]
            self.batches = [b for b in self.batches if b["rows"]]
            self.save()

    def rows(self, e, base, found, item, now=None):
        """(clues, whole page or not) for this item. Newest first, up to the first page with three close ones: older copies are an older market.
        Those older than DAYS only fill up what is missing to three. self.days: how old the oldest of them is, else 0."""
        now, want, k, me = now or time.time(), stats(e, base, found, item), kind(e, base), key(item, base)
        out, page, self.days, self.keys, weights = [], False, 0, set(), heft(e, e.slot_of(base))
        for b in sorted(self.batches, key=lambda b: -b["ts"]) if want else ():
            if self._old(b, now) and len(out) >= NEED:
                break
            new = []
            for r in b["rows"]:
                if r["kind"] == k and r["key"] != me and r.get("fixed", False) <= fixed(item):
                    c = clues(want, (r,), weights)
                    if c:
                        new += c
                        self.keys.add(r["key"])
            out += new
            if new and self._old(b, now):
                self.days = int((now - b["ts"]) / 86400)
            if b["page"] and sum(c[5] for c in new) >= NEED:
                page = True
                break
        return out, page

    @staticmethod
    def part(price, near, known=0):
        """How much of the way these clues move a price. All of it when three copies are close, when three better ones ask no more, or when
        the app holds no three close listings itself and one of the copies is near. Else the copies know less than the app does: with all
        of the way, rares of kinds it knows went from 78 to 70% within 2x."""
        return 1.0 if sum(c[5] for c in near) >= NEED or proven(price, near) or known < NEED and min(c[2] for c in near) < LOOSE else PART

    def look(self, e, base, found, item, ex, known=0, now=None):
        """dict(price, n, close, proven) this item should have instead of ex, or None. n: the listings it comes from. known: how many
        close listings the app holds itself."""
        near, page = self.near = self.rows(e, base, found, item, now)
        self.share = 1.0
        if len(near) < NEED:
            return None
        price = settle(ex, near, page)
        self.share = self.part(price, near, known)
        price = max(ex, 1) * (price / max(ex, 1)) ** self.share
        return dict(price=price, n=len(near), close=sum(c[5] for c in near), proven=proven(price, near), days=self.days, part=self.share) if abs(math.log(price / max(ex, 1))) > STILL else None

    def chance(self, plain, odds):
        """How likely the item look() was just asked about is worth 10 exalted, now that listings like it are known. plain: the price
        without them, odds: the chance without them."""
        from .judge import grow, stored
        near, page = self.near
        if len(near) < NEED or not stored()[3]:
            return odds
        s = grow(stored()[3], facts(math.log(max(1, plain)), near, page) + [logit(odds)])
        return 1 / (1 + math.exp(-(logit(odds) + self.share * (s - logit(odds)))))

    def unique(self, item, base, now=None):
        """(price, number of listings) of this very unique, from the newest copies that make three of it together, or None."""
        now, k, asks = now or time.time(), unique_kind(item, base), []
        for b in sorted(self.batches, key=lambda b: -b["ts"]):
            new = [r["ask"] for r in b["rows"] if r["kind"] == k]
            asks += new
            if new and len(asks) >= NEED:
                self.days = int((now - b["ts"]) / 86400) if self._old(b, now) else 0
                return sorted(asks)[NEED - 1], len(asks)
        return None

    def crafted(self, e, base, found, item, now=None):
        """(at least as good, alike, plainer, whole page or not) for a blue or white item, the first three as [(ask, key)]. Newest first, as in rows().
        At least as good is strict, because those lower a price: the item level step, the base, every affix. Alike is not: any base of the
        kind with the same skill levels. To miss a dear item is worse than a false alarm. Plainer: the same skill levels, nothing this item
        does not have at least as well. It is worth no less than those cost."""
        from . import blue
        now, (k, want), mine, level = now or time.time(), crafting(e, base, found, item), grade(item, big(e, base)), e.db.bases[base]["l"]
        good, like, weak, page, white, self.days = [], [], [], False, item.rarity == "Normal", 0
        for b in sorted(self.batches, key=lambda b: -b["ts"]):
            if self._old(b, now) and max(len(good), len(like)) >= NEED:
                break
            every = [r for r in b["rows"] if r["kind"] == k and r["fixed"] <= fixed(item)]
            here = [r for r in every if blue.as_good(r["stats"], want)]
            same = [(r["ask"], r["key"]) for r in here if (r["grade"] == mine if white else r["grade"][1:] == mine[1:] and blue.alike(r["stats"], want))]
            good += [(r["ask"], r["key"]) for r in here if all(x >= y for x, y in zip(r["grade"], mine)) and r["level"] >= level - 5]
            like += same
            known = {x for _, x in same}
            less = [(r["ask"], r["key"]) for r in every if r["key"] not in known and r["fixed"] == fixed(item) and all(x <= y for x, y in zip(r["grade"], mine)) and (not white or r["level"] <= level + 5) and blue.alike(want, r["stats"])]
            weak += less
            if (here or less) and self._old(b, now):
                self.days = int((now - b["ts"]) / 86400)
            if b["page"] and len(same) >= NEED:
                page = True
                break
        return sorted(good), sorted(like), sorted(weak), page

    def craft_price(self, e, base, found, item, ex, known=False, now=None):
        """As look(), for a blue or white item. Alike and plainer ones can only raise it, three at least as good are the most it is worth.
        known: the app has collected prices for it, see _among() for blue ones. A white one is raised to the cheapest copy alike then, or
        to the third cheapest of ten: few copies are a random pick of the asks, and buyers take the cheapest."""
        good, like, weak, page = self.crafted(e, base, found, item, now)
        price, both, white = ex, sorted(like + weak), item.rarity == "Normal"
        known = known and (not e.reference or e.reference.fresh(now) or not white)
        if known and not white:
            price = self._among(e, base, found, ex, {k for _, k in good + both}, len(like), now) if max(len(good), len(both)) >= NEED else ex
        elif known:
            price = max(ex, like[0 if len(like) < 10 else NEED - 1][0]) if len(like) >= NEED else ex
        for some in () if known else (like, both) if white or crafting(e, base, found, item)[1] else ():
            if len(some) >= NEED:
                price = max(price, some[min(NEED - 1, (len(some) - 1) // 2)][0])      # of three the second: the third is the dearest
        if len(good) >= NEED and (white or not known):
            price = min(price, good[NEED - 1][0])
        if abs(math.log(max(price, 1) / max(ex, 1))) <= STILL:
            return None
        return dict(price=price, n=max(len(good), len(both)), close=len(like), proven=len(good) >= NEED and price >= good[NEED - 1][0] - 1e-6, days=self.days)

    def _among(self, e, base, found, ex, keys, alike, now=None):
        """The price of a blue item by the collected listings with these copies among them. A few copies are not the cheapest ones, so by
        themselves they said too much: within 2x 84% without copies, 65 to 80% by the copies, 86 to 88% together."""
        from . import blue
        rows = [(r["ask"], r["stats"]) for b in self.batches for r in b["rows"] if r["key"] in keys]
        got = e.reference.blue.joined(e, blue.kind(e, base), rows, alike >= NEED and not e.reference.fresh(now)).look(e, base, found, ex)
        return got["price"] if got else ex

    @staticmethod
    def group(e, item, base):
        """Items of one group are compared with each other."""
        return unique_kind(item, base) if item.rarity == "Unique" else kind(e, base) if item.rarity == "Rare" else crafting(e, base, [], item)[0]

    def held(self, group):
        """How many listings of this group are kept."""
        return sum(r["kind"] == group for b in self.batches for r in b["rows"])

    def bearing(self, e, base, found, item):
        """(how many of the listings kept help to price this item, their keys). NEED of them are needed."""
        if item.rarity == "Unique":
            k = unique_kind(item, base)
            keys = {r["key"] for b in self.batches for r in b["rows"] if r["kind"] == k}
            return len(keys), keys
        if item.rarity == "Rare":
            near = self.rows(e, base, found, item)[0]
            return len(near), self.keys
        good, like, weak, _ = self.crafted(e, base, found, item)
        return max(len(good), len(like) + len(weak)), {k for some in (good, like, weak) for _, k in some}
