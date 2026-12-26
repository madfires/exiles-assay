"""Cached market data: exchange rates and unique prices from poe.ninja, refreshed at most hourly, plus links that open a search on the
official trade site in your browser. poe.ninja is asked once an hour for everybody by feed.py on GitHub, and the app reads that file."""
from __future__ import annotations
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import REPO, VERSION

API = "https://poe.ninja/poe2/api/economy/"
UNIQUE_TYPES = ["UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms", "UniqueJewels"]
FEED = "https://raw.githubusercontent.com/{}/prices/{}.json"
AUTO_EVERY, MANUAL_EVERY = 3600, 300


class MarketError(Exception):
    pass


def feed_name(league):
    """The file with this league's prices on GitHub: 'HC Some League' is hc-some-league."""
    return re.sub(r"[^a-z0-9]+", "-", league.lower()).strip("-")


class Market:
    def __init__(self, folder: Path, league: str, contact="", repo=None):
        self.folder, self.league, self.contact, self.repo = Path(folder), league, contact, REPO if repo is None else repo
        self.folder.mkdir(parents=True, exist_ok=True)
        self.state = {"rates": None, "uniques": {}, "etag": {}, "at": 0, "history": [], "league": league}
        try:
            old = json.loads((self.folder / "market.json").read_text(encoding="utf-8"))
            if old.get("league") == league:
                self.state.update(old)
        except (OSError, ValueError):
            pass
        if "costs" not in self.state:          # saved by an older version: fetch everything once more
            self.state["costs"], self.state["etag"] = {}, {}

    @property
    def rates(self):
        return self.state["rates"]

    @property
    def age(self):
        return time.time() - self.state["at"] if self.state["at"] else None

    def due(self, manual=False):
        asked = self.state.get("asked", self.state["at"])          # the prices themselves can be older than that
        return not asked or time.time() - asked > (MANUAL_EVERY if manual else AUTO_EVERY)

    def _get(self, path, **params):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        head = {"User-Agent": f"ExilesAssay/{VERSION} (personal desktop tool{'; ' + self.contact if self.contact else ''})", "Accept": "application/json"}
        if url in self.state["etag"]:
            head["If-None-Match"] = self.state["etag"][url]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=20) as r:
                data = json.loads(r.read(20_000_000))
                if r.headers.get("ETag"):
                    self.state["etag"][url] = r.headers["ETag"]
                return data
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None
            raise MarketError({404: f"poe.ninja has no data for '{self.league}'. Check the league name in Settings.", 403: "poe.ninja refused the request. Try again later.",
                               429: "poe.ninja asked for a pause. Try again later."}.get(e.code, f"poe.ninja answered with error {e.code}.")) from None
        except (OSError, ValueError) as e:
            raise MarketError("Could not reach poe.ninja. The cached prices stay in use.") from e

    def _file(self):
        """The prices GitHub got from poe.ninja. None: nothing new since the last time."""
        url = FEED.format(self.repo, feed_name(self.league))
        head = {"User-Agent": f"ExilesAssay/{VERSION}", "Accept": "application/json"}
        if url in self.state["etag"]:
            head["If-None-Match"] = self.state["etag"][url]
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=head), timeout=20) as r:
                d, tag = json.loads(r.read(20_000_000)), r.headers.get("ETag")
            good = lambda *x: all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in x)
            new = {"at": d["at"], "rates": {"ex": d["rates"]["ex"], "chaos": d["rates"]["chaos"]}, "costs": {str(k): v for k, v in d["costs"].items() if good(v)},
                   "uniques": {str(t): [dict(name=str(x["name"]), base=str(x["base"]), div=x["div"], count=int(x["count"]), corrupted=bool(x["corrupted"]), variant=x.get("variant")) for x in rows if good(x["div"])] for t, rows in d["uniques"].items()}}
            if d["league"] != self.league or not good(new["at"], *new["rates"].values()):
                raise ValueError
        except urllib.error.HTTPError as e:
            e.close()
            if e.code == 304:
                return None
            raise MarketError({404: f"There are no live prices for '{self.league}'. Check the league name in Settings.", 429: "GitHub asked for a pause. Try again later."}.get(e.code, f"GitHub answered with error {e.code}. The cached prices stay in use.")) from None
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise MarketError("The prices on GitHub could not be read. The cached prices stay in use.") from None
        except OSError:
            raise MarketError("Could not reach GitHub. The cached prices stay in use.") from None
        if tag:
            self.state["etag"][url] = tag
        return new

    def refresh(self):
        """Blocking. Run it off the interface thread."""
        if not self.repo:
            return self._ninja()
        new = self._file()
        if new:
            seen = new["at"] == self.state["at"]
            self.state.update(new)
            self.state["history"] = self.state["history"] if seen else (self.state["history"] + [[new["at"], new["rates"]["ex"], new["rates"]["chaos"]]])[-400:]
        self.state["asked"], self.state["league"] = time.time(), self.league
        self.save()

    def _ninja(self):
        d = self._get("exchange/current/overview", league=self.league, type="Currency")
        if d is not None:
            rates = (d.get("core") or {}).get("rates") or {}
            ex, ch = rates.get("exalted"), rates.get("chaos")
            if not ex or not ch or (d["core"].get("primary") or "divine") != "divine":
                raise MarketError("poe.ninja changed its rate format. The cached rates stay in use.")
            self.state["rates"] = {"ex": float(ex), "chaos": float(ch)}
            self._costs(d)
            self.state["history"] = (self.state["history"] + [[time.time(), float(ex), float(ch)]])[-400:]
        problems = []
        try:
            time.sleep(.4)
            self._costs(self._get("exchange/current/overview", league=self.league, type="Ritual"))
        except MarketError:
            pass                               # the omens keep their last price
        for t in UNIQUE_TYPES:
            time.sleep(.4)
            try:
                d = self._get("stash/current/item/overview", league=self.league, type=t)
            except MarketError as e:
                problems.append(str(e))
                continue
            if d is not None:
                self.state["uniques"][t] = self._rows(d)
        self.state["at"] = self.state["asked"] = time.time()
        self.state["league"] = self.league
        self.save()
        if len(problems) == len(UNIQUE_TYPES):
            raise MarketError("Exchange rates updated, but unique prices did not. " + problems[0])

    def _costs(self, d):
        """What orbs and omens cost, in exalts."""
        if not d or (d.get("core") or {}).get("primary", "divine") != "divine":
            return
        names = {x.get("id"): x.get("name") for x in (d.get("items") or []) + (d["core"].get("items") or [])}
        for x in d.get("lines") or []:
            n = names.get(x.get("id")) or ""
            if x.get("primaryValue") and "Exalt" in n:
                self.state["costs"][n] = float(x["primaryValue"]) * self.state["rates"]["ex"]

    def _rows(self, d):
        core = d.get("core") or {}
        unit = {"divine": 1.0, "exalted": 1 / self.state["rates"]["ex"], "chaos": 1 / self.state["rates"]["chaos"]}.get(core.get("primary") or "divine", 1.0)
        out = []
        for x in d.get("lines") or []:
            if x.get("name") and x.get("primaryValue"):
                out.append(dict(name=x["name"], base=x.get("baseType") or "", div=float(x["primaryValue"]) * unit, count=x.get("listingCount") or 0,
                                corrupted=bool(x.get("corrupted")), variant=x.get("variant")))
        if not core.get("primary") and out:       # no unit given: check it against an item everyone knows is worth hundreds of divines
            known = max((r["div"] for r in out if r["name"] in ("Mageblood", "Headhunter")), default=None)
            if known:
                opts = {1.0: known, 1 / self.state["rates"]["chaos"]: known / self.state["rates"]["chaos"], 1 / self.state["rates"]["ex"]: known / self.state["rates"]["ex"]}
                k = min(opts, key=lambda u: abs(math.log(opts[u] / 400)))
                for r in out:
                    r["div"] *= k
        return out

    def unique_index(self):
        out = {}
        for rows in self.state["uniques"].values():
            for r in rows:
                out.setdefault(r["name"].lower(), []).append(r)
        for v in out.values():
            v.sort(key=lambda r: -r["count"])
        return out

    def save(self):
        tmp = self.folder / "market.tmp"
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        tmp.replace(self.folder / "market.json")


