"""Reads the text Path of Exile 2 puts on the clipboard. Handles plain Ctrl+C and the
advanced copy (Ctrl+Alt+C) that includes affix names, tiers and roll ranges."""
from __future__ import annotations
import re
from dataclasses import dataclass, field

NUM = r"-?\d+(?:\.\d+)?"
ROLL = re.compile(r"(" + NUM + r")\((" + NUM + r")-(" + NUM + r")\)")
FLAG = re.compile(r"\s*\((implicit|rune|added rune|enchant|crafted|desecrated|fractured|corrupted)\)\s*$", re.I)
HEAD = re.compile(r"^\{\s*(?P<flags>(?:(?:Fractured|Desecrated|Crafted|Vaal|Corruption|Master)\s+)*)"
                  r"(?P<kind>Prefix|Suffix|Implicit|Unique|Enhancement|Corruption)?[^\"—}]*"
                  r"(?:\"(?P<name>[^\"]*)\")?\s*(?:\((?:Tier|Rank):\s*(?P<tier>\d+)\))?")


class NotAnItem(ValueError):
    pass


def template(text: str):
    """'+45% to Fire Resistance' -> ('#% to fire resistance', [45.0])"""
    vals = []
    def f(m):
        vals.append(float(m[0]))
        return "#"
    t = re.sub(NUM, f, text)
    return re.sub(r"\s+", " ", t.replace("+#", "#")).strip().lower(), vals


@dataclass
class Line:
    text: str
    tmpl: str
    vals: list
    flags: set = field(default_factory=set)
    head: int = -1


@dataclass
class Head:
    kind: str
    name: str
    tier: int
    flags: set


@dataclass
class Item:
    cls: str = ""
    rarity: str = ""
    name: str = ""
    base: str = ""
    ilvl: int = 0
    req: int = 0                                   # level a character needs to wear it
    quality: int = 0
    sockets: int = 0
    props: dict = field(default_factory=dict)
    lines: list = field(default_factory=list)      # explicit affix lines
    implicits: list = field(default_factory=list)
    extras: list = field(default_factory=list)     # runes and enchants
    heads: list = field(default_factory=list)
    corrupted: bool = False
    mirrored: bool = False
    sanctified: bool = False
    unidentified: bool = False
    fractured: bool = False
    veiled: list = field(default_factory=list)
    unid_tier: int = 0
    listed: float = None                           # hours it has been for sale, when read from a trade page


NOISE = ("Requires", "Requirements", "Note:", "Stack Size", "Level:", "Str:", "Dex:", "Int:", "Grants Skill",
         "Right click", "Shift click", "Place into", "You cannot use", "Radius:", "Limited to", "Charm Slots",
         "Allocates", "Reload Time", "Currently has", "Consumes", "Recovers", "Lasts")
STATE = {"Corrupted": "corrupted", "Twice Corrupted": "corrupted", "Mirrored": "mirrored", "Sanctified": "sanctified",
         "Unmodifiable": "corrupted", "Fractured Item": "fractured"}
DMG = {"Physical Damage": "phys", "Fire Damage": "fire", "Cold Damage": "cold", "Lightning Damage": "light",
       "Chaos Damage": "chaosd", "Elemental Damage": "ele"}
PROP = {"Armour": "ar", "Evasion Rating": "ev", "Energy Shield": "es", "Runic Ward": "ward", "Block chance": "block",
        "Block Chance": "block", "Spirit": "spirit", "Critical Hit Chance": "crit", "Attacks per Second": "aps"}


def looks_like_item(text: str) -> bool:
    return bool(text) and len(text) < 400000 and text.lstrip().startswith(("Item Class:", "Rarity:")) and "Rarity:" in text[:200]


def copies(text: str) -> list:
    """The items in a copied text, in order. Some clipboard tools add a new copy to the old ones, with or without a line break, and read as one item their stats would add up."""
    return [x.strip() + "\n" for x in re.split(r"(?=Item Class:)", text.replace("\r", "")) if "Rarity:" in x[:200]] or [text]


