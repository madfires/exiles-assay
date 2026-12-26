"""Blue items to craft on: priced from the user's searches, one tier less is another price, and unknown top levels say so."""
import unittest

from assay import blue
from assay.engine import Engine
from tests.test_assay import item


def magic(base, *lines, level=82):
    return item(base, level, *lines).replace("Rarity: Rare\nTest Piece\n", "Rarity: Magic\n")


class BlueItems(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()

    def test_the_helper_makes_blue_items(self):
        r = self.e.evaluate(magic("Solar Amulet", "+3 to Level of all Projectile Skills"))
        self.assertEqual((r.item.rarity, r.base), ("Magic", "Solar Amulet"))

    def test_top_tier_is_dear_and_the_next_one_cheap(self):
        for base, top, less in (("Solar Amulet", "+3 to Level of all Projectile Skills", "+2 to Level of all Projectile Skills"), ("Aeonic Quarterstaff", "+5 to Level of all Melee Skills", "+4 to Level of all Melee Skills")):
            a, b = self.e.evaluate(magic(base, top)), self.e.evaluate(magic(base, less))
            self.assertGreater(a.price, 5 * self.e.chime_ex)
            self.assertEqual(a.verdict, "treasure")
            self.assertLess(b.price, 1.5 * self.e.chaos)
            self.assertEqual(a.source, "listings")

    def test_weak_blue_items_stay_vendor_items(self):
        for t in (magic("Gold Ring", "+20 to maximum Life", "+10% to Fire Resistance"), magic("Solar Amulet", "+30 to maximum Mana", "+1 to Level of all Projectile Skills"), magic("Gold Ring", "Adds 12 to 22 Physical Damage to Attacks")):
            self.assertEqual(self.e.evaluate(t).verdict, "vendor")

    def test_top_levels_nobody_looked_up_say_so(self):
        r = self.e.evaluate(magic("Solar Amulet", "+3 to Level of all Trap Skills"))
        self.assertEqual((r.cheap, r.verdict, self.e.say(r)), ("open", "market", self.e.money(r.price)))
        self.assertTrue(r.low < r.price < r.high and r.trust < .5)             # the middle of the types that were looked up, and the meter says so
        self.assertNotEqual(self.e.evaluate(magic("Solar Amulet", "+2 to Level of all Trap Skills")).cheap, "open")

    def test_a_two_hand_sword_with_much_physical_damage_is_dear(self):
        """The app said under 1 ex. The cheapest ask about 130 ex, with critical hit chance from about 600 (25 Dec 2026)."""
        plain = self.e.evaluate(magic("Ancestral Sword", "140% increased Physical Damage"))
        crit = self.e.evaluate(magic("Ancestral Sword", "140% increased Physical Damage", "+4.8% to Critical Hit Chance"))
        self.assertGreater(plain.price, 3 * self.e.chaos)
        self.assertGreater(crit.price, 2 * plain.price)
        self.assertNotIn("vendor", (plain.verdict, crit.verdict))
        self.assertEqual(self.e.evaluate(magic("Ancestral Sword", "60% increased Physical Damage")).verdict, "vendor")

    def test_much_physical_damage_is_dear_on_some_weapons_only(self):
        """135% and nothing else, 25 Dec 2026: from 109 ex on bows and daggers, 1 ex on quarterstaffs, crossbows and spears."""
        say = lambda base, *lines: self.e.evaluate(magic(base, *lines))
        for base in ("Warmonger Bow", "Hexed Blade"):
            r = say(base, "140% increased Physical Damage")
            self.assertEqual(r.verdict, "treasure", base)
            self.assertGreater(r.price, 60, base)
            self.assertNotEqual(say(base, "115% increased Physical Damage").verdict, "vendor", base)      # the app said "vendor", they ask about 10
            self.assertEqual(say(base, "90% increased Physical Damage").verdict, "vendor", base)
        for base in ("Aeonic Quarterstaff", "Construct Crossbow", "Orichalcum Spear"):
            r = say(base, "140% increased Physical Damage")
            self.assertEqual((r.verdict, r.unseen), ("vendor", False), base)
            self.assertLess(r.price, 3, base)
            self.assertGreater(say(base, "140% increased Physical Damage", "45% increased Critical Hit Chance").price, .8 * self.e.chaos, base)

    def test_much_physical_damage_nobody_looked_up_asks_for_it(self):
        for base in ("Mechanised Trap", "Fury Talisman"):
            r = self.e.evaluate(magic(base, "140% increased Physical Damage"))
            self.assertEqual((r.verdict, r.unseen), ("market", True), base)

    def test_a_tier_less_does_not_set_the_price(self):
        """Up to 1.34.0 "at least as good" took 10% less, so a bow with 140% was priced by those with 126 to 134%, a tier lower."""
        a, b = (self.e.evaluate(magic("Warmonger Bow", f"{v}% increased Physical Damage")) for v in (134, 136))
        self.assertGreater(b.price, 3 * a.price)
        a, b = (self.e.evaluate(magic("Ornate Belt", f"+{v}% to Chaos Resistance")) for v in (23, 24))
        self.assertGreater(b.price, 3 * a.price)

    def test_attack_speed_on_a_crossbow_counts_where_a_search_asks_for_it(self):
        a, b = self.e.evaluate(magic("Construct Crossbow", "140% increased Physical Damage")), self.e.evaluate(magic("Construct Crossbow", "140% increased Physical Damage", "17% increased Attack Speed"))
        self.assertLess(a.price, 3)
        self.assertGreater(b.price, .9 * self.e.chaos)

    def test_only_better_ones_seen_is_priced_half_way(self):
        """Quarterstaffs with 160% and nothing else are on no page. With critical hit chance or speed as well they ask 900."""
        b, base = self.e.reference.blue, "Aeonic Quarterstaff"
        r = self.e.evaluate(magic(base, "160% increased Physical Damage"))
        want = blue.stats(self.e, base, r.affixes)
        low = blue.tiers(self.e, base, r.affixes, want)["hit"][0]
        like = [ask for ask, have in b.kinds["weapon|Quarterstaff"] if blue.alike(have, want) and have["hit"] >= low]
        self.assertGreater(blue.going(like), 300)
        self.assertTrue(5 < r.price < .3 * blue.going(like), r.price)

    def test_better_than_every_listing_is_never_cheap(self):
        """No page shows a quarterstaff or bow of the best tier. The first try of 1.35.0 gave the staff 1 ex, what the third tier asks."""
        a, b = (self.e.evaluate(magic("Aeonic Quarterstaff", f"{v}% increased Physical Damage")) for v in (160, 175))
        self.assertGreaterEqual(b.price, .99 * a.price)
        self.assertNotEqual(b.verdict, "vendor")
        self.assertTrue(self.e.evaluate(magic("Warmonger Bow", "175% increased Physical Damage")).unseen)
        plain, leech = self.e.evaluate(magic("Torment Club", "140% increased Physical Damage")), self.e.evaluate(magic("Torment Club", "140% increased Physical Damage", "Leeches 8.5% of Physical Damage as Life"))
        self.assertGreaterEqual(leech.price, .99 * plain.price)       # one more affix never makes it cheaper

    def test_armour_with_only_a_top_resistance_is_quiet(self):
        """Up to 1.33.0 every such helmet beeped, because nobody had looked them up. They ask 1 ex."""
        for base in ("Gladiatorial Helm", "Polished Bracers"):
            r = self.e.evaluate(magic(base, "+44% to Fire Resistance"))
            self.assertEqual(r.verdict, "vendor", base)
            self.assertLess(r.price, 5)

    def test_a_level_less_is_not_priced_by_dearer_ones(self):
        """+4 with a good damage prefix once got the price of +5."""
        r = self.e.evaluate(magic("Aeonic Quarterstaff", "Adds 58 to 86 Fire Damage", "+4 to Level of all Melee Skills"))
        self.assertLess(r.price, 5)

    def test_corrupted_and_rare_items_do_not_use_it(self):
        t = magic("Solar Amulet", "+3 to Level of all Projectile Skills")
        self.assertNotEqual(self.e.evaluate(t + "\n--------\nCorrupted").source, "listings")
        r, keep = item("Solar Amulet", 82, "+3 to Level of all Projectile Skills", "+60 to maximum Mana"), self.e.reference.blue
        before = self.e.evaluate(r).price
        try:
            self.e.reference.blue = None
            self.assertEqual(self.e.evaluate(r).price, before)
        finally:
            self.e.reference.blue = keep

    def test_a_search_needs_every_stat_it_asked_for(self):
        found = self.e.evaluate(magic("Two-Point Quiver", "41% increased Damage with Bow Skills", "+1 to Level of all Projectile Skills")).affixes
        ids = {f.fam: str(f.hash) for f in found}
        self.assertTrue(blue.fits([[2, [[ids["bowdmg"], 31], [ids["proj_lv"], 1]]]], found))
        self.assertFalse(blue.fits([[2, [[ids["bowdmg"], 45], [ids["proj_lv"], 1]]]], found))
        self.assertTrue(blue.fits([[1, [[ids["bowdmg"], 45], [ids["proj_lv"], 1]]]], found))


if __name__ == "__main__":
    unittest.main()
