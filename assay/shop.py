"""What you put up for sale yourself, and what became of it. Plain rows, kept by the controller in user/shop.json."""
import re
import time

from .item import NotAnItem, parse

KEEP = 500
AFTERWARDS = 300           # seconds. Memorized and finished this fast: entered after the fact, so the time says nothing


def keeps(r):
    """Can this item go in the list? Uniques too: they have no rated affixes, but they sell all the same."""
    return bool(r and (r.item.rarity == "Unique" and r.item.name and not r.item.unidentified or r.slot and r.affixes and r.item.rarity in ("Rare", "Magic")))


def key(item, base):
    """A rare keeps its name, base and item level, whichever way it was copied and whatever note it has. Every copy of a unique has the
    same name, so there the rolls tell them apart."""
    k = f"{item.name}|{base}|{item.ilvl}"
    return k + "|" + "|".join(rolls(item)) if item.rarity == "Unique" else k


def rolls(item):
    return sorted(re.sub(r"\([^)]*\)", "", x.text) for x in item.lines)


def same(row, item, base):
    """Is this row that item? Two blue items often share name, base and item level, so there the rolls have to agree too."""
    if row["key"] != key(item, base):
        return False
    if item.rarity != "Magic" or not row.get("text"):
        return True
    try:
        return rolls(parse(row["text"])) == rolls(item)
    except NotAnItem:
        return True


def find(rows, item, base):
    """The latest row of this item, or None."""
    return next((r for r in reversed(rows) if same(r, item, base)), None)


def put(rows, r, text, ask, now=None):
    """Remember an item at a price. One that is still up only gets the new price."""
    now = now or time.time()
    d = find(rows, r.item, r.base)
    if d and d["status"] == "up":
        if abs(d["ask"] - ask) > .01 * ask:
            d["before"] = (d.get("before") or []) + [[d["since"], d["ask"]]]
            d.update(ask=ask, since=now)
        return d
    d = dict(key=key(r.item, r.base), ts=now, since=now, name=r.item.name, base=r.base, text=text, ask=ask, app=r.price, status="up", closed=None, book=None)
    rows.append(d)
    for old in [x for x in rows if x["status"] != "up"][:max(0, len(rows) - KEEP)]:
        rows.remove(old)
    return d


def span(s):
    n, unit = (s / 86400, "day") if s >= 86400 else (s / 3600, "hour") if s >= 3600 else (s / 60, "minute")
    n = max(1, int(n))
    return f"{n} {unit}{'s' * (n > 1)}"


def tries(d):
    """What a finished row says about its price: [(asked, hours it surely stood there, hours within which it then sold or None)].
    The app only knows when the user said it is gone, so a sale lies between the last time the item was seen and that moment."""
    if not d.get("before") and d["closed"] - d["since"] < AFTERWARDS:
        return []
    out, steps = [], (d.get("before") or []) + [[d["since"], d["ask"]]]
    for (start, ask), (end, _) in zip(steps, steps[1:]):
        out.append((ask, max(0, end - start) / 3600, None))
    seen = max(d["since"], d.get("seen") or 0) if d["status"] == "sold" else d["closed"]
    return out + [(d["ask"], max(0, seen - d["since"]) / 3600, max(0, d["closed"] - seen) / 3600 if d["status"] == "sold" else None)]


def line(d, money, app=None, now=None):
    """One sentence for the popup and the list."""
    now = now or time.time()
    if d["status"] == "sold":
        return f"Sold for {money(d['ask'])} within {span(d['closed'] - d['since'])}."
    if d["status"] == "unsold":
        return f"Did not sell at {money(d['ask'])} in {span(d['closed'] - d['since'])}."
    up = now - d["since"]
    tip = f" Try about {money(max(.5 * d['ask'], min(.75 * d['ask'], app)))}." if app and up >= 86400 else ""
    return f"In your shop for {money(d['ask'])}, {span(up)} so far.{tip}"


def summary(rows):
    """How the app did on items that really sold: (sold, unsold, up, app within 2x of the sale)."""
    sold = [r for r in rows if r["status"] == "sold"]
    near = sum(max(r["app"], .05) / r["ask"] <= 2 and r["ask"] / max(r["app"], .05) <= 2 for r in sold)
    return len(sold), sum(r["status"] == "unsold" for r in rows), sum(r["status"] == "up" for r in rows), near
