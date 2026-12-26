"""The hourly prices: what feed.py leaves on GitHub is what the app reads. A small server on this PC stands in for GitHub, the tests never go online."""
import http.server
import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from assay import feed, market
from assay.market import Market, MarketError, feed_name

REPO, LEAGUE = "someone/some-app", "HC Some League"
CORE = {"primary": "divine", "rates": {"exalted": 300.0, "chaos": 25.0}}


def ninja(self, path, **k):
    """poe.ninja's answers."""
    if "exchange" in path:
        return {"core": CORE, "items": [{"id": "g", "name": "Greater Exalted Orb"}], "lines": [{"id": "g", "primaryValue": .02}]}
    return {"core": CORE, "lines": [{"name": "Headhunter", "baseType": "Heavy Belt", "primaryValue": 360, "listingCount": 3}] if k["type"] == "UniqueAccessories" else []}


class GitHub(http.server.BaseHTTPRequestHandler):
    folder, asked, status = None, [], None

    def do_GET(self):
        GitHub.asked.append((self.path, dict(self.headers)))
        f = Path(GitHub.folder) / self.path.rsplit("/", 1)[1]
        body = f.read_bytes() if f.exists() else b"404: Not Found"
        tag = f'"{hash(body)}"'
        code = GitHub.status or (404 if not f.exists() else 304 if self.headers.get("If-None-Match") == tag else 200)
        self.send_response(code)
        self.send_header("ETag", tag)
        self.end_headers()
        if code != 304:
            self.wfile.write(body)

    def log_message(self, *_):
        pass


class Feed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        a, b = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(a.cleanup), self.addCleanup(b.cleanup)
        self.pub, self.home = Path(a.name), Path(b.name)
        GitHub.folder, GitHub.asked, GitHub.status = self.pub, [], None
        real, here, raw = urllib.request.urlopen, f"http://127.0.0.1:{self.server.server_port}", "https://raw.githubusercontent.com"

        def urlopen(r, timeout):
            self.assertTrue(r.full_url.startswith(raw + f"/{REPO}/prices/"), r.full_url)          # above all: never poe.ninja
            return real(urllib.request.Request(r.full_url.replace(raw, here), headers=dict(r.header_items())), timeout=5)
        for p in (mock.patch.object(market.urllib.request, "urlopen", urlopen), mock.patch.object(market.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def publish(self, league=LEAGUE):
        with mock.patch.object(Market, "_get", ninja):
            return feed.update(self.pub, league)

    def app(self):
        return Market(self.home, LEAGUE, repo=REPO)

    def test_the_app_gets_what_github_got_from_poe_ninja(self):
        self.assertEqual(self.publish(), "")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(Market, "_get", ninja):
            direct = Market(Path(d), LEAGUE, repo="")
            direct.refresh()
        m = self.app()
        m.refresh()
        self.assertEqual((m.rates, m.unique_index(), m.state["costs"]), (direct.rates, direct.unique_index(), direct.state["costs"]))
        self.assertEqual((m.rates, m.unique_index()["headhunter"][0]["div"], m.state["costs"]), ({"ex": 300.0, "chaos": 25.0}, 360, {"Greater Exalted Orb": 6.0}))
        path, head = GitHub.asked[0]
        self.assertEqual((path, len(GitHub.asked)), (f"/{REPO}/prices/hc-some-league.json", 1))
        self.assertTrue(head["User-Agent"].startswith("ExilesAssay/"))
        self.assertEqual(self.app().rates, m.rates)                       # saved

    def test_unchanged_prices_are_not_sent_again(self):
        self.publish()
        m = self.app()
        m.refresh()
        m = self.app()
        m.refresh()
        self.assertIn("If-None-Match", GitHub.asked[1][1])
        self.assertEqual((m.rates["ex"], len(m.state["history"])), (300.0, 1))

    def test_old_prices_show_their_age_and_are_not_asked_for_every_minute(self):
        self.publish()
        f = self.pub / "hc-some-league.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        d["at"] = time.time() - 5 * 3600
        f.write_text(json.dumps(d), encoding="utf-8")
        m = self.app()
        self.assertTrue(m.due())
        m.refresh()
        self.assertAlmostEqual(m.age / 3600, 5, places=1)
        self.assertEqual((m.due(), m.due(True), self.app().due()), (False, False, False))

    def test_a_bad_file_changes_nothing(self):
        self.publish()
        m, f = self.app(), self.pub / "hc-some-league.json"
        m.refresh()
        good, was = f.read_text(encoding="utf-8"), json.dumps(m.state["uniques"])
        for a, b in ((good, "<html>"), (good, "[]"), (good, "{}"), ('"ex":300.0', '"ex":0'), ('"ex":300.0', '"ex":NaN'), ('"ex":300.0', '"ex":"300"'), ('"HC Some League"', '"Standard"'), ('"div":360.0', '"div":null')):
            self.assertIn(a, good)
            f.write_text(good.replace(a, b), encoding="utf-8")
            if "div" in b:                                                 # one bad row is left out, the rest counts
                m.refresh()
                self.assertEqual((m.unique_index(), m.rates["ex"]), ({}, 300.0))
                continue
            with self.assertRaises(MarketError, msg=b):
                m.refresh()
            self.assertEqual((m.rates["ex"], json.dumps(m.state["uniques"])), (300.0, was))

    def test_what_it_says_when_github_does_not_help(self):
        m = self.app()
        with self.assertRaisesRegex(MarketError, "no live prices for 'HC Some League'"):
            m.refresh()
        for code, text in ((429, "pause"), (500, "error 500")):
            GitHub.status = code
            with self.assertRaisesRegex(MarketError, text):
                m.refresh()
        with mock.patch.object(market.urllib.request, "urlopen", side_effect=OSError), self.assertRaisesRegex(MarketError, "Could not reach GitHub"):
            m.refresh()
        self.assertIsNone(m.rates)

    def test_the_old_file_stays_when_poe_ninja_is_away(self):
        self.publish(feed.LEAGUES[0])
        f = self.pub / (feed_name(feed.LEAGUES[0]) + ".json")
        old = f.read_bytes()

        def away(self, path, **k):
            raise MarketError("away")
        with mock.patch.object(Market, "_get", away):
            self.assertEqual(feed.update(self.pub, feed.LEAGUES[0]), "away")
            with mock.patch("builtins.print"):
                self.assertFalse(feed.main(self.pub))                     # a fresh file: no mail to the owner
                self.assertEqual((f.read_bytes(), len(list(self.pub.iterdir()))), (old, 1))
                for hours, mail in ((23, False), (25, True), (30, False)):
                    f.write_text(json.dumps({"at": time.time() - hours * 3600, "league": feed.LEAGUES[0]}), encoding="utf-8")
                    self.assertEqual(feed.main(self.pub), mail, hours)

    def test_settings_offer_the_leagues_github_has(self):
        text = (Path(market.__file__).parent / "window.py").read_text(encoding="utf-8")
        self.assertIn(json.dumps(list(feed.LEAGUES)), text)


if __name__ == "__main__":
    unittest.main()
