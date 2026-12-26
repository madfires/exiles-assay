"""Find similar: what to enter in the game's market, the button on the popup, and the guide."""
import unittest
from unittest import mock

from assay import similar
from tests.test_assay import GOOD_AMULET, item
from tests import test_shop

GLOVES = item("Grand Bracers", 70, "Adds 12 to 19 Physical Damage to Attacks", "+107 to Evasion Rating", "+12 to maximum Life", "+19% to Fire Resistance", name="Rapture Nails").replace("Item Class: Belts", "Item Class: Gloves")
DEAR = item("Grand Bracers", 80, "Adds 12 to 19 Physical Damage to Attacks", "+107 to Evasion Rating", "+20% to Fire Resistance", name="Other Nails")
priced = lambda t, ask: t + f"\n--------\nNote: ~b/o {ask} exalted"


class Similar(unittest.TestCase):
    setUpClass = classmethod(test_shop.Shop.setUpClass.__func__)
    setUp, tearDown, start, stop = (getattr(test_shop.Shop, k) for k in ("setUp", "tearDown", "start", "stop"))

    def open(self, **kw):
        r = self.c.evaluate(GLOVES)
        self.assertTrue(self.c.find_similar(r, **kw))
        return r, self.c.guide

    def test_searches_for_what_counts_and_loosens_step_by_step(self):
        r = self.c.evaluate(GLOVES)
        x = similar.recipe(self.c.engine, r)
        self.assertEqual((x["type"], x["rarity"]), ("Gloves", "Rare"))
        names = [a["name"] for a in x["tries"][0]]
        self.assertIn("Adds # to # Physical Damage to Attacks", names)
        self.assertNotIn("# to maximum Life", names)                     # 12 life: nobody pays for it, and asking for it hides the like
        for a, b in zip(x["tries"], x["tries"][1:]):
            self.assertLessEqual({k["name"] for k in b}, {k["name"] for k in a})
            for k in b:
                self.assertLessEqual(k["least"], next(j["least"] for j in a if j["name"] == k["name"]))
        self.assertLess(next(a["least"] for a in x["tries"][0] if a["two"]), 15.5)

    def test_levels_are_never_loosened(self):
        r = self.c.evaluate(GOOD_AMULET)
        levels = [k["least"] for t in similar.recipe(self.c.engine, r)["tries"] for k in t if "Level of" in k["name"]]
        self.assertTrue(levels)
        self.assertEqual(set(levels), {3})

    def test_what_it_sells_for_is_never_left_out(self):
        """The best stat and skill levels stay in every search, whatever is scarce on that type."""
        for t, stay in ((item("Vile Robe", 80, "+41 to Spirit", "+33% to Cold Resistance", "+33% to Fire Resistance"), "# to Spirit"),
                        (GOOD_AMULET, "Level of")):
            for x in similar.recipe(self.c.engine, self.c.evaluate(t))["tries"]:
                self.assertTrue(any(stay in a["name"] for a in x), (stay, x))

    def test_defence_is_asked_for_at_20_quality(self):
        """As the market shows it: his boots have 412 armour, and the game fills in 494."""
        one = lambda q, armour: item("Totemic Greaves", 69, "20% increased Movement Speed", "+182 to Armour", "+16% to Cold Resistance", "+30% to Lightning Resistance", props=q + f"Armour: {armour} (augmented)")
        got = []
        for t in (one("", 412), one("Quality: +20% (augmented)\n", 494)):
            x = similar.recipe(self.c.engine, self.c.evaluate(t))
            got.append({a["name"]: a["least"] for a in x["tries"][0]})
        self.assertEqual(got[0], got[1])
        self.assertTrue(.8 * 494 < got[0]["Armour"] < 494, got)
        self.assertEqual(got[0]["#% increased Movement Speed"], 20)

    def test_bases_of_the_other_level_group_are_kept_out_and_explained(self):
        """The user's boots of 24 Dec 2026: a near twin on a level 70 base never counted for his level 61 base, and nothing said why."""
        boots = lambda base, name: item(base, 72, "20% increased Movement Speed", "+182 to Armour", "+16% to Cold Resistance", "+30% to Lightning Resistance", name=name, props="Armour: 412 (augmented)")
        r = self.c.evaluate(boots("Totemic Greaves", "Rune Track"))
        self.assertEqual(similar.recipe(self.c.engine, r)["level"], max(64, r.item.req or 0))
        self.assertEqual(similar.recipe(self.c.engine, self.c.engine.evaluate(boots("Ornate Greaves", "X")))["level"], 0)
        self.c.find_similar(r)
        self.assertIn("max", str(self.c.guide.pages[0]["rows"]))
        self.c.evaluate(priced(boots("Ornate Greaves", "Twin"), 10))
        self.assertIn("Does not count for your Rune Track: this base is from level 65", self.c.last.learn_line)
        self.c.evaluate(priced(boots("Totemic Greaves", "Like"), 10))
        self.assertIn("1 of 3", self.c.last.learn_line)

    def test_the_room_follows_the_item_type(self):
        """A stat that is worth more gets less room, and which one goes first is counted per type."""
        dear, plain = (dict(key="life", value=100.0, x=x, affix=1) for x in (6.0, 1.3))
        self.assertGreater(similar._least(dear, .35), similar._least(plain, .35))
        self.assertEqual(similar._least(dict(key="melee_lv", value=3.0, x=9.0, affix=1), .35), 3.0)
        r = self.c.evaluate(item("Plate Belt", 80, "+110 to maximum Life", "+33% to Fire Resistance", "+36% to Cold Resistance"))
        e, a = self.c.engine, [dict(key=k, value=v, x=2.0, affix=1) for k, v in (("cold", 36.0), ("fire", 33.0), ("life", 110.0))]
        want, keep, kind = [(x, x["value"] * .6) for x in a], e.reference.full, similar.lessons.kind(e, r.base)
        try:
            for gone, few in (("life", {"res0": 40, "res1": 40}), ("fire", {"res0": 40, "life": 120})):
                e.reference.full = {kind: [(few, 0, 0, None)] * 60}
                self.assertNotIn(gone, [x["key"] for x, _ in similar._drop(e, r, want)])
        finally:
            e.reference.full = keep

    def test_every_kind_of_gear_can_be_searched(self):
        e = self.c.engine
        for row in e.tier_list():
            t = item(row["base"], 80, *(f.text for f in row["affixes"]))
            r = e.evaluate(t)
            x = similar.recipe(e, r)
            if r.slot and r.contributions and row["combo"]["name"] != "Triple top defence":     # these texts have no Evasion Rating line
                self.assertTrue(x and x["type"] and x["tries"], row["combo"]["name"])

    def test_offered_only_when_unsure(self):
        r = self.c.evaluate(GLOVES)
        r.verdict, r.maybe, r.cheap, r.unseen, r.odd_type, r.price, r.trust, r.deal, r.learned = "market", False, "", False, False, 12.0, .5, None, None
        self.assertTrue(self.c._unsure(r))
        self.assertFalse(self.c._unsure(r, note=(5, "ex")))              # somebody's listing
        for k, v in (("trust", .9), ("deal", {"status": "up"}), ("learned", {"n": 3}), ("verdict", "skip"), ("verdict", "vendor")):
            with mock.patch.object(r, k, v):
                self.assertFalse(self.c._unsure(r), k)
        with mock.patch.object(r, "verdict", "vendor"), mock.patch.object(r, "maybe", True):
            self.assertTrue(self.c._unsure(r))                           # the quiet beep
        self.c.change({"similar": False})
        self.assertFalse(self.c._unsure(r))

    def test_offered_while_the_learned_listings_are_not_close(self):
        """The user's Onslaught Core of 24 Dec 2026: 9 listings of the day before, none close, had hidden the button."""
        r = self.c.evaluate(GLOVES)
        r.verdict, r.maybe, r.cheap, r.unseen, r.odd_type, r.price, r.trust, r.deal = "treasure", False, "", False, False, 600.0, .53, None
        for close, offered in ((0, True), (2, True), (3, False)):
            r.learned = {"n": 9, "close": close}
            self.assertEqual(self.c._unsure(r), offered, close)

    def test_says_when_a_listing_does_not_count_because_learning_is_off(self):
        hint = "Learning mode is off, so this does not count for your Rapture Nails."
        self.c.evaluate(priced(DEAR, 10))
        self.assertNotIn("Learning mode is off", self.c.last.learn_line)         # nothing is being priced
        r = self.c.evaluate(GLOVES)
        kept = len(self.c.lessons.batches)
        self.c.evaluate(priced(DEAR, 10))
        self.assertIn(hint, self.c.last.learn_line)
        self.assertEqual(len(self.c.lessons.batches), kept)                      # it only says so
        r.at -= 3600
        self.c.evaluate(priced(DEAR, 10))
        self.assertNotIn(hint, self.c.last.learn_line)                           # an hour later it is no longer about that item
        r.at += 3600
        self.c.set_learning(True)
        self.c.evaluate(priced(DEAR, 10))
        self.assertNotIn("Learning mode is off", self.c.last.learn_line)

    def test_the_button_turns_learning_on_for_this_item(self):
        r = self.c.evaluate(GLOVES)
        r.similar = True
        r.verdict = "market"
        o = self.c.overlay
        o.show_result(r)
        shown = [k for k, b in o.b.items() if not b.isHidden()]
        self.assertEqual(shown, ["similar", "trade", "details"])
        self.assertLessEqual(max(o.b[k].geometry().right() for k in shown), o.width() - 14)
        with mock.patch("webbrowser.open", side_effect=AssertionError):  # it stays in the game
            o.b["similar"].click()
        g = self.c.guide
        self.assertTrue(self.c.learning and g.isVisible())
        self.assertIn("0 of 3", g.line)
        self.assertEqual(self.c.lessons.batches, [])
        self.c.evaluate(priced(DEAR, 1))
        self.assertIn("1 of 3", g.line)
        self.assertIn("Rapture Nails", self.c.last.learn_line)

    def test_one_step_per_page_and_the_steps_can_be_hidden_and_come_back(self):
        r, g = self.open()
        n = len(g.pages)
        self.assertGreaterEqual(n, 4)
        self.assertFalse(g.back.isVisibleTo(g))
        for i in range(n):
            self.assertEqual(g.at, i)
            for t in (0, 1, 2, 3.5):                                      # the cursor stays in the picture
                x, y, _ = g.cursor(t)
                pic, k = g._picture(g.pages[i]["art"])
                self.assertTrue(0 <= x * k <= pic.width() and 0 <= y * k <= pic.height())
            g.grab()
            g.next.click()
        self.assertFalse(g.isVisible())                                   # Done
        self.c.find_similar(r)
        g.never.click()
        self.assertFalse(self.c.settings["guide"])
        self.assertEqual(self.c._load("settings.json", {})["guide"], False)
        g.hide()
        self.c.find_similar(r)
        self.assertEqual((g.short, len(g.pages)), (True, 1))              # only what to enter
        g.steps.click()
        self.assertEqual(len(g.pages), n)
        self.c.window.go(6)
        self.c.window.m_guide.click()
        self.assertTrue(self.c.settings["guide"])
        self.c.window._replay()
        self.assertFalse(g.short)

    def test_nothing_to_show_without_an_item(self):
        self.assertFalse(self.c.find_similar())
        self.c.window._replay()
        self.assertFalse(self.c.guide.isVisible())
        self.assertFalse(self.c.learning)

    def test_white_items_are_searched_by_name_and_level(self):
        t = item("Grand Bracers", 82).replace("Rarity: Rare", "Rarity: Normal")
        x = similar.recipe(self.c.engine, self.c.engine.evaluate(t))
        if x:
            self.assertEqual((x["base"], x["tries"]), ("Grand Bracers", []))
            self.c.guide.open("Grand Bracers", x)
            while self.c.guide.isVisible():
                self.c.guide.grab()
                self.c.guide.turn(1)


if __name__ == "__main__":
    unittest.main()
