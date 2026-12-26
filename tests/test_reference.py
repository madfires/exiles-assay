import json
import tempfile
import unittest
from pathlib import Path

from assay import lessons
from assay.engine import Engine, MAYBE
from assay.learn import Book
from assay.reference import Reference, digest, moved
from tests.test_assay import GOOD_AMULET, JUNK_RING, MID_CROSSBOW, item

RING = item("Ruby Ring", 80, "+100 to maximum Life", "+30% to Fire Resistance", "+30% to Cold Resistance", "+30% to Lightning Resistance")
WEAK = item("Ruby Ring", 80, "+40 to maximum Life", "+12% to Fire Resistance")


class Listings(unittest.TestCase):
    def setUp(self):
        self.e = Engine()
        self.e.reference = None
        self.plain = self.e.evaluate(RING)
        self.kind = lessons.kind(self.e, "Ruby Ring")
        self.st = lessons.stats(self.e, "Ruby Ring", self.plain.affixes, self.plain.item)

    def given(self, *rows):
        """rows: (ask, share of the ring's stats)"""
        self.e.reference = Reference({self.kind: [[ask, {k: v * n for k, v in self.st.items()}, None] for ask, n in rows]}, self.e.rates["ex"])
        return self.e.evaluate(RING)

    def test_shipped_listings_belong_to_the_shipped_table(self):
        d = json.loads((Path(__file__).parents[1] / "data" / "reference.json").read_text(encoding="utf-8"))
        self.assertEqual(d["values"], digest())
        self.assertTrue(all(len(r) == 5 and r[2] is None for v in d["kinds"].values() for r in v))         # no names, no sellers

    def test_certainty(self):
        """Dear twins make it surer, cheap better ones less sure, and the price never contradicts it."""
        w = Reference.load().odds
        self.assertEqual(len(w), 13)
        def given(ask, share, worth):
            rows = [[ask, {k: v * share for k, v in self.st.items()}, None, self.plain.price, worth] for _ in range(4)]
            self.e.reference = Reference({self.kind: rows}, self.e.rates["ex"], w)
            return self.e.evaluate(RING)
        dear, cheap = given(60, 1, 60), given(1, 2, 1)
        self.assertGreater(dear.ten, .9)
        self.assertGreaterEqual(dear.price, 10)
        self.assertLess(cheap.ten, .2)
        self.assertLess(cheap.price, 10)
        self.e.reference = Reference({}, self.e.rates["ex"], w)                                            # nothing to compare with
        self.assertLessEqual(self.e.evaluate(RING).ten, .9)
        self.assertAlmostEqual(self.e.evaluate(GOOD_AMULET).ten, .99)
        self.e.reference = Reference({}, self.e.rates["ex"])                                               # no weights, no claim
        self.assertIsNone(self.e.evaluate(RING).ten)

    def test_one_exalted_or_less_is_a_promise(self):
        """Only said with evidence. Otherwise it is the best guess, and never that label."""
        e = Engine()
        seen = {}
        for t in (JUNK_RING, WEAK, RING, GOOD_AMULET, MID_CROSSBOW):
            r = e.evaluate(t)
            seen[e.say(r)] = r
            self.assertEqual(bool(r.cheap), r.plain < 1.5)
            self.assertTrue(r.cheap != "safe" or r.plain <= .2 and r.ten < MAYBE)
            self.assertTrue(.05 <= r.trust <= .97)
            if not r.cheap:
                self.assertEqual(e.say(r), e.money(r.price))
        r = e.evaluate(JUNK_RING)
        self.assertEqual((r.cheap, e.say(r)), ("safe", "1 ex or less"))
        r = e.evaluate(JUNK_RING.replace("+12 to Dexterity", "+12 to Something New"))                       # an affix nobody rated
        self.assertEqual((r.cheap, e.say(r)), ("unclear", "1 to 2 ex"))
        e.reference = None                                                                                 # nothing to judge the chance by
        r = e.evaluate(JUNK_RING)
        self.assertEqual((r.cheap, r.trust), ("unclear", None))

    def test_certainty_follows_a_sale(self):
        self.assertAlmostEqual(moved(.7, 0), .7)
        self.assertTrue(moved(.7, -1) < .5 < .9 < moved(.7, 1) <= .99)

    def test_better_listings_are_a_ceiling(self):
        p = self.plain.price
        r = self.given((p * .1, 2), (p * .2, 2), (p * .3, 2))
        self.assertAlmostEqual(r.price, self.e.follow(p * .3, self.e.rates["ex"]))
        self.assertEqual(r.listed["close"], 0)
        self.assertAlmostEqual(self.given((p * 5, 2), (p * 6, 2), (p * 7, 2)).price, p)                    # dear ones that beat it say nothing
        self.assertAlmostEqual(self.given((p * .1, 2), (p * .2, 2)).price, p)                              # two are not enough
        self.assertAlmostEqual(self.given(*[(p * .1, .5)] * 5).price, p)                                   # nor are worse ones

    def test_close_listings_raise_part_of_the_way(self):
        p = self.plain.price
        r = self.given((p * 4, 1), (p * 4, 1), (p * 4, 1))
        self.assertTrue(p < r.price < p * 4)
        self.assertEqual((r.source, r.listed["close"]), ("listings", 3))
        self.assertLess(r.ask[1], r.ask[0])

    def test_other_items_do_not_move(self):
        self.e.reference = None
        before = self.e.evaluate(WEAK).price, self.e.evaluate(MID_CROSSBOW).price
        self.given(*[(self.plain.price * 4, 1)] * 5)
        self.assertEqual(self.e.evaluate(MID_CROSSBOW).price, before[1])
        self.assertLessEqual(self.e.evaluate(WEAK).price, before[0])

    def test_a_confirmed_sale_outranks_the_listings(self):
        p = self.plain.price
        r = self.given(*[(p * .3, 1)] * 5)
        with tempfile.TemporaryDirectory() as d:
            self.e.book = Book(Path(d) / "p.json")
            self.e.book.add(self.e, r.slot, r.base, "Sold", r.affixes, p * 2, "sold", r.plain)
            after = self.e.evaluate(RING)
            self.assertGreater(after.price, 2 * r.price)
            self.assertEqual(after.plain, r.plain)                                                        # the sale is not counted twice
            self.e.book.add(self.e, r.slot, r.base, "Sold", r.affixes, p * 2, "sold", after.plain)
            self.assertLess(self.e.evaluate(RING).price, 3 * p)

    def test_asking_prices_are_ones_people_type(self):
        d = self.e.rates["ex"]
        for ex, ask in ((1.2, 1), (6.4, 6), (13, 12), (.9 * d, d), (1.6 * d, 1.5 * d), (7.3 * d, 7 * d)):
            self.assertAlmostEqual(self.e.round_ask(ex), ask)


if __name__ == "__main__":
    unittest.main()
