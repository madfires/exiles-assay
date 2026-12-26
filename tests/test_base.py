"""What the base itself gives, and what else is known about an item without any listing."""
import unittest

from assay.comps import parse_page
from assay.engine import Engine, sound
from tests.test_assay import item, site_page

AFFIXES = ["+104 to maximum Life", "+15% to all Elemental Resistances"]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()

    def ring(self, *lines, base="Ruby Ring", level=80):
        it = self.e.evaluate(item(base, level, *lines)).item
        return it, self.e.db.identify(it, base)[0]

    def test_a_page_keeps_the_bases_own_line_apart_from_a_like_affix(self):
        got = parse_page(site_page([(["Doom Loop", "Ruby Ring", "Ring"], ["+26% to Fire Resistance"] + AFFIXES, "3×chaosChaos Orb", "1 hour ago"),
                                    (["Rift Loop", "Ruby Ring", "Ring"], ["+26% to Fire Resistance", "+104 to maximum Life", "+25% to Fire Resistance"], "3×chaosChaos Orb", "1 hour ago")]), self.e.db)
        self.assertEqual([[x.text for x in c.item.implicits] for c in got], [["+26% to Fire Resistance"]] * 2)
        fams = [sorted((f.fam, f.value) for f in self.e.db.identify(c.item, c.base)[0]) for c in got]
        self.assertEqual(fams, [[("allres", 15), ("life", 104)], [("fire", 25), ("life", 104)]])      # the fire affix fits the base's range and used to be lost

    def test_a_copy_and_a_page_say_the_same(self):
        it, found = self.ring("+26% to Fire Resistance (implicit)", "--------", *AFFIXES)
        c = parse_page(site_page([(["Doom Loop", "Ruby Ring", "Ring"], ["+26% to Fire Resistance"] + AFFIXES, "3×chaosChaos Orb", "1 hour ago")]), self.e.db)[0]
        c.item.ilvl = it.ilvl
        self.assertEqual(self.e.traits(it, "Ruby Ring", found), self.e.traits(c.item, c.base, self.e.db.identify(c.item, c.base)[0]))

    def test_the_bases_own_resistance_counts_in_the_total(self):
        it, found = self.ring("+26% to Fire Resistance (implicit)", "--------", *AFFIXES)
        self.assertEqual([(f.fam, f.value) for f in self.e.own(it, "Ruby Ring")], [("fire", 26)])
        own, res, *_ , all_ = self.e.traits(it, "Ruby Ring", found)
        self.assertGreater(own, 0)
        self.assertEqual((res, all_), (3 * 15 + 26, 1.0))
        it, found = self.ring("+104 to maximum Life", base="Iron Ring")
        self.assertEqual((self.e.traits(it, "Iron Ring", found)[1], self.e.traits(it, "Iron Ring", found)[-1]), (0, 0.0))

    def test_a_better_base_is_never_worth_much_less(self):
        """The same affixes on a base that gives something and on one that gives nothing."""
        a = self.e.evaluate(item("Ruby Ring", 80, "+30% to Fire Resistance (implicit)", "--------", *AFFIXES)).price
        b = self.e.evaluate(item("Iron Ring", 80, "Adds 1 to 4 Physical Damage to Attacks (implicit)", "--------", *AFFIXES)).price
        self.assertGreaterEqual(a, .8 * b)

    def test_a_more_sensitive_setting_beeps_from_a_smaller_chance(self):
        self.assertTrue(sound(100) < sound(75) < sound(50) < 1)


if __name__ == "__main__":
    unittest.main()
