import json
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path

from assay.comps import hours, looks_like_page, note_price, parse_page
from assay.engine import CRAFT, MARKET, SKIP, TREASURE, VENDOR, Engine
from assay.item import NotAnItem, parse
from assay.learn import Book
from assay.market import Market, trade_url


def item(base, ilvl, *lines, rarity="Rare", cls="Gear", name="Test Piece", props="", tail=""):
    return (f"Item Class: {cls}\nRarity: {rarity}\n{name}\n{base}\n--------\n" + (props + "\n--------\n" if props else "") + f"Item Level: {ilvl}\n--------\n" + "\n".join(lines) + tail)


ADV = item("Amethyst Ring", 82, "{ Implicit Modifier — Chaos, Resistance }", "+10(7-13)% to Chaos Resistance", "--------",
           '{ Prefix Modifier "Flaring" (Tier: 2) — Damage, Physical, Attack }', "Adds 12(10-15) to 22(18-26) Physical Damage to Attacks",
           '{ Fractured Suffix Modifier "of the Ice" (Tier: 2) — Elemental, Cold, Resistance }', "+37(36-40)% to Cold Resistance",
           '{ Desecrated Suffix Modifier "of Amanamu" (Tier: 1) — Elemental, Fire, Chaos, Resistance }', "+17(13-17)% to Fire and Chaos Resistances")
GOOD_AMULET = item("Solar Amulet", 82, "+12 to Spirit (implicit)", "--------", "+3 to Level of all Projectile Skills", "+48 to Spirit", "+35% to Cold Resistance", "+60 to maximum Mana")
CRAFT_QUIVER = item("Primed Quiver", 80, "13% increased Attack Speed", "48% increased Damage with Bow Skills", "Adds 1 to 45 Lightning Damage to Attacks", "27% increased Critical Hit Chance for Attacks")      # room for two more
JUNK_RING = item("Iron Ring", 70, "+45 to maximum Mana", "+12 to Dexterity", "+15% to Cold Resistance", "Gain 5 Life per enemy killed")


MID_CROSSBOW = item("Cumbrous Crossbow", 70, "{ Fractured Prefix Modifier \"Arcing\" (Tier: 4) — Damage, Elemental, Lightning, Attack }", "Adds 3(1-4) to 149(112-172) Lightning Damage",
                    "{ Prefix Modifier \"Tempered\" (Tier: 3) — Damage, Physical, Attack }", "Adds 28(24-37) to 47(41-63) Physical Damage",
                    "{ Prefix Modifier \"Catalysing\" (Tier: 2) — Damage, Elemental, Attack }", "102(87-109)% increased Elemental Damage with Attacks",
                    "{ Suffix Modifier \"of the Marksman\" (Tier: 3) — Gem }", "+3 to Level of all Projectile Skills", cls="Crossbows",
                    props="Quality: +20% (augmented)\nPhysical Damage: 69-215 (augmented)\nLightning Damage: 3-149 (augmented)\nCritical Hit Chance: 5.00%\nAttacks per Second: 1.50")


def page(items, style):
    """The text of a results page, in the layouts a browser copy can produce."""
    out = ["Trade", "Item Class", "Buyout Price", "Exalted Orb Equivalent", "Search"]
    for name, base, lv, mods, price in items:
        out += [name, base, base.split()[-1], "Quality: +20%", f"Item Level: {lv}", "Requires Level 65, 81 Int"]
        for i, m in enumerate(mods):
            out += [m] if style == 0 else [f"{'PS'[i % 2]}{i + 1}", m] if style == 1 else [f"{m} [10—50] {'PS'[i % 2]}{i + 1}"]
        n, cur = price.split()
        out += {0: ["Price:", f"{n} {cur.lower()}"], 1: ["Asking Price:", f"{n}×{cur} Orb"], 2: ["Exact Price", n, "×", f"{cur} Orb"]}[style] + ["Listed 2 hours ago", "Travel to Hideout"]
    return "\n".join(out)


def site_page(items):
    """The text of a pathofexile.com results page: (header lines, affix lines, '15×exaltedExalted Orb', age)."""
    out = ["Search Items...", "Item Category", "Crossbow", "Item Level", "Exalted Orb", "Showing 100 results (10000 matched)"]
    for i, (head, mods, price, age) in enumerate(items):
        out += head + ["Item Level: 60", "Requires: Level 54, 53 Str, 53 Dex"] + mods + ["~b/o 1 something", "DPS73.63Physical DPS73.63", "Asking Price: ", price + "Fee:  1,940", f"Seller_{i}#1234 listed {age}"]
    return "\n".join(out)


