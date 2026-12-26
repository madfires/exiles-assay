"""Reads a whole page of priced listings that you copied yourself (Ctrl+A, Ctrl+C on a trade results page),
and priced items copied in the game. Needs no login, no web requests and no fixed page layout: it looks for
known base names, known affix texts and prices, and ignores everything else."""
from __future__ import annotations
import re
from dataclasses import dataclass

from .item import DMG, NUM, PROP, Item, Line, template

CUR = {"exalted": "ex", "exalt": "ex", "ex": "ex", "divine": "div", "div": "div", "chaos": "chaos"}
PRICE = re.compile(r"^(?:.*?(?:price|b/o|buyout)\s*:?\s*)?~?\s*(\d+(?:[.,]\d+)?)\s*[×x]?\s*(exalted|exalt|ex|divine|div|chaos)(?:\s+orbs?)?\s*$", re.I)
NOTE = re.compile(r"~(?:b/o|price)\s+(\d+(?:[.,]\d+)?)\s+([a-z][a-z-]*)", re.I)
TAIL = re.compile(r"\s*[\[(]\s*" + NUM + r"\s*[-–—]\s*" + NUM + r"\s*[\])]")          # printed roll ranges
TIER = r"(?:[PSTR]\d{1,2}(?:\s*\+\s*[PSTR]?\d{1,2})*)"                                # affix tier tags the trade site prints beside each line
LABEL = re.compile(rf"^(?:{TIER}|Tier:? ?\d+|[A-Z])$")

# The official trade site: every listing ends with "Asking Price:", "15×exaltedExalted OrbFee:  1,940" and "seller#1234 listed 6 days ago"
SELLER = re.compile(r"^\S.*#\d+ listed (.+)$")
OFFICIAL = re.compile(r"^(\d+(?:[.,]\d+)?)\s*×\s*([a-z][a-z-]*?)(?=[A-Z]|\s|$)")
SMALL = {"transmute": .02, "aug": .03, "regal": .5}      # in exalted. Guesses: cheapest-first pages put all three below 1 exalted
HOURS = {"minute": 1 / 60, "hour": 1, "day": 24, "week": 168, "month": 720}
GENERIC = {"Ring", "Amulet", "Belt", "Quiver", "Focus", "Sceptre", "Wand", "Staff", "Bow", "Crossbow", "Spear", "Dagger", "Claw", "Trap", "Flail", "Talisman", "Shield", "Boots", "Gloves", "Helmet"}   # category words


@dataclass
class Comp:
    item: Item
    base: str
    amount: float
    unit: str

    def ex(self, rates):
        return self.amount * (1 if self.unit == "ex" else rates["ex"] if self.unit == "div" else rates["ex"] / rates["chaos"])


def note_price(text):
    """The price on an item copied from a shop or your own priced tab: 'Note: ~b/o 10 divine'."""
    m = NOTE.search(text)
    if not m or m[2].lower() not in CUR and m[2].lower() not in SMALL:
        return None
    n, unit = float(m[1].replace(",", ".")), m[2].lower()
    return None if n <= 0 else (n * SMALL[unit], "ex") if unit in SMALL else (n, CUR[unit])


def strange_price(text):
    """The currency of a price the app cannot convert, or None."""
    m = NOTE.search(text)
    return m[2].lower() if m and m[2].lower() not in CUR and m[2].lower() not in SMALL else None


def _join(text):
    """Trade pages split '15 × Exalted Orb' over several lines."""
    t = text.replace("\r", "").replace("\u00a0", " ").replace("\u2212", "-").replace("\t", "\n")
    t = re.sub(r"(\d+(?:[.,]\d+)?)\s*\n?\s*[×x]\s*\n?\s*(Exalted|Divine|Chaos)(?:\s*\n?\s*Orbs?)?", r"\n\1 \2 Orb\n", t, flags=re.I)
    t = re.sub(r"(Price|b/o):?\s*\n+\s*(\d)", r"\1: \2", t, flags=re.I)
    return [x.strip() for x in t.split("\n") if x.strip()]


def looks_like_page(text):
    return bool(text) and 400 < len(text) < 3_000_000 and not text.lstrip().startswith(("Item Class:", "Rarity:")) and text.count("Item Level") >= 2


def hours(text):
    """'6 days ago' -> 144. None when it does not say."""
    t = text.lower()
    m = re.search(r"(\d+|an?|last)\s+(minute|hour|day|week|month)", t)
    if m:
        return (int(m[1]) if m[1].isdigit() else 1) * HOURS[m[2]]
    return 24.0 if "yesterday" in t else 0.0 if "now" in t or "second" in t else None


