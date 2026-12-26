"""Learning mode with the real controller: off by default, closely similar items only, and everything can be taken back."""
import json
import math
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication, QPushButton

from assay import lessons, shop, theme
from assay.app import Controller
from assay.lessons import DAYS, Lessons
from tests.test_assay import GOOD_AMULET, JUNK_RING, MID_CROSSBOW, item, page

MODS = ("+{0} to maximum Life", "+{1}% to Fire Resistance", "+{1}% to Cold Resistance")
MINE = item("Plate Belt", 80, *(m.format(110, 34) for m in MODS), name="Mine")
WEAK = item("Plate Belt", 80, *(m.format(60, 12) for m in MODS), name="Weak")
STRONG = item("Plate Belt", 80, *(m.format(140, 45) for m in MODS), name="Strong")
OTHERS = (WEAK, GOOD_AMULET, JUNK_RING, MID_CROSSBOW, item("Ruby Ring", 80, "+110 to maximum Life", "+34% to Fire Resistance", "+34% to Cold Resistance", name="Ring"))


def belts(asks, name="Belt", life=108, res=34):
    return page([(f"{name} {i}", "Plate Belt", 80, [m.format(life + i % 5, res + i % 3) for m in MODS], f"{x} Exalted") for i, x in enumerate(asks)], 1)


