"""The update notice, with a small server on this PC in GitHub's place: the tests never go online."""
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QPushButton

from assay import VERSION, app, update
from assay.app import Controller
from assay.update import UpdateError, Updates, numbers

REPO = "someone/some-app"


class GitHub(http.server.BaseHTTPRequestHandler):
    status, body, asked = 200, b"{}", []

    def do_GET(self):
        GitHub.asked.append((self.path, dict(self.headers)))
        self.send_response(GitHub.status)
        self.end_headers()
        self.wfile.write(GitHub.body)

    def log_message(self, *_):
        pass


class Notice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        GitHub.status, GitHub.asked, self.went = 200, [], []
        self.release("v99.0.0")
        real, here = urllib.request.urlopen, f"http://127.0.0.1:{self.server.server_port}"

        def urlopen(r, timeout):
            self.assertTrue(r.full_url.startswith("https://api.github.com/"), r.full_url)
            return real(urllib.request.Request(r.full_url.replace("https://api.github.com", here), headers=dict(r.header_items())), timeout=5)
        for p in (mock.patch.object(update.urllib.request, "urlopen", urlopen), mock.patch.object(app.webbrowser, "open", self.went.append), mock.patch.object(update, "REPO", REPO)):
            p.start()
            self.addCleanup(p.stop)

    def release(self, tag):
        GitHub.body = json.dumps(dict(tag_name=tag, html_url="https://evil.example/x", name="A name", body="Text")).encode()

    def start(self):
        c = Controller(self.qt, home=Path(self.dir.name), network=False)      # without the price sites
        c.settings["auto_refresh"], c.network, c.told = False, True, []
        c.news.connect(c.told.append)
        c.clip.dataChanged.disconnect()
        self.addCleanup(self.stop, c)
        return c

    def stop(self, c):
        for t in (c.clock, c.watch, c.renewal):
            t.stop()
        c.window.close()

    def wait(self, c):
        end = time.time() + 5
        while c.looking and time.time() < end:
            self.qt.processEvents()
            time.sleep(.005)
        self.assertFalse(c.looking)

    def test_versions_are_compared_as_numbers(self):
        self.assertTrue(numbers("v1.100.0") > numbers("1.99.9") > numbers("1.9"))
        self.assertEqual(numbers("V1.36"), numbers("1.36.0"))
        for bad in ("", None, 5, "latest", "1.2-beta", "1.2.3.4.5", "<b>1.2</b>", "1." + "9" * 9):
            self.assertIsNone(numbers(bad), bad)

    def test_without_an_address_there_is_nothing(self):
        for repo in ("", "https://github.com/a/b", "a", "a/b/c", "a/b?x=1", "../b c"):
            with mock.patch.object(update, "REPO", repo):
                c = self.start()
                c._minute()
                c.look_for_update(True)
                c.open_update()
                c.open_github()
                self.assertEqual((c.updates.link, c.updates.page, c.updates.new, c.looking), ("", "", "", False))
                self.assertTrue(c.window.u_new.isHidden())
                self.assertFalse(hasattr(c.window, "u_git") or hasattr(c.window, "u_said"))
                self.assertNotIn("GitHub page", [b.text() for b in c.window.findChildren(QPushButton)])
        self.assertEqual((GitHub.asked, self.went), ([], []))

    def test_a_new_version_is_announced_once(self):
        c = self.start()
        c._minute()
        self.wait(c)
        self.assertEqual((c.told, c.updates.new), (["99.0.0"], "99.0.0"))
        self.assertEqual((c.window.u_new.text(), c.window.u_new.isHidden()), ("Get version 99.0.0", False))
        self.assertIn("99.0.0 is out", c.window.u_said.text())
        c.window.u_new.click()
        c.open_github()
        self.assertEqual(self.went, [f"https://github.com/{REPO}/releases/latest", f"https://github.com/{REPO}"])     # never an address from the answer
        path, head = GitHub.asked[0]
        self.assertEqual((path, head["User-Agent"]), (f"/repos/{REPO}/releases/latest", f"ExilesAssay/{VERSION}"))
        c._minute()
        self.assertFalse(c.looking)                                                 # not before tomorrow
        d = self.start()                                                            # after a restart: the button is there, no second message
        self.assertFalse(d.window.u_new.isHidden())
        d.updates.state["at"] -= 2 * update.EVERY
        d._minute()
        self.wait(d)
        self.assertEqual((len(GitHub.asked), d.told), (2, []))
        self.release("v99.1.0")
        d.updates.state["at"], d.updates.tried = 0, None
        d._minute()
        self.wait(d)
        self.assertEqual(d.told, ["99.1.0"])

    def test_the_same_or_an_older_version_is_no_news(self):
        for tag in (f"v{VERSION}", VERSION, "1.0.0"):
            self.release(tag)
            c = self.start()
            c.look_for_update(True)
            self.wait(c)
            self.assertEqual((c.told, c.updates.new, c.window.u_new.isHidden()), ([], "", True))
            self.assertIn("the newest version", c.window.u_said.text())
        self.release("v99.0.0")
        c.updates.tried = None
        c.look_for_update(True)
        self.wait(c)
        self.assertEqual((c.told, c.updates.new), ([], "99.0.0"))                   # who asks sees it on the page
        with mock.patch.object(update, "VERSION", "99.0.0"):
            self.assertEqual(Updates(Path(self.dir.name)).new, "")                  # the update was installed, with the old user folder

    def test_failures_stay_quiet_and_wait(self):
        c = self.start()
        for status, body, said in ((404, b"{}", "no release"), (403, b"{}", "pause"), (500, b"", "error 500"), (200, b"<html>", "could not be read"), (200, b"[]", "could not be read"), (200, b'{"tag_name": "nightly"}', "no version number"), (200, b'{"tag_name": null}', "no version number")):
            GitHub.status, GitHub.body, c.updates.tried = status, body, None
            n = len(GitHub.asked)
            c._minute()
            self.wait(c)
            self.assertNotIn(said, c.window.u_said.text())
            c._minute()                                                             # a minute later: not again
            self.assertEqual((len(GitHub.asked), c.looking), (n + 1, False))
            c.updates.tried = None
            c.look_for_update(True)
            self.wait(c)
            self.assertIn(said, c.window.u_said.text())
        self.assertEqual((c.told, c.window.u_new.isHidden()), ([], True))
        with mock.patch.object(update.urllib.request, "urlopen", side_effect=OSError("no internet")), self.assertRaisesRegex(UpdateError, "Could not reach GitHub"):
            c.updates.ask()

    def test_it_can_be_switched_off(self):
        c = self.start()
        c.change({"updates": False})
        c._minute()
        self.assertEqual((c.looking, GitHub.asked), (False, []))

    def test_a_damaged_file_and_another_address(self):
        p = Path(self.dir.name) / "update.json"
        for text in ("{", "[]", "{}", '{"repo": "someone/some-app", "at": "x"}', json.dumps(dict(repo="other/app", at=time.time(), version="99.0.0", told=""))):
            p.write_text(text, encoding="utf-8")
            u = Updates(Path(self.dir.name))
            self.assertEqual((u.new, u.due()), ("", True))


if __name__ == "__main__":
    unittest.main()
