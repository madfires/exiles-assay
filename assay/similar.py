"""What to search for in the market when the app is not sure about an item: the stats that carry its price, with room below them.
Both depend on the item: a stat that is worth more on this type gets less room, and the first one to go is the scarcest on this type for
what it is worth, counted in the collected listings. The best stat and skill levels always stay. Measured with exiles-assay-dev/model/searching.py."""
from __future__ import annotations
import math
import re

from . import lessons
from .market import DEFENCE

LEAST = 1.12               # a roll that adds less than this to the price is not worth a line in the search
SHELL = {"es": "Energy Shield", "ev": "Evasion Rating", "ar": "Armour"}
TOP = 3                    # so many stats at most. More found no better matches
ROOM = .1, .35             # below your value, at first and when that finds too little
LAST = .5                  # the last try where no stat can be left out
EARLY = 65                 # bases from below this level are compared with each other only, as in lessons.kind()
KNOWN = 50                 # listings of a type it takes to say which stat is scarce on it
ENOUGH = 10                # listings to copy, the cheapest first. With fewer hits the search is loosened


def measure(e, base, found, item):
    """{what a search can ask for: value} of an item or a listing."""
    out = {f.fam: 0.0 for f in found}
    for f in found:
        out[f.fam] += f.value
    slot = e.slot_of(base)
    s = e.v["slots"][slot]
    if s.get("curve"):
        ph, el = e.damage(base, found, item)
        el = sum(el.values())
        out["pdps" if ph >= el else "edps"] = max(ph, el)
    if s.get("def"):
        out["defence"] = e.defence(base, found, item)
    return out


def wanted(e, r):
    """[dict(key, value, x, affix or None)] to search for, what is worth the most first."""
    slot, have, out = r.slot, measure(e, r.base, r.affixes, r.item), []
    s = e.v["slots"][slot]
    worth = {}
    for f, x, _ in r.contributions:
        if f.fam.startswith("w_") and s.get("curve"):
            continue
        k = "defence" if s.get("def") and f.fam in DEFENCE else f.fam
        worth[k] = worth.get(k, 1) * x
    for k in ("pdps", "edps"):
        if k in have:
            worth[k] = 99.0                               # damage is what weapons are bought for
    by = {f.fam: f for f in r.affixes}
    for k, x in worth.items():
        if (x >= LEAST or k == "ms") and have.get(k):          # slow boots are cheap, but boots without any speed are another item
            out.append(dict(key=k, value=have[k], x=x, affix=by.get(k)))
    return sorted(out, key=lambda a: -a["x"])


TYPE = {"body": "Body Armour", "caster": None, "weapon": None, "onehand": None, "bow": "Bow", "crossbow": "Crossbow"}
CLASS = {"Trap": "Trap", "One Hand Sword": "One-Handed Sword", "Two Hand Sword": "Two-Handed Sword", "One Hand Mace": "One-Handed Mace", "Two Hand Mace": "Two-Handed Mace",
         "One Hand Axe": "One-Handed Axe", "Two Hand Axe": "Two-Handed Axe"}
WHOLE = ("ms",)            # movement speed and skill levels are searched as they are: one level less is another item
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _whole(a):
    return a["key"] in WHOLE or a["key"].endswith("_lv")


def _least(a, room):
    """The minimum to ask for. room: how much less than your value, for a stat that makes an item 2.2 times as dear."""
    if _whole(a):
        return a["value"]
    return a["value"] * (1 - room * min(1.6, max(.5, math.log(2.2) / math.log(max(LEAST, a["x"])))))


def _tidy(a, v):
    return a["value"] if _whole(a) else math.floor(v) if v >= 5 else math.floor(v * 10) / 10