def parse(text: str) -> Item:
    if not looks_like_item(text):
        raise NotAnItem("The clipboard does not hold a Path of Exile 2 item.")
    text = copies(text)[-1].replace("\u2212", "-").replace("\u00a0", " ")
    sections = [[x.strip() for x in s.split("\n") if x.strip()] for s in re.split(r"\n-{4,}\n?", text.strip("\n -"))]
    it = Item()
    names = []
    for l in sections[0]:
        if l.startswith("Item Class:"):
            it.cls = l.split(":", 1)[1].strip()
        elif l.startswith("Rarity:"):
            it.rarity = l.split(":", 1)[1].strip()
        elif not l.startswith("You cannot use"):
            names.append(l)
    if not names:
        raise NotAnItem("The item has no name line.")
    it.name, it.base = names[0], names[-1]
    seen_level = False
    head = -1
    for sec in sections[1:]:
        head = -1
        for l in sec:
            if l in STATE:
                setattr(it, STATE[l], True)
                continue
            m = re.match(r"Unidentified(?: \(Tier (\d+)\))?$", l)
            if m:
                it.unidentified, it.unid_tier = True, int(m[1] or 0)
                continue
            if l.startswith("Item Level:"):
                it.ilvl = int(re.search(r"\d+", l)[0])
                seen_level = True
                continue
            m = re.match(r"Requires:? Level (\d+)", l)
            if m:
                it.req = int(m[1])
                continue
            if l.startswith("Sockets:"):
                it.sockets = len(re.findall(r"[A-Za-z]", l.split(":", 1)[1]))
                continue
            if l.startswith("{"):
                m = HEAD.match(l)
                kind = (m["kind"] or "").lower() if m else ""
                if "Implicit" in l.split("—")[0]:
                    kind = "implicit"
                elif "Unique Modifier" in l:
                    kind = "unique"
                fl = {x.lower() for x in (m["flags"] or "").split()} if m else set()
                it.heads.append(Head(kind, (m["name"] or "") if m else "", int(m["tier"] or 0) if m else 0, fl))
                head = len(it.heads) - 1
                if "fractured" in fl:
                    it.fractured = True
                continue
            key, sep, val = l.partition(":")
            if sep and key in PROP:
                x = re.search(NUM, val)
                if x:
                    it.props[PROP[key]] = float(x[0])
                continue
            if sep and key == "Quality" or (sep and key.startswith("Quality (")):
                x = re.search(r"\d+", val)
                it.quality = int(x[0]) if x else 0
                continue
            if sep and key == "Elemental Damage":      # "27-36 (fire), 9-13 (cold)"
                for a, b, el in re.findall(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(?:\s*\((\w+)\))?", val):
                    el = {"fire": "fire", "cold": "cold", "lightning": "light"}.get(el, "ele")
                    it.props[el] = it.props.get(el, 0) + (float(a) + float(b)) / 2
                continue
            if sep and key in DMG:
                it.props[DMG[key]] = sum((float(a) + float(b)) / 2 for a, b in re.findall(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", val))
                continue
            if re.fullmatch(r"Desecrated (Prefix|Suffix)", l):
                it.veiled.append(l.split()[1][0])
                continue
            if not seen_level or l.startswith(NOISE):
                continue
            fl = set()
            while True:
                m = FLAG.search(l)
                if not m:
                    break
                fl.add(m[1].lower().replace("added ", ""))
                l = l[:m.start()]
            l = l.replace(" — Unscalable Value", "")
            plain = ROLL.sub(lambda m: m[1], l)
            tm, vals = template(plain)
            ln = Line(plain, tm, vals, fl, head)
            if head >= 0:
                ln.flags |= it.heads[head].flags
            kind = it.heads[head].kind if head >= 0 else ""
            if "fractured" in ln.flags:
                it.fractured = True
            if "implicit" in ln.flags or kind == "implicit":
                it.implicits.append(ln)
            elif ln.flags & {"rune", "enchant"} or kind in ("enhancement", "corruption"):
                it.extras.append(ln)
            else:
                it.lines.append(ln)
    if it.rarity == "Unique":        # flavour text has no numbers and no header
        if it.heads:
            it.lines = [x for x in it.lines if x.head >= 0]
    return it
