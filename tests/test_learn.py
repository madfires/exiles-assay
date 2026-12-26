"""What confirmed results teach, and what they must not touch."""
import json
import math
import tempfile
import time
import unittest
from pathlib import Path

from assay import shop
from assay.engine import Engine
from assay.learn import PER_KIND, Belief, Book
from tests.test_assay import GOOD_AMULET, JUNK_RING, MID_CROSSBOW, item

RING = item("Gold Ring", 80, "+100 to maximum Life", "+30% to Fire Resistance", "+30% to Cold Resistance", name="Mine")
TWIN = item("Gold Ring", 80, "+97 to maximum Life", "+31% to Fire Resistance", "+29% to Cold Resistance", name="Twin")
OTHERS = (GOOD_AMULET, JUNK_RING, MID_CROSSBOW, item("Gold Ring", 80, "+20% increased Rarity of Items found", "+15 to Dexterity"), item("Plate Belt", 80, "+100 to maximum Life", "+30% to Fire Resistance"))


class Learn(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.e = Engine()
        self.r = self.e.evaluate(RING)
        self.twin, self.others = self.e.evaluate(TWIN).price, [self.e.evaluate(t).price for t in OTHERS]
        self.fresh()

    def tearDown(self):
        self.dir.cleanup()

    def fresh(self):
        self.e.book = Book(Path(self.dir.name) / f"{time.time_ns()}.json")

    def learn(self, ask, kind="sold", tries=None, name="Mine"):
        """The factor a result puts on the price of a near twin. ask: times the app's price."""
        p = self.r.plain
        self.e.book.add(self.e, self.r.slot, self.r.base, name, self.r.affixes, p * ask, kind, p, self.r.item, tries and [(p * a, up, sold) for a, up, sold in tries], RING)
        self.assertEqual([self.e.evaluate(t).price for t in OTHERS], self.others)              # nothing else moves, whatever is learned
        return self.e.evaluate(TWIN).price / self.twin

    def once(self, *a, **k):
        self.fresh()
        return self.learn(*a, **k)

    def test_a_fast_sale_was_too_cheap(self):
        fast, day, slow = (self.once(1, tries=[(1, up, sold)]) for up, sold in ((0, 1), (0, 72), (120, 4)))
        self.assertGreater(fast, day)
        self.assertLess(fast, 2)                                                                # one lucky sale is no proof of a dear item
        self.assertGreater(day, 1)
        self.assertTrue(.93 < slow < 1.07)                                                      # it took five days, but someone paid it
        self.assertTrue(.4 < self.once(.4, tries=[(.4, 120, 4)]) < .9)                          # slow and cheap: it is worth less than the app says
        self.assertGreaterEqual(self.once(.2, tries=[(.2, 0, 6)]), 1)                           # a cheap sale never teaches a low price

    def test_not_sold_counts_by_time_and_price(self):
        hour, days, dear = (self.once(a, "nosale", [(a, up, None)]) for a, up in ((1, 1), (1, 72), (8, 72)))
        self.assertTrue(.9 < hour < 1)
        self.assertLess(days, .8)
        self.assertTrue(.9 < dear <= 1)

    def test_a_lowered_price_is_remembered(self):
        alone, after = self.once(.5, tries=[(.5, 0, 24)]), self.once(.5, tries=[(1, 72, None), (.5, 0, 24)])
        self.assertGreater(alone, 1)
        self.assertLess(after, 1)                                                               # between the two prices

    def test_results_add_up_and_more_of_them_are_surer(self):
        one = self.learn(3)
        sigma = lambda: math.log(self.e.evaluate(TWIN).high / self.e.evaluate(TWIN).price)
        s = sigma()
        four = [self.learn(3, name=f"T{i}") for i in range(3)][-1]
        self.assertTrue(1 < one < four < 3.3)
        self.assertLess(sigma(), s + 1e-9)

    def test_many_results_stay_stable_and_quick(self):
        v = self.e.book._view(self.e, self.r.slot, self.r.base, self.r.affixes, self.r.item, self.r.plain)
        rows = [dict(v, price=v["plain"], ts=0, tries=[(v["plain"] * (.2 + i % 9), i % 50, 5 if i % 2 else None)]) for i in range(PER_KIND)]
        t = time.process_time()
        c = Belief(rows, 0).look(v)[0]
        self.assertLess(time.process_time() - t, 1.5)
        self.assertLess(abs(c), 3)

    def test_a_new_version_works_results_out_again(self):
        self.learn(3)
        p = self.e.book.path
        row = json.loads(p.read_text())[0]
        fixed = dict(row, v="0", plain=row["plain"] / 3)                                        # the old version was 3 times lower
        old = {k: v for k, v in row.items() if k in ("ts", "slot", "base", "title", "price", "kind", "rate", "text", "key")}      # as 1.6.0 kept them
        for x in (fixed, old):
            p.write_text(json.dumps([x]))
            b = Book(p)
            b.renew(self.e)
            self.assertAlmostEqual(b.rows[0]["plain"], row["plain"], delta=.02 * row["plain"])
            self.e.book = b
            self.assertTrue(1.2 * self.twin < self.e.evaluate(TWIN).price < 3 * self.twin)
        p.write_text(json.dumps([dict(old, base="No Such Base")]))
        self.e.book = Book(p)
        self.e.book.renew(self.e)                                                               # unreadable: kept, teaches nothing
        self.assertEqual((len(self.e.book.rows), self.e.evaluate(TWIN).price), (1, self.twin))

    def test_what_the_shop_knows_about_time(self):
        d = dict(since=36000, ask=5, before=[[0, 10]], seen=43200, closed=50400, status="sold")
        self.assertEqual(shop.tries(d), [(10, 10, None), (5, 2, 2)])
        self.assertEqual(shop.tries(dict(d, status="unsold")), [(10, 10, None), (5, 4, None)])
        self.assertEqual(shop.tries(dict(since=0, ask=5, closed=60, status="sold")), [])        # entered after the fact


if __name__ == "__main__":
    unittest.main()
