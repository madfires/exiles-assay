"""The evaluator. Item text in, verdict out. Pure local table work: no network, no waiting.

Price model: every slot has a base price for a junk rare, every affix family multiplies it. The
multiplier is the measured average, bent by how good this tier is, with a premium for the top tier.
Combos that buyers search for add a bonus. Armour is also priced on its total defence, and weapons on
their damage against a top weapon. Prices you record or import pull the model towards your market
(see learn.py)."""
from __future__ import annotations
import random
import json
import math
import re
import time
from dataclasses import dataclass, field

from .affixes import AffixDB, DATA, Found
from .item import Item, NotAnItem, parse
from . import lessons
from . import blue
from .judge import Judge, evidence
from .reference import LIFT, QUICK, Reference, WORTH, guess, moved, trust

ASKS = (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 75, 100, 125, 150, 200, 250)
SURE = .7                  # how far off prices with close listings still are, on listings the app had not seen
CHASE = 3                  # divine. A white base is pointed out when a unique on it is worth this much
CHEAP = 1.5                # prices below this are shown as 1 ex or less
SAFE = .2, .15             # called "1 ex or less" only when the price and the chance of 10 ex are below these. 99% of what was worth 10 ex stays out
FIRM = .38                 # spread for the beep where judge.py set the price: at the usual sensitivity it sounds from 4 exalted on. See model/misses.py
EVEN = .5
LOUD = .87                 # judge.py puts dear items a little low (see HANDOFF.md, 1.33.0), so for the chime they count from this share of the price on
PEAK = .9                  # how sure the app is of 10 exalted with a best possible roll that buyers look for
MAYBE = .03                # from this chance of 10 ex on, a rare without a sound gets the quiet "look it up". See model/misses.py
VENDOR, MARKET, TREASURE, CRAFT, SKIP = "vendor", "market", "treasure", "craft", "skip"


def lines(sensitivity):
    """Sensitivity 0..100 -> how likely an item must be above the beep and chime prices before it sounds."""
    k = max(0, min(100, sensitivity)) / 100
    return .72 - .59 * k, .66 - .32 * k


def sound(sensitivity):
    """From which chance of 10 exalted on a rare beeps, whatever its price says."""
    return .18 * 2 ** ((75 - max(0, min(100, sensitivity))) / 25)


@dataclass
class Result:
    item: Item
    base: str
    slot: str
    verdict: str
    price: float = 0.0            # exalted
    low: float = 0.0
    high: float = 0.0
    letter: str = "D"
    headline: str = ""
    reasons: list = field(default_factory=list)
    affixes: list = field(default_factory=list)
    unknown: list = field(default_factory=list)
    combo: dict = None
    craft: dict = None
    source: str = "model"         # model, reference, lessons, listings, market
    sure: float = 0.0             # probability the verdict's side of the line is right
    ms: float = 0.0
    dps: tuple = None             # physical, elemental, share of a top weapon
    defence: float = 0.0          # share of the best possible piece
    reference: dict = None
    learned: dict = None          # what learning mode changed: price, was, n
    listed: dict = None           # what the built-in listings say: price, was, close
    ten: float = None             # how likely it is worth 10 exalted or more
    cheap: str = ""               # rares priced at 1 ex or less: "safe" to call that, or "unclear", then the price is the best guess. Blue: "open"
    maybe: bool = False           # no beep, but the chance of 10 exalted is too good to throw it away unseen
    odd_type: bool = False        # unclear because plain ones of its type did sell for more
    unseen: bool = False          # a blue item with strong affixes, of a kind without one listing to compare with
    trust: float = None           # how likely the price is within 2x of the going one
    plain: float = 0.0            # the price before confirmed sales and learning mode
    ask: tuple = None             # (what to ask, what to ask for a quick sale), exalted
    when: float = field(default_factory=time.time)
    contributions: list = field(default_factory=list)


def cdf(x):
    return .5 * (1 + math.erf(x / math.sqrt(2)))


BEND = [(0, 0), (.3, .1), (.5, .42), (.65, .85), (.8, 1.2), (.92, 1.5), (1.0, 1.7), (1.15, 1.9)]
STEPS = list(zip(BEND, BEND[1:]))


def bend(q, mult):
    """How much of a family's multiplier this roll earns. 1.0 at a middling-good roll, more near the top."""
    q = max(0, min(1.15, q))
    for (a, x), (b, y) in STEPS:
        if q <= b:
            g = x + (y - x) * (q - a) / (b - a)
            break
    return min(g, 1.55) if mult > 8 else g


DEFENCE = {"ar": "Armour", "ev": "Evasion", "es": "EnergyShield"}
SHELL = {"flat_def", "pct_def", "hyb_base", "hyb_life", "hyb_mana", "hyb_stun"}
FULL_BASE = 1.62                       # top tier base of the most wanted type, where the model is calibrated
DAMAGE = {"w_phys", "w_physp", "w_hyb", "w_fire", "w_cold", "w_light", "eleatk"}
MS = [(10, .5), (15, .6), (20, .85), (25, 1.35), (30, 2.4), (35, 4.2)]


