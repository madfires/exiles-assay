"""Affix database: identifies which affix and tier produced each line of an item."""
from __future__ import annotations
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .item import template

DATA = Path(__file__).resolve().parent.parent / "data"


@dataclass(slots=True)
class Affix:
    id: str
    side: str        # P or S
    name: str
    level: int
    group: str
    lines: list      # [template, [[lo, hi], ...], trade hash]
    src: str         # n normal, d desecrated, b bloodmark, e essence
    fam: str = ""
    weights: list = None

    def mid(self):
        return sum((a + b) / 2 for a, b in self.lines[0][1]) / max(1, len(self.lines[0][1]))


@dataclass(slots=True)
class Found:
    """One affix on an item."""
    fam: str
    side: str
    name: str
    tier: int            # 1 is best, 0 unknown
    tiers: int
    q: float             # value against the middle of the best tier, 0..1+
    roll: float          # position inside its own tier, 0..1
    text: str
    src: str
    group: str = ""
    hash: int = 0
    value: float = 0.0
    fractured: bool = False
    hybrid: bool = False


class AffixDB:
    def __init__(self, values):
        raw = json.loads((DATA / "db.json").read_text(encoding="utf-8"))
        self.version = raw["version"]
        self.bases = raw["bases"]
        self.econ = [(lv, t, set(n)) for lv, t, n in raw["econ"]]
        self.trade_ids = raw["trade_ids"]
        self.exotic, self.chance = set(raw["exotic"]), set(raw["chance"])
        exact, pats = {}, []
        for fam, spec in values["fam"].items():
            if spec.startswith("re:"):
                pats.append((re.compile(spec[3:]), fam))
            else:
                for g in spec.split():
                    exact[g] = fam
        cache = {}

        def fam_of(g):
            if g not in cache:
                cache[g] = exact.get(g) or next((f for p, f in pats if p.fullmatch(g)), "?" + g)
            return cache[g]
        self.mods = [Affix(i, s, a, lv, g, l, src, fam_of(g), w) for i, s, a, lv, g, w, l, src in raw["mods"]]
        self.base_names = sorted(self.bases, key=len, reverse=True)
        self._pools = {}

    # -- bases -------------------------------------------------------------
    def find_base(self, name: str):
        n = re.sub(r"^(Superior|Exceptional) ", "", name)
        if n in self.bases:
            return n
        for b in self.base_names:
            if b in n:
                return b
        return None

    def pool(self, base: str):
        """Affixes that can roll on this base, indexed for lookup. Bases with the same tags share a pool."""
        key = tuple(self.bases[base]["g"])
        if key in self._pools:
            return self._pools[key]
        tags = set(key)
        by_t, fams, by_name = {}, {}, {}
        for m in self.mods:
            w = next((w for t, w in m.weights if t in tags), 0)
            if not w:
                continue
            for tm, _, _ in m.lines:
                by_t.setdefault(tm, []).append(m)
            by_name.setdefault(m.name, []).append(m)
            if m.src in "nd":
                fams.setdefault((m.group, m.src), []).append(m)
        best = {}
        for k, v in fams.items():
            v.sort(key=lambda m: (m.level, abs(m.mid())), reverse=True)
            for i, m in enumerate(v):
                best[m.id] = (i + 1, len(v), abs(v[0].mid()) or 1.0)
        sides = {"P": set(), "S": set()}
        for m in {m.id: m for l in by_t.values() for m in l}.values():
            if m.src == "n":
                sides[m.side].add(m.fam)
        p = self._pools[key] = dict(t=by_t, best=best, name=by_name, sides=sides, fams=fams)
        return p

    # -- identification ----------------------------------------------------
    @staticmethod
    def _fits(vals, ranges, slack=0.0):
        if len(vals) != len(ranges):
            return False
        return all(min(a, b) - slack <= abs(v) <= max(a, b) + slack if a >= 0 else True for v, (a, b) in zip(vals, ranges))

    def _found(self, m, pool, vals, text, flags):
        tier, n, top = pool["best"].get(m.id, (0, 0, abs(m.mid()) or 1.0))
        v = sum(abs(x) for x in vals) / max(1, len(vals)) if vals else 1.0
        rs = m.lines[0][1]
        roll = 1.0
        spans = [((x - min(a, b)) / (abs(b - a))) for x, (a, b) in zip(map(abs, vals), rs) if a != b]
        if spans:
            roll = max(0.0, min(1.0, sum(spans) / len(spans)))
        if m.fam == "attreq" or "red_" in m.fam:
            top = top or 1
        return Found(m.fam, m.side, m.name, tier, n, v / top, roll, text, "f" if "fractured" in flags else m.src, m.group,
                     m.lines[0][2], v, "fractured" in flags, len(m.lines) > 1)

    def identify(self, item, base):
        """Returns (found affixes, unmatched lines)."""
        pool = self.pool(base)
        found, unknown, plain = [], [], []
        # Advanced copies name every affix. Group lines by header.
        by_head = {}
        # A copy without the "(implicit)" marker: the implicit is the line that fits the base's own range.
        imp = {}
        if not item.implicits:
            for x in (self.bases[base].get("i") or "").split("\n"):
                rg = [(float(a or c), float(b or c)) for a, b, c in re.findall(r"\((-?[\d.]+)-(-?[\d.]+)\)|(-?\d+(?:\.\d+)?)", x)]
                imp[template(re.sub(r"\((-?[\d.]+)-(-?[\d.]+)\)", r"\1", x))[0]] = rg
        for ln in item.lines:
            if any(ln is x for x in item.implicits):        # found by an earlier call: still the base's own
                continue
            if ln.head < 0 and ln.tmpl in imp and self._fits(ln.vals, imp[ln.tmpl]):
                imp.pop(ln.tmpl)
                item.implicits.append(ln)
                continue
            if ln.head >= 0 and item.heads[ln.head].kind in ("prefix", "suffix"):
                by_head.setdefault(ln.head, []).append(ln)
            else:
                plain.append(ln)
        for h, lns in by_head.items():
            head = item.heads[h]
            flags = set().union(*(l.flags for l in lns)) | head.flags
            text = " / ".join(l.text for l in lns)
            tms = {l.tmpl for l in lns}
            side = "P" if head.kind == "prefix" else "S"
            cands = [m for m in pool["t"].get(lns[0].tmpl, []) if m.side == side and {t[0] for t in m.lines} == tms]
            named = [m for m in cands if m.name == head.name]
            pick = None
            for group in (named, cands):
                fit = [m for m in group if self._fits(next(l.vals for l in lns if l.tmpl == m.lines[0][0]), m.lines[0][1], .51)]
                if fit:
                    pick = fit[0]
                    break
            pick = pick or (named or [None])[0]
            if pick is None and cands:       # essence, forged or future tier: use the nearest known tier
                v = lns[0].vals
                pick = min(cands, key=lambda m: abs(sum(map(abs, v)) / max(1, len(v)) - abs(m.mid())))
            if pick is None:
                unknown.append((text, side))
                continue
            main = next(l for l in lns if l.tmpl == pick.lines[0][0])
            f = self._found(pick, pool, main.vals, text, flags)
            f.name = head.name or f.name
            if head.tier and f.tiers:
                f.tier = head.tier
            if "desecrated" in flags and f.src == "n":
                f.src = "d"
            found.append(f)
        if plain:
            a, b = self._solve(plain, pool)
            found += a
            unknown += b
        return found, unknown

    def _solve(self, lines, pool):
        """Plain copies merge identical stats, so 'x% increased Energy Shield' may be one affix or two.
        Finds the explanation that uses the fewest affixes and respects 3 prefixes and 3 suffixes."""
        rest = {}
        for l in lines:                      # the same stat on two lines: add them up, then split by affix
            if l.tmpl in rest and l.vals:
                o = rest[l.tmpl]
                rest[l.tmpl] = type(l)(o.text + " and " + l.text, l.tmpl, [a + b for a, b in zip(o.vals, l.vals)], o.flags | l.flags)
            else:
                rest[l.tmpl] = l
        order = sorted(rest, key=lambda t: len(pool["t"].get(t, [])))
        unknown = [(rest[t].text, "") for t in order if not pool["t"].get(t)]
        order = [t for t in order if pool["t"].get(t)]
        best = [None, 1e9]
        budget = [4000]

        def go(i, used, cover, acc, cost, np, ns):
            budget[0] -= 1
            if cost >= best[1] or budget[0] < 0:
                return
            while i < len(order) and order[i] in cover:
                i += 1
            if i == len(order):
                pen = 6 * (max(0, np - 3) + max(0, ns - 3))
                if cost + pen < best[1]:
                    best[0], best[1] = list(acc), cost + pen
                return
            t = order[i]
            l = rest[t]
            opts = []
            for m in pool["t"][t]:
                if m.group in used:
                    continue
                k = 1.0 if m.src == "n" else 1.35
                if len(m.lines) == 1:
                    if self._fits(l.vals, m.lines[0][1], .01):
                        opts.append((k, [m], {t}, {m.group}))
                else:
                    ts = [x[0] for x in m.lines]
                    if any(x not in rest or x in cover for x in ts):
                        continue
                    ms, gs, ok = [m], {m.group}, True
                    over = {x: (abs(rest[x].vals[0]), *rg[0]) for x, rg, _ in m.lines
                            if not self._fits(rest[x].vals, rg, .01) and len(rg) == 1 and len(rest[x].vals) == 1}
                    if any(x not in over and not self._fits(rest[x].vals, rg, .01) for x, rg, _ in m.lines):
                        continue
                    while over:                  # the surplus on each stat must come from another affix, sometimes one that covers two of them
                        part = [p for p in pool["t"][next(iter(over))] if p.group not in used | gs and all(
                            y in over and len(rg) == 1 and rg[0][0] + over[y][1] <= over[y][0] <= rg[0][1] + over[y][2] for y, rg, _ in p.lines)]
                        if not part:
                            ok = False
                            break
                        p = min(part, key=lambda p: (p.src != "n", -len(p.lines), sum(abs(sum(rg[0]) / 2 + (over[y][1] + over[y][2]) / 2 - over[y][0]) for y, rg, _ in p.lines)))
                        ms.append(p)
                        gs.add(p.group)
                        for y, *_ in p.lines:
                            over.pop(y)
                    if ok:
                        opts.append((k + len(ms) - 1 + .05, ms, set(ts), gs))
            if not opts and len(l.vals) == 1:        # one prefix and one suffix with the same stat, such as item rarity
                v, solo = abs(l.vals[0]), [m for m in pool["t"][t] if len(m.lines) == 1 and m.group not in used]
                for m in solo:
                    for m2 in solo:
                        if m.group < m2.group and m.lines[0][1][0][0] + m2.lines[0][1][0][0] <= v <= m.lines[0][1][0][1] + m2.lines[0][1][0][1]:
                            opts.append((2 + (m.src != "n") + (m2.src != "n"), [m, m2], {t}, {m.group, m2.group}))
            opts.sort(key=lambda o: o[0])
            for c, ms, ts, gs in opts[:10]:
                go(i + 1, used | gs, cover | ts, acc + [(ms, ts)], cost + c,
                   np + sum(m.side == "P" for m in ms), ns + sum(m.side == "S" for m in ms))
            go(i + 1, used, cover | {t}, acc + [(None, {t})], cost + 4, np, ns)
        go(0, frozenset(), frozenset(), [], 0, 0, 0)
        out = []
        for ms, ts in best[0] or []:
            if ms is None:
                for t in ts:
                    # value outside every known range: keep the family, take the nearest tier
                    l = rest[t]
                    c = [m for m in pool["t"][t] if len(m.lines) == 1 and len(m.lines[0][1]) == len(l.vals)]
                    if c:
                        v = sum(map(abs, l.vals)) / max(1, len(l.vals))
                        m = min(c, key=lambda m: abs(abs(m.mid()) - v))
                        out.append(self._found(m, pool, l.vals, l.text, l.flags))
                    else:
                        unknown.append((l.text, ""))
                continue
            main = ms[0]
            text = " / ".join(rest[t].text for t in ts)
            flags = set().union(*(rest[t].flags for t in ts))
            if len(ms) == 1:
                out.append(self._found(main, pool, rest[main.lines[0][0]].vals, text if len(ts) > 1 else rest[main.lines[0][0]].text, flags))
            else:                            # split a merged stat between its two affixes
                for m in ms:
                    x = m.lines[0]
                    lo, hi = x[1][0]
                    if m is main:
                        v = [(a + b) / 2 for a, b in x[1]]
                    else:
                        o = next(r for tt, r, _ in main.lines if tt == x[0])
                        v = [max(lo, min(hi, abs(rest[x[0]].vals[0]) - sum(o[0]) / 2))]
                    out.append(self._found(m, pool, v, self._render(m, v), flags))
        return out, unknown

    @staticmethod
    def _render(m, v):
        s, it = m.lines[0][0], iter(v)
        return re.sub("#", lambda _: f"{next(it, 0):.0f}", s) + (" (hybrid)" if len(m.lines) > 1 else "")