CATEGORY = {"ring": "accessory.ring", "amulet": "accessory.amulet", "belt": "accessory.belt", "boots": "armour.boots", "gloves": "armour.gloves", "helmet": "armour.helmet",
            "body": "armour.chest", "shield": "armour.shield", "focus": "armour.focus", "quiver": "armour.quiver", "sceptre": "weapon.sceptre"}
WEAPON = {"Wand": "weapon.wand", "Staff": "weapon.staff", "Quarterstaff": "weapon.warstaff", "Bow": "weapon.bow", "Crossbow": "weapon.crossbow", "Dagger": "weapon.dagger", "Claw": "weapon.claw",
          "Spear": "weapon.spear", "Flail": "weapon.flail", "Trap": "weapon.trap", "Talisman": "weapon.talisman", "One Hand Sword": "weapon.onesword", "Two Hand Sword": "weapon.twosword",
          "One Hand Mace": "weapon.onemace", "Two Hand Mace": "weapon.twomace", "One Hand Axe": "weapon.oneaxe", "Two Hand Axe": "weapon.twoaxe"}
DEFENCE = {"flat_def", "pct_def", "hyb_base", "hyb_life", "hyb_mana", "hyb_stun"}


def trade_url(league, engine, slot, base, affixes, item=None, unique=None):
    """A search for comparable items, opened in your own browser with your own login."""
    q = {"status": {"option": "securable"}, "stats": [{"type": "and", "filters": []}], "filters": {}}
    if unique:
        q["name"], q["type"] = unique, base
    elif item is not None and item.rarity == "Normal":
        q["type"] = base
        q["filters"]["type_filters"] = {"filters": {"rarity": {"option": "normal"}, "ilvl": {"min": item.ilvl}}}
        if item.sockets:
            q["filters"]["equipment_filters"] = {"filters": {"rune_sockets": {"min": item.sockets}}}
    else:
        cat = CATEGORY.get(slot) or WEAPON.get(engine.weapon_class(base), "weapon")
        q["filters"]["type_filters"] = {"filters": {"category": {"option": cat}, "rarity": {"option": "nonunique"}}}
        eq = {}
        if item is not None and engine.v["slots"][slot].get("dps") and item.props.get("aps"):
            ph, el = engine.damage(base, affixes, item)
            el = sum(el.values())
            eq["pdps" if ph >= el else "edps"] = {"min": int(max(ph, el) * .92)}
        if item is not None and slot in ("boots", "gloves", "helmet", "body", "shield", "focus"):
            top = max(("es", "ev", "ar"), key=lambda k: item.props.get(k, 0) * (3 if k == "es" else 1))
            if item.props.get(top) and any(f.fam in DEFENCE and f.q >= .6 for f in affixes):
                eq[top] = {"min": int(item.props[top] * .9)}
        if eq:
            q["filters"]["equipment_filters"] = {"filters": eq}
        if item is not None and item.corrupted:
            q["filters"]["misc_filters"] = {"filters": {"corrupted": {"option": "true"}}}
        rank = sorted((f for f in affixes if f.hash and not (eq and (f.fam in DEFENCE or f.fam.startswith("w_")))),
                      key=lambda f: -((engine.mult(slot, f.fam, base)[0] or 1) ** min(1.5, f.q)))
        for f in [f for f in rank if (engine.mult(slot, f.fam, base)[0] or 1) >= 1.5 or f.fam == "ms"][:3 if engine.v["slots"][slot].get("dps") else 5]:
            have = engine.db.trade_ids.get(str(f.hash), "e")
            kind = "fractured" if f.fractured and "f" in have else "desecrated" if f.src == "d" and "d" in have else "explicit"
            v = f.value if f.fam in ("ms", "spell_lv", "proj_lv", "melee_lv", "minion_lv", "all_lv", "trap_lv", "ele_spell_lv") else math.floor(f.value * .88)
            q["stats"][0]["filters"].append({"id": f"{kind}.stat_{f.hash}", "value": {"min": v}})
    body = {"query": q, "sort": {"price": "asc"}}
    return f"https://www.pathofexile.com/trade2/search/poe2/{urllib.parse.quote(league)}?q=" + urllib.parse.quote(json.dumps(body, separators=(",", ":")))