class Learning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        theme.load_fonts()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.c = self.start()
        self.before = self.price(MINE)
        self.others = [self.price(t) for t in OTHERS]

    def tearDown(self):
        self.stop()
        self.dir.cleanup()

    def start(self):
        c = Controller(self.qt, home=Path(self.dir.name), network=False)
        c.clock.stop()
        c.clip.dataChanged.disconnect()
        c.sounds.play = c.sounds.warm = lambda *_, **__: None
        return c

    def stop(self):
        self.c.overlay.hide()
        self.c.window.close()

    def price(self, text):
        return self.c.engine.evaluate(text).price

    def copy(self, ask, n, life=110, res=34):
        self.c.evaluate(item("Plate Belt", 80, *(m.format(life, res) for m in MODS), name=f"Copy {n}") + f"\n--------\nNote: ~b/o {ask} exalted")

    def same_elsewhere(self):
        self.assertEqual([self.price(t) for t in OTHERS], self.others)

    def test_off_means_off(self):
        self.assertFalse(self.c.learning)
        self.c.read_page(belts(range(200, 230)))
        for i in range(5):
            self.copy(.5, i)
        self.assertEqual((self.price(MINE), self.c.lessons.batches), (self.before, []))
        self.same_elsewhere()

    def test_a_page_moves_similar_items_both_ways_and_nothing_else(self):
        self.c.set_learning(True)
        for asks, low, high in ((range(200, 230), 80, 202), ([2] * 5 + list(range(3, 28)), 1.9, 3)):      # a raise goes part of the way
            self.c.read_page(belts(asks))
            r = self.c.engine.evaluate(MINE)
            self.assertTrue(low <= r.price <= high, r.price)
            self.assertEqual((r.source, r.learned["was"]), ("lessons", self.before))
            self.assertGreater(self.price(STRONG), r.price)                         # better than everything on the page
            self.same_elsewhere()
            self.c.read_page(belts(asks))                                           # the same page again changes nothing
            self.assertEqual((self.price(MINE), len(self.c.lessons.batches)), (r.price, 1))

    def test_single_copies(self):
        self.c.set_learning(True)
        for i in range(8):
            self.copy(900, i)
        self.assertLessEqual(self.price(MINE), lessons.MOST_UP * self.before + .01)  # that is as far as dear copies raise it
        self.c.forget_lesson()
        low = self.before / 4
        self.copy(low, 20)
        self.copy(low, 21)
        for _ in range(10):
            self.copy(low, 21)                                                      # the same item ten times is one item
        self.assertEqual(self.price(MINE), self.before)                             # two are not enough
        self.copy(low, 22)
        self.assertAlmostEqual(self.price(MINE), low, delta=.02 * low + .06)
        self.same_elsewhere()

    def test_a_page_out_of_order_or_short_counts_as_single_copies(self):
        self.c.set_learning(True)
        for asks in ([900, 200] * 15, [500] * 5):
            self.c.read_page(belts(asks))
            self.assertLessEqual(self.price(MINE), lessons.MOST_UP * self.before + .01)
            self.c.forget_lesson()

    def test_the_newest_page_decides(self):
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230), "New"))
        alone = self.price(MINE)
        self.c.forget_lesson()
        self.c.read_page(belts(range(40, 70)))
        cheap = self.price(MINE)
        self.c.lessons.batches[0]["ts"] -= 86400
        self.c.read_page(belts(range(200, 230), "New"))
        self.assertAlmostEqual(self.price(MINE), alone, delta=.02 * alone)          # the old page has no say any more
        self.assertGreater(self.price(MINE), 3 * cheap)                             # the market went up

    def test_a_confirmed_sale_counts_before_lessons(self):
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230)))
        r = self.c.engine.evaluate(MINE)
        self.c._learn(r, 30, "sold")
        r = self.c.engine.evaluate(MINE)
        self.assertEqual((r.source, r.learned), ("reference", None))
        self.assertLess(r.price, 60)

    def test_your_own_shop_teaches_nothing(self):
        self.c.set_learning(True)
        for i in range(4):
            t = item("Plate Belt", 80, *(m.format(110, 34) for m in MODS), name=f"Copy {i}")
            shop.put(self.c.shop, self.c.engine.evaluate(t), t, 1)
            self.copy(1, i)
        self.assertEqual((self.c.lessons.batches, self.price(MINE)), ([], self.before))

    def test_undo_restart_and_age(self):
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230)))
        learned = self.price(MINE)
        self.stop()
        self.c = self.start()
        self.assertFalse(self.c.learning)                                           # off again after a start
        self.assertEqual(self.price(MINE), learned)                                 # what it learned stays
        b = self.c.lessons.batches[0]
        now = b["ts"]
        b["ts"] = time.time() - (DAYS + 1) * 86400
        self.assertEqual(self.price(MINE), learned)                                 # also when it is older than a week
        self.assertIn(f"{DAYS + 1} days old", self.c._learned_line(self.c.engine.evaluate(MINE)))
        b["ts"] = now
        self.c.window.go(6)
        self.c.forget_lesson(b["id"])                                               # or removed
        self.assertEqual((self.price(MINE), self.c.lessons.batches), (self.before, []))

    def test_newer_copies_come_first(self):
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230)))
        dear = self.price(MINE)
        self.c.lessons.batches[0]["ts"] -= (DAYS + 1) * 86400
        self.c.read_page(belts(range(20, 50)))
        self.assertLess(self.price(MINE), dear)
        self.assertNotIn("days old", self.c._learned_line(self.c.engine.evaluate(MINE)))

    def test_an_update_and_another_league_keep_what_was_copied(self):
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230)))
        learned, p = self.price(MINE), self.c.lessons.path
        d = json.loads(p.read_text(encoding="utf-8"))
        n = len(d["batches"][0]["rows"])
        for r in d["batches"][0]["rows"]:
            r["app"], r["stats"] = 1.0, {}                                          # what an older version made of them
        league = self.c.lessons.league
        d["batches"][0]["version"] = f"0.1|{league}"
        p.write_text(json.dumps(d), encoding="utf-8")
        new = Lessons(p, f"9.9|{league}")
        new.renew(self.c.engine)
        self.assertEqual([len(b["rows"]) for b in new.batches], [n])
        self.c.lessons = self.c.engine.lessons = new
        self.assertAlmostEqual(self.price(MINE), learned, delta=.01)                # worked out anew
        other = Lessons(p, "9.9|Another League")
        self.assertEqual(other.batches, [])
        other.add_uniques([], "x")
        other.save()
        self.assertEqual(len(Lessons(p, f"9.9|{league}").batches), 1)               # still there

    def test_a_file_of_an_older_app_is_kept(self):
        p = Path(self.dir.name) / "old.json"
        row = dict(key="a|b|c", kind="belt||False", stats={"life": 100.0}, ask=20.0, fixed=False, app=5.0)
        p.write_text(json.dumps(dict(version="1.24.0|L", batches=[dict(id="a", ts=time.time(), title="t", page=False, rows=[row])])))
        new = Lessons(p, "9.9|L")
        new.renew(self.c.engine)
        self.assertEqual(new.batches[0]["rows"], [row])

    def test_broken_files_are_ignored(self):
        p = Path(self.dir.name) / "lessons.json"
        p.write_text(json.dumps(dict(version="0.1|x", batches=[dict(id="a", ts=time.time(), title="", page=True, rows=[1])])))
        self.assertEqual(Lessons(p, "1|x").batches, [])
        for text in ("{", "[]", '{"version": "1"}', '{"version": "1", "batches": [{}]}'):
            p.write_text(text)
            self.assertEqual(Lessons(p, "1").batches, [])

    def test_the_card_says_what_was_learned(self):
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230)))
        self.c.evaluate(MINE)
        self.assertIn("similar listings you copied. Without them:", self.c.last.learn_line)
        self.copy(20, 50)
        self.assertIn("Your Mine: ", self.c.last.learn_line)                        # about the item being priced, not about this listing


    # -- uniques, extra stats, and what the popup says ---------------------------------
    TUSK = "Item Class: One Hand Swords\nRarity: Unique\nGreentusk\nSanctuary Sword\n--------\nItem Level: {}\n--------\nAdds {} to 20 Physical Damage\n15% increased Attack Speed{}\n--------\nNote: ~b/o {} chaos"

    def tusk(self, n, chaos, extra=""):
        self.c.engine.uniques = {"greentusk": [dict(name="Greentusk", base="Sanctuary Sword", div=.036, count=9, corrupted=False, variant=None)]}
        return self.c.evaluate(self.TUSK.format(81, n, extra, chaos))

    def test_uniques_learn_from_the_same_unique(self):
        """Reported by the user on 23 Dec 2026: copies of Greentusk at 6 to 10 chaos changed nothing."""
        was = self.tusk(8, 6).price
        self.assertEqual(self.c.lessons.batches, [])                                # the mode is off
        self.c.set_learning(True)
        for _ in range(5):
            r = self.tusk(8, 6)                                                     # spam counts once
        self.assertEqual((r.price, r.learned), (was, None))
        self.assertIn("1 of 3", r.learn_line)
        self.assertIn("2 of 3", self.tusk(9, 7).learn_line)
        r = self.tusk(10, 9)
        self.assertAlmostEqual(r.price, 9 * self.c.engine.chaos, delta=.01)         # at once, and the third cheapest
        self.assertEqual((r.source, r.learned["was"], r.learned["n"]), ("lessons", was, 3))
        self.assertIn("times the poe.ninja price", " ".join(r.reasons))
        self.assertAlmostEqual(self.tusk(11, 500).price, 9 * self.c.engine.chaos, delta=.01)       # a dear one changes nothing
        self.assertAlmostEqual(self.tusk(12, 1).price, 7 * self.c.engine.chaos, delta=.01)         # a cheap one does
        self.assertIsNone(self.c.engine.evaluate(self.TUSK.format(81, 8, "\nCorrupted", 6).replace("Speed\nCorrupted", "Speed\n--------\nCorrupted")).learned)
        self.same_elsewhere()

    def test_your_own_unique_teaches_nothing(self):
        self.c.set_learning(True)
        for i in range(3):
            r = self.tusk(8 + i, 6 + i)
        self.assertTrue(r.learned)
        self.c._put(r, 50)
        self.assertIsNone(self.tusk(10, 8).learned)
        self.assertIn("skips your own", self.c.last.learn_line)

    def test_a_page_of_a_unique(self):
        self.tusk(8, 6)
        mods = ["Adds 12 to 20 Physical Damage", "15% increased Attack Speed"]
        text = page([("Greentusk", "Sanctuary Sword", 80, mods, f"{x} Chaos") for x in range(4, 20)], 1)
        self.c.read_page(text)
        self.assertEqual(self.c.lessons.batches, [])
        self.assertIn("learning mode is off", self.c.window.status.text())
        self.c.set_learning(True)
        self.c.read_page(text)
        self.assertAlmostEqual(self.c.last.price, 6 * self.c.engine.chaos, delta=.01)

    def test_better_listings(self):
        self.c.set_learning(True)
        extra = MODS + ("+27% to Chaos Resistance",)                                 # a stat that counts
        text = lambda ask: page([(f"Extra {i}", "Plate Belt", 80, [m.format(110 + i % 3, 34) for m in extra], f"{ask + i} Exalted") for i in range(20)], 1)
        self.c.read_page(text(900))
        self.assertGreaterEqual(self.price(MINE), self.before)                      # dear ones with one stat more are no reason to go down
        self.assertLess(self.price(MINE), 100)                                      # and no reason to ask as much
        self.c.forget_lesson()
        for i in range(8):
            self.copy(900, i, life=150, res=45)
        self.assertGreaterEqual(self.price(MINE), self.before)
        self.c.forget_lesson()
        for i in range(3):                                                          # far better ones for next to nothing
            self.copy(.5, i, life=150, res=45)
        self.assertLessEqual(self.price(MINE), 1)
        self.same_elsewhere()

    def test_corrupted_listings_say_nothing_about_clean_items(self):
        self.c.set_learning(True)
        for i in range(4):
            self.c.evaluate(item("Plate Belt", 80, *(m.format(110, 34) for m in MODS), name=f"Copy {i}") + "\n--------\nCorrupted\n--------\nNote: ~b/o 0.5 exalted")
        self.assertTrue(self.c.last.item.corrupted)
        self.assertEqual(self.price(MINE), self.before)
        self.assertLessEqual(self.price(MINE + "\n--------\nCorrupted"), 1)

    def test_the_popup_says_why_it_learned_nothing(self):
        self.c.set_learning(True)
        self.c.evaluate(MINE + "\n--------\nNote: ~b/o 5 exalted")
        self.assertIn("1 rare belts so far", self.c.last.learn_line)
        self.assertIn("Learning mode compares:", " ".join(self.c.last.reasons))

    def test_white_items(self):
        """Toxic Quivers of item level 60 to 80 asked 1 regal on 23 Dec 2026, the app said 9 ex."""
        white = lambda lv, note="", base="Fire Quiver": f"Item Class: Quivers\nRarity: Normal\n{base}\n--------\nItem Level: {lv}" + (f"\n--------\nNote: ~b/o {note}" if note else "")
        price = lambda t: self.c.engine.evaluate(t).price
        before = price(white(82)), price(white(67))
        self.assertGreater(before[0], 3)
        self.c.set_learning(True)
        for lv in (60, 61, 62):
            self.c.evaluate(white(lv, "40 exalted"))
        self.assertAlmostEqual(price(white(67)), 40, delta=.1)                      # the same step, so they set the price
        self.assertAlmostEqual(price(white(82)), 40, delta=.1)                      # a better one is worth at least that
        for lv, ask in ((82, "1 exalted"), (83, "2 exalted"), (82, "1 regal")):
            r = self.c.evaluate(white(lv, ask))
        self.assertAlmostEqual(price(white(82)), 2, delta=.01)
        self.assertAlmostEqual(price(white(67)), 2, delta=.01)                      # a better one is cheaper
        self.assertIn("white listings you copied", self.c.evaluate(white(82)).learn_line)
        self.assertEqual(price(white(67, base="Toxic Quiver")), price(white(66, base="Toxic Quiver")))
        self.assertIsNone(self.c.engine.evaluate(white(67, base="Toxic Quiver")).learned)
        self.c.forget_lesson()
        self.assertEqual((price(white(82)), price(white(67))), before)

    def test_blue_items(self):
        blue = lambda lv, ele, note="": f"Item Class: One Hand Swords\nRarity: Magic\nEmpowering Mortuary Sword of Battle\n--------\nItem Level: 70\n--------\n{ele}% increased Elemental Damage with Attacks\n+{lv} to Level of all Melee Skills" + (f"\n--------\nNote: ~b/o {note} exalted" if note else "")
        price = lambda t: self.c.engine.evaluate(t).price
        before = price(blue(3, 56))
        self.assertGreater(before, 2)
        self.c.set_learning(True)
        self.c.evaluate(blue(2, 60, 1)), self.c.evaluate(blue(2, 61, 1)), self.c.evaluate(blue(2, 62, 1))
        self.assertEqual(price(blue(3, 56)), before)                                # one level less says nothing
        self.c.evaluate(blue(3, 56))
        self.assertIn("1 of 3 listings", self.c.evaluate(blue(3, 57, 1)).learn_line)
        self.assertIn("too different", self.c.evaluate(blue(2, 63, 1)).learn_line)
        self.c.evaluate(blue(3, 58, 1)), self.c.evaluate(blue(3, 59, 1))
        self.assertAlmostEqual(price(blue(3, 56)), 1)
        self.c.forget_lesson()
        for ele in (57, 58, 59):
            self.c.evaluate(blue(3, ele, 500))
        self.assertAlmostEqual(price(blue(3, 56)), 500, delta=1)                    # nobody looked this kind up, so listings know better
        self.assertEqual(price(blue(2, 56)), price(blue(2, 56)))
        self.assertLess(price(blue(2, 56)), 5)

    def test_the_count_belongs_to_your_item(self):
        """Reported by the user on 24 Dec 2026: with every other listing the count started over, and it took three of the same to learn a price."""
        bow = lambda base, first="", note="": f"Item Class: Bows\nRarity: Magic\n{first and 'Discharging '}{base} of Shards\n--------\nItem Level: 79\n--------\n{first and first + chr(10)}Bow Attacks have +137% Surpassing chance to fire an additional Projectile" + (f"\n--------\nNote: ~b/o {note} exalted" if note else "")
        flat = "Adds 4 to {} Lightning Damage"
        self.c.set_learning(True)
        self.c.evaluate(bow("Tribal Bow", flat.format(128)))
        said = [self.c.evaluate(x).learn_line for x in (bow("Tribal Bow", "", 5), bow("Chieftain Bow", "", 6), bow("Chieftain Bow", flat.format(127), 9), bow("Tribal Bow", flat.format(20), 8))]
        for text, n in zip(said, ("1 of 3", "2 of 3", "from 3", "from 4")):         # none is the same as another, and three are plainer
            self.assertIn("our Discharging Tribal Bow of Shards: ", text)
            self.assertIn(n, text)
        self.assertGreaterEqual(self.price(bow("Tribal Bow", flat.format(128))), 5)
        self.assertIn("Had this one already", self.c.evaluate(bow("Tribal Bow", "", 5)).learn_line)
        self.c.evaluate(MINE)                                                       # something else in between
        self.assertIn("from 5", self.c.evaluate(bow("Tribal Bow", "", 7)).learn_line)
        self.assertEqual(self.c.progress()[0][1], True)
        self.assertIn("alch is worth", self.c.evaluate(bow("Tribal Bow", "", 1).replace("exalted", "alch")).learn_line)

    def test_copies_of_a_unique_add_up_over_days(self):
        """The copies of one day are one batch, and three in one batch were needed: past midnight the count began at one."""
        self.c.set_learning(True)
        self.tusk(8, 6), self.tusk(9, 7)
        for b in self.c.lessons.batches:
            b.update(id="yesterday", ts=b["ts"] - 86400)
        r = self.tusk(10, 9)
        self.assertEqual((r.learned["n"], round(r.price / self.c.engine.chaos, 2)), (3, 9))

    def test_the_learning_page_and_the_tips(self):
        w = self.c.window
        w.go(6)
        self.assertIn("is off", w.m_state.text())
        self.c.set_learning(True)
        self.assertIn("is on", w.m_state.text())
        self.assertEqual(w.m_learn.text(), "Turn off")
        self.tusk(8, 6)
        self.assertEqual(w.m_lessons.count(), 1)                                    # shown at once
        for b in self.c.overlay.b.values():
            self.assertTrue(b.toolTip())
        for t in ("Search trade", "Record price", "Evaluate", "Clear ledger", "Refresh prices", "Turn off", "Remove"):
            got = [b for b in w.findChildren(QPushButton) if b.text() == t]
            self.assertTrue(got and all(b.toolTip() for b in got), t)


    def test_one_odd_listing_and_few_copies(self):
        self.c.set_learning(True)
        self.copy(.1, 0)
        self.copy(.1, 1)
        self.assertEqual(self.price(MINE), self.before)                             # two say nothing
        self.c.forget_lesson()
        for i, ask in enumerate((1, 11, 12, 11, 13)):
            self.copy(ask, i)
        self.assertGreater(self.price(MINE), self.before / 2)                       # one joke among fair ones
        self.assertEqual(self.c.engine.evaluate(MINE).learned["n"], 5)

    def test_clues_lower_no_further_than_two_exalted(self):
        """Only three better listings may take a price to 1 ex. Asked for on 22 Dec 2026: 10 ex must not be called 1 ex."""
        near = [(0.0, 3.0, .05, False, False, True)] * 9
        self.assertGreaterEqual(lessons.settle(20, near), lessons.FLOOR)
        self.assertAlmostEqual(lessons.settle(4, near), lessons.FLOOR)
        self.assertFalse(lessons.proven(2, near))
        better = [c[:3] + (True,) + c[4:] for c in near]
        self.assertAlmostEqual(lessons.settle(20, better), 1)
        self.assertTrue(lessons.proven(1, better))

    # -- what the app knows already is not thrown away (26 Dec 2026) -----------------------
    def aged(self, days):
        """As if the collected listings were that old. Without this the tests would change by themselves a week from now."""
        self.c.engine.reference.at = time.time() - days * 86400

    def test_weak_evidence_moves_a_price_only_part_of_the_way(self):
        part, clue = Lessons.part, lambda gap, better=False, close=False: (3.0, 1.0, gap, better, False, close)
        self.assertEqual(part(9, [clue(.1)] * 5, 0), 1)                             # the app knows nothing close itself
        self.assertEqual(part(9, [clue(.1)] * 5, 3), lessons.PART)                  # it does, and the copies are not close
        self.assertEqual(part(9, [clue(.1, close=True)] * 3, 9), 1)                 # three close ones count in full
        self.assertEqual(part(99, [clue(.1, better=True)] * 3, 9), 1)               # and so do three better ones that ask less
        self.assertEqual(part(9, [clue(.3)] * 9, 0), lessons.PART)                  # nothing like it among the copies

    def test_copies_of_another_sort_hardly_move_a_rare_the_app_knows(self):
        L, near = self.c.lessons, [(math.log(300), math.log(10), .2, False, False, False)] * 12
        L.rows = lambda *_, **__: (near, False)
        e, r = self.c.engine, self.c.engine.evaluate(MINE)
        all_, some = lessons.settle(10, near), L.look(e, r.base, r.affixes, r.item, 10, 5)["price"]
        self.assertGreater(all_, 11)
        self.assertAlmostEqual(some, 10 * (all_ / 10) ** lessons.PART, delta=.01)
        odds = L.chance(10, .2)
        L.share = 1.0
        self.assertLess(abs(odds - .2), abs(L.chance(10, .2) - .2) + 1e-9)          # the chance of 10 ex goes the same share of the way

    SPEAR = "Item Class: Spears\nRarity: Magic\nMerciless Winged Spear\n--------\nItem Level: 82\n--------\n{}% increased Physical Damage"

    def spears(self, *asks):
        for i, ask in enumerate(asks):
            self.c.evaluate(self.SPEAR.format(150 + i % 5) + f"\n--------\nNote: ~b/o {ask} exalted")

    def test_blue_copies_join_the_collected_listings(self):
        """Three copies out of a hundred are a random pick of the asks. Of kinds the app had collected they put 30% more than 2x too high,
        and 37% of the cheap ones beeped."""
        mine = self.SPEAR.format(150)
        self.aged(0)
        before = self.c.engine.evaluate(mine)
        self.assertEqual((before.source, before.verdict), ("listings", "vendor"))
        self.c.set_learning(True)
        self.spears(40, 60, 90)
        r = self.c.engine.evaluate(mine)
        self.assertEqual((r.verdict, r.price < 2 * max(1, before.price)), ("vendor", True))
        self.aged(DAYS + 1)                                                         # an old collection: now the copies know better
        self.assertGreater(self.c.engine.evaluate(mine).price, 5)
        self.c.forget_lesson()
        self.assertEqual(self.c.engine.evaluate(mine).price, before.price)

    def test_cheaper_blue_copies_still_lower_the_price(self):
        sword = "Item Class: Two Hand Swords\nRarity: Magic\nMerciless Ancestral Sword\n--------\nItem Level: 82\n--------\n{}% increased Physical Damage"
        self.aged(0)
        before = self.price(sword.format(140))
        self.assertGreater(before, 60)
        self.c.set_learning(True)
        for i in range(12):
            self.c.evaluate(sword.format(141 + i % 9) + f"\n--------\nNote: ~b/o {5 + i / 10} exalted")
        self.assertLess(self.price(sword.format(140)), before / 2)

    def test_a_known_white_base_goes_to_the_cheapest_copy(self):
        ring = lambda note="": "Item Class: Rings\nRarity: Normal\nGold Ring\n--------\nItem Level: 82" + (f"\n--------\nNote: ~b/o {note} exalted" if note else "")
        self.aged(0)
        before = self.price(ring())
        self.c.set_learning(True)
        for x in (2, 4, 9):
            self.c.evaluate(ring(round(before * x)))
        self.assertAlmostEqual(self.price(ring()), round(before * 2), delta=1)      # it was 4 times the price
        self.aged(DAYS + 1)
        self.assertAlmostEqual(self.price(ring()), round(before * 4), delta=1)

    def test_a_price_of_nothing_is_no_price(self):
        self.c.set_learning(True)
        for i in range(4):
            self.copy(0, i)
        self.assertEqual((self.c.lessons.batches, self.price(MINE)), ([], self.before))
        self.assertNotIn("does not know what", self.c.last.learn_line)

    def test_a_damaged_file_is_kept_aside(self):
        home = Path(self.dir.name)
        self.stop()
        for name in ("lessons", "shop", "prices"):
            (home / f"{name}.json").write_text('{"half a fi', encoding="utf-8")
        self.c = self.start()
        for name in ("lessons", "shop", "prices"):
            self.assertEqual((home / f"{name}.broken.json").read_text(encoding="utf-8"), '{"half a fi')

    def test_a_long_list_is_renewed_bit_by_bit(self):
        """A full list takes half a minute after an update, and the app stood still for that long."""
        self.c.set_learning(True)
        self.c.read_page(belts(range(200, 230)))
        learned, league = self.price(MINE), self.c.lessons.league
        new = Lessons(self.c.lessons.path, f"9.9|{league}")
        new.batches[0]["rows"] = [dict(r, app=1.0, stats={}) for r in new.batches[0]["rows"]]
        self.assertTrue(new.renew(self.c.engine, 1e-9))                             # no time: more to do, and nothing is lost
        n, turns = len(new.batches[0]["rows"]), 1
        self.c.lessons = self.c.engine.lessons = new
        self.copy(210, 7)                                                           # a copy in between, on another day's list
        while new.renew(self.c.engine, .02) and turns < 500:
            turns += 1
        self.assertGreater(turns, 2)
        self.assertEqual({b["version"] for b in new.batches}, {f"9.9|{league}"})
        self.assertEqual(sum(len(b["rows"]) for b in new.batches), n + 1)
        again = Lessons(new.path, f"9.9|{league}")
        self.assertEqual([[r["key"] for r in b["rows"]] for b in again.batches], [[r["key"] for r in b["rows"]] for b in new.batches])
        self.c.forget_lesson(next(b["id"] for b in new.batches if len(b["rows"]) == 1))
        self.assertAlmostEqual(self.price(MINE), learned, delta=.01)


if __name__ == "__main__":
    unittest.main()
