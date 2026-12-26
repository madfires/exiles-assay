"""judge.py: what the listings say together."""
import json
import math
import unittest

from assay import lessons
from assay.affixes import DATA
from assay.engine import MAYBE, Engine
from assay.item import parse
from assay.judge import FOLDS, Judge, compare, evidence, firm, grow
from assay.reference import digest
from tests.test_assay import GOOD_AMULET, JUNK_RING, MID_CROSSBOW
from tests.test_reference import RING


class Judging(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.e = Engine()

    def test_the_trees_belong_to_this_value_table(self):
        d = json.loads((DATA / "trees.json").read_text(encoding="utf-8"))
        self.assertEqual(d["values"], digest())
        self.assertEqual((len(d["price"]), len(d["ten"])), (FOLDS, FOLDS))

    def test_better_weaker_and_close_listings(self):
        want = {"life": 100, "fire": 40}
        rows = [({"life": 110, "fire": 41}, 3.0, 2.0, 2.5),              # better, and close
                ({"life": 60}, 2.0, 1.0, 1.5),                           # weaker in every way
                ({"life": 95, "ms": 30}, 4.0, 1.0, None),                # neither: it has something this one lacks
                ({"life": 300, "fire": 200}, 5.0, 5.0, 5.0)]             # better, but nothing like it
        up, nu, down, nd, close = compare(want, rows)
        self.assertEqual(([a for a, _ in up], nu), ([3.0, 5.0], 2))
        self.assertEqual(([w for w, _ in down], nd), ([-1.5], 1))
        self.assertEqual(close[0][1], 3.0)
        self.assertNotIn(5.0, [c[1] for c in close])
        for a, b in ((want, r[0]) for r in rows):                        # the same measure learning mode uses
            got = next((g for g, ask, *_ in compare(a, [(b, 1.0, 1.0, 1.0)])[4]), None)
            self.assertTrue(got is None and lessons.gap(a, b) >= .5 or abs(got - lessons.gap(a, b)) < 1e-9)

    def test_a_tree_is_read_as_it_was_grown(self):
        self.assertEqual(grow(firm([1.0, [0, 5.0, .25, [1, 0.0, .5, 2.0]]]), [4.9, 9]), 1.25)
        self.assertEqual(grow(firm([1.0, [0, 5.0, .25, [1, 0.0, .5, 2.0]]]), [5.0, 9]), 3.0)

    def test_as_many_numbers_as_the_trees_ask_for(self):
        d = json.loads((DATA / "trees.json").read_text(encoding="utf-8"))
        top = 0
        todo = [t for k in ("price", "ten") for part in d[k] for t in part[1:]]
        while todo:
            t = todo.pop()
            if isinstance(t, list):
                top = max(top, t[0])
                todo += t[2:]
        it = parse(RING)
        found, _ = self.e.db.identify(it, "Ruby Ring")
        got = self.e.weigh(it, "Ruby Ring", found, 5.0)
        self.assertEqual(len(got), len(evidence({"life": 90}, [], 5.0, 5.0, .2, [0.0] * 12, .8)) + len(self.e.traits(it, "Ruby Ring", found)))
        self.assertLess(top, len(got))

    def test_works_without_its_file_and_without_listings(self):
        e = Engine()
        with_ = e.evaluate(MID_CROSSBOW).price
        judge, e.judge = e.judge, None
        self.assertGreater(e.evaluate(MID_CROSSBOW).price, 0)
        e.judge = judge
        self.assertEqual(e.evaluate(MID_CROSSBOW).price, with_)
        e.reference = None
        self.assertGreater(e.evaluate(GOOD_AMULET).price, 0)

    def test_the_rate_is_put_back(self):
        e = Engine(rates={"ex": 450.0, "chaos": 40.0})
        rates = e.rates
        a = e.evaluate(GOOD_AMULET)
        self.assertIs(e.rates, rates)
        self.assertGreater(a.price, self.e.evaluate(GOOD_AMULET).price)

    def test_quiet_only_where_nothing_else_sounds(self):
        for t in (JUNK_RING, RING, GOOD_AMULET, MID_CROSSBOW):
            r = self.e.evaluate(t)
            self.assertEqual(r.maybe, r.verdict == "vendor" and r.ten >= MAYBE)
            self.assertFalse(r.maybe and r.cheap == "safe")
            self.assertTrue(math.isfinite(r.price) and r.price > 0)


if __name__ == "__main__":
    unittest.main()
