"""Blue items to craft on. A blue item has two affixes at most, and buyers pay for top tiers of the right ones: one tier less can
cost a hundred times less. So a table of multipliers does not work. The user's searches do: an item that fits one of them is worth
about what the cheapest listings at least as good cost. Built by exiles-assay-dev/model/make_reference.py."""
import math

from .lessons import FLAT, RES

HIT = {"w_physp", "w_fire", "w_cold", "w_light"}
SPREAD = .5                # how far off such a price is. Asking prices, so the true one is rather lower
LEVELS = 3.5               # skill levels that multiply a rare's price this much are what crafters look for


def kind(e, base):
    slot = e.slot_of(base)
    return f"{slot}|{e.weapon_class(base) if slot in ('weapon', 'onehand', 'caster') else ''}"


def stat(f):
    return "res" if f.fam in RES else "flat" if f.fam in FLAT else "hit" if f.fam in HIT else "ele_spell_lv" if f.fam == "chaos_spell_lv" else f.fam


def stats(e, base, found):
    """{stat: how good} of the affixes a crafter pays for. Skill levels as they are, the rest as a share of the best tier. Attack speed
    always: it does little for a finished crossbow, but on a blue one with much physical damage it is the difference between 1 ex and 11."""
    slot, out = e.slot_of(base), {}
    for f in found:
        if f.fam not in ("ms", "w_as") and f.fam not in HIT and not f.fam.endswith("_lv") and (e.mult(slot, f.fam, base)[0] or 1) < 1.5:
            continue
        k = stat(f)
        out[k] = max(out.get(k, 0), round(f.value if k.endswith("_lv") else f.q, 3))
    return out


def as_good(have, want):
    return all(have.get(k, 0) >= (v - .01 if k.endswith("_lv") else .9 * v) for k, v in want.items())


def alike(have, want):
    """At least as good, but not another class of item: the same skill levels. One level more can cost a thousand times as much."""
    return as_good(have, want) and all(have[k] == want.get(k, 0) for k in have if k.endswith("_lv"))


def tiers(e, base, found, want):
    """{stat: (where its tier starts, where the next better one does)}. The price jumps there and hardly moves in between: belts with
    22 to 23% chaos resistance ask 5 ex, with 24 to 25% 55. Bows with 126 to 134% physical damage 22 ex, with 135 to 141% 219."""
    out = {}
    for f in found:
        k, all_ = stat(f), e.db.pool(base)["fams"].get((f.group, "n" if f.src == "f" else f.src), ())
        if k in want and not k.endswith("_lv") and round(f.q, 3) == want[k] and 0 < f.tier <= len(all_):
            low = [sum(min(abs(a), abs(b)) for a, b in m.lines[0][1]) / max(1, len(m.lines[0][1])) / (abs(all_[0].mid()) or 1) - .002 for m in all_[max(0, f.tier - 2):f.tier]]
            out[k] = low[-1], low[0] if f.tier > 1 else math.inf
    return out