def _official(text, db):
    """Listings on a pathofexile.com results page. None when it is another kind of page."""
    L = [x.strip() for x in text.replace("\r", "").replace("\u00a0", " ").replace("\u2212", "-").split("\n")]
    ends = [i for i, l in enumerate(L) if SELLER.match(l)]
    if not ends:
        return None
    start = next((i + 1 for i, l in enumerate(L) if re.match(r"Showing \d+ results?", l)), 0)
    out = []
    for end in ends:
        block, start, age = [x for x in L[start:end] if x], end + 1, hours(SELLER.match(L[end])[1])
        sockets = block.count("socket")       # picture captions and the seller's status come along with the copy
        block = [x for x in block if x not in ("socket", "Offline", "Online", "AFK", "Item no longer available")]      # the last one: sold since the search
        price = next((m for m in map(OFFICIAL.match, reversed(block)) if m), None)
        stop = next((i for i, l in enumerate(block) if l.startswith("~") or re.match(r"(DPS|Asking Price|Exact Price|Fee)", l)), len(block))
        head = next((i for i, l in enumerate(block[:4]) if i and re.match(r"(Item Level|Quality|Sockets|Requires|[A-Z][A-Za-z ]+):", l)), None)
        if not price or head is None or price[2] not in CUR and price[2] not in SMALL:
            continue                         # no price, or a currency without a known rate
        names = block[:head]
        if len(names) > 1 and not db.bases.get(names[-1]):
            names = names[:-1]               # the item class, printed under the name
        elif len(names) > 1 and names[-1] in GENERIC:
            names = names[:-1]
        base = db.find_base(names[-1])
        if not base:
            continue
        it = _build(base, names[0], block[head:stop], db)
        if not it:
            continue
        it.rarity = "Rare" if len(names) > 1 else "Magic" if it.lines else "Normal"
        it.listed, it.sockets = age, it.sockets or sockets
        n, cur = float(price[1].replace(",", ".")), price[2]
        out.append(Comp(it, base, n * SMALL[cur], "ex") if cur in SMALL else Comp(it, base, n, CUR[cur]))
    return out


def parse_page(text, db):
    """Every listing with a known base, at least one affix and a price."""
    out = _official(text, db)
    if out is not None:
        return out
    out, start, name, lines = [], None, "", []
    prev = ""
    for l in _join(text):
        l = l.replace("[", "").replace("]", "") if "[" in l and not TAIL.search(l) else l
        m = PRICE.match(l)
        if m and start:
            it = _build(start, name, lines, db)
            if it and (it.lines or it.rarity == "Normal"):
                out.append(Comp(it, start, float(m[1].replace(",", ".")), CUR[m[2].lower()]))
            start, lines = None, []
            continue
        plain = re.sub(r"^(Superior|Exceptional) ", "", l)
        if plain in db.bases and plain not in GENERIC:
            if start is None or (lines and plain != start):      # a new listing, also when the one before it had no price
                name, lines = prev, []
                start = plain
            continue
        if start:
            lines.append(l)
        prev = l
    return out


def _build(base, name, lines, db):
    it = Item(rarity="Rare", name=name if name not in ("Rare", "Unique", "Magic", "Normal") else base, base=base)
    pool = db.pool(base)["t"]
    imp = {template(re.sub(r"\((" + NUM + r")-(" + NUM + r")\)", r"\1", x))[0] for x in (db.bases[base].get("i") or "").split("\n") if x}
    stats, cut = [], 0
    for l in lines:
        if LABEL.match(l):
            continue
        l = TAIL.sub("", l)
        l = re.sub(rf"^{TIER}\s+(?=[+\-\dA-Z])|\s+{TIER}$|(?<=[a-z%)]){TIER}$", "", l).strip()
        key, sep, val = l.partition(":")
        key = key.strip()
        if l in ("Corrupted", "Twice Corrupted"):
            it.corrupted = True
        elif l == "Mirrored":
            it.mirrored = True
        elif l.startswith("Item Level"):
            it.ilvl = int((re.findall(r"\d+", l) or [0])[0])
        elif re.match(r"Requires:? Level:? \d", l):
            it.req = int(re.search(r"\d+", l)[0])
        elif sep and key == "Bonded":
            cut = len(stats)                 # rune lines come before the affixes
        elif sep and key.startswith("Quality"):
            it.quality = int((re.findall(r"\d+", val) or [0])[0])
        elif sep and key == "Sockets":
            it.sockets = len(re.findall(r"[A-Za-z]", val))
        elif sep and key in PROP:
            x = re.search(NUM, val)
            if x:
                it.props[PROP[key]] = float(x[0])
        elif sep and (key in DMG or key == "Damage"):
            v = sum((float(a) + float(b)) / 2 for a, b in re.findall(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", val))
            k = DMG.get(key, "phys")
            it.props[k] = it.props.get(k, 0) + v
        elif sep and key in ("Requires", "Requires Level", "DPS", "Note"):
            continue
        else:
            flag = re.search(r"\((rune|enchant|implicit|desecrated|fractured|crafted)\)$", l)
            t, v = template(re.sub(r"\s*\([a-z]+\)$", "", l))
            if t in imp:                         # what the base itself gives. Kept apart, so that a like affix is not taken for it
                imp.discard(t)
                cut = len(stats)
                it.implicits.append(Line(re.sub(r"\s*\([a-z]+\)$", "", l), t, v, {"implicit"}))
                continue
            if flag and flag[1] in ("rune", "enchant", "implicit"):
                continue
            if t in pool:
                stats.append(Line(re.sub(r"\s*\([a-z]+\)$", "", l), t, v, {flag[1]} if flag else set()))
            elif re.match(r"\+\d to Level of all ", l) or re.search(r"\d", l) and re.search(r"increased|to Critical|Leech|Gain|reduced|more|Skills", l) and len(l) < 110:
                stats.append(Line(l, t, v, set()))
    it.lines = stats[cut:]
    return it if it.ilvl or it.lines else None
