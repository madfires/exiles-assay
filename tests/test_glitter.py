"""The card's light show: more of it the more an item is worth, and never in the way."""
import copy
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from assay.engine import Engine
from assay.glitter import BURST, worth
from assay.overlay import Overlay

app = QApplication.instance() or QApplication([])
RING = "Item Class: Rings\nRarity: Rare\nDoom Loop\nGold Ring\n--------\nItem Level: 82\n--------\n+110 to maximum Life\n+40% to Fire Resistance\n+40% to Cold Resistance"


class Card(unittest.TestCase):
    def setUp(self):
        self.o = Overlay(Engine(rates={"ex": 300.0, "chaos": 27.0}))
        self.r = self.o.engine.evaluate(RING)

    def tearDown(self):
        self.o.hide()

    def show(self, ex, verdict="market", cheap="", trust=.8):
        r = copy.copy(self.r)
        r.price, r.verdict, r.cheap, r.trust = ex, verdict, cheap, trust
        self.o.show_result(r, 0)
        return self.o.glitter

    def test_more_worth_more_glitter(self):
        n = [len(self.show(ex).bits) for ex in (6, 40, 300, 1500, 3000)]
        self.assertEqual(n, sorted(set(n)))
        self.assertEqual(worth(4, 300), 0)
        self.assertEqual(worth(1e6, 300), 1)

    def test_none_for_what_is_worth_little(self):
        for g in (self.show(2, "vendor"), self.show(1.5, "market", "unclear"), self.show(1, "vendor", "safe")):
            self.assertEqual(g.bits, [])

    def test_cheap_ones_come_to_rest(self):
        self.assertTrue(self.show(7).over(BURST + .1))
        self.assertFalse(self.show(400).over(60))
        self.show(2, "vendor")
        self.o.started -= 5
        self.o._tick()
        self.assertFalse(self.o.ticker.isActive())
        self.show(400)
        self.o.hide()
        self.assertFalse(self.o.ticker.isActive())

    def test_size_stays_and_every_moment_draws(self):
        self.show(3000, "treasure")
        size = self.o.size()
        for t in (0, .1, .5, 1, 3, 30):
            self.o.started -= t
            p = QPixmap(size)
            self.o.render(p)
        self.o.animate = False
        self.show(3000, "treasure")
        self.assertEqual(self.o.size(), size)
        self.assertFalse(self.o.ticker.isActive() or self.o.glitter.bits)

    def test_a_new_line_on_the_card_does_not_start_it_again(self):
        self.show(400)
        self.o.started = at = self.o.started - 3
        self.show(400)
        self.assertEqual(self.o.started, at)
        self.show(500)
        self.assertGreater(self.o.started, at)

    def test_notice_without_an_item(self):
        self.o.show_notice("Listings read", ["ten of them"])
        self.o.render(QPixmap(self.o.size()))
        self.assertEqual(self.o.glitter.bits, [])


if __name__ == "__main__":
    unittest.main()
