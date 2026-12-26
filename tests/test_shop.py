"""The sale history, through the real controller, popup and window, in a temporary folder and without a screen."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton

from assay import lessons, shop, theme
from assay.app import Controller
from assay.blue import Blue
from assay.window import hit, wording
from tests.test_assay import GOOD_AMULET, JUNK_RING, MID_CROSSBOW, item, page

BELT = item("Plate Belt", 80, "+110 to maximum Life", "+33% to Fire Resistance", "+36% to Cold Resistance", name="Spirit Buckle")
LIKE = item("Plate Belt", 80, "+108 to maximum Life", "+34% to Fire Resistance", "+35% to Cold Resistance", name="Other Buckle")


class Shop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        theme.load_fonts()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.c = self.start()

    def tearDown(self):
        self.stop(self.c)
        self.dir.cleanup()

    def start(self):
        c = Controller(self.qt, home=Path(self.dir.name), network=False)
        c.clock.stop()
        c.clip.dataChanged.disconnect()
        c.sounds.play = c.sounds.warm = lambda *_, **__: None
        return c

    def stop(self, c):
        c.overlay.hide()
        c.window.close()

    def test_one_copy_and_one_click(self):
        """Asked for by the user on 24 Dec 2026. A priced item that is not in My shop yet offers a button. Nothing is kept without it."""
        t = JUNK_RING + "\n--------\nNote: ~b/o 5 exalted"
        r = self.c.evaluate(t)
        o = self.c.overlay
        self.assertEqual((r.offer, self.c.shop), (5, []))
        self.assertIn("Yours?", r.deal_line)
        self.assertTrue(o.b["record"].isVisibleTo(o))                               # also on the short card of a cheap item
        self.assertEqual(o.b["record"].text(), "Add to My shop")
        with mock.patch("assay.app.PriceDialog.exec", side_effect=AssertionError):  # it asks for nothing more
            o.b["record"].click()
        self.assertEqual([(d["ask"], d["status"]) for d in self.c.shop], [(5, "up")])
        self.assertTrue(o.b["undo"].isVisibleTo(o))
        self.assertIsNone(self.c.evaluate(t).offer)
        self.assertIsNone(self.c.evaluate(JUNK_RING).offer)
        self.assertEqual(o.b["record"].text(), "Memorize")

    def test_a_slow_double_copy_counts(self):
        """The user's own ones are 0.56 to 0.61 seconds apart, and the limit was 0.6."""
        t = JUNK_RING + "\n--------\nNote: ~b/o 5 exalted"
        self.c.clip = mock.Mock(text=lambda: t)
        self.c._clip(0, 10.0), self.c._clip(0, 10.7)
        self.assertEqual(len(self.c.shop), 1)
        self.c.shop.clear()
        self.c.set_learning(True)                                                   # mostly other people's items, so stricter
        self.c._clip(0, 20.0), self.c._clip(0, 20.7)
        self.assertEqual(self.c.shop, [])

    def memorize(self, text, price):
        """Copy, press Memorize, press OK."""
        r = self.c.evaluate(text)

        def accept(d):
            d.unit.setCurrentIndex(0)
            d.amount.setValue(price)
            return QDialog.Accepted
        with mock.patch("assay.app.PriceDialog.exec", accept):
            self.c.overlay.b["record"].click()
        return r

    def shown(self):
        return [k for k, b in self.c.overlay.b.items() if not b.isHidden()]

    def price(self, text):
        return self.c.engine.evaluate(text).price

    def test_glued_without_a_line_break_or_very_often(self):
        a = item("Hungering Longsword", 81, "+4 to Level of all Melee Skills", "52% increased Physical Damage").replace("Rarity: Rare", "Rarity: Magic").strip()
        one = self.c.engine.evaluate(a)
        for text in (a + a, a + "\n" + a, a * 300, (a + "\n") * 300):
            r = self.c.engine.evaluate(text)
            self.assertEqual((round(r.price, 2), len(r.affixes)), (round(one.price, 2), len(one.affixes)))

    def test_blue_items_with_the_same_name_are_told_apart_by_their_rolls(self):
        blue = lambda n: self.c.engine.evaluate(item("Hungering Longsword", 81, "+4 to Level of all Melee Skills", f"{n}% increased Physical Damage").replace("Rarity: Rare", "Rarity: Magic"))
        a, b, rows = blue(52), blue(47), []
        shop.put(rows, a, a.text if hasattr(a, "text") else item("Hungering Longsword", 81, "+4 to Level of all Melee Skills", "52% increased Physical Damage").replace("Rarity: Rare", "Rarity: Magic"), 100)
        self.assertIsNotNone(shop.find(rows, a.item, a.base))
        self.assertIsNone(shop.find(rows, b.item, b.base))

    def test_wands_are_not_compared_with_staffs_and_curse_with_exposure_counts(self):
        e = self.c.engine
        self.assertNotEqual(lessons.kind(e, "Dueling Wand"), lessons.kind(e, "Chiming Staff"))
        r = e.evaluate(item("Dueling Wand", 81, "24% increased Curse Magnitudes", "45% increased Exposure Effect", "24% increased Spell Damage"))
        have = {f.fam for f in r.affixes}
        self.assertTrue({"curse", "exposure"} <= have, have)
        self.assertTrue({"curse", "exposure"} <= set(lessons.stats(e, r.base, r.affixes, r.item)))

    def test_better_than_every_listing_is_not_cheaper(self):
        """With listings made up for the test."""
        e, kind = self.c.engine, "gloves||False"
        make = lambda n: item("Cultist Gauntlets", 81, f"+{n} to maximum Life", "15% increased Attack Speed", "+37% to Cold Resistance")
        want = lessons.stats(e, *(lambda r: (r.base, r.affixes, r.item))(e.evaluate(make(158))))
        keep = e.reference.kinds[kind]
        e.reference.kinds[kind] = [(900.0, dict(want), str(i)) for i in range(6)]
        try:
            self.assertGreaterEqual(e.evaluate(make(166)).price, .94 * e.evaluate(make(157)).price)
        finally:
            e.reference.kinds[kind] = keep

    def test_items_glued_together_are_not_one_item(self):
        """Reported by the user on 22 Dec 2026: the clipboard held up to 7 swords, their stats were added up, and it went into My shop."""
        priced = BELT.rstrip() + "\n--------\nNote: ~b/o 1 divine\n"
        both = GOOD_AMULET.rstrip() + "\n\n" + priced
        self.c.clip.text = lambda: both
        self.c._clip(0, 10.0)
        self.assertEqual(self.c.last.item.name, "Spirit Buckle")
        self.assertAlmostEqual(self.c.last.price, self.price(priced), 6)
        self.assertAlmostEqual(self.price(both), self.price(priced), 6)
        self.assertEqual(self.c.ledger[-1]["text"].count("Item Class:"), 1)
        self.c._clip(0, 10.3)                               # twice in quick succession: still never memorized
        self.assertEqual(self.c.shop, [])
        self.c.clip.text = lambda: priced
        self.c._clip(0, 20.0)
        self.c._clip(0, 20.3)
        self.assertEqual([d["ask"] for d in self.c.shop], [self.c.engine.rates["ex"]])

    def test_a_blue_item_nobody_looked_up_says_so(self):
        """With listings made up for the test, so new pages do not change it: +4 alone costs 1 ex on this type, swords were never searched."""
        magic = lambda base, *lines: item(base, 81, *lines).replace("Rarity: Rare", "Rarity: Magic")
        level, e, keep = "+4 to Level of all Melee Skills", self.c.engine, self.c.engine.reference.blue
        staff = "weapon|Quarterstaff"
        e.reference.blue = Blue({staff: [[1.0, {"melee_lv": 4.0}]] * 9 + [[1.0, {"melee_lv": 4.0, "hit": .3}]] * 5, "weapon|Two Hand Sword": [[900.0, {"melee_lv": 4.0, "hit": .9}]] * 5},
                                [dict(kind=staff, cost=1.0, asks=[[1, [["9187492", 4]]]])], e.rates["ex"])
        try:
            for base, damage, unseen in (("Hungering Longsword", 52, True), ("Bolting Quarterstaff", 40, False), ("Bolting Quarterstaff", 150, True)):
                r = self.c.evaluate(magic(base, level, f"{damage}% increased Physical Damage"))
                self.assertEqual((r.unseen, "Nobody looked up" in r.sure_line), (unseen, unseen), base)
                self.assertLess(r.trust, .5) if unseen else self.assertGreater(r.trust, .8)
        finally:
            e.reference.blue = keep

    def test_buttons_follow_the_item(self):
        self.c.evaluate(GOOD_AMULET)
        self.assertEqual(self.shown(), ["similar" if self.c.last.similar else "record", "trade", "details"] if self.c.last.similar else ["trade", "record", "details"])
        self.memorize(GOOD_AMULET, 20)
        self.c.evaluate(GOOD_AMULET)
        self.assertEqual(self.shown(), ["trade", "sold", "unsold", "details"])
        self.assertIn("In your shop for 20", self.c.last.deal_line)
        b = [x for x in self.c.overlay.b.values() if not x.isHidden()]
        self.assertLessEqual(b[-1].geometry().right(), self.c.overlay.width())
        self.c.evaluate(JUNK_RING)
        self.assertEqual(self.shown(), [])

    def test_a_vendor_verdict_still_offers_the_buttons_for_your_own_item(self):
        r = self.c.evaluate(JUNK_RING)
        shop.put(self.c.shop, r, JUNK_RING, 2)
        self.c.evaluate(JUNK_RING)
        self.assertIn("unsold", self.shown())

    def test_unsold_only_pulls_down(self):
        for ask, low in ((500, False), (.5, True)):
            before = self.price(LIKE)
            self.memorize(BELT, ask)
            self.c.evaluate(BELT)
            self.c.overlay.b["unsold"].click()
            after = self.price(LIKE)
            self.assertLess(after, before * .9) if low else self.assertAlmostEqual(after, before, delta=.02 * before)
            self.assertEqual(self.c.shop[-1]["status"], "unsold")

    def test_sold_pulls_towards_the_price_and_undo_takes_it_back(self):
        before = self.price(LIKE)
        self.memorize(BELT, before * 6)
        self.assertAlmostEqual(self.price(LIKE), before, delta=.02 * before)       # an asking price alone teaches nothing
        self.c.settle(self.c.shop[-1], "sold")
        self.assertGreater(self.price(LIKE), 1.5 * before)
        self.c.settle(self.c.shop[-1], "unsold")                                   # a second click does nothing
        self.assertEqual((self.c.shop[-1]["status"], len(self.c.book.rows)), ("sold", 1))
        self.c.reopen(self.c.shop[-1])
        self.assertAlmostEqual(self.price(LIKE), before, delta=.02 * before)
        self.assertEqual((self.c.shop[-1]["status"], len(self.c.book.rows)), ("up", 0))

    def test_a_note_never_adds_an_item_but_updates_a_known_one(self):
        self.c.evaluate(BELT + "\n--------\nNote: ~b/o 30 exalted")
        self.assertEqual(self.c.shop, [])                                          # it may be somebody else's
        self.memorize(BELT, 30)
        self.c.evaluate(BELT + "\n--------\nNote: ~b/o 20 exalted")
        self.assertEqual((len(self.c.shop), self.c.shop[0]["ask"], len(self.c.shop[0]["before"])), (1, 20, 1))

    def test_copying_never_changes_a_price(self):
        items = (BELT, LIKE, GOOD_AMULET, JUNK_RING)
        before = [self.price(t) for t in items]
        for ask in ("30 exalted", "10 divine", "1 exalted"):
            for t in items * 3:
                self.c.evaluate(t)
                self.c.evaluate(t + f"\n--------\nNote: ~b/o {ask}")
        self.c.evaluate(MID_CROSSBOW)
        crossbow = self.price(MID_CROSSBOW)
        self.c.read_page(page([(f"Core {i}", "Siege Crossbow", 72, [f"Adds 3 to {140 + i} Lightning Damage", "+3 to Level of all Projectile Skills"], f"{900 + i} Exalted") for i in range(8)], 1))
        self.assertEqual([self.price(t) for t in items], before)
        self.assertEqual((self.price(MID_CROSSBOW), self.c.book.rows), (crossbow, []))

    def copy(self, text, at):
        """One Ctrl+C at a moment in seconds, the way the clipboard reports it."""
        with mock.patch.object(self.c, "clip", mock.Mock(text=lambda: text)):
            self.c._clip(0, at)

    def test_a_quick_double_copy_puts_a_priced_item_in_the_shop(self):
        mine = BELT + "\n--------\nNote: ~b/o 30 exalted"
        before = self.price(LIKE)
        self.copy(mine, 100)
        self.assertEqual(self.c.shop, [])
        self.copy(mine, 100.25)
        self.assertEqual([(d["ask"], d["status"]) for d in self.c.shop], [(30, "up")])
        self.assertIn("Memorized", self.c.overlay.r.deal_line)
        self.assertEqual(self.shown(), ["trade", "undo", "details"])
        b = [x for x in self.c.overlay.b.values() if not x.isHidden()]
        self.assertLessEqual(b[-1].geometry().right(), self.c.overlay.width())
        for at in (100.5, 100.7, 100.9, 101.1):                                    # hammering the keys adds nothing
            self.copy(mine, at)
        self.assertEqual((len(self.c.shop), len(self.c.ledger)), (1, 1))
        self.assertEqual(self.shown(), ["trade", "sold", "unsold", "details"])
        self.assertAlmostEqual(self.price(LIKE), before)                           # a price nobody paid yet teaches nothing

    def test_copying_it_later_counts_as_not_sold_yet(self):
        mine = BELT + "\n--------\nNote: ~b/o 30 exalted"
        for text, at in ((mine, 5000), (mine, 5000.2)):
            self.copy(text, at)
        d = self.c.shop[0]
        for times in ((9000,), (9100, 9100.2)):                                    # once or twice, both count
            d.update(since=time.time() - 40 * 3600, seen=time.time() - 40 * 3600)
            for at in times:
                self.copy(mine, at)
            self.assertAlmostEqual((d["seen"] - d["since"]) / 3600, 40, delta=.01)
        d.update(seen=d["since"])
        self.copy(BELT, 9150)                                                      # no price on it: not for sale, so it says nothing
        self.copy(BELT, 9150.2)
        self.assertEqual((d["seen"], d["ask"], len(self.c.shop)), (d["since"], 30, 1))
        cheaper = mine.replace("30", "20")
        self.copy(cheaper, 9200)
        self.copy(cheaper, 9200.2)
        self.assertEqual((len(self.c.shop), d["ask"], [a for _, a in d["before"]]), (1, 20, [30]))
        self.assertAlmostEqual(shop.tries(dict(d, status="sold", closed=time.time() + 3600))[0][1], 40, delta=.01)

    def test_uniques_go_in_the_shop_too(self):
        """Reported by the user on 22 Dec 2026: cheap uniques were not memorized, the popup only showed their price."""
        def unique(roll, note="~b/o 2 exalted"):
            return item("Firm Bracers", 60, f"{roll}% increased Freeze Buildup", f"+{roll} to Strength", rarity="Unique", name="Grip of Winter", tail=f"\n--------\nNote: {note}" if note else "")
        self.c.engine.uniques = {"grip of winter": [dict(name="Grip of Winter", base="Firm Bracers", div=.0025, count=99, corrupted=False, variant=None)]}
        rates = self.c.engine.book.rows[:]
        for n, t in enumerate((unique(20), unique(25), unique(30, "~b/o 1 regal"))):
            self.c.copied = ("", 0)
            for at in (10 * n, 10 * n + .3):
                self.c.clip = mock.Mock(text=lambda t=t: t)
                self.c._clip(9, 100 + at)
            self.assertEqual(len(self.c.shop), n + 1)                        # other rolls are another item
            self.assertIn("Memorized", self.c.last.deal_line)
        self.c.copied = ("", 0)
        for at in (190, 190.3):
            self.c.clip = mock.Mock(text=lambda: unique(35, "~b/o 1 mirror"))
            self.c._clip(9, at)
        self.assertEqual(len(self.c.shop), 3)
        self.assertIn("what mirror is worth", self.c.last.deal_line)
        self.c.evaluate(unique(20))                                          # seen again later: still one row, not sold yet
        self.assertEqual((len(self.c.shop), self.c.last.deal["ask"]), (3, 2))
        d = self.c.last.deal
        self.c.settle(d, "sold")
        self.assertEqual((d["status"], d["book"], self.c.engine.book.rows), ("sold", None, rates))
        self.c.reopen(d)
        self.assertEqual(d["status"], "up")
        self.c.window.go(5)

    def test_a_priced_item_the_shop_cannot_keep_says_why(self):
        t = "Item Class: Body Armours\nRarity: Normal\nExpert Hexer's Robe\n--------\nItem Level: 80\n--------\nNote: ~b/o 1 exalted"
        self.c.clip = mock.Mock(text=lambda: t)
        self.c._clip(9, 50)
        self.c._clip(9, 50.3)
        self.assertEqual(self.c.shop, [])
        self.assertIn("Not memorized", self.c.last.deal_line)

    def test_what_is_not_a_double_copy(self):
        mine, other = (BELT + f"\n--------\nNote: ~b/o {n} exalted" for n in (30, 31))
        for first, second, gap in ((mine, mine, .01), (mine, mine, 1.5), (mine, other, .2), (GOOD_AMULET, GOOD_AMULET, .2), (JUNK_RING, JUNK_RING, .2)):
            self.c.copied = ("", 0)
            self.copy(first, 100)
            self.copy(second, 100 + gap)
            self.assertEqual(self.c.shop, [])
        self.c.copied = ("", 0)
        self.copy(GOOD_AMULET, 200)
        self.copy(GOOD_AMULET, 200.2)
        self.assertIn("no price on it", self.c.overlay.r.deal_line)
        self.c.settings["double_copy"] = False
        self.copy(mine, 300)
        self.copy(mine, 300.2)
        self.assertEqual(self.c.shop, [])

    def test_not_mine_and_a_wrong_sold(self):
        mine = BELT + "\n--------\nNote: ~b/o 30 exalted"
        self.c.set_learning(True)
        self.copy(mine, 100)
        self.assertEqual(len(self.c.lessons.batches), 1)
        self.copy(mine, 100.2)
        self.assertEqual(self.c.lessons.batches, [])                               # your own price is no lesson
        self.c.overlay.b["undo"].click()
        self.assertEqual(self.c.shop, [])
        self.copy(mine, 200)
        self.copy(mine, 200.2)
        self.c.settle(self.c.shop[0], "sold")
        self.copy(mine, 300)
        self.copy(mine, 300.2)                                                     # it is still there, so it was not sold
        self.assertEqual((len(self.c.shop), self.c.shop[0]["status"], self.c.book.rows), (1, "up", []))

    def test_list_buttons_and_restart(self):
        self.memorize(BELT, 30)
        self.memorize(GOOD_AMULET, 20)
        w = self.c.window
        w.go(5)
        press = lambda t: next(b for b in w.pages.widget(5).findChildren(QPushButton) if b.text() == t and b.parent() is not None).click()
        press("Sold")                                                              # the newest is on top
        self.qt.processEvents()
        self.assertEqual([d["status"] for d in self.c.shop], ["up", "sold"])
        self.assertIn("1 for sale, 1 sold", w.s_sum.text())
        self.stop(self.c)
        self.c = self.start()
        self.assertEqual([d["status"] for d in self.c.shop], ["up", "sold"])
        self.c.forget_deal(self.c.shop[1])
        self.assertEqual((len(self.c.shop), len(self.c.book.rows)), (1, 1))

    def test_a_broken_history_never_stops_a_verdict(self):
        for bad in ([{"key": "x"}], [{"nonsense": 1}], {"a": 1}, None):
            self.c.shop = bad
            with mock.patch("assay.app.log_error"):
                self.assertIsNotNone(self.c.evaluate(GOOD_AMULET))
        (Path(self.dir.name) / "shop.json").write_text("{broken", encoding="utf-8")
        self.stop(self.c)
        self.c = self.start()
        self.assertEqual(self.c.shop, [])
        self.assertIsNotNone(self.c.evaluate(GOOD_AMULET))

    def test_the_line_counts_time_and_gives_a_tip_after_a_day(self):
        r = self.c.engine.evaluate(BELT)
        rows, now = [], time.time()
        d = shop.put(rows, r, BELT, 20, now - 2 * 86400)
        self.assertEqual(shop.line(d, lambda x: f"{x:.0f} ex", 8, now), "In your shop for 20 ex, 2 days so far. Try about 10 ex.")
        self.assertNotIn("Try", shop.line(d, lambda x: f"{x:.0f} ex", 8, now - 1.5 * 86400))

    # -- search boxes of the window --------------------------------------------
    def seen(self):
        l = self.c.window.l_list
        return [l.item(i).data(Qt.UserRole + 1)[2] for i in range(l.count()) if not l.item(i).isHidden()]

    def test_ledger_search(self):
        w = self.c.window
        for t in (LIKE, JUNK_RING, GOOD_AMULET):
            self.c.evaluate(t)
        w.go(1)
        self.assertEqual(len(self.seen()), 3)
        w.l_find.setText("FIRE  buckle")                        # any case, any order, affixes too
        w.l_find.find.emit()
        self.assertEqual(self.seen(), ["Other Buckle"])
        self.assertIn("1 of 3", w.l_sum.text())
        self.c.evaluate(MID_CROSSBOW)                           # a new item does not undo the search
        self.assertEqual(self.seen(), ["Other Buckle"])
        w.l_find.setText("no such thing")
        w.l_find.find.emit()
        self.assertEqual(self.seen(), [])
        self.assertIn("No item matches", w.l_sum.text())
        QTest.keyClick(w.l_find, Qt.Key_Escape)
        w.l_find.find.emit()
        self.assertEqual(len(self.seen()), 4)
        self.assertIn("4 items checked", w.l_sum.text())

    def test_other_searches(self):
        w = self.c.window
        self.memorize(LIKE, 20)
        w.go(5)
        rows = lambda box: [x for i in range(box.count()) for x in [box.itemAt(i).widget()] if x and x.findChildren(QPushButton)]
        for find, n in (("", 1), ("plate cold", 1), ("sapphire", 0)):
            w.s_find.setText(find)
            w.fill_shop()
            self.assertEqual(len(rows(w.s_rows)), n, find)
        w.go(2)
        every = len(rows(w.t_lay))
        w.t_find.setText("spirit")
        w.fill_tiers()
        self.assertTrue(0 < len(rows(w.t_lay)) < every)
        w.t_find.setText("no such thing")
        w.fill_tiers()
        self.assertEqual(len(rows(w.t_lay)), 0)
        self.assertIn("Nothing matches", w.t_note.text())
        r = self.c.engine.evaluate(GOOD_AMULET)
        self.c._learn(r, 50, "sold", GOOD_AMULET)
        w.go(3)
        for find, n in (("", 1), (r.item.name, 1), ("did not sell", 0)):
            w.b_find.setText(find)
            w._fill_book()
            self.assertEqual(len(rows(w.m_book)), n, find)

    def test_wording_of_a_copy_with_ranges(self):
        t = wording('Item Class: Rings\nGold Ring\n{ Prefix Modifier "Stout" (Tier: 5) - Life }\n+69(60-79) to maximum Life')
        self.assertEqual(t, "Item Class: Rings Gold Ring +69 to maximum Life")
        self.assertTrue(hit("life ring 69", t))
        self.assertFalse(hit("prefix", t))
        self.assertFalse(hit("ring", "Hungering Longsword"))
        self.assertTrue(hit("sword +4", "Hungering Longsword +4 to Level of all Melee Skills"))
        self.assertTrue(hit("blood", "Mageblood", inside=True))
