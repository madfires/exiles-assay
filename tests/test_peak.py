"""Best possible rolls, attack and reload speed on crossbows, and few great stats against a filled item."""
import unittest

from assay import lessons
from assay.engine import MARKET, TREASURE, Engine
from tests.test_assay import item

OTHER = ("+134 to Accuracy Rating", "+11 to Strength", "19 Life Regeneration per second")


class Peak(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()

    def look(self, base, *lines, **k):
        return self.e.evaluate(item(base, 80, *lines, **k))

    def stats(self, r):
        return lessons.stats(self.e, r.base, r.affixes, r.item)

    def test_the_best_spirit_roll_is_never_called_cheap(self):
        """24 Dec 2026: of more than 10000 amulets with +50 the third cheapest asks 37 exalted, and +50 asks 3.8 times what +49 does."""
        best, near = self.look("Solar Amulet", "+50 to Spirit", *OTHER), self.look("Solar Amulet", "+49 to Spirit", *OTHER)
        self.assertGreaterEqual(best.price, 36)
        self.assertLess(best.price, 120)                               # the first guess was 300
        self.assertIn(best.verdict, (MARKET, TREASURE))
        self.assertGreaterEqual(best.ten, .9)
        self.assertIn("best possible roll", best.reasons[0])
        self.assertLess(near.price, best.price / 3)
        self.assertFalse(any("best possible roll" in x for x in near.reasons))

    def test_spirit_body_armour_sells_with_life_and_a_resistance(self):
        """The cheapest ask 12 exalted, with 60 as with 61 Spirit. The roll alone asks 2."""
        good = "+140 to maximum Life", "+36% to Fire Resistance"
        for n in (60, 61):
            r = self.look("Vile Robe", f"+{n} to Spirit", *good)
            self.assertGreater(r.price, 5, n)
            self.assertIn(r.verdict, (MARKET, TREASURE), n)
        self.assertLess(self.look("Vile Robe", "+61 to Spirit", "+31 to Intelligence").price, 6)

    def test_a_focus_with_spell_levels_is_not_called_cheap(self):
        """The cheapest with a resistance ask 20 exalted. The app said 2 before it had seen a page of them."""
        r = self.look("Tasalian Focus", "+1 to Level of all Spell Skills", "+38% to Cold Resistance", "+77 to maximum Energy Shield")
        self.assertGreater(r.price, 10)
        self.assertIn(r.verdict, (MARKET, TREASURE))

    def test_a_listing_without_the_best_roll_is_no_match(self):
        best, near = (self.stats(self.look("Solar Amulet", f"+{n} to Spirit", *OTHER)) for n in (50, 49))
        self.assertFalse(lessons.as_good(near, best, .9))          # so cheap +49 amulets on a learned page do not pull a +50 down
        self.assertTrue(lessons.as_good(best, near, .9))

    def test_attack_and_reload_speed_of_crossbows_count_by_themselves(self):
        lines = "Adds 40 to 60 Physical Damage", "+3 to Level of all Projectile Skills"
        plain, fast, reload = (self.stats(self.look("Intricate Crossbow", *lines, *x)) for x in ((), ("19% increased Attack Speed",), ("40% increased Reload Speed",)))
        self.assertTrue({"w_as"} <= set(fast) and "w_as" not in plain)
        self.assertTrue({"reload"} <= set(reload) and "reload" not in plain)
        self.assertNotIn("w_as", self.stats(self.look("Gemini Bow", "Adds 40 to 60 Physical Damage", "18% increased Attack Speed")))

    def test_worthless_stats_add_nothing(self):
        """A few great stats with free slots are worth no less than the same stats with junk beside them."""
        ring = "+140 to maximum Life", "+42% to Cold Resistance", "+40% to Lightning Resistance"
        for base, good, junk in (("Solar Amulet", ("+3 to Level of all Melee Skills", "+150 to maximum Life"), ("+134 to Accuracy Rating", "8.4 Life Regeneration per second")),
                                 ("Ruby Ring", ring, ("Gain 6 Mana per enemy killed", "+134 to Accuracy Rating"))):
            free, full = self.look(base, *good), self.look(base, *good, *junk)
            self.assertGreater(len(full.affixes), len(free.affixes))
            self.assertGreaterEqual(free.price, .87 * full.price, base)


if __name__ == "__main__":
    unittest.main()