def _drop(e, r, want):
    """want without one stat: the one that frees the most known listings of this type for the worth it takes away. Never the best one or
    skill levels, they are what the item sells for. None: there is nothing to leave out."""
    may = [i for i, (a, _) in enumerate(want) if i and not _whole(a)]
    if not may:
        return None
    rows = e.reference.full.get(lessons.kind(e, r.base), ()) if e.reference else ()
    if len(rows) < KNOWN:
        i = may[-1]                                         # nothing to count: the one worth the least
    else:
        res = sorted((a["value"] for a, _ in want if a["key"] in lessons.RES), reverse=True)
        need = []
        for a, v in want:
            k = a["key"]
            k = f"res{res.index(a['value'])}" if k in lessons.RES else {"pdps": "physdps", "edps": "dps", "phys": "phys"}.get(k, "flat" if k in lessons.FLAT else k)
            need.append((k, 1 if k == "flat" else v))
        freed = lambda i: math.log(1 + sum(all(h.get(k, 0) >= v for j, (k, v) in enumerate(need) if j != i) for h, *_ in rows))
        i = max(may, key=lambda i: freed(i) - math.log(want[i][0]["x"]))
    return want[:i] + want[i + 1:]


def tries(e, r, asks=None):
    """[[(stat, minimum)]]: the search for this item, then a looser one for when it finds too little, then one with a stat less."""
    asks = wanted(e, r) if asks is None else asks
    asks = [a for a in asks if a["key"] != "ms"][:TOP] + [a for a in asks if a["key"] == "ms"]
    near, wide = ([(a, _least(a, room)) for a in asks] for room in ROOM)
    return [near, wide, _drop(e, r, wide) or [(a, _least(a, LAST)) for a in asks]]


def _name(text):
    """'+19% to Fire Resistance' -> '#% to Fire Resistance', as the market lists it."""
    return NUMBER.sub("#", re.sub(r"\([^)]*\)", "", text)).replace("+#", "#").strip()


def recipe(e, r):
    """What to enter in the market for items like this one, or None: dict(type, rarity, base, ilvl, tries=[[dict(where, name, least)]]).
    The first try is the strictest. Each next one finds more."""
    if not r.slot or r.item.rarity == "Unique" or r.item.unidentified:
        return None
    c = e.weapon_class(r.base)
    kind = TYPE.get(r.slot, r.slot.title()) or CLASS.get(c, c)
    out = dict(type=kind, rarity=r.item.rarity, corrupted=bool(r.item.corrupted), level=max(EARLY - 1, r.item.req or 0) if e.db.bases[r.base]["l"] < EARLY else 0, base="", ilvl=0, sockets=0, tries=[])
    if r.item.rarity == "Normal":
        return dict(out, base=r.base, ilvl=r.item.ilvl or 0, sockets=r.item.sockets or 0)
    said = {}
    for a in wanted(e, r):
        if a["key"] == "defence":
            top = max(SHELL, key=lambda k: r.item.props.get(k, 0) * (3 if k == "es" else 1))
            if r.item.props.get(top):
                said["defence"] = dict(where="Equipment Filters", name=SHELL[top].replace(" Rating", ""), two=False, scale=r.item.props[top] * (1.2 / (1 + r.item.quality / 100) if r.item.quality < 20 else 1) / a["value"])     # the market filters on what it has at 20% quality
        elif a["key"] in ("pdps", "edps"):
            said[a["key"]] = dict(where="Equipment Filters", name="Physical DPS" if a["key"] == "pdps" else "Elemental DPS", two=False, scale=1)
        elif a["affix"]:
            said[a["key"]] = dict(where="Stat Filters", name=_name(a["affix"].text), two=len(NUMBER.findall(a["affix"].text)) > 1, scale=1)
    if not said:
        return None
    for want in tries(e, r, [a for a in wanted(e, r) if a["key"] in said]):
        t = [dict({k: v for k, v in said[a["key"]].items() if k != "scale"}, least=_tidy(a, v * said[a["key"]]["scale"])) for a, v in want]
        if t not in out["tries"]:
            out["tries"].append(t)
    return out