class Engine:
    def __init__(self, rates=None, settings=None, book=None, uniques=None):
        self.v = json.loads((DATA / "values.json").read_text(encoding="utf-8"))
        self.db = AffixDB(self.v)
        self.rates = rates or dict(self.v["ref_rate"])
        self.costs = dict(self.v["craft_cost"])          # exalts per orb and omen, replaced by live prices
        self.set = {"beep_ex": 5.0, "chime_chaos": 5.0, "sensitivity": 75, "beep_unrated": True, "craft_min_div": .5, "base_min_ex": 15.0}
        self.set.update(settings or {})
        self.book = book
        self.hefts = {}                   # lessons.heft(), once per slot
        self.lessons = None               # set by the app. The price table and its checks never use it
        self.reference = Reference.load()
        self.judge = Judge.load()         # works on the reference, so it is silent without one
        self._combos, self._fixes, self._fit, self._orbs = {}, {}, {}, {}
        self._worth = {}                  # what single affixes add, worked out once
        self.uniques = uniques or {}
        self._defmax, self._tops, self._reach = {}, {}, {}
        self.wanted = {}
        for c in self.v["combos"]:
            self.wanted.setdefault(c["slot"], set()).update(x for n in c["need"] for x in n["any"])
        self.level_of = {(m.group, m.name): m.level for m in self.db.mods}
        self.fam_side = {}
        for m in self.db.mods:
            if m.src == "n":
                self.fam_side.setdefault(m.fam, m.side)

    # -- money -------------------------------------------------------------
    @property
    def chaos(self):
        return self.rates["ex"] / max(.01, self.rates["chaos"])

    @property
    def chime_ex(self):
        return self.set["chime_chaos"] * self.chaos

    def live(self, v):
        """The model is calibrated at 300 ex per divine. Cheap items stay priced in exalts, good ones follow the divine."""
        if v <= 1:
            return v
        if v > 900:                   # above about 3 divines buyers get rare, so stacked multipliers overshoot
            v = 900 * (v / 900) ** .6
        s = min(1.0, math.log(v) / math.log(150))
        return v * (self.rates["ex"] / self.v["ref_rate"]["ex"]) ** s

    def follow(self, v, rate):
        """An asking price from when a divine cost that many exalts, today. Cheap items stay priced in exalts."""
        return v if v <= 1 else v * (self.rates["ex"] / rate) ** min(1.0, math.log(v) / math.log(150))

    def round_ask(self, ex):
        """The nearest price people really type."""
        d = self.rates["ex"]
        if ex >= .8 * d:
            x = ex / d
            return (round(x * 2) / 2 if x < 5 else round(x)) * d if x >= 1.25 else d
        return min(ASKS, key=lambda a: abs(math.log(a / max(ex, .5))))

    def money(self, ex):
        d = self.rates["ex"]
        if ex >= .8 * d:
            x = ex / d
            return f"{x:.1f} div" if x < 20 else f"{x:.0f} div"
        if ex >= 2.5 * self.chaos:
            return f"{ex / self.chaos:.0f} chaos"
        return f"{ex:.0f} ex" if ex >= 1.5 else "1 ex" if ex >= .7 else "< 1 ex"

    def say(self, r):
        """The price as shown. "1 ex or less" is a promise. Without good evidence it is the best guess, and r.trust says how good that is."""
        if r.cheap == "safe":
            return "1 ex or less"
        if r.cheap == "unclear" and r.price < 2.5:
            return "1 to 2 ex"
        return self.money(r.price)

    def letter(self, ex):
        d = self.rates["ex"]
        return "S" if ex >= d else "A" if ex >= self.chime_ex else "B" if ex >= self.chaos else "C" if ex >= self.set["beep_ex"] else "D"

    # -- helpers -----------------------------------------------------------
    def slot_of(self, base):
        b = self.db.bases[base]
        c = b["c"]
        if c in ("Staff", "Wand"):
            return "weapon" if b["s"] == "Warstaff" else "caster"
        if c == "Crossbow" or c == "Bow":
            return c.lower()
        return {"Ring": "ring", "Amulet": "amulet", "Belt": "belt", "Boots": "boots", "Gloves": "gloves", "Helmet": "helmet",
                "Body Armour": "body", "Shield": "shield", "Focus": "focus", "Quiver": "quiver", "Sceptre": "sceptre"}.get(c, "weapon" if {"twohand", "two_hand_weapon"} & set(b["g"]) else "onehand")

    def weapon_class(self, base):
        b = self.db.bases[base]
        return "Quarterstaff" if b["s"] == "Warstaff" else b["c"]

    def attr_of(self, base):
        return next((t for t in self.db.bases[base]["g"] if t.endswith("_armour") and t != "body_armour"), "")

    def mult(self, slot, fam, base=None):
        s = self.v["slots"][slot]
        if slot == "body" and base and "es_over" in s and fam in s["es_over"] and self.attr_of(base) != "dex_armour":
            m = s["es_over"][fam]
            return (m if "int" in self.attr_of(base) else round(1 + (m - 1) * .6, 2)), "x"
        return s["mods"].get(fam, (None, None))

    # -- pricing -----------------------------------------------------------
    def price(self, slot, base, found, item=None):
        """Returns (ex before learning, combo, contributions, dps). Ordinary items are far more common than their stats suggest,
        so below a certain value the price falls faster than the sum of the affixes. Measured on copied trade pages."""
        ex, combo, contrib, dps = self._price(slot, base, found, item)
        s = self.v["slots"][slot]
        s = s.get("classes", {}).get(self.weapon_class(base), s)          # weapon types with trade pages of their own
        steep = s.get("steep")
        if steep and steep.get("elemental") and not (dps and len(dps) == 3 and dps[1] > dps[0]):
            steep = s.get("steep_physical")                 # weapons that hit mostly physically have a curve of their own
        if steep and 0 < ex < steep["below"] and self.db.bases[base]["l"] >= steep.get("from", 0) and not any(f.fam in fam and f.value >= least for f in found for fam, least in steep.get("no", ())):
            ex = steep["below"] * (ex / steep["below"]) ** steep["power"]
        low = self.v["dps"].get("low")
        if low and ex > 0 and dps and len(dps) == 3 and self.db.bases[base]["l"] < 65 and self.weapon_class(base) in low["ref"] and not any(f.fam.endswith("_lv") for f in found):
            a, b1, b2, c = low["w"]                         # levelling weapons sell by damage alone, and only the rare high rolls are worth anything
            x = math.log(max(1, dps[0] + dps[1]) / low["ref"][self.weapon_class(base)])
            ex = math.exp(a + b1 * min(x, 0) + b2 * max(x, 0)) * ex ** c
        if dps and len(dps) == 3:                       # that much damage sells on its own, whatever else is on the weapon
            for pts, x in ((s.get("dps_floor", ()), dps[0] + dps[1]), (s.get("physical_floor", ()), dps[0])) if self.db.bases[base]["l"] >= 65 else ((s.get("low_floor", ()), dps[0]),):
                for (a, low), (b, high) in zip(pts, list(pts[1:]) + [pts[-1]] if pts else ()):
                    if a <= x and (x < b or a == b):
                        ex = max(ex, low * (high / low) ** ((x - a) / (b - a)) if b > a else low)
        return ex, combo, contrib, dps

    def _affix(self, slot, base, f, top):
        """(log factor, factor, evidence) of one affix by itself."""
        m, ev = self.mult(slot, f.fam, base)
        if f.fam == "ms":
            v = f.value
            m2 = next((MS[i][1] + (MS[i + 1][1] - MS[i][1]) * (v - MS[i][0]) / 5 for i in range(5) if v <= MS[i + 1][0]), 4.2) if v > 10 else .5
            return math.log(m2), m2, ev
        if m is None:
            m, ev = 1.05, "?"
        q = f.q
        if f.tier == 1 and f.tiers == 1:
            q = max(q, .9)
        x = math.log(m) * (bend(q, m) if m >= 1 else 1.0)
        if f.tier == 1 and f.tiers >= 3:         # buyers filter on the top tier, so it sells above the curve
            x += math.log(top.get(f.fam, 1))
        return x, math.exp(x), ev

    def own(self, item, base):
        """What the base itself gives, read like affixes: 26% fire resistance on a Ruby Ring. Lines without a like affix are left out."""
        if not item.implicits:
            return []
        pool, out = self.db.pool(base), []
        for l in item.implicits:
            m = next((m for m in pool["t"].get(l.tmpl, ()) if len(m.lines) == 1), None)
            if m and l.vals:
                out.append(self.db._found(m, pool, l.vals, l.text, set()))
        return out

    def traits(self, item, base, found):
        """What is known about an item without any listing, for judge.py: the base and what it gives, how good the affixes are."""
        slot, b, own = self.slot_of(base), self.db.bases[base], self.own(item, base)
        top = self.v["slots"][slot].get("top", {})
        res = sum(f.value * (3 if f.fam == "allres" else 1) for f in found + own if f.fam in lessons.RES)
        return [sum(max(0, self._affix(slot, base, f, top)[0]) for f in own), res, math.log(max(1, self.white_price(item, base, slot)[0])), float(base in self.v["hot"]), b.get("t", 0) or 0,
                item.ilvl or 0, float(bool(item.corrupted or item.mirrored)), len(found), sum(f.tier == 1 and f.tiers >= 3 for f in found), sum(f.q for f in found), float(any(f.fam == "allres" for f in found))]

    def fixes(self, slot, base, found, fams=None):
        """The corrections that apply: what stats are really worth in company, measured on copied trade pages."""
        k = id(self.v), slot, base, frozenset(fams or {f.fam for f in found})
        likely = self._fixes.get(k)
        if likely is None:                    # by the kinds of affixes alone. The same few sets come up again and again
            if len(self._fixes) > 20000:
                self._fixes.clear()
            level = self.db.bases[base]["l"]
            likely = self._fixes[k] = [x for x in self.v["slots"][slot].get("fixes", ()) if x.get("from", 0) <= level < x.get("under", 999)
                                       and k[3].isdisjoint(x.get("no", ())) and all(not k[3].isdisjoint(fam) for fam, *_ in x["need"])]
        return [x for x in likely if all(sum(f.fam in fam and f.value >= least for f in found) >= n for fam, n, least in x["need"])]

    def _price(self, slot, base, found, item=None):
        s = self.v["slots"][slot]
        b = self.db.bases[base]
        if s.get("curve"):
            return self._weapon(slot, base, found, item)
        logs, dps, fams, top = [], None, {f.fam for f in found}, s.get("top", {})
        k = (id(self.v), slot, base)
        worth = self._worth.get(k)
        if worth is None or len(worth) > 5000:
            if len(self._worth) > 200:
                self._worth.clear()
            worth = self._worth[k] = {}
        for f in found:
            k = f.fam, f.q, f.value, f.tier, f.tiers
            got = worth.get(k)
            if got is None:
                got = worth[k] = self._affix(slot, base, f, top)
            logs.append((got[0], f, got[1], got[2]))
        plenty = s.get("plenty", 1) if b["l"] < 65 else 1       # life and resistances are everywhere on levelling pieces. Alone they sell for next to nothing
        if plenty != 1 and any(l >= math.log(2) and f.fam not in self.v["common"] for l, f, *_ in logs):
            plenty = 1                                           # beside an affix people search for, they keep their value
        if plenty != 1:
            logs = [(l * plenty if l > 0 and f.fam in self.v["common"] else l, f, x, ev) for l, f, x, ev in logs]
        logs.sort(key=lambda x: -x[0])
        shrink, damp, total = self.v["shrink"], self.v["damp"], 0          # affixes on listed items are correlated, so averages overstate
        for i, (l, f, x, ev) in enumerate(logs):
            if l > 0:
                l *= damp[i if i < 5 else 5] * shrink
                logs[i] = l, f, x, ev
            total += l
        if "ms" in s.get("missing", {}) and "ms" not in fams:
            total += math.log(s["missing"]["ms"])
        ex, k = s["base"], self.v["base_tier"][str(b.get("t", 0))]
        if base not in self.v["hot"]:         # the sale sample only holds the bases people ask for, so others start lower
            k *= self.v["cold"].get(slot, 1)
        if s["attr"]:
            k *= self.v["attr"].get(self.attr_of(base), 1)
        if b["l"] < 45 and slot in ("boots", "gloves", "helmet", "body", "shield", "focus"):
            k *= .35
        if s.get("def") and k < FULL_BASE:    # a weak base spoils its defence. Skill levels, speed or resistances are worth the same on any base
            up = [(l, f.fam in SHELL) for l, f, *_ in logs if l > 0]
            share = sum(l for l, shell in up if not shell) / (sum(l for l, _ in up) + .6)
            k = FULL_BASE * (k / FULL_BASE) ** (1 - .65 * share)
        ex *= k
        combo = self.best_combo(slot, found)
        if combo:
            total += math.log(combo["bonus"]) * (plenty if all(set(n["any"]) <= set(self.v["common"]) for n in combo["need"]) else 1)
        elif slot in ("ring", "amulet", "belt") and logs and logs[0][0] < 2.7 and sum(1 for l, *_ in logs if l > .5) < 2:      # one good affix rarely sells, unless it is a top one
            total += math.log(.6)
        for x in self.fixes(slot, base, found, fams):
            total += math.log(x["x"])
        if s.get("def"):              # what the finished piece protects for matters more than how the affixes add up to it
            r = self.defence(base, found, item)
            d0, d6, d8 = s["def"]
            total += d0 * r + d6 * max(0, r - .6) / .4 + d8 * max(0, r - .8) / .2
            dps = (r,)
        if s.get("build"):
            total += s["build"] * self.build_fit(found)[0]
        if s.get("early"):
            total += s["early"] * self.early_fit(slot, base, found, item)
        return ex * math.exp(total), combo, [(f, math.exp(l), ev) for l, f, _, ev in logs], dps

    # -- who would wear it ----------------------------------------------------
    def build_fit(self, found):
        """(score, build): how much the affixes serve one build together. The first affix that fits scores nothing,
        because its own value already counts. Every further one adds up to 1."""
        by = {}
        for f in found:
            k = f.fam, f.q
            if k not in self._fit:
                self._fit[k] = [(name, want[f.fam] * max(0.0, min(1.0, (f.q - .35) / .5))) for name, want in self.v["builds"].items() if f.fam in want]
            for name, x in self._fit[k]:
                by.setdefault(name, []).append(x)
        return max(((sum(sorted(x, reverse=True)[1:]), name) for name, x in by.items()), default=(0.0, ""))

    def required(self, base, found, item=None):
        """The level needed to wear it: printed on the item, or worked out from the base and its highest affix."""
        if item is not None and item.req:
            return item.req
        return max([self.db.bases[base]["l"]] + [int(.8 * self.level_of.get((f.group, f.name), 0)) for f in found])

    def early_fit(self, slot, base, found, item=None):
        """0 for endgame gear. For gear that can be worn before level 65: how good its useful affixes are
        against the best a character of that level can have."""
        if item is None and self.db.bases[base]["l"] >= 65:
            return 0.0
        req = self.required(base, found, item)
        w = max(0.0, min(1.0, (65 - req) / 25))
        if not w:
            return 0.0
        fams, s = self.db.pool(base)["fams"], 0.0
        for f in found:
            k = (id(self.v), base, f.fam, f.group, req)
            if k not in self._reach:
                self._reach[k] = max((abs(m.mid()) for m in fams.get((f.group, "n"), []) if int(.8 * m.level) <= req), default=0) if (self.mult(slot, f.fam, base)[0] or 1) >= 1.5 else 0
            top = self._reach[k]
            if top and f.value > .5 * top:
                s += min(1.0, (f.value / top - .5) / .5)
        return w * s

    # -- totals: defence and damage -------------------------------------------
    def _best_defence(self, base):
        """The most defence this slot and attribute type can reach, at 20% quality."""
        slot, attr = self.slot_of(base), self.attr_of(base)
        if (slot, attr) not in self._defmax:
            best = {}
            for b, x in self.db.bases.items():
                if x.get("a") and x.get("t") and self.attr_of(b) == attr and self.slot_of(b) == slot:
                    flat, pct = self._def_tops(b)
                    for k, name in DEFENCE.items():
                        if name in x["a"]:
                            best[k] = max(best.get(k, 0), (x["a"][name] + sum(flat[k].values())) * (1 + (pct["pct_def"] + max(v for f, v in pct.items() if f != "pct_def")) / 100) * 1.2)
            self._defmax[(slot, attr)] = best
        return self._defmax[(slot, attr)]

    def _def_tops(self, base):
        if base not in self._tops:
            self._tops[base] = self._find_tops(base)
        return self._tops[base]

    def _find_tops(self, base):
        flat, pct = {k: {} for k in DEFENCE}, dict.fromkeys(("pct_def", "hyb_base", "hyb_life", "hyb_mana", "hyb_stun"), 0)
        words = {"ar": "# to armour", "ev": "# to evasion rating", "es": "# to maximum energy shield"}
        for (g, src), v in self.db.pool(base)["fams"].items():
            fam = v[0].fam
            if src == "n" and (fam in pct or fam == "flat_def"):
                for t, rg, _ in v[0].lines:
                    mid = sum(rg[0]) / 2
                    if t.startswith("#% increased") and fam in pct:
                        pct[fam] = max(pct[fam], mid)
                    for k, w in words.items():
                        if t == w and fam in ("flat_def", "hyb_base"):
                            flat[k][fam] = max(flat[k].get(fam, 0), mid)
        return flat, pct

    def defence(self, base, found, item=None):
        """0 to about 1: this piece against the best possible one of its slot and type."""
        best = self._best_defence(base)
        have = {k: v for k, v in item.props.items() if k in best} if item is not None else {}
        if have:
            k = 1.2 / (1 + item.quality / 100) if item.quality < 20 else 1
            have = {x: v * k for x, v in have.items()}
        else:
            flat, pct = self._def_tops(base)
            q = {}
            for f in found:
                q[f.fam] = q.get(f.fam, 0) + f.q
            for k in best:
                a = self.db.bases[base].get("a", {}).get(DEFENCE[k], 0)
                have[k] = (a + sum(v * q.get(f, 0) for f, v in flat[k].items())) * (1 + sum(v * q.get(f, 0) for f, v in pct.items()) / 100) * 1.2
        return sum(min(1.2, v / best[k]) for k, v in have.items() if best[k]) / max(1, len(have)) if best else 0

    def damage(self, base, found, item=None):
        """(physical DPS, {element: DPS}) at 20% quality."""
        w = self.db.bases[base].get("w", {})
        if item is not None and item.props.get("aps"):
            p, aps = item.props, item.props["aps"]
            q = 1.2 / (1 + item.quality / 100) if item.quality < 20 else 1
            el = {k: p.get(k, 0) * aps for k in ("fire", "cold", "light", "ele", "chaosd")}
            parts = {k: sum(f.value for f in found if f.fam == "w_" + k) for k in ("fire", "cold", "light")}
            if el["ele"] and sum(parts.values()):         # one combined number: share it out by the affixes
                for k, v in parts.items():
                    el[k] += el["ele"] * v / sum(parts.values())
                el["ele"] = 0
            return p.get("phys", 0) * aps * q, el
        val = {f.fam: f.value for f in found}
        aps = w.get("AttackRateBase", 1.4) * (1 + val.get("w_as", 0) / 100)
        ph = ((w.get("PhysicalMin", 0) + w.get("PhysicalMax", 0)) / 2 + val.get("w_phys", 0)) * (1 + (val.get("w_physp", 0) + val.get("w_hyb", 0)) / 100) * 1.2
        return ph * aps, {k: (val.get("w_" + k, 0) + (w.get(n + "Min", 0) + w.get(n + "Max", 0)) / 2) * aps for k, n in (("fire", "Fire"), ("cold", "Cold"), ("light", "Lightning"))}

    def _ratio(self, base, found, ph, el):
        """Damage against a top weapon of its class. Elements count by how much its builds want them."""
        D, c = self.v["dps"], self.weapon_class(base)
        rp, re_ = D["ref"].get(c, (700, 520))
        want = D["want"].get(c, {})
        scale = 1 + .6 * sum(f.value for f in found if f.fam == "eleatk") / 100     # "elemental damage with attacks" is damage the tooltip leaves out
        a, b = ph / rp, sum(v * want.get(k, 1) for k, v in el.items()) * scale / re_
        return max(a, b) + .65 * min(a, b), min(1, b / max(.01, a + b))

    def _weapon(self, slot, base, found, item):
        s = self.v["slots"][slot]
        C, top = s["curve"], s.get("top", {})

        def curve(ph, el, fs):
            r, e = self._ratio(base, fs, ph, el)
            return C["r"] * (r - .15) + C["r5"] * max(0, r - .5) + C["r8"] * max(0, r - .8) + C["e"] * e, r
        ph, el = self.damage(base, found, item)
        dmg, r = curve(ph, el, found)
        total = math.log(C["junk"]) + C["b0"] + .6 * math.log(self.v["dps"]["demand"].get(self.weapon_class(base), .7)) + dmg
        full, contrib = curve(*self.damage(base, found), found)[0], []
        for f in found:
            m, ev = self.mult(slot, f.fam, base)
            if f.fam in DAMAGE:                          # worth what the weapon loses without it
                rest = [x for x in found if x is not f]
                x = max(0.0, full - curve(*self.damage(base, rest), rest)[0])
            else:
                q = max(f.q, .9) if f.tier == 1 and f.tiers == 1 else f.q
                x = .8 * bend(q, 2) * math.log(m or 1.05) + (math.log(top.get(f.fam, 1)) if f.tier == 1 and f.tiers >= 3 else 0)
                if f.fam.endswith("_lv") and s.get("lv_needs"):      # skill levels sell a weapon that hits hard enough to use them
                    x *= min(1, r / s["lv_needs"])
                total += x
                if f.fam == "w_as":
                    rest = [x for x in found if x is not f]
                    x += max(0.0, full - curve(*self.damage(base, rest), rest)[0])
            contrib.append((f, math.exp(x), ev or "?"))
        combo = self.best_combo(slot, found)
        if combo:
            total += .5 * math.log(combo["bonus"])
        contrib.sort(key=lambda x: -x[1])
        return math.exp(total), combo, contrib, (ph, sum(el.values()), r)

    def best_combo(self, slot, found):
        k = id(self.v), slot, frozenset([f.fam for f in found])
        likely = self._combos.get(k)
        if likely is None:                    # the best first, so the first match is the answer
            if len(self._combos) > 20000:
                self._combos.clear()
            likely = self._combos[k] = sorted((c for c in self.v["combos"] if c["slot"] == slot and all(not k[2].isdisjoint(n["any"]) for n in c["need"])), key=lambda c: -c["bonus"])
        best = sorted(found, key=lambda f: -f.q) if likely else ()
        for c in likely:                      # as _meets, without the lists of what is used and missing
            free = best
            for need in c["need"]:
                any_, q, n, rest = need["any"], need["q"], need["n"], []
                for f in free:
                    if n and f.fam in any_ and (f.q >= q or f.tier == 1 < f.tiers):
                        n -= 1
                    else:
                        rest.append(f)
                if n:
                    break
                free = rest
            else:
                return c
        return None

    @staticmethod
    def _meets(c, found):
        """Greedy match of a combo's needs. Returns (complete, used affixes, missing needs)."""
        free, used, missing = sorted(found, key=lambda f: -f.q), [], []
        for need in c["need"]:
            got = [f for f in free if f.fam in need["any"] and (f.q >= need["q"] or f.tier == 1 < f.tiers)][:need["n"]]
            used += got
            if got:
                free = [f for f in free if not any(f is g for g in got)]
            if len(got) < need["n"]:
                missing.append((need, need["n"] - len(got)))
        return not missing, used, missing

    # -- item states that move the price ------------------------------------
    def _shell(self, item, base, slot):
        k, notes = 1.0, []
        big = slot == "body" or bool({"twohand", "two_hand_weapon"} & set(self.db.bases[base]["g"]))
        normal = 2 if big else 1
        if slot not in ("ring", "amulet", "belt", "quiver") and item.sockets > normal and not item.corrupted:
            k *= 1.3
            notes.append(f"Exceptional: {item.sockets} sockets")
        if item.quality > 20 and slot not in ("ring", "amulet", "belt"):
            k *= 1.25
            notes.append(f"Exceptional quality {item.quality}%")
        elif any(t == 1 and item.ilvl >= lv and base in names for lv, t, names in self.db.econ):
            k *= 1.4
        if item.corrupted:
            k *= .7
        if item.mirrored:
            k *= .6
        return k, notes

    def base_price(self, item, base, slot):
        """What crafters pay for the bare base, in exalts. Returns (price, evidence, extra sockets)."""
        b, R = self.db.bases[base], self.v["resale"]
        normal = 2 if slot == "body" or {"twohand", "two_hand_weapon"} & set(b["g"]) else 1
        extra = max(0, item.sockets - normal) if slot not in ("ring", "amulet", "belt", "quiver") else 0
        il, t = item.ilvl, b.get("t", 0)
        step = 1.0 if il >= 82 else .5 if il == 81 else .3 if il == 80 else .15 if il >= 75 else .03
        ask, med, ev = R["ask"].get(base), R["median"].get(base), "estimate"
        if med:                       # listing medians run far above what sells, so lean on the low side
            m = med[2] if il >= 82 else med[1] if il == 81 else med[0] if il == 80 else med[0] * .5
            plain, ev = (m * .3 if not ask or il < 82 else math.sqrt(m * ask[0])), "listings"
        elif ask:
            plain, ev = ask[0] * 1.2 * step, "listings"
        else:
            e = min((x for lv, x, names in self.db.econ if il >= lv and base in names), default=0)
            plain = {1: 7.0, 2: 3.5}.get(e, {1: 1.5, 2: 1.5}.get(t, .4) * step)
        price = plain
        if extra:
            s = ask[1] if ask and ask[1] else {1: 300, 2: 200, 3: 40}.get(t, 10)
            price = max(plain, min(s, 900) * .5 * step) * (3 if extra > 1 else 1)
        if item.quality > 20:
            price = max(price * 1.5, {1: 40, 2: 20}.get(t, 3) * step * (2 if item.quality >= 27 else 1))
        if base in self.db.exotic:
            price = max(price, 40)
        if base in self.db.chance:
            price = max(price, 8)
        return self.live(price), ev, extra

    def white_price(self, item, base, slot):
        """A plain white base, in exalts: (price, evidence, extra sockets). Asked prices where they were collected, else the old estimate."""
        R = self.v["resale"]
        w, il = R["white"].get(base, {}), item.ilvl
        old, ev, extra = self.base_price(item, base, slot) if slot else (0, "estimate", 0)
        top, plain, ev2 = w.get("82"), None, "derived"
        near = str(min(il, 82)) if il >= 80 else "any"
        if slot == "quiver" and near not in w:      # the base matters little: at one item level step the three collected are within 4x
            return self.follow(R["white_quiver"][near], R["white_rate"]), "kin", extra
        if extra and il >= 82:
            plain, ev2 = w.get("more"), "asked"
        elif extra:
            pass                          # never collected below item level 82
        elif il >= 82 and top:
            plain, ev2 = top, "asked"
        elif str(il) in w:
            plain, ev2 = w[str(il)], "asked"
        elif top and il in (80, 81):      # collected: Gold Ring 81 asks 14% of 82 and 80 9%, Greatsword 81 13%. A guess for the rest
            plain = top * (.14 if il == 81 else .09)
            if w.get("any", 0) >= plain:
                plain, ev2 = w["any"], "asked"
        elif "any" in w:
            plain, ev2 = w["any"], "asked"
            if il >= 82 and slot in ("ring", "amulet", "belt"):
                plain, ev2 = max(plain, 10), "unmeasured"
        if plain is not None:
            return self.follow(plain * (1.9 if item.quality > 20 and slot else 1), R["white_rate"]), ev2, extra
        if il >= 80 and not extra and slot:      # nobody looked. Every such ring, amulet and belt collected asks 23 or more at 82, good weapons and armour 2 to 460
            jewel = slot in ("ring", "amulet", "belt") and self.db.bases[base].get("t") in (1, 2, 3)
            tier = min((x for lv, x, names in self.db.econ if x in (1, 2) and base in names), default=0)
            guess = (R["white_jewel"] if jewel else 10.0 if tier else 0) * (1 if il >= 82 else .14 if il == 81 else .09)
            if guess > old:
                return max(guess, self.set["beep_ex"]), "unmeasured", extra      # the shares of 81 and 80 are measured on two bases
        if ev == "listings" and not extra and il < 75:      # a share of what item level 80 asks. Below 75 every other base is a fifth of 75
            old *= .2
        return old, ev, extra

    # -- main entry --------------------------------------------------------
    def evaluate(self, text):
        t0 = time.perf_counter()
        item = parse(text)
        r = self._evaluate(item)
        r.ms = (time.perf_counter() - t0) * 1000
        return r

    def table(self, item, base, slot, found):
        """The price from the affix table alone: (exalted, raw, combo, contributions, dps, notes)."""
        raw, combo, contrib, dps = self.price(slot, base, found, item)
        k, notes = self._shell(item, base, slot)
        raw *= k * (.55 if item.rarity == "Magic" else 1)
        ex = self.live(raw)
        bare, _, extra = self.base_price(item, base, slot)
        if extra and not item.corrupted and not item.mirrored:
            ex += .35 * bare              # an extra socket keeps part of its value under bad affixes
        return ex, raw, combo, contrib, dps, notes

    def _listed(self, item, base, found, ex, judge=True):
        """(what the collected listings say, how likely it is worth 10 exalted, the price, the price before judge.py) of a rare the table puts at ex."""
        ref, live = self.reference, self.rates
        if not (judge and self.judge and ref.filled):
            listed, odds, ex, _ = self._compared(item, base, found, ex)
            return listed, odds, ex, ex
        away = abs(math.log(live["ex"] / ref.rate)) > 1e-4
        try:
            if away:                      # the trees know prices at the rate they were fitted at
                self.rates = dict(live, ex=ref.rate)
                ex = self.follow(ex, live["ex"])
            listed, odds, old, signs = self._compared(item, base, found, ex)
            ex, odds = self.judge.look(self._numbers(item, base, found, ref.rows(self, lessons.kind(self, base)), ex, old, odds, signs))
            if odds >= EVEN and ex < WORTH:
                ex = float(WORTH)         # more likely worth that much than not
            if ex < CHEAP:
                ex = min(ex, old)         # to the trees 1 exalted and less is all the same
        finally:
            self.rates = live
        if away:
            was, ex, old = ex, self.follow(ex, ref.rate), self.follow(old, ref.rate)
            odds = moved(max(.001, min(.999, odds)), math.log(ex / was) / SURE)
            if listed:
                listed["was"] = self.follow(listed["was"], ref.rate)
        best = self.peak(base, found)
        if best:                          # no cheap listing has such a roll, so the listings cannot say what it adds
            least = self.follow(best[1], ref.rate)
            ex, old, odds = max(ex, least), max(old, least), max(odds, PEAK)
        if listed:
            listed["price"] = ex
        return listed, max(.01, min(.99, odds)), ex, old

    def peak(self, base, found):
        """(affix, the least it is worth, why) when the item has a roll that buyers pay for only at its very best (values.json, "peak")."""
        for fam, least, ex, why in self.v["slots"][self.slot_of(base)].get("peak", ()):
            for f in found:
                if f.fam == fam and f.value >= least:
                    return f, ex, why

    def _compared(self, item, base, found, ex):
        """The rules of reference.py alone: (what look() says, the chance of 10 exalted, the price, signs())"""
        listed = self.reference.look(self, base, found, item, ex)
        signs = self.reference.signs(self, base, found, item, ex, listed)
        odds = self.reference.sure(self, base, found, item, ex, listed, signs)
        if listed:
            listed["was"], ex = ex, listed["price"]
        return listed, odds, float(WORTH) if odds and odds >= LIFT and ex < WORTH else ex, signs[0]      # likely worth that much, so a lower price would mostly be wrong

    def weigh(self, item, base, found, table):
        """The numbers judge.py goes by, for make_trees.py."""
        rows = self.reference.rows(self, lessons.kind(self, base))
        _, odds, old, signs = self._compared(item, base, found, table)
        return self._numbers(item, base, found, rows, table, old, odds, signs)

    def _numbers(self, item, base, found, rows, table, old, odds, signs):
        slot = self.slot_of(base)
        return evidence(lessons.stats(self, base, found, item), rows, table, old, odds, signs, self.v["slots"][slot]["sigma"], lessons.heft(self, slot)) + self.traits(item, base, found)

    def plain(self, item, base, found):
        """The price of a rare by the table and the collected listings alone: no sales, no copies. All that a copied page needs."""
        ex = self.table(item, base, self.slot_of(base), found)[0]
        return self._listed(item, base, found, ex)[2] if self.reference else ex

    def _evaluate(self, item):
        base = self.db.find_base(item.base) or self.db.find_base(item.name)
        if item.rarity == "Unique":
            return self._unique(item, base or item.base, self.slot_of(base) if base else "")
        plain = re.sub(r"^(Superior|Exceptional) ", "", item.base)
        if not base and item.rarity == "Normal" and plain in self.v["resale"]["white"] and not (item.corrupted or item.mirrored):      # charms with a known price
            ex, *_ = self.white_price(item, plain, "")
            sells = ex >= self.set["beep_ex"]
            return Result(item, plain, "", MARKET if sells else VENDOR, ex, ex * .5, ex * 2, self.letter(ex), "Sells as it is" if sells else "Plain base", sure=.8,
                          reasons=[self._chase_line(plain)] * bool(self.chase(plain)) + ["The cheapest ones on trade ask about this."])
        if not base and item.rarity == "Normal" and self.chase(item.base) and not (item.corrupted or item.mirrored):      # charms
            return Result(item, item.base, "", SKIP, headline=f"Chance base for {self.chase(item.base)['name']}?", reasons=[self._chase_line(item.base), "The app has no prices for this plain base, so compare on trade."])
        if not base:
            return Result(item, item.base, "", SKIP, headline="Not appraised", reasons=[f"{item.cls or 'This item type'} is outside this app. It covers gear, uniques and crafting bases."])
        slot = self.slot_of(base)
        if item.unidentified:
            hot = item.unid_tier >= 5 or self.db.bases[base].get("t") == 1
            return Result(item, base, slot, MARKET if hot else VENDOR if item.rarity == "Magic" else MARKET, headline="Identify it first",
                          reasons=["The affixes decide the price, and they are hidden."] + (["High unidentified tier on a sought-after base."] if hot else []))
        if item.rarity == "Normal":
            return self._white(item, base, slot)
        found, unknown = self.db.identify(item, base)
        unknown = self._rescue(unknown, found, slot)
        real_unknown = [u for u, _ in unknown if any(ch.isdigit() for ch in u)]
        ex, raw, combo, contrib, dps, notes = self.table(item, base, slot, found)
        sigma = self.v["slots"][slot]["sigma"] + min(.45, .15 * len(real_unknown))
        source, ref, learned, listed, odds = "model", None, None, None, None
        if self.reference and item.rarity == "Rare":          # an unrated affix counts for nothing here. That was right more often than the table alone
            listed, odds, ex, old = self._listed(item, base, found, ex)
            if listed:
                source = "listings"
                if listed["close"] >= 3:
                    sigma = min(sigma, SURE)
        judged = item.rarity == "Rare" and bool(self.reference and self.judge and self.reference.filled)
        known, top, unseen = False, None, False          # blue items: is there a search it fits, and top skill levels nobody looked up yet
        if self.reference and self.reference.blue and item.rarity == "Magic" and not real_unknown and not (item.corrupted or item.mirrored or item.sanctified):
            got = self.reference.blue.look(self, base, found, ex)
            known = bool(got and got["known"])
            if got:
                listed = dict(price=got["price"], close=got["close"], was=ex)
                ex, source = got["price"], "listings"
                sigma = blue.SPREAD if known else sigma
            top = None if known else blue.levels(self, base, found)
            # dearer listings of better ones only say what it is not worth more than, so they settle it only where they lowered the price
            unseen = bool(got.get("odd")) if known else not top and ex >= 2 and blue.strong(self, base, found) and not (got and got["price"] < .99 * listed["was"])
            unseen = unseen or not known and not top and blue.untried(self, base, found, self.reference.blue.searches)
        plain = ex                        # sales are measured against this price, and they come last: a sale outranks asking prices
        if self.book:
            ex, sigma, ref = self.book.adjust(self, slot, base, found, item, ex, sigma, (listed or {}).get("close", 0))
            source = "reference" if ref else source
        if self.lessons and item.rarity == "Rare" and not real_unknown and not ref:
            got = self.lessons.look(self, base, found, item, ex, (listed or {}).get("close", 0) if self.reference and self.reference.fresh() else 0)
            if got:
                learned, ex, source = dict(got, was=ex), got["price"], "lessons"
        if self.lessons and item.rarity == "Magic" and not real_unknown and not ref:
            got = self.lessons.craft_price(self, base, found, item, ex, known)
            if got:
                learned, ex, source, unseen = dict(got, was=ex), got["price"], "lessons", False
                top = None if got["proven"] or got["close"] >= 3 else top
            elif unseen and len(self.lessons.crafted(self, base, found, item)[0]) >= 3:
                unseen = False            # three at least as good ask no more than the app says
        if odds and self.lessons and item.rarity == "Rare" and not real_unknown and not ref:
            odds = self.lessons.chance(plain, odds)
        elif odds and ex != plain:
            odds = moved(odds, math.log(ex / plain) / sigma)
        cheap, heard = "", ex            # heard: the price the sounds go by. A best guess is only shown: as a sound it made twice as much junk beep
        if item.rarity == "Rare" and ex < CHEAP:
            told = source == "reference" or bool(learned and learned["proven"])      # a confirmed sale says so, or three better listings do
            doubt = source != "reference" and self.db.bases[base]["l"] >= 65 and self.weapon_class(base) in self.v["dps"].get("doubt", ())      # plain ones did sell for more
            cheap = "safe" if not doubt and not real_unknown and odds is not None and odds < (MAYBE if judged else SAFE[1]) and (told or (old if judged else ex) <= SAFE[0]) else "unclear"
            if cheap == "unclear" and not told and not judged and odds is not None and self.reference.hunch:
                ex = max(ex, min(float(WORTH), guess(self.reference.hunch, odds)))
        # sold items landed above the estimate more often than below it, so the range leans up
        r = Result(item, base, slot, VENDOR, ex, ex / math.exp(sigma * .8), ex * math.exp(sigma * 1.3), self.letter(ex),
                   affixes=found, unknown=real_unknown, combo=combo, dps=dps if dps and len(dps) == 3 else None, defence=dps[0] if dps and len(dps) == 1 else 0.0, source=source, reference=ref, contributions=contrib, learned=learned, listed=listed, plain=plain, ten=odds)
        if (item.rarity == "Rare" or known or learned) and ex >= 2:
            r.ask = (self.round_ask(ex), self.round_ask(ex * QUICK))
        r.craft = self.craft(item, base, slot, found, raw) if item.rarity == "Magic" else self.slam(item, base, slot, found, old if judged else ex) if not real_unknown else None
        if (known or learned) and r.craft and ex < self.set["beep_ex"]:
            r.craft["flag"] = False       # crafters can buy it for less than that, so it is no find
        if r.craft and r.craft["flag"]:
            r.craft["resale"] = ex
        p_beep = cdf((math.log(max(heard, .01)) - math.log(self.set["beep_ex"])) / (min(sigma, FIRM) if judged else sigma))
        p_chime = cdf((math.log(max(heard, .01)) - math.log(self.chime_ex * (LOUD if judged and source in ("model", "listings") else 1))) / sigma)
        lo, hi = lines(self.set["sensitivity"])
        if p_chime >= hi:
            r.verdict, r.sure = TREASURE, p_chime
        elif r.craft and r.craft["flag"]:
            r.verdict, r.sure = CRAFT, r.craft["odds"]
        elif p_beep >= lo or judged and odds >= sound(self.set["sensitivity"]) or (real_unknown and self.set["beep_unrated"] and item.rarity == "Rare"):
            r.verdict, r.sure = MARKET, p_beep
        else:
            r.verdict, r.sure = VENDOR, 1 - p_beep
        r.cheap = cheap
        if top and not ref and r.verdict != TREASURE:
            r.verdict, r.cheap, r.sure = MARKET, "open", p_beep
            if self.reference.trusted:            # the middle of what such items cost on the types that were looked up
                mid, lo, hi = self.reference.trusted["levels"]
                r.price, r.low, r.high = (self.follow(x, self.reference.rate) for x in (max(ex, mid), min(ex, lo) if ex > lo else lo, max(ex, hi)))
                r.letter = self.letter(r.price)
        r.unseen = unseen
        if unseen and r.verdict == VENDOR:
            r.verdict, r.sure = MARKET, p_beep            # to miss a dear one is worse than a look for nothing
        r.maybe = judged and r.verdict == VENDOR and odds >= MAYBE
        r.odd_type = cheap == "unclear" and doubt
        if self.reference:
            r.trust = trust(self.reference.trusted, r)
        self._explain(r, notes)
        best = self.peak(base, found) if item.rarity == "Rare" else None
        if best:
            r.reasons.insert(0, f"{best[0].text} is the best possible roll. {best[2]}")
        if r.cheap == "open":
            r.headline = "Top skill levels, look it up"
        elif unseen and r.verdict == MARKET and r.price < self.set["beep_ex"]:
            r.headline = "Strong affix, look it up"
        elif r.maybe:
            r.headline = "Maybe worth a chaos, look it up"
        return r

    def _rescue(self, unknown, found, slot):
        """Essence affixes that are not in the normal pool but follow a known stat."""
        import re
        left = []
        rules = [(r"to level of all attack skills", "melee_lv", 5), (r"to level of all spell skills", "spell_lv", 4), (r"to level of all minion skills", "minion_lv", 4),
                 (r"to critical hit chance", "w_crit", 5), (r"increased spell damage", "spelldmg", 60)]
        for text, side in unknown:
            for p, fam, top in rules:
                if re.search(p, text.lower()):
                    x = float(re.search(r"\d+(?:\.\d+)?", text)[0])
                    found.append(Found(fam, side or "S", "Essence", 0, 0, min(1.1, x / top), 1, text, "e", value=x))
                    break
            else:
                left.append((text, side))
        return left

    def _explain(self, r, notes):
        good = [f for f, x, _ in r.contributions if x >= 1.7]
        names = self.v["names"]
        if r.dps:
            r.headline = f"{max(r.dps[0], r.dps[1]):.0f} {'physical' if r.dps[0] >= r.dps[1] else 'elemental'} DPS " + self.weapon_class(r.base).lower()
            if r.combo:
                r.headline = f"{r.combo['name']}, {r.dps[0] + r.dps[1]:.0f} DPS"
                r.reasons.append(r.combo["why"])
        elif r.combo:
            r.headline = r.combo["name"]
            r.reasons.append(r.combo["why"])
        elif r.verdict == CRAFT:
            r.headline = "Worth crafting on"
        elif good:
            r.headline = " + ".join(names.get(f.fam, f.group) for f in good[:2]) + (" only" if len(good) == 1 else ", no full combo")
        else:
            r.headline = "No affix buyers search for"
        if r.verdict == MARKET and r.unknown and r.price < self.set["beep_ex"] * .6:
            r.headline = "Unrated affix, check it by hand"
        elif r.verdict == VENDOR and r.cheap == "unclear":
            r.headline = "Probably cheap" if r.price < 2.5 else "Best guess, compare it"
        if r.verdict == CRAFT and r.craft:
            r.headline = "Finish it: " + r.craft["target"]
        if r.dps:
            r.reasons.append(f"{r.dps[0]:.0f} physical DPS, {r.dps[1]:.0f} elemental. About {min(1.2, r.dps[2]) * 100:.0f}% of a top {self.weapon_class(r.base).lower()}.")
        elif r.defence >= .7:
            r.reasons.append(f"Total defence is about {min(1.2, r.defence) * 100:.0f}% of the best possible for this type.")
        if self.db.bases[r.base].get("t") == 1:
            r.reasons.append("Top base for its type.")
        r.reasons += notes
        if r.unknown:
            r.reasons.append("The value table has no entry for: " + "; ".join(r.unknown[:2]) + ".")
        if r.item.corrupted:
            r.reasons.append("Corrupted, so it cannot be improved.")

    # -- uniques and white bases -------------------------------------------
    def _unique(self, item, base, slot):
        u = self.uniques.get(item.name.lower())
        r = Result(item, base, slot, MARKET, headline="Unique, price not cached")
        got = self.lessons.unique(item, base) if self.lessons and not item.unidentified else None      # copied in learning mode
        if u:
            rows = [x for x in u if x["base"].lower() in (base.lower(), "")] or u
            same = [x for x in rows if bool(x.get("corrupted")) == item.corrupted] or rows
            div = max(x["div"] for x in same) if len({x.get("variant") for x in same}) > 1 else same[0]["div"]
            r.price = div * self.rates["ex"]
            r.source, r.headline, r.sure = "market", "Market price from poe.ninja", .9
            r.reasons.append(f"{same[0].get('count', 0)} listed in {self.set.get('league', 'the league')}.")
            if len({x.get("variant") for x in same}) > 1:
                r.reasons.append("Several variants exist. This is the dearest one, so check yours.")
            r.reasons.append("Rolls can move a unique well above or below this.")
        if got:
            r.learned = dict(price=got[0], was=r.price, n=got[1], days=self.lessons.days)
            r.price, r.source, r.headline, r.sure = got[0], "lessons", "Asking price of the listings you copied", .7
        if u or got:
            r.low, r.high, r.letter = r.price * .75, r.price * 1.3, self.letter(r.price)
            r.verdict = TREASURE if r.price >= self.chime_ex else MARKET if r.price >= self.set["beep_ex"] else VENDOR
        elif item.unidentified:
            r.headline = "Identify it first"
        else:
            r.reasons.append("Open Market and refresh prices, or look it up before you vendor it.")
        return r

    def chase(self, base):
        """The dearest unique on this base by the live prices, if it is worth CHASE divine or more, else None."""
        name = re.sub(r"^(Superior|Exceptional) ", "", base).lower()
        rows = [r for u in self.uniques.values() for r in u if r["base"].lower() == name and not r.get("corrupted") and r["div"] >= CHASE]
        return max(rows, key=lambda r: r["div"], default=None)

    def _chase_line(self, base):
        u = self.chase(base)
        return f"{u['name']} is on this base and goes for about {self.money(u['div'] * self.rates['ex'])}. An Orb of Chance might make it, but some uniques only come from bosses."

    def _white(self, item, base, slot):
        ex, ev, extra = self.white_price(item, base, slot)
        got = self.lessons.craft_price(self, base, [], item, ex, ev == "asked") if self.lessons and not (item.corrupted or item.mirrored) else None
        was, ex, ev = ex, got["price"] if got else ex, "asked" if got else ev
        r = Result(item, base, slot, VENDOR, ex, ex * .5, ex * 2, self.letter(ex), "Plain base", learned=dict(got, was=was) if got else None)
        if item.corrupted or item.mirrored:
            r.price = r.low = r.high = 0
            r.reasons.append("Cannot be crafted on.")
            return r
        what = f"{item.sockets} sockets" if extra else f"{item.quality}% quality" if item.quality > 20 else f"item level {item.ilvl}"
        if ev in ("unmeasured", "derived", "kin") and ex >= self.set["beep_ex"]:
            r.verdict, r.headline = MARKET, f"Look it up: good base, item level {item.ilvl}"
        elif ex >= self.set["base_min_ex"]:
            r.verdict, r.headline = CRAFT, f"Sells as a base: {what}"
        elif ex >= self.set["beep_ex"]:
            r.verdict, r.headline = MARKET, f"Small sale as a base: {what}"
        chase = self.chase(base)
        if chase:
            if r.verdict == VENDOR and ev != "asked":      # its own price is a guess, so it is worth a look whatever that says
                r.verdict, r.headline = MARKET, f"Chance base for {chase['name']}?"
            r.reasons.append(self._chase_line(base))
        if base in self.db.exotic:
            r.reasons.append("This base rarely or never drops on its own.")
        elif chase:
            pass
        elif extra:
            r.reasons.append("The extra socket carries the price. Without it this base is worth little.")
        elif base in self.db.chance:
            r.reasons.append("Used with Orbs of Chance to fish for " + {"Heavy Belt": "Headhunter.", "Utility Belt": "Mageblood."}.get(base, "a chase unique."))
        elif item.ilvl < 82 and self.db.bases[base].get("t") in (1, 2):
            r.reasons.append(f"Good base, but item level {item.ilvl} cannot roll every top tier. Buyers want 82.")
        else:
            r.reasons.append("Plain bases are common. Extra sockets, high quality or item level 82 on the right type are what sell.")
        r.reasons.append("The cheapest ones on trade ask about this." if ev == "asked" else "Other white quivers of this item level ask about this." if ev == "kin" else "Worked out from what item level 82 ones ask." if ev == "derived" else
                         f"The app has no prices for this one. Others ask {'23 to 253' if slot in ('ring', 'amulet', 'belt') else '2 to 461'} ex at item level 82." if ev == "unmeasured" else
                         "Based on current listings for this base." if ev == "listings" else "No listing data for this base, so this is an estimate from its filter tier.")
        r.sure = .8
        if r.verdict == CRAFT:
            r.craft = dict(flag=True, target="sell it as it is", steps=["List it as it is. Compare it with other listings of the same item level and sockets."], odds=.8, finished=0, keep=[], resale=ex)
        return r

    # -- crafting ----------------------------------------------------------
    def craft(self, item, base, slot, found, now):
        """For magic items: the combo this item is closest to, what it would sell for finished, and the odds."""
        if item.corrupted or item.mirrored or item.sanctified or item.rarity != "Magic" or not found:
            return None
        bt, b = self.db.bases[base].get("t", 0), self.db.bases[base]
        jewel = slot in ("ring", "amulet", "belt", "quiver")
        if item.ilvl < 75 or (not jewel and bt not in (1, 2) and slot not in ("caster", "sceptre")):
            return None
        pool = self.db.pool(base)
        n = {s: sum(f.side == s for f in found) + (s in item.veiled) for s in "PS"}
        core = [f for f in found if (f.fam in self.wanted.get(slot, ()) or (self.mult(slot, f.fam, base)[0] or 1) >= 2)]
        core = [f for f in core if f.q >= .78 or (f.tier in (1, 2) and f.q >= .7)]
        keepers = [f for f in core if f.fam in self.v["keep"].get(slot, []) and f.tier == 1 and f.q >= .8]
        if not core:
            return None
        best = None
        for c in self.v["combos"]:
            if c["slot"] != slot:
                continue
            ok, used, missing = self._meets(c, found)
            if ok or not any(f in core for f in used):
                continue
            used_core = [f for f in used if f in core]
            adds, odds, steps, syn, feasible = 0, 1.0, [], [], True
            open_ = {s: 3 - n[s] for s in "PS"}
            junk = {s: [f for f in found if f.side == s and f not in used and f not in core and not f.fractured] for s in "PS"}
            for need, cnt in missing:
                for _ in range(cnt):
                    side, fams = None, []
                    for s in "PS":
                        fs = [x for x in need["any"] if x in pool["sides"][s] and x not in {f.fam for f in found} | {f.fam for f in syn}]
                        room = open_[s] + len(junk[s])
                        if fs and room > 0 and (side is None or (open_[s] > 0, len(fs)) > (open_[side] > 0, len(fams))):
                            side, fams = s, fs
                    if side is None:
                        feasible = False
                        break
                    # share of the side's affix families that would do, times the chance of a usable tier with greater or perfect orbs
                    p = min(.3, len(fams) / max(6, len(pool["sides"][side])) * .8) * (.6 if need["q"] < .9 else .2)
                    word = "prefix" if side == "P" else "suffix"
                    orb = "Sinistral" if side == "P" else "Dextral"
                    label = " or ".join(self.v["names"].get(x, x) for x in fams[:3])
                    if open_[side] > 0:
                        open_[side] -= 1
                        steps.append(f"Add a {word} ({label}): Omen of {orb} Exaltation with a Greater Exalted Orb")
                    else:
                        j = junk[side].pop()
                        p *= .45
                        steps.append(f"Remove {self.v['names'].get(j.fam, 'the weak ' + word)}: Omen of {orb} Annulment, then add a {word} ({label})")
                    odds *= p
                    adds += 1
                    fam = max(fams, key=lambda x: self.mult(slot, x, base)[0] or 1)
                    syn.append(self._synthetic(pool, fam, side, max(.78, need["q"])))
                if not feasible:
                    break
            if not feasible or adds > (4 if item.rarity == "Magic" else 2):
                continue
            kept = [f for f in found if f in used or f in core]
            fin = self.live(self.price(slot, base, kept + syn)[0]) if slot else 0
            ev = fin * odds
            big = fin >= self.set["craft_min_div"] * self.rates["ex"] and odds >= .02
            if best is None or (big, ev) > (best["big"], best["ev"]):
                best = dict(big=big, target=c["name"], finished=fin, odds=odds, ev=ev, steps=steps, keep=used_core, adds=adds, combo=c)
        if not best:
            if keepers and item.rarity == "Magic":
                best = dict(target="sell as a one-affix base", finished=0, odds=.5, ev=0, steps=["Sell the magic base, or use a Regal Orb and build on it."], keep=keepers, adds=0, combo=None)
            else:
                return None
        if best["adds"] == 2 and best["steps"][0].split(":")[0].split("(")[0] == best["steps"][1].split(":")[0].split("(")[0] and best["steps"][0].startswith("Add"):
            best["steps"] = [best["steps"][0].replace("Add a ", "Add two ").replace("fix (", "fixes (") + " and an Omen of Greater Exaltation"]
        if item.rarity == "Magic":
            best["steps"].insert(0, "Make it rare: Perfect or Greater Regal Orb")
        if len(found) >= 4 and len(best["keep"]) * 2 >= len(found) and not item.fractured and all(f.src != "d" for f in best["keep"]):
            best["steps"].insert(0, f"Optional: Fracturing Orb first, hoping to lock {self.v['names'].get(best['keep'][0].fam, 'the best affix')} (needs four regular affixes)")
        if not item.veiled and not any(f.src == "d" for f in found) and best["adds"]:
            best["steps"].append("Desecration is unused. A bone gives three choices for the last affix.")
        d = self.rates["ex"]
        worth = best["finished"] >= self.set["craft_min_div"] * d
        top = [f for f in core if f.q >= .85 or f.tier == 1]
        junk = sum(f not in core and f not in best["keep"] and not (self.mult(slot, f.fam, base)[0] or 1) >= 2 for f in found)
        strong = len([f for f in core if f.tier <= 2]) >= 2 or bool(keepers) or bool(item.fractured and any(f.fractured for f in core))
        gain = best["ev"] >= max(2 * self.set["beep_ex"], 1.2 * self.live(now))
        clean = len(top) >= 2 and junk <= 1 and best["finished"] >= 3 * self.live(now)      # two or three top rolls and little to remove
        best["flag"] = bool((item.rarity == "Magic" and keepers) or (worth and strong and (gain or clean)))
        best["keepers"] = keepers
        return best

    def _rolls(self, base, ilvl):
        """[(group, side, {least affix level an orb gives: [(weight, affix), ...]})], what an orb can add to such an item.
        An affix with no tier at the orb's minimum level comes at its best tier."""
        k = id(self.v), base, ilvl
        if k not in self._orbs:
            if len(self._orbs) > 100:
                self._orbs.clear()
            pool, out = self.db.pool(base), []
            for (group, src), mods in pool["fams"].items():
                mods = [m for m in mods if m.level <= ilvl]          # best first
                if src != "n" or not mods:
                    continue
                tiers, w, floors = [], self.v["roll"].get(mods[0].fam, 1), {}
                for i, m in enumerate(mods):
                    t, n, top = pool["best"][m.id]
                    f = Found(m.fam, m.side, m.name, t, n, abs(m.mid()) / top if m.lines[0][1] else 1.0, .5, m.name, "n", group=group, value=abs(m.mid()) if m.lines[0][1] else 0)
                    tiers.append((m.level, (.25, .5)[i] if len(mods) > 3 and i < 2 else 1.0, f))
                for floor in (0, 35, 50):
                    ok = [t for t in tiers if t[0] >= floor] or tiers[:1]
                    total = sum(t[1] for t in ok)
                    floors[floor] = [(w * t[1] / total, t[2]) for t in ok]
                out.append((group, mods[0].side, floors))
            self._orbs[k] = out
        return self._orbs[k]

    def slam(self, item, base, slot, found, ex):
        """For rare items with a free affix: every result of the next exalt, what each would sell for, and what the orbs cost.
        One craft at a time: the finished item is copied again and judged afresh. Removing an affix is never advised, the omens cost divines.
        The prices are the app's own. How often each affix comes up is a guess (values.json, "roll")."""
        if item.rarity != "Rare" or item.corrupted or item.mirrored or item.sanctified or item.ilvl < 75:
            return None
        free = {s: 3 - sum(f.side == s for f in found) - (s in item.veiled) for s in "PS"}
        if max(free.values()) < 1 or not any((self.mult(slot, f.fam, base)[0] or 1) >= 1.5 for f in found):
            return None
        have, rolls = {f.group for f in found}, {"P": [], "S": []}
        for group, side, floors in self._rolls(base, item.ilvl):
            if group not in have and free[side] > 0:
                rolls[side].append(floors)
        plain = self.live(self.price(slot, base, found)[0])
        trust, known, good, single = min(1.0, ex / plain) if plain > 0 else 1.0, {(): ex}, {}, {}

        def wanted(f):
            if f.fam not in good:
                good[f.fam] = (self.mult(slot, f.fam, base)[0] or 1) >= 1.5
            return good[f.fam]

        def value(more):                    # the price model gives filler some credit too, but no buyer pays for it
            more = [f for f in more if f.q >= .4 and wanted(f)]      # a low roll adds next to nothing, see BEND
            k = tuple(sorted((f.group, f.name) for f in more))
            if k not in known:
                known[k] = self.live(self.price(slot, base, found + more)[0]) * trust
            return known[k]

        def alone(f):                       # asked about nine times each
            if id(f) not in single:
                single[id(f)] = value((f,))
            return single[id(f)]

        def results(floor, sides):
            """[(chance, affix)] of one added affix."""
            out = [x for s in sides for floors in rolls[s] for x in floors[floor]]
            total = sum(p for p, _ in out)
            return [(p / total, f) for p, f in out]

        open_, best = "".join(s for s in "PS" if free[s] > 0 and rolls[s]), None
        for sides in dict.fromkeys((open_, *open_)):
            omen = "" if sides == open_ else "Omen of Sinistral Exaltation" if sides == "P" else "Omen of Dextral Exaltation"
            tries = []
            for orb, floor in (("Exalted Orb", 0), ("Greater Exalted Orb", 35), ("Perfect Exalted Orb", 50)):
                tries.append(([orb], [(p, alone(f), (f,)) for p, f in results(floor, sides)]))
            if sum(free[s] for s in sides) > 1:
                res = results(35, sides)
                draw = [x[1] for x in random.Random(1).choices(res, [p for p, _ in res], k=400)]
                pairs = [(a, b) for a, b in zip(draw[::2], draw[1::2]) if a.group != b.group and (a.side != b.side or free[a.side] > 1)][:60]
                look = 15 if sides == open_ else 10
                use, vals = ["Greater Exalted Orb", "Omen of Greater Exaltation"], [value(list(x)) for x in pairs[:look]]
                if vals and sum(vals) / len(vals) - ex - sum(self.costs.get(u, 1e6) for u in use + [omen] * bool(omen)) > (.6 * best["net"] if best else 0):      # a few tries show whether it is worth looking closer
                    vals += [value(list(x)) for x in pairs[look:]]
                    tries.append((use, [(1 / len(pairs), v, x) for v, x in zip(vals, pairs)]))
            for use, res in tries:
                use = use + [omen] * bool(omen)
                cost = sum(self.costs.get(u, 1e6) for u in use)
                res.sort(key=lambda r: -r[1])
                mean, lucky = 0.0, .02
                for p, v, _ in res:             # the luckiest 2% do not count, or one dream result would decide everything
                    cut = min(p, lucky)
                    lucky -= cut
                    mean += (p - cut) * v
                mean /= .98
                wins = [r for r in res if r[1] > ex + cost + 1]
                win = sum(r[0] for r in wins)
                if wins and (best is None or mean - ex - cost > best["net"]):
                    half, typical = win / 2, wins[-1][1]
                    for p, v, _ in wins:
                        half -= p
                        if half <= 0:
                            typical = v
                            break
                    best = dict(net=mean - ex - cost, cost=cost, odds=win, finished=typical, use=use, wins=wins, sides=sides, adds=len(res[0][2]), res=res)
        if best is None or best["net"] <= 0:
            return None
        res = best.pop("res")
        if self.reference and best["odds"] >= .15 and best["net"] >= best["cost"]:      # a result is worth no more than better listings ask
            kind, capped = lessons.kind(self, base), {}
            among = self.reference.better(kind, lessons.stats(self, base, found))        # what beats a result beats the item as it is
            for i, (p, v, fs) in enumerate(res if len(among) >= 3 else ()):
                k = tuple(sorted((f.group, f.name) for f in fs if wanted(f)))
                if k and k not in capped:
                    top = self.reference.ceiling(kind, lessons.stats(self, base, found + [f for f in fs if wanted(f)]), among=among)
                    capped[k] = v if top is None else min(v, self.follow(top, self.reference.rate))
                res[i] = (p, capped.get(k, v), fs)
            res.sort(key=lambda r: -r[1])
            wins = [r for r in res if r[1] > ex + best["cost"] + 1]
            if not wins:
                return None
            lucky, mean, half = .02, 0.0, sum(r[0] for r in wins) / 2
            for p, v, _ in res:
                cut = min(p, lucky)
                lucky -= cut
                mean += (p - cut) * v
            best.update(net=mean / .98 - ex - best["cost"], odds=sum(r[0] for r in wins), wins=wins, finished=wins[-1][1])
            for p, v, _ in wins:
                half -= p
                if half <= 0:
                    best["finished"] = v
                    break
            if best["net"] <= 0:
                return None
        gain = {}
        for p, v, fs in best.pop("wins"):
            for f in filter(wanted, fs):
                gain[f.fam] = gain.get(f.fam, 0) + p * v
        hope = ", ".join(self.v["names"].get(x, x) for x in sorted(gain, key=gain.get, reverse=True)[:3])
        side = {"P": "prefix", "S": "suffix"}.get(best["sides"], "affix")
        what = f"add {'two ' + side + 'es' if best['adds'] == 2 else 'an affix' if side == 'affix' else 'a ' + side}"
        best.update(target=what, ev=best["net"], keepers=[], combo=None, keep=[f for f in found if (self.mult(slot, f.fam, base)[0] or 1) >= 1.5],
                    steps=[f"{' + '.join(best['use'])}: about {self.money(best['cost'])}", f"Best results: {hope}", "Copy it again afterwards"])
        best["flag"] = best["odds"] >= .15 and best["net"] >= max(best["cost"], self.set["beep_ex"], .5 * ex) and best["finished"] >= self.set["craft_min_div"] * self.rates["ex"]
        return best

    def _synthetic(self, pool, fam, side, q):
        """A made-up affix at the tier whose middle is closest to q, used for tier lists and craft targets."""
        c = [m for (g, src), v in pool["fams"].items() for m in v if m.fam == fam]
        if not c:
            return Found(fam, side, "", 2, 8, q, .5, self.v["names"].get(fam, fam), "n", value=0)
        c = [m for m in c if m.src == "n"] or c
        c = sorted(c, key=lambda m: abs(m.mid()) / pool["best"][m.id][2])
        m = next((m for m in c if abs(m.mid()) / pool["best"][m.id][2] >= q), c[-1])
        t, n, top = pool["best"][m.id]
        vals = [(a + b) / 2 for a, b in m.lines[0][1]]
        return Found(fam, m.side, m.name, t, n, abs(m.mid()) / top, .5, self.db._render(m, vals), "n", m.group, m.lines[0][2], abs(m.mid()))

    # -- tier list ----------------------------------------------------------
    SHOW = dict(ring="Gold Ring", amulet="Solar Amulet", belt="Plate Belt", boots="Daggerfoot Shoes", gloves="Polished Bracers", helmet="Ancestral Tiara",
                body="Vile Robe", shield="Desert Buckler", focus="Tasalian Focus", quiver="Primed Quiver", caster="Dueling Wand", sceptre="Omen Sceptre", weapon="Holy Longsword", crossbow="Siege Crossbow", bow="Gemini Bow", onehand="Messer")

    def example(self, c, quality=.85):
        base = self.SHOW[c["slot"]]
        pool = self.db.pool(base)
        fs = []
        for need in c["need"]:
            opts = [x for x in need["any"] if x in pool["sides"]["P"] | pool["sides"]["S"] or x in ("all_lv", "maxres_all")]
            opts = [x for x in opts if x not in {f.fam for f in fs}]
            for x in opts[:need["n"]]:
                fs.append(self._synthetic(pool, x, self.fam_side.get(x, "P"), max(need["q"], quality)))
        return base, fs

    def tier_list(self):
        rows = []
        for c in self.v["combos"]:
            base, fs = self.example(c)
            raw, *_ = self.price(c["slot"], base, fs)
            ex, sigma, ref = self.live(raw), .8, None
            if self.book:
                ex, sigma, ref = self.book.adjust(self, c["slot"], base, fs, None, ex, self.v["slots"][c["slot"]]["sigma"])
            ev = [self.mult(c["slot"], f.fam, base)[1] for f in fs]
            rows.append(dict(combo=c, base=base, affixes=fs, ex=ex, letter=self.letter(ex), measured=(ev.count("m") + ev.count("s")) / max(1, len(ev)), reference=ref))
        rows.sort(key=lambda r: -r["ex"])
        return rows

    def affix_list(self, slot):
        s = self.v["slots"][slot]
        return sorted(((self.v["names"].get(f, f.replace("_", " ").capitalize()), m, ev, self.fam_side.get(f, "")) for f, (m, ev) in s["mods"].items()), key=lambda x: -x[1])