def going(asks, need=3):
    """What buyers find when they look: the dearest of the cheapest tenth, or the third cheapest of a few. Out of a hundred
    listings a handful are far too cheap. Those were hours old at most, so somebody buys them at once."""
    a = sorted(asks)
    return a[max(need, (len(a) + 5) // 10) - 1] if len(a) >= need else None


def fits(asks, found):
    """asks: [[how many of these, [[trade id, lowest value], ...]], ...]"""
    v = {}
    for f in found:
        v[str(f.hash)] = max(v.get(str(f.hash), 0), f.value)
    return all(sum(v.get(i, -99) >= low - 1e-6 for i, low in group) >= n for n, group in asks)


class Blue:
    """kinds: {kind: [[ask, {stat: value}], ...]}. searches: [dict(kind, asks, cost)]. need: listings for a price."""

    def __init__(self, kinds, searches, rate, need=3):
        self.kinds, self.searches, self.rate, self.need = {k: sorted(v, key=lambda r: r[0]) for k, v in kinds.items()}, searches, rate, need

    def look(self, e, base, found, ex):
        """dict(price, close, known) or None. known: it fits a search, so the price may go up. Otherwise listings can only lower it."""
        k, want = kind(e, base), stats(e, base, found)
        tier = tiers(e, base, found, want)
        best = max((s for s in self.searches if s["kind"] == k and fits(s["asks"], found)), key=lambda s: s["cost"], default=None)
        better = [(ask, have) for ask, have in self.kinds.get(k, ()) if as_good(have, want) and all(have[x] >= low for x, (low, _) in tier.items())] if want else []
        if best is None:
            return dict(price=min(ex, e.follow(better[self.need - 1][0], self.rate)), close=0, known=False) if len(better) >= self.need else None
        cost, like = best["cost"], [(ask, have) for ask, have in better if alike(have, want)]
        if not want or len(like) >= self.need:
            return dict(price=e.follow(self._half(like, want, tier, cost), self.rate), close=max(3, len(like)), known=True)
        # it fits a search, but no listing has a tier or an affix that it has. It is worth no less than those a tier lower, or without that affix
        less = [want] + [{x: v for x, v in want.items() if x != gone} for gone in want if len(want) > 1 and not gone.endswith("_lv")]
        near = [[r for r in self.kinds.get(k, ()) if alike(r[1], w)] for w in less]
        return dict(price=e.follow(max(self._half(rows, w, tier, cost) for rows, w in zip(near, less)), self.rate), close=0, known=True, odd=len(near[0]) < self.need)

    def joined(self, e, kind, copies, alone=False):
        """This with listings copied today, [(ask, stats)], among those collected, all at today's rates. alone: without the collected ones."""
        old = [] if alone else [[e.follow(ask, self.rate), have] for ask, have in self.kinds.get(kind, ())]
        return Blue({kind: old + [list(x) for x in copies]}, [dict(s, cost=e.follow(s["cost"], self.rate)) for s in self.searches if s["kind"] == kind], e.rates["ex"], self.need)

    def _half(self, like, want, tier, cost):
        """What the listings at least as good ask. Where fewer than three are no better by a tier or an affix, the others say too much, and
        the price is half way (geometric) between them and the search. With the equals hidden, 23 kinds: within 2x 60 -> 76%."""
        price = going([ask for ask, _ in like], self.need) or cost
        equal = sum(set(have) <= set(want) and all(have[x] < high for x, (_, high) in tier.items() if x in want) for _, have in like)
        return price if equal >= self.need else math.sqrt(max(price, cost) * cost)


def levels(e, base, found):
    """The top tier of skill levels, on a kind of item where nobody looked up what that costs."""
    slot = e.slot_of(base)
    return next((f for f in found if f.fam.endswith("_lv") and f.tier == 1 and f.tiers > 1 and (e.mult(slot, f.fam, base)[0] or 1) >= LEVELS), None)


HEAVY = 135                # % physical damage. That alone asks 109 exalted and more on bows, daggers and two-hand swords, 1 on spears and crossbows


def untried(e, base, found, searches):
    """One of the two best tiers of an affix that can carry a price, on a kind of item where nobody searched for that affix. With each
    kind hidden once, 16% of the blue items worth 10 exalted went by in silence without this, and 3% with it. Also much physical damage
    on a kind of weapon where nobody searched for that alone. 9 kinds were: 3 dear, 2 at 5 to 11 exalted, 4 cheap. Left: traps, talismans."""
    slot, k = e.slot_of(base), kind(e, base)
    mine = [s["asks"] for s in searches if s["kind"] == k]
    asked = {i for asks in mine for _, group in asks for i, _ in group}
    if any(f.fam == "w_physp" and f.value >= HEAVY and not any(fits(asks, [f]) for asks in mine) for f in found):
        return True
    return any(f.tier <= 2 and f.tiers >= 3 and str(f.hash) not in asked and (e.mult(slot, f.fam, base)[0] or 1) >= 2.5 for f in found)


def strong(e, base, found):
    """Skill levels a crafter pays for, of any tier."""
    slot = e.slot_of(base)
    return any(f.fam.endswith("_lv") and (e.mult(slot, f.fam, base)[0] or 1) >= LEVELS for f in found)