class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()

    def v(self, text):
        return self.e.evaluate(text)

    def table(self, text):
        """Without judge.py: what the table and the first rules say."""
        judge, self.e.judge = self.e.judge, None
        try:
            return self.v(text)
        finally:
            self.e.judge = judge

    def test_four_verdicts(self):
        self.assertEqual(self.v(JUNK_RING).verdict, VENDOR)
        self.assertEqual(self.v(GOOD_AMULET).verdict, TREASURE)
        self.assertEqual(self.v(CRAFT_QUIVER).verdict, CRAFT)
        self.assertEqual(self.v(item("Vaal Greaves", 80, "30% increased Movement Speed", "+34% to Fire Resistance", "+31% to Lightning Resistance", "+70 to maximum Life")).verdict, MARKET)

    def test_advanced_copy(self):
        r = self.v(ADV)
        self.assertEqual([(f.fam, f.tier) for f in sorted(r.affixes, key=lambda f: f.fam)], [("cold", 2), ("dual_chaos", 1), ("phys", 2)])
        self.assertTrue(next(f for f in r.affixes if f.fam == "cold").fractured)
        self.assertEqual(len(r.item.implicits), 1)

    def test_merged_stats_are_split(self):
        r = self.v(item("Vile Robe", 82, "146% increased Energy Shield", "+45 to maximum Life", "+44% to Fire Resistance"))
        self.assertEqual({f.fam for f in r.affixes}, {"pct_def", "hyb_life", "fire"})
        r = self.v(item("Gold Ring", 80, "15% increased Rarity of Items found (implicit)", "--------", "33% increased Rarity of Items found"))
        self.assertEqual({f.fam for f in r.affixes}, {"rarity_p", "rarity_s"})

    def test_corrupted_is_never_a_craft(self):
        self.assertNotEqual(self.v(CRAFT_QUIVER + "\n--------\nCorrupted").verdict, CRAFT)

    def test_white_chance_bases_follow_live_prices(self):
        row = lambda n, b, d, c=False: {"name": n, "base": b, "div": d, "count": 9, "corrupted": c, "variant": None}
        e = Engine(uniques={"the vertex": [row("The Vertex", "Tribal Mask", 10)], "makoto": [row("Makoto", "Cursed Blade", 7)], "junk": [row("Junk", "Cursed Blade", .01)],
                            "astramentis": [row("Astramentis", "Stellar Amulet", .6)], "rite of passage": [row("Rite of Passage", "Golden Charm", 160)],
                            "other": [row("Other", "Ruby Charm", 50)], "polcirkeln": [row("Polcirkeln", "Topaz Ring", 90, True)]})
        see = lambda b, more="": e.evaluate(f"Item Class: X\nRarity: Normal\n{b}\n--------\nItem Level: 70\n{more}")
        for b in ("Cursed Blade", "Superior Cursed Blade"):
            r = see(b)
            self.assertEqual(r.verdict, MARKET)
            self.assertIn("Makoto", r.headline)
            self.assertLess(r.price, 2)                               # the unique's price never becomes the base's price
        r = see("Tribal Mask")
        self.assertEqual(r.verdict, VENDOR)                           # thousands ask 1 exalted, so no sound, but the card names it
        self.assertIn("The Vertex", " ".join(r.reasons))
        self.assertEqual(see("Stellar Amulet").verdict, VENDOR)       # its unique is cheap now
        self.assertEqual(see("Topaz Ring").verdict, VENDOR)           # only a corrupted one is dear
        self.assertEqual(see("Cursed Blade", "--------\nCorrupted\n").verdict, VENDOR)
        self.assertEqual(see("Golden Charm").verdict, MARKET)         # charms: with a collected price
        self.assertGreater(see("Golden Charm").price, 15)
        self.assertIn("Other", see("Ruby Charm").headline)            # and without one

    def test_white_bases_follow_collected_asks(self):
        w = lambda b, il, props="": self.v(item(b, il, rarity="Normal", name=b, props=props))
        self.assertGreater(w("Greatsword", 82).price, 300)
        self.assertGreater(w("Greatsword", 82, "Sockets: S S S").price, 9000)
        self.assertGreater(w("Greatsword", 82, "Quality: +25%").price, 1.4 * w("Greatsword", 82).price)
        self.assertLess(w("Greatsword", 70).price, 5)
        self.assertIn("Look it up", w("Sekhema Sandals", 81).headline)      # worked out, not collected
        self.assertIn("Look it up", w("Ruby Ring", 82).headline)
        self.assertGreater(w("Heavy Belt", 82).price, w("Heavy Belt", 70).price)
        self.assertGreater(w("Heavy Belt", 81).price, 15)
        rare = lambda n: self.v(item("Sekhema Sandals", 82, "30% increased Movement Speed", "+80 to maximum Life", cls="Boots", props="Sockets: " + "S " * n)).price
        self.assertLess(rare(2), rare(1) + 300)                       # what white ones ask never goes into rares

    def test_white_quivers_follow_the_market(self):
        w = lambda b, il: self.v(item(b, il, rarity="Normal", name=b))
        for b in ("Toxic Quiver", "Volant Quiver", "Fire Quiver", "Primed Quiver"):       # the last one was never collected
            self.assertLess(w(b, 70).price, 3)
            self.assertEqual(w(b, 75).verdict, VENDOR)                # 0.5 to 2 ex, the app said 9
            self.assertLess(w(b, 80).price, 6)                        # 1 to 4 ex, the app said 18
            self.assertGreater(w(b, 82).price, 7)
            self.assertNotEqual(w(b, 82).verdict, VENDOR)

    def test_white_bases_sell_on_sockets(self):
        w = lambda b, il, props="": self.v(item(b, il, rarity="Normal", name=b, props=props))
        self.assertEqual(w("Ancestral Tiara", 79).verdict, VENDOR)
        self.assertEqual(w("Ancestral Tiara", 82).verdict, MARKET)      # no price at 82: look it up
        self.assertEqual(w("Ancestral Tiara", 82, "Sockets: S S").verdict, CRAFT)
        self.assertGreater(w("Siege Crossbow", 82, "Sockets: S S S").price, 100)
        self.assertEqual(w("Siege Crossbow", 82, "Sockets: S S").verdict, MARKET)
        self.assertEqual(w("Iron Crown", 60).verdict, VENDOR)

    def test_crossbow_fire_beats_cold(self):
        def xb(el, tag):
            return self.v(item("Siege Crossbow", 82, "150% increased Physical Damage", f"Adds 110 to 170 {el} Damage", "+4 to Level of all Projectile Skills", cls="Crossbows",
                               props=f"Quality: +20% (augmented)\nPhysical Damage: 72-342 (augmented)\nElemental Damage: 110-170 ({tag})\nCritical Hit Chance: 5.00%\nAttacks per Second: 1.55"))
        fire, cold = xb("Fire", "fire"), xb("Cold", "cold")
        self.assertEqual(fire.slot, "crossbow")
        self.assertGreater(fire.price, cold.price)                # was 2x, a guess: 100 listings (23 Dec 2026) show fire and cold ask much the same
        self.assertLess(fire.price, 150)
        self.assertEqual(fire.combo["name"], "Physical and fire with skill levels")

    def test_a_mid_level_crossbow_with_skill_levels_is_not_vendored(self):
        r = self.v(MID_CROSSBOW)
        self.assertEqual(r.verdict, MARKET)
        self.assertTrue(8 < r.price < 40, r.price)

    def test_a_weak_base_does_not_erase_skill_levels(self):
        def cost(*mods):                  # how much the same affixes lose on a level 45 base
            return self.table(item("Champion Helm", 57, *mods)).plain / self.table(item("Closed Helm", 57, *mods)).plain
        self.assertLess(cost("+2 to Level of all Minion Skills", "+78 to maximum Life"), cost("+89 to Armour", "80% increased Armour and Evasion"))
        listings, self.e.reference = self.e.reference, None      # the three close ones ask about 5 ex, the user paid 20
        self.addCleanup(setattr, self.e, "reference", listings)
        r = self.table(item("Closed Helm", 57, "+78 to maximum Life", "+89 to Armour", "+90 to Evasion Rating", "29% increased Armour and Evasion", "+24 to maximum Mana", "+14% to Fire Resistance",
                        "+2 to Level of all Minion Skills", "+9 to Intelligence", props="Armour: 280 (augmented)\nEvasion Rating: 264 (augmented)"))
        self.assertEqual(r.verdict, MARKET)
        self.assertTrue(r.price > 9 and r.high > 20, (r.price, r.high))

    def test_what_sold_items_have_in_common(self):
        self.assertTrue(3 < self.v(item("Solar Amulet", 80, "+49 to Spirit", "+12 to Dexterity", "+110 to maximum Life")).price < 40)      # 75 listed with Spirit 47 and life 95 or more, from 4 ex
        self.assertGreater(self.v(item("Dueling Wand", 80, "24% increased Curse Magnitudes", "45% increased Exposure Effect", "+82 to maximum Mana")).price, 5)      # 6 of 8 sold ones had both
        self.assertEqual(self.v(item("Rattling Sceptre", 81, "+4 to Level of all Minion Skills", "Minions have 45% increased maximum Life", "+20 to Intelligence")).verdict, TREASURE)
        shell = ("94% increased Energy Shield", "+58 to maximum Energy Shield", "+31% to Cold Resistance")
        self.assertGreater(self.v(item("Sirenscale Gloves", 82, *shell, props="Quality: +20% (augmented)\nEnergy Shield: 285 (augmented)")).price,
                           2 * self.v(item("Sirenscale Gloves", 82, *shell, props="Quality: +20% (augmented)\nEnergy Shield: 150 (augmented)")).price)

    def test_affixes_that_serve_one_build_fit_together(self):
        found = lambda *mods: self.v(item("Breach Ring", 80, *mods)).affixes
        one = self.e.build_fit(found("Minions deal 28% increased Damage", "+40% to Fire Resistance"))[0]
        score, build = self.e.build_fit(found("Minions deal 28% increased Damage", "Minions have 28% increased maximum Life", "Minions have +23% to all Elemental Resistances"))
        self.assertEqual((one, build), (0, "minion"))
        self.assertGreater(score, .8)
        mixed = self.e.build_fit(found("Minions deal 28% increased Damage", "25% increased Cast Speed", "+300 to Accuracy Rating"))[0]
        self.assertGreater(score, mixed)

    def test_required_level(self):
        self.assertEqual(parse(item("Closed Helm", 57, "+78 to maximum Life", props="Requires: Level 47, 36 Str, 36 Dex")).req, 47)
        t = "\n".join(["Doom Loop", "Gold Ring", "Item Level: 80", "Requires Level 52, 81 Int", "+90 to maximum Life", "Price:", "12 exalted"])
        self.assertEqual(parse_page(t, self.e.db)[0].item.req, 52)
        r = self.v(item("Solar Amulet", 81, "+49 to Spirit", "+12 to Dexterity"))          # not printed: worked out from the affixes
        self.assertTrue(30 < self.e.required(r.base, r.affixes) < 65)

    def test_levelling_term_is_zero_for_endgame_gear(self):
        early = lambda b, il, *mods: self.e.early_fit((r := self.v(item(b, il, *mods))).slot, r.base, r.affixes)
        self.assertEqual(early("Ancestral Tiara", 82, "139% increased Energy Shield", "+38% to Lightning Resistance"), 0)
        self.assertGreater(early("Rattling Sceptre", 40, "+2 to Level of all Minion Skills", "45% increased Spirit"), 0)

    def test_three_defence_affixes_are_told_apart(self):
        r = self.v(item("Sleek Jacket", 81, "120% increased Evasion and Energy Shield", "+174 to Evasion Rating", "+57 to maximum Energy Shield", "+33% to Fire Resistance"))
        self.assertEqual({f.fam for f in r.affixes}, {"pct_def", "flat_def", "hyb_base", "fire"})
        self.assertFalse(r.unknown)

    def test_reads_a_page_of_listings(self):
        items = [("Doom Loop", "Gold Ring", 80, ["+90 to maximum Life", "+30% to Fire Resistance", "+35% to Cold Resistance"], "12 Exalted"),
                 ("Rift Coil", "Prismatic Ring", 78, ["+110 to maximum Life", "+28% to Lightning Resistance", "+33% to Cold Resistance"], "2 Divine"),
                 ("Storm Core", "Siege Crossbow", 82, ["150% increased Physical Damage", "Adds 110 to 170 Fire Damage"], "3 Chaos")]
        for style in range(3):
            t = page(items, style)
            self.assertTrue(looks_like_page(t))
            got = parse_page(t, self.e.db)
            self.assertEqual([(c.item.name, c.base, c.amount, c.unit, len(c.item.lines)) for c in got],
                             [("Doom Loop", "Gold Ring", 12, "ex", 3), ("Rift Coil", "Prismatic Ring", 2, "div", 3), ("Storm Core", "Siege Crossbow", 3, "chaos", 2)], style)
        self.assertFalse(looks_like_page(GOOD_AMULET))
        self.assertFalse(looks_like_page("an ordinary web page. " * 60))

    def test_reads_the_official_site(self):
        cb = ["Physical Damage: 47-158", "Attacks per Second: 1.50"]
        got = parse_page(site_page([
            (["Corpse Core", "Cumbrous Crossbow", "Crossbow"] + cb, ["+1 to Ballista Totem Limit", "42% increased Physical Damage", "+96 to Accuracy Rating"], "2×transmuteOrb of Transmutation", "13 hours ago"),
            (["Construct Crossbow of the Fletcher", "Crossbow"] + cb, ["+2 to Level of all Projectile Skills"], "15×exaltedExalted Orb", "6 days ago"),
            (["Offline", "Gloom Core", "Piercing Crossbow", "Crossbow"] + cb, ["Adds 13 to 25 Physical Damage"], "1.5×divineDivine Orb", "yesterday"),
            (["Odd Core", "Piercing Crossbow", "Crossbow"] + cb, ["Adds 13 to 25 Physical Damage"], "3×annulOrb of Annulment", "just now"),
            (["socket", "socket", "Blood Brow", "Gallant Helm", "Helmet", "Armour: 259"], ["+25 to maximum Life", "+2 to Level of all Minion Skills"], "1×regalRegal Orb", "8 minutes ago")]), self.e.db)
        self.assertEqual([(c.item.name, c.base, c.item.rarity, len(c.item.lines), c.unit) for c in got],
                         [("Corpse Core", "Cumbrous Crossbow", "Rare", 2, "ex"), ("Construct Crossbow of the Fletcher", "Construct Crossbow", "Magic", 1, "ex"),
                          ("Gloom Core", "Piercing Crossbow", "Rare", 1, "div"), ("Blood Brow", "Gallant Helm", "Rare", 2, "ex")])       # annulment orbs have no known rate
        self.assertEqual([c.item.listed for c in got][:3], [13, 144, 24])
        self.assertTrue(got[0].amount < 1 and got[3].amount < 1 and got[3].item.sockets == 2 and got[0].item.req == 54)
        self.assertEqual([hours(x) for x in ("just now", "an hour ago", "last week", "whenever")], [0, 1, 168, None])

    def test_only_confirmed_results_change_a_price(self):
        with tempfile.TemporaryDirectory() as d:
            e, r = Engine(), self.v(MID_CROSSBOW)
            row = lambda kind, i, price: dict(Book(Path(d) / "x.json").add(e, r.slot, r.base, f"T{i}", r.affixes, price, "sold", r.price), kind=kind, ts=i)
            p = Path(d) / "p.json"
            p.write_text(json.dumps([row("note", 1, r.price * 9), row("listed", 2, r.price * 9), row("listed", 3, r.price / 9)]))      # learned by an older version
            e.book = Book(p)
            self.assertEqual((e.book.rows, json.loads(p.read_text())), ([], []))
            self.assertEqual(len(json.loads((Path(d) / "prices-unused.json").read_text())), 3)      # set aside, not lost
            self.assertEqual(e.evaluate(MID_CROSSBOW).price, r.price)
            e.book.add(e, r.slot, r.base, "Mine", r.affixes, r.price / 9, "nosale", r.price)
            self.assertLess(e.evaluate(MID_CROSSBOW).price, r.price * .7)
            e.book.add(e, r.slot, r.base, "Mine", r.affixes, r.price * 9, "nosale", r.price)
            self.assertTrue(.85 * r.price < e.evaluate(MID_CROSSBOW).price <= r.price)              # it can only pull down, and a dear price hardly does

    def test_one_sale_moves_similar_items_only(self):
        with tempfile.TemporaryDirectory() as d:
            e, r = Engine(), self.v(MID_CROSSBOW)
            other = item("Cumbrous Crossbow", 60, "+20 to Accuracy Rating", "+12 to Strength", cls="Crossbows", props="Physical Damage: 23-90\nAttacks per Second: 1.50")
            plain = e.evaluate(other).price
            e.book = Book(Path(d) / "p.json")
            for i in range(12):
                e.book.add(e, r.slot, r.base, f"T{i}", r.affixes, r.price * 5, "sold", r.price)
                self.assertGreater(e.evaluate(MID_CROSSBOW).price, 2 * r.price)
                self.assertEqual(e.evaluate(other).price, plain)                                    # however many there are

    def test_what_attack_gloves_and_melee_amulets_cost(self):
        g = lambda *mods: self.v(item("Vaal Gloves", 78, "15% increased Attack Speed", "+125 to maximum Life", "+33% to Fire Resistance", *mods, cls="Gloves")).price
        plain, one, two = g(), g("Adds 12 to 19 Cold damage to Attacks"), g("Adds 12 to 19 Cold damage to Attacks", "Adds 9 to 15 Physical Damage to Attacks")
        self.assertLess(plain, 20)                               # pages of 22 December: 7 to 11 ex, 15 to 50 ex, 300 ex and more
        self.assertLess(plain, one)
        self.assertGreater(two, 5 * one)
        a = lambda n, kind: self.v(item("Azure Amulet", 78, f"+{n} to Level of all {kind} Skills", "+60 to maximum Mana", cls="Amulets")).price
        self.assertTrue(a(1, "Melee") < a(2, "Melee") < a(3, "Melee"))
        self.assertGreater(a(3, "Melee"), 150)

    def test_ordinary_endgame_gear_is_cheap(self):
        boots = ("30% increased Movement Speed", "+34% to Fire Resistance", "+31% to Lightning Resistance")
        self.assertLess(self.v(item("Vaal Greaves", 80, *boots)).price, 6)                             # the cheapest ask 1 to 5 ex
        self.assertGreater(self.v(item("Vaal Greaves", 80, *boots, "+100 to maximum Life")).price, 5.5)      # with life they start at 11 ex
        self.assertLess(self.v(item("Vile Robe", 80, "+45 to Spirit", "+30% to Fire Resistance")).price, 3)

    def test_reading_an_item_twice_gives_the_same_affixes(self):
        it = parse(item("Visceral Quiver", 80, "25% increased Critical Hit Chance for Attacks", "30% increased Critical Damage Bonus for Attack Damage"))
        first = [f.fam for f in self.e.db.identify(it, "Visceral Quiver")[0]]
        self.assertEqual(first, ["atkcritm"])                   # the crit chance is the base's own
        self.assertEqual(first, [f.fam for f in self.e.db.identify(it, "Visceral Quiver")[0]])

    def test_stats_are_worth_more_or_less_together(self):
        p = lambda base, *a: self.table(item(base, 80, *a)).plain
        gloves = ("Adds 7 to 13 Physical Damage to Attacks", "Adds 14 to 22 Cold damage to Attacks", "14% increased Attack Speed", "+30% to Fire Resistance")
        self.assertGreater(p("Vaal Gloves", "+125 to maximum Life", *gloves), 5 * p("Vaal Gloves", "+70 to maximum Life", *gloves))
        minion = "Minions deal 26% increased Damage", "Minions have 26% increased maximum Life"
        self.assertGreater(p("Gold Ring", *minion), 5 * (p("Gold Ring", minion[0]) + p("Gold Ring", minion[1])))
        self.assertLess(p("Visceral Quiver", "38% increased Damage with Bow Skills", "14% increased Attack Speed", "Adds 7 to 13 Physical Damage to Attacks"), 5)

    def test_a_fast_enough_crossbow_sells_on_damage_alone(self):
        x = lambda base, dps: self.v(item(base, 80, "+20 to Accuracy Rating", cls="Crossbows", props=f"Quality: +20%\nPhysical Damage: {dps * .5:.0f}-{dps * .75:.0f}\nAttacks per Second: 1.60")).price
        self.assertGreater(x("Siege Crossbow", 640), 30)          # the cheapest with 620+ DPS ask 22 to 51 ex
        self.assertLess(x("Siege Crossbow", 450), 5)              # with 460+ DPS 1 ex

    def test_physical_daggers_and_shields_follow_the_market(self):
        x = lambda dps, base="Storm Dagger": self.v(item(base, 80, "+20 to Accuracy Rating", cls="Daggers", props=f"Quality: +20%\nPhysical Damage: {dps * .5:.0f}-{dps * .75:.0f}\nAttacks per Second: 1.60")).price
        self.assertLess(x(205), 5)               # 200 physical DPS asks 1 to 3 ex, 300 from 55 ex
        self.assertGreater(x(310), 50)
        self.assertGreater(x(310, "Obsidian Dagger"), 3)          # wearable from level 33: the pages say nothing about those
        self.assertLess(self.v(item("Tawhoan Tower Shield", 80, "+105 to maximum Life", "+32% to Fire Resistance", "+33% to Cold Resistance")).price, 3)

    def test_belts_and_melee_weapons_follow_the_market(self):
        belt = lambda *res: self.v(item("Plate Belt", 80, "+125 to maximum Life", *(f"+30% to {x} Resistance" for x in res))).price
        self.assertLess(belt("Fire"), 5)                                 # from 1 ex
        self.assertGreater(belt("Fire", "Cold", "Lightning"), 100)       # from 219 ex
        x = lambda base, dps: self.v(item(base, 80, "+20 to Accuracy Rating", cls="Weapons", props=f"Quality: +20%\nPhysical Damage: {dps * .5:.0f}-{dps * .75:.0f}\nAttacks per Second: 1.60")).price
        for cls in ("One Hand Sword", "Two Hand Mace"):
            base = max((b for b, y in self.e.db.bases.items() if self.e.weapon_class(b) == cls and y.get("t")), key=lambda b: self.e.db.bases[b]["l"])
            top = self.e.v["dps"]["ref"][cls][0]
            self.assertLess(x(base, .55 * top), 10)                      # real one-hand swords with 360+ physical DPS start at 3 to 33 ex
            self.assertGreater(x(base, .77 * top), 30)

    def test_what_nobody_buys_on_levelling_gear(self):
        h = lambda *mods: self.v(item("Magus Tiara", 65, *mods))
        plain = ("+122 to maximum Life", "+30% to Fire Resistance", "+28% to Cold Resistance")
        self.assertEqual(h(*plain).verdict, VENDOR)
        self.assertGreater(h("+2 to Level of all Minion Skills", *plain).price, 3 * h(*plain).price)
        weak = self.v(item("Cumbrous Crossbow", 60, "+4 to Level of all Projectile Skills", "Adds 2 to 4 Physical Damage", cls="Crossbows", props="Physical Damage: 25-94\nAttacks per Second: 1.50"))
        self.assertEqual(weak.verdict, VENDOR)

    def test_a_page_of_listings_is_only_compared(self):
        with tempfile.TemporaryDirectory() as d:
            e = Engine()
            e.book = Book(Path(d) / "p.json")
            before = e.evaluate(MID_CROSSBOW).price
            items = [(f"Core {i}", "Siege Crossbow", 72, [f"Adds 3 to {140 + i} Lightning Damage", f"Adds {27 + i % 4} to 46 Physical Damage", f"{95 + i}% increased Elemental Damage with Attacks", "+3 to Level of all Projectile Skills"],
                      f"{x} Exalted") for i, x in enumerate((100, 110, 110, 120, 130, 150, 150, 90000))]
            comps = [("crossbow", c.base, c.item.name, e.db.identify(c.item, c.base)[0], c.amount, c.item) for c in parse_page(page(items, 1), e.db)]
            rows = e.book.listings(e, comps)
            self.assertEqual(len(rows), 7)                       # the joke price is dropped
            r = e.evaluate(MID_CROSSBOW)
            self.assertEqual(r.price, before)
            low, mid, high, n = e.book.comparables(e, "crossbow", r.affixes, rows)
            self.assertTrue(100 <= low <= mid <= high <= 150 and n >= 3)
            self.assertEqual(e.book.rows, [])

    def test_price_notes(self):
        self.assertEqual(note_price("Item Level: 80\n--------\nNote: ~b/o 10 divine"), (10, "div"))
        self.assertEqual(note_price("Note: ~price 3.5 exalted"), (3.5, "ex"))
        self.assertIsNone(note_price(GOOD_AMULET))

    def test_sensitivity_is_adjustable(self):
        t = item("Plate Belt", 80, "+98 to maximum Life", "+29% to Fire Resistance", "+30% to Cold Resistance")
        for sensitivity, verdict in ((100, MARKET), (0, VENDOR)):
            e = Engine(settings={"sensitivity": sensitivity})
            e.reference = None                                           # 75 close listings settle this belt, the table alone is unsure
            self.assertEqual(e.evaluate(t).verdict, verdict)
        u = item("Iron Ring", 70, "+77 to Invented Future Stat")
        self.assertEqual(Engine(settings={"beep_unrated": False}).evaluate(u).verdict, VENDOR)

    def test_craft_advice_counts_the_cost(self):
        c = self.v(CRAFT_QUIVER).craft
        self.assertTrue(c["flag"] and c["net"] > c["cost"] > 0 and 0 < c["odds"] <= 1)
        self.assertFalse(any("Annulment" in s for s in c["steps"]))                  # the omens for that cost divines
        e = Engine()
        e.costs = {k: 5000.0 for k in e.costs}
        r = e.evaluate(CRAFT_QUIVER)
        self.assertFalse(r.craft and r.craft["flag"])
        self.assertNotEqual(r.verdict, CRAFT)
        full = item("Ruby Ring", 80, "+30 to maximum Life", "+30 to maximum Mana", "Adds 3 to 6 Fire damage to Attacks", "+10% to Fire Resistance", "+10% to Cold Resistance", "+12 to Dexterity")
        self.assertIsNone(self.v(full).craft)                                        # no room left
        self.assertIsNone(self.v(item("Ruby Ring", 80, "+99 to maximum Life", "+77 to Invented Future Stat")).craft)

    def test_orb_and_omen_prices_come_from_poe_ninja(self):
        import tempfile
        from assay.market import Market
        with tempfile.TemporaryDirectory() as d:
            m = Market(d, "Test")
            m.state["rates"] = {"ex": 300.0, "chaos": 25.0}
            m._costs({"core": {"primary": "divine", "items": []}, "items": [{"id": "g", "name": "Greater Exalted Orb"}, {"id": "w", "name": "Omen of Whittling"}],
                      "lines": [{"id": "g", "primaryValue": .02}, {"id": "w", "primaryValue": 3}]})
            m._costs(None)
            self.assertEqual({k: round(v, 6) for k, v in m.state["costs"].items()}, {"Greater Exalted Orb": 6.0})

    def test_craft_items_have_a_resale_price(self):
        c = self.v(CRAFT_QUIVER).craft
        self.assertGreaterEqual(c["resale"], self.v(CRAFT_QUIVER).price)

    def test_levelling_weapons_sell_by_damage(self):
        """From pages of three types, used for the types without pages: ordinary damage is worth nothing, the rarest rolls are."""
        e = Engine()
        def price(cls, share, *more):
            b = max((b for b, x in e.db.bases.items() if e.weapon_class(b) == cls and x["l"] < 65 and not b.startswith("Rune")), key=lambda b: e.db.bases[b]["l"])
            d = e.v["dps"]["low"]["ref"][cls] * share
            t = item(b, 78, "Adds 30 to 50 Fire Damage", *more, props=f"Quality: +20% (augmented)\nPhysical Damage: {d / 1.5 * .7:.0f}-{d / 1.5 * 1.3:.0f} (augmented)\nAttacks per Second: 1.50")
            found = e.evaluate(t).affixes
            return e.table(parse(t), b, e.slot_of(b), found)[0]
        for cls in ("One Hand Mace", "Quarterstaff", "Talisman", "Two Hand Mace"):
            low, mid, high = (price(cls, x) for x in (.75, 1, 1.2))
            self.assertLess(low, 3)
            self.assertLess(low, mid)
            self.assertGreater(high, 4 * mid)
        for cls in ("Spear", "Two Hand Sword", "Dagger", "Crossbow", "Bow"):   # with their own listings the rule only lost good ones
            self.assertNotIn(cls, e.v["dps"]["low"]["ref"])

    def test_ordinary_traps_are_cheap(self):
        """Three pages of endgame traps, 330 to 490+ DPS: all 0.5 to 1 ex. The app said 5 to 15."""
        b = "Masterwork Trap"
        for dps, most in ((330, 3), (430, 5)):
            t = item(b, 82, "Adds 30 to 50 Fire Damage", props=f"Quality: +20% (augmented)\nPhysical Damage: {dps / 1.5 * .6:.0f}-{dps / 1.5 * 1.1:.0f} (augmented)\nFire Damage: 30-50 (augmented)\nAttacks per Second: 1.50")
            self.assertLess(self.v(t).price, most)
        t = item(b, 82, "+31 to Dexterity", "35% reduced Attribute Requirements", props="Quality: +20% (augmented)\nPhysical Damage: 60-90 (augmented)\nAttacks per Second: 1.50")
        self.assertEqual(self.v(t).cheap, "unclear")            # three plain traps sold for a divine each

    def test_style_works_in_any_folder(self):
        """An apostrophe or accent in the folder's name turned the window white, because the style sheet held the full path."""
        import re
        from PySide6.QtCore import QFile
        from assay import theme
        self.assertNotIn(theme.ASSETS.as_posix(), theme.QSS)
        for n in re.findall(r"url\((.*?)\)", theme.QSS):
            self.assertTrue(QFile.exists(n), n)

    def test_magic_one_affix_base(self):
        n = "Azure Amulet of the Sharpshooter"
        self.assertEqual(self.v(item(n, 82, "+3 to Level of all Projectile Skills", rarity="Magic", name=n)).verdict, "treasure")      # listings: 90 chaos as it is. Before 1.11.0 the app only knew it is worth crafting on

    def test_unknown_affix_is_not_vendored(self):
        self.assertEqual(self.v(item("Iron Ring", 70, "+77 to Invented Future Stat")).verdict, MARKET)

    def test_unsupported_and_garbage(self):
        self.assertEqual(self.v(item("Waystone (Tier 15)", 80, rarity="Rare", cls="Waystones")).verdict, SKIP)
        for t in ("", "a password", "Item Class: Rings"):
            with self.assertRaises(NotAnItem):
                parse(t)

    def test_uniques_use_cached_prices(self):
        e = Engine(uniques={"mageblood": [dict(name="Mageblood", base="Utility Belt", div=415.0, count=20, corrupted=False, variant=None)],
                            "wanderlust": [dict(name="Wanderlust", base="Wrapped Sandals", div=.003, count=900, corrupted=False, variant=None)]})
        self.assertEqual(e.evaluate(item("Utility Belt", 80, rarity="Unique", name="Mageblood")).verdict, TREASURE)
        self.assertEqual(e.evaluate(item("Wrapped Sandals", 80, rarity="Unique", name="Wanderlust")).verdict, VENDOR)
        self.assertEqual(e.evaluate(item("Utility Belt", 80, rarity="Unique", name="Brand New Thing")).verdict, MARKET)

    def test_prices_follow_the_divine(self):
        a = self.v(GOOD_AMULET).price
        e = Engine(rates={"ex": 600.0, "chaos": 24.6})
        self.assertAlmostEqual(e.evaluate(GOOD_AMULET).price / a, 2, places=1)

    def test_recorded_price_moves_item_and_tier_list(self):
        with tempfile.TemporaryDirectory() as d:
            e = Engine()
            e.book = Book(Path(d) / "p.json")
            t = item("Plate Belt", 80, "+140 to maximum Life", "+33% to Fire Resistance", "+36% to Cold Resistance", "+30% to Lightning Resistance")
            r = e.evaluate(t)
            rows = {x["combo"]["name"]: x["ex"] for x in e.tier_list()}
            e.book.add(e, "belt", r.base, "x", r.affixes, r.price * 5, "sold", r.price)
            r2 = e.evaluate(t)
            self.assertGreater(r2.price, 2.5 * r.price)
            self.assertEqual(r2.source, "reference")
            self.assertGreater({x["combo"]["name"]: x["ex"] for x in e.tier_list()}["Life and triple resistance"], rows["Life and triple resistance"] * 1.3)
            self.assertEqual(len(Book(Path(d) / "p.json").rows), 1)

    def test_market_refresh_and_units(self):
        with tempfile.TemporaryDirectory() as d:
            m = Market(Path(d), "L", repo="")
            core = {"primary": "divine", "rates": {"exalted": 300.0, "chaos": 25.0}}
            m._get = lambda path, **k: {"core": core} if "exchange" in path else {"core": core, "lines": [{"name": "Headhunter", "baseType": "Heavy Belt", "primaryValue": 360, "listingCount": 3}]}
            time.sleep, keep = lambda s: None, time.sleep
            try:
                m.refresh()
            finally:
                time.sleep = keep
            self.assertEqual(m.rates, {"ex": 300.0, "chaos": 25.0})
            self.assertEqual(m.unique_index()["headhunter"][0]["div"], 360)
            rows = m._rows({"lines": [{"name": "Headhunter", "baseType": "Heavy Belt", "primaryValue": 108000}]})     # exalted, unit not stated
            self.assertAlmostEqual(rows[0]["div"], 360, places=0)

    def test_trade_link(self):
        r = self.v(GOOD_AMULET)
        u = trade_url("Conquerors of Wraeclast", self.e, r.slot, r.base, r.affixes, r.item)
        q = json.loads(urllib.parse.unquote(u.split("?q=")[1]))["query"]
        self.assertEqual(q["filters"]["type_filters"]["filters"]["category"]["option"], "accessory.amulet")
        self.assertIn({"id": "explicit.stat_1202301673", "value": {"min": 3}}, q["stats"][0]["filters"])

    def test_every_combo_can_be_built_and_matches_itself(self):
        for row in self.e.tier_list():
            self.assertTrue(self.e._meets(row["combo"], row["affixes"])[0], row["combo"]["name"])

    def test_three_flat_damage_affixes_on_a_ring_are_worth_far_more_than_two(self):
        """Rings with three ask about 10 ex at least, the best sold for divines (25 Dec 2026). The table said about 1 ex."""
        two = ["Adds 9 to 15 Physical Damage to Attacks", "Adds 14 to 23 Fire Damage to Attacks", "+20 to Dexterity"]
        found = lambda *lines: self.v(item("Amethyst Ring", 82, *lines))
        a, b = found(*two), found(*two, "Adds 11 to 18 Cold Damage to Attacks")
        price = lambda r: self.e.table(r.item, r.base, r.slot, r.affixes)[0]
        self.assertGreater(price(b), 5 * price(a))
        self.assertNotEqual(b.verdict, "vendor")

    def test_the_same_item_again_gets_the_same_advice(self):
        """What orbs can add is worked out once for every base and item level, and must not carry anything over from another item."""
        first = self.v(GOOD_AMULET)
        self.v(item("Solar Amulet", 82, "+3 to Level of all Melee Skills", "+70 to maximum Life"))
        self.v(item("Solar Amulet", 76, "+3 to Level of all Projectile Skills", "+48 to Spirit"))
        again = self.v(GOOD_AMULET)
        show = lambda r: r.craft and {k: v for k, v in r.craft.items() if k in ("target", "net", "odds", "finished", "steps")}
        self.assertEqual((first.price, show(first)), (again.price, show(again)))

    def test_speed(self):
        # processor time, so that other programs do not count
        self.v(GOOD_AMULET)
        t = time.process_time()
        for _ in range(200):
            self.v(GOOD_AMULET)
        self.assertLess((time.process_time() - t) / 200, .01)


if __name__ == "__main__":
    unittest.main()
