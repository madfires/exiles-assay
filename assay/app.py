"""Wires the clipboard, evaluator, sounds, overlay and window together."""
from __future__ import annotations
import json
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QLockFile, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import APP, shop, theme as T
from .comps import looks_like_page, note_price, parse_page, strange_price
from .engine import Engine
from .guide import Guide
from .item import NotAnItem, copies, looks_like_item
from .learn import Book
from . import VERSION
from .reference import LIFT
from . import lessons
from .lessons import NEED, Lessons, key as lesson_key
from .market import Market, MarketError, trade_url
from .overlay import Overlay
from .sound import Sounds
from .similar import EARLY, recipe
from .stack import Stack
from .update import UpdateError, Updates
from .window import PriceDialog, Window

HOME = Path(__file__).resolve().parent.parent / "user"
DEFAULTS = dict(league="Conquerors of Wraeclast", beep_ex=5.0, chime_chaos=5.0, craft_min_div=.5, sensitivity=75, beep_unrated=True, base_min_ex=15.0, volume=75, overlay=True, vendor_card=True, hold=25, opacity=95,
                pos=None, auto_refresh=True, contact="", double_copy=True, animate=True, stack_items=False, similar=True, guide=True, guide_pos=None, updates=True)
DEAR = 3                   # copies of a unique that ask this many times the poe.ninja price get a warning
UNSURE = .6                # below this accuracy, an item with a real chance of 10 exalted is worth a look at the market
STRICT = .6                # the same in learning mode, where most copies are other people's items
DOUBLE = .05, 1.0           # seconds between two copies of one item that count as a double copy. Closer than that is one press reported twice
RECENT = 900               # seconds an item without a price counts as the one you are pricing, for the hint that learning mode is off


def log_text(text):
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        with open(HOME / "error.log", "a", encoding="utf-8") as f:
            f.write(text.rstrip() + "\n")
    except OSError:
        pass


def log_error(*args):
    log_text(time.strftime("%Y-%m-%d %H:%M:%S ") + ("".join(traceback.format_exception(*args)) if args else traceback.format_exc()))


class Controller(QObject):
    fetched = Signal(str)
    looked, news = Signal(str, str, bool), Signal(str)     # what GitHub said, and a version to announce

    def __init__(self, qt, home=HOME, network=True):
        super().__init__()
        self.qt, self.home, self.network = qt, Path(home), network
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings = dict(DEFAULTS)
        self.settings.update(self._load("settings.json", {}))
        self.updates, self.looking = Updates(self.home), False
        self.ledger = self._load("ledger.json", [])
        self.shop = self._load("shop.json", [])
        self.last, self.market_error, self.refreshing = None, "", False
        self.copied = ("", 0.0)           # the text of the last copy and when it came
        self.book = Book(self.home / "prices.json")
        self.market = Market(self.home, self.settings["league"], self.settings["contact"])
        self.engine = Engine(self.market.rates, self.settings, self.book, self.market.unique_index())
        self.engine.costs.update(self.market.state["costs"])
        try:
            self.book.renew(self.engine, {d["book"]: (d["text"], shop.tries(d)) for d in self.shop if d.get("book")})
        except Exception:
            log_error()
        self.learning = False             # learning mode is off at every start
        self.pricing = []                 # items without a price and your own, the latest last. Listings copied in learning mode are counted for these
        self.series = {}                  # {group: text of the item the listings are counted for}, until you copy another one of that group
        self.stack = Stack()              # so is multi copy
        self.watch = QTimer(self, interval=8, timeout=self._watch)          # runs only while something waits to be pasted
        self.watch.setTimerType(Qt.PreciseTimer)
        self.renewal = QTimer(self, interval=40, timeout=self._renew)
        self._lessons()
        self.sounds = Sounds(self.home / "sounds")
        self.sounds.volume = int(self.settings["volume"])
        self.overlay = Overlay(self.engine)
        self.window = Window(self)
        self.guide, self.seeking = Guide(), None            # seeking: the item similar ones are being looked for
        self._apply()
        o, w = self.overlay, self.window
        o.trade.connect(self.trade)
        o.record.connect(self.add_offer)
        o.sold.connect(lambda r: self.settle(getattr(r, "deal", None), "sold"))
        o.unsold.connect(lambda r: self.settle(getattr(r, "deal", None), "unsold"))
        o.undo.connect(self.undo)
        o.details.connect(lambda _: self.open_window(0))
        o.similar.connect(self.find_similar)
        self.guide.changed.connect(self.change)
        self.guide.moved.connect(lambda x, y: self.change({"guide_pos": [x, y]}))
        o.moved.connect(lambda x, y: self.change({"pos": [x, y]}))
        w.evaluate.connect(self.evaluate)
        w.trade_item.connect(self.trade)
        w.record_item.connect(lambda r: self.record(r))
        w.trade_combo.connect(self.trade_combo)
        w.record_combo.connect(self.record_combo)
        w.refresh.connect(lambda: self.refresh(True))
        w.changed.connect(self.change)
        w.test_sound.connect(self.sounds.play)
        w.forget.connect(self.forget)
        w.reset_overlay.connect(lambda: (self.change({"pos": None}), self.overlay.place(-9999, -9999), self.last and self.overlay.show_result(self.last, 6)))
        self.fetched.connect(self._fetched)
        self.looked.connect(self._looked)
        self.clip = qt.clipboard()
        self.clip.dataChanged.connect(lambda: self._clip(0, time.monotonic()))
        self.clock = QTimer(self, interval=60000, timeout=self._minute)
        self.clock.start()
        QTimer.singleShot(400, lambda: (self.sounds.warm(), self._minute()))
        self._status()

    # -- files -------------------------------------------------------------
    def _load(self, name, default):
        try:
            return json.loads((self.home / name).read_text(encoding="utf-8"))
        except OSError:
            return default
        except ValueError:
            lessons.aside(self.home / name)
            return default

    def _save(self, name, data):
        tmp = self.home / (name + ".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        tmp.replace(self.home / name)

    # -- the main path: Ctrl+C -> verdict ----------------------------------------
    def _clip(self, tries, at):
        """Runs when the clipboard changes. The game may still hold it for a moment, so retry briefly."""
        if self.stack.on:                                   # it reads for both: what was just copied, never the stack it wrote itself
            text = self.stack.collect(at)
            if text is None and tries < 50:
                QTimer.singleShot(10, lambda: self._clip(tries + 1, at))
            elif text:
                self._stacked()
                self._read(text, at)
            return
        text = self.clip.text()
        if not text and tries < 4:
            QTimer.singleShot(20, lambda: self._clip(tries + 1, at))
        else:
            self._read(text, at)

    def _read(self, text, at):
        if looks_like_item(text):
            twice = self.settings["double_copy"] and text == self.copied[0] and DOUBLE[0] <= at - self.copied[1] <= (DOUBLE[1] if not self.learning else STRICT)
            self.copied = ("", 0.0) if twice else (text, at)
            several = copies(text)
            if len(several) > 1:                            # copies glued together: the last one is the new one. Never a double copy
                self.evaluate(several[-1])
                self.window.status.setText(f"The clipboard held {len(several)} items at once. Only the last one was read.")
            elif not (twice and self._memorize(text)):
                self.evaluate(text)
        elif looks_like_page(text):
            self.read_page(text)

    def evaluate(self, text, quiet=False):
        try:
            r = self.engine.evaluate(text)
        except NotAnItem as e:
            self.window.status.setText(str(e))
            return None
        except Exception:
            log_error()
            self.window.status.setText("This item could not be read. Its text was saved to user/error.log.")
            log_text(text)
            self.sounds.play("market")
            return None
        self.last, r.text = r, text
        note = note_price(text)
        if self._keep_first(r, note, quiet):                # its own price counts at once
            r = self.engine.evaluate(text)
            self.last, r.text = r, text
        self._deal(r, note, quiet)
        if not quiet and r.slot and r.verdict != "skip" and not r.item.unidentified and (not note and not strange_price(text) or r.deal):
            r.at = time.monotonic()
            self.pricing = [x for x in self.pricing if x.text != text][-59:] + [r]
            self.series.pop(self.lessons.group(self.engine, r.item, r.base), None)
        self._lesson(r, note, quiet)
        r.offer = self._ex(*note) if note and not quiet and shop.keeps(r) and (r.deal or {}).get("status") != "up" else None
        if r.offer and not r.deal and not self.learning:
            r.deal_line = f"Yours? Add it to My shop at {self.engine.money(r.offer)}."
        r.similar = self._unsure(r, note)
        r.ask_line, r.sure_line = self._advice(r), self._sure(r)
        if note and r.slot and r.affixes and r.item.rarity in ("Rare", "Magic"):
            ask = self._ex(*note)
            r.reasons.insert(0, f"Priced at {self.engine.money(ask)}. The app says {self.engine.say(r)}.")
        if not quiet:
            self.sounds.play("market" if r.maybe else r.verdict, soft=r.maybe)      # a third of the volume: probably nothing, but look before you vendor it
            if self.settings["overlay"] and (r.verdict != "vendor" or r.maybe or r.cheap == "unclear" or self.settings["vendor_card"] or r.deal or r.offer):
                self.overlay.show_result(r)
            if r.verdict != "skip":
                if self.ledger and self.ledger[-1]["text"] == text:
                    self.ledger.pop()                       # the same item again is one line, at its latest time
                self.ledger.append(dict(ts=time.time(), text=text, name=r.item.name, price=r.price, verdict=r.verdict, headline=r.headline, say=self.engine.say(r) if r.cheap else ""))
                self.ledger = self.ledger[-400:]
                self._save("ledger.json", self.ledger)
        self.window.show_item(r)
        if not quiet:
            self._sought()
        if self.window.pages.currentIndex() == 1:
            self.window.fill_ledger()
        self._status()
        return r

    def _ex(self, amount, unit):
        return amount * {"ex": 1, "div": self.engine.rates["ex"], "chaos": self.engine.chaos}[unit]

    def read_page(self, text):
        """Listings you copied from a trade results page: Ctrl+A, Ctrl+C. Nothing is requested from the site."""
        e, comps, uni, plain = self.engine, [], [], []      # plain: blue items with one affix and white ones. Only learning mode can use them
        try:
            for c in parse_page(text, e.db):
                if c.item.name.lower() in e.uniques:
                    c.item.rarity = "Unique"
                    uni.append((c.item, c.base, self._ex(c.amount, c.unit)))
                    continue
                if c.item.rarity == "Normal":
                    plain.append((e.slot_of(c.base), c.base, c.item.name, [], self._ex(c.amount, c.unit), c.item))
                if not c.item.lines or c.item.rarity == "Normal":
                    continue
                found, unknown = e.db.identify(c.item, c.base)
                if len(found) >= 2 and len(found) >= len(unknown):
                    comps.append((e.slot_of(c.base), c.base, c.item.name, found, self._ex(c.amount, c.unit), c.item))
                if c.item.rarity == "Magic" and found and not unknown:
                    plain.append((e.slot_of(c.base), c.base, c.item.name, found, self._ex(c.amount, c.unit), c.item))
        except Exception:
            log_error()
        last = self.last if self.last and self.last.slot and self.last.affixes else None
        if len(uni) > len(comps):
            return self._read_uniques(uni)
        if len(plain) >= 2 and len(plain) > sum(x[5].rarity != "Magic" for x in comps):
            return self._read_plain(plain)
        if len(comps) < 2:
            (self.home / "last-page.txt").write_text(text[:400000], encoding="utf-8")
            self.overlay.show_notice("No listings read", ["The copied page has item text, but no prices the app could match to it. A copy is in user/last-page.txt."])
            return []
        kept = self._page_lesson(comps)
        rows = self.book.listings(e, comps)              # to compare with. Asking prices change no estimate outside learning mode
        self.sounds.play("market")
        titles = sorted({e.v["slots"][r["slot"]]["title"].lower() for r in rows})
        say = f"{len(rows)} listings read: {', '.join(titles)}.{kept}"
        self.window.status.setText(say)
        if last and any(r["slot"] == last.slot for r in rows):
            near = self.book.comparables(e, last.slot, last.affixes, rows)
            r = self.evaluate(last.text, quiet=True)
            if near:
                say = f"{len(rows)} listings read. The {near[3]} closest ask {e.money(near[0])} to {e.money(near[2])}.{kept}"
            r.reasons.insert(0, say)
            self.window.show_item(r)
            if self.settings["overlay"]:
                self.overlay.show_result(r, 15)
        else:
            self.overlay.show_notice("Listings read", [say, "Copy an item first, then the page, to compare the two."])
        return rows

    def _read_uniques(self, uni):
        """A copied page of one unique. Only learning mode lets it change the price."""
        names = [i.name for i, *_ in uni]
        name = max(set(names), key=names.count)
        item, base, _ = next(x for x in uni if x[0].name == name)
        kept = 0
        if self.learning:
            try:
                kept = self.lessons.add_uniques([x for x in uni if not shop.find(self.shop, x[0], x[1])], f"{name} page")
            except Exception:
                log_error()
        r = self.engine._unique(item, base, self.engine.slot_of(base))
        self.sounds.play("market")
        say = f"{len(uni)} listings read. " + (self._learned_line(r) if kept and r.learned else f"Learning mode kept {kept}. It needs three of the same unique." if kept else
                                               f"The price stays at {self.engine.money(r.price)}, because learning mode is off." if not self.learning else "They are your own, so they teach nothing.")
        if self.last and self.last.item.name == name:
            r = self.evaluate(self.last.text, quiet=True)
            r.reasons.insert(0, say)
            self.window.show_item(r)
            if self.settings["overlay"]:
                self.overlay.show_result(r, 15)
        else:
            self.overlay.show_notice(name, [say])
        self.window.status.setText(say)
        self._learning_page()
        return []

    def _read_plain(self, rows):
        """A copied page of blue or white items. Only learning mode lets it change a price."""
        kept = self._page_lesson(rows)
        self.sounds.play("market")
        say = f"{len(rows)} {'white' if rows[0][5].rarity == 'Normal' else 'blue'} listings read.{kept if self.learning else ' They change no price, because learning mode is off.'}"
        self.window.status.setText(say)
        last = self.last if self.last and self.last.slot and self.last.item.rarity == rows[0][5].rarity else None
        if last:
            r = self.evaluate(last.text, quiet=True)
            r.reasons.insert(0, say)
            self.window.show_item(r)
            if self.settings["overlay"]:
                self.overlay.show_result(r, 15)
        else:
            self.overlay.show_notice("Listings read", [say])
        self._learning_page()
        return rows

    def _learning_page(self):
        if self.window.pages.currentIndex() == 6:
            self.window.fill_learning()

    # -- multi copy ----------------------------------------------------------------
    def set_stack(self, on):
        problem = self.stack.start() if on else self.stack.stop()
        self._stacked()
        if problem:
            self.open_window(7)
            self.window.k_state.setText(problem)

    def _stacked(self):
        """After any change of the stack."""
        if self.stack.busy != self.watch.isActive():
            self.watch.start() if self.stack.busy else self.watch.stop()
        if self.window.pages.currentIndex() == 7:
            self.window.fill_stack()
        self._status()

    def _watch(self):
        if self.stack.tick(time.monotonic()) or not self.stack.busy:
            self._stacked()

    def drop_copy(self, i=None):
        done = self.stack.drop(i)
        self._stacked()
        if not done:
            self.window.k_state.setText("Another program is using the clipboard. Try again.")

    def revisit(self, text):
        self.evaluate(text, quiet=True)

    def clear_ledger(self):
        self.ledger = []
        self._save("ledger.json", [])
        self.window.fill_ledger()

    def preview(self):
        """How the last checked items would sound with the current settings."""
        n = {}
        texts = [r["text"] for r in self.ledger[-120:]]
        for t in texts:
            try:
                v = self.engine.evaluate(t).verdict
            except Exception:
                continue
            n[v] = n.get(v, 0) + 1
        return len(texts), n

    # -- prices ---------------------------------------------------------------------
    def trade(self, r):
        if not r or r.verdict == "skip":
            return
        u = r.item.name if r.item.rarity == "Unique" and not r.item.unidentified else None
        webbrowser.open(trade_url(self.settings["league"], self.engine, r.slot, r.base, r.affixes, r.item, u))
        if not u:
            self.window.status.setText("On the results page, press Ctrl+A and then Ctrl+C. The app reads the prices.")

    def trade_combo(self, row):
        webbrowser.open(trade_url(self.settings["league"], self.engine, row["combo"]["slot"], row["base"], row["affixes"]))

    @staticmethod
    def _sure(r):
        """How sure it is that the item is worth 10 exalted. Silent on what is clearly not, and on what is in your shop already."""
        if r.deal:
            return ""
        if r.cheap == "open":
            return "Nobody looked this type up yet. The price is what such blue items cost on other types, so compare on trade."
        if r.unseen:
            return "Nobody looked up blue items like this yet. The price is a guess and can be far off, so compare on trade."
        if r.odd_type and (r.ten or 0) < .2:
            return "Some plain ones of this type sold for a divine. Compare on trade."
        if (r.maybe or r.cheap == "unclear") and r.ten is not None and r.ten < .2:
            return f"{'Under 5' if r.ten < .05 else f'{r.ten * 100:.0f}'}% chance it is worth 10 ex or more."
        if r.ten is None or r.ten < .2:
            return ""
        return f"{r.ten * 100:.0f}% sure it is worth 10 ex or more." if r.ten >= LIFT else f"{r.ten * 100:.0f}% chance it is worth 10 ex or more."

    def _advice(self, r):
        """What to ask for it, or that nobody knows. Nothing for vendor items and for what is in your shop already."""
        e, near = self.engine, max((r.listed or {}).get("close", 0), (r.learned or {}).get("close", 0)) if r.item.rarity == "Magic" or not r.listed else r.listed.get("close", 0)
        if r.item.rarity not in ("Rare", "Magic") or r.cheap == "open" or r.item.rarity == "Magic" and near < 3 or r.verdict in ("vendor", "skip") or r.deal or not r.ask:
            return ""
        if near >= 3:
            low = f", or {e.money(r.ask[1])} for a quick sale" if e.money(r.ask[0]) != e.money(r.ask[1]) else ""
            return f"Ask {e.money(r.ask[0])}{low}. {near} close listings."
        return f"Ask {e.money(r.ask[0])}. Your own results count in this." if r.reference else "No close listings known. Press Find similar first." if r.similar else "No close listings known. Compare on trade before you price it."

    # -- learning mode -------------------------------------------------------------------
    def _lessons(self):
        self.lessons = self.engine.lessons = Lessons(self.home / "lessons.json", f"{VERSION}|{self.settings['league']}")
        self.renewal.start() if self.lessons.renew(self.engine, 1) else self.renewal.stop()

    def _renew(self):
        """After an update, a little at a time, so that the app stays quick while a long list is worked out anew."""
        try:
            if self.lessons.renew(self.engine, .03):
                return
        except Exception:
            log_error()
        self.renewal.stop()

    def set_learning(self, on):
        self.learning = bool(on)
        self._status()
        self._prices_changed("Learning mode is on until you turn it off or close the app." if on else "Learning mode is off. What it learned stays until you remove it.")

    def forget_lesson(self, batch_id=None):
        self.lessons.remove(batch_id)
        self._prices_changed("Removed. Those listings no longer change any price.")

    def _unsure(self, r, note=None):
        """Could it be worth more than the app can tell? Then the popup offers to look for similar items. Never for what is clearly cheap."""
        settled = r.learned and r.learned.get("close", NEED) >= NEED          # listings that are only a bit alike settle nothing
        if not self.settings["similar"] or note or r.deal or settled or r.verdict == "skip" or not r.slot or r.item.rarity == "Unique" or r.item.unidentified:
            return False
        open_ = r.maybe or r.cheap in ("unclear", "open") or r.unseen or r.odd_type
        return bool((open_ or r.verdict != "vendor" and (r.trust or 0) < UNSURE and ((r.ten or 0) >= .2 or r.price >= 5)) and recipe(self.engine, r))

    def find_similar(self, r=None, steps=None):
        """Turns learning mode on for this item and shows what to enter in the game's market. steps: with every step, or as in the settings."""
        r = r or self.last
        x = recipe(self.engine, r) if r else None
        if not x:
            return False
        try:
            if not self.learning:
                self.set_learning(True)
            r.at = time.monotonic()
            self.pricing = [p for p in self.pricing if p.text != r.text][-59:] + [r]
            group = self.lessons.group(self.engine, r.item, r.base)
            self.series[group], self.seeking = r.text, r
            if not self.guide.isVisible():
                self.guide.place(self.settings["guide_pos"], self.overlay.pos())
            self.guide.animate = self.settings["animate"]
            self.guide.open(r.item.name, x, self.settings["guide"] if steps is None else steps)
            self._sought()
        except Exception:
            log_error()
        return True

    def _sought(self):
        """The guide shows what the copied listings say about the item it was opened for."""
        if self.seeking and self.guide.isVisible():
            try:
                self.guide.note(self._progress(self.seeking)[0])
            except Exception:
                log_error()

    def _keep_first(self, r, note, quiet):
        """In learning mode, a priced copy of anything but a rare is kept before the price is shown."""
        self.kept = None
        if not self.learning or not note or quiet or r.item.rarity == "Rare" or r.item.unidentified or not r.slot or shop.find(self.shop, r.item, r.base):
            return False
        try:
            self.kept = self.lessons.add_item(self.engine, r.base, r.affixes, r.item, self._ex(*note))
            return True
        except Exception:
            log_error()
            return False

    def _learned_line(self, r):
        d, e = r.learned, self.engine
        what = {"Unique": "", "Normal": "white "}.get(r.item.rarity, "similar ")
        return f"From {d['n']} {what}listings you copied. Without them: {e.money(d['was']) if d['was'] else 'no price'}." + (f" Some are {d['days']} days old, copy a new page if you can." if d.get("days") else "")

    def _lesson(self, r, note, quiet):
        """Says what learning mode changed for this item, and what it did with its price note while the mode is on."""
        r.learn_line = ""
        try:
            e, say = self.engine, []
            if r.learned:
                say.append(self._learned_line(r))
                if r.item.rarity != "Rare" and r.price >= 3 and r.learned["was"] and r.price >= DEAR * r.learned["was"]:
                    r.reasons.insert(0, f"That is {r.price / r.learned['was']:.0f} times {'the poe.ninja price' if r.item.rarity == 'Unique' else 'what the app says without them'}. If you skipped cheaper listings, remove these on the Learning page.")
                if r.learned.get("part", 1) < 1:
                    r.reasons.append("Those listings are not close to it, so they moved the price only part of the way.")
            if self.learning and not quiet and strange_price(r.text) and r.slot:
                say.append(f"Learning mode skips it: the app does not know what {strange_price(r.text)} is worth.")
            if self.learning and not quiet and (r.deal or not note) and not r.learned and self._wanted(r):
                line, _, n = self._progress(r)
                say += [line] if n else []
            missed = not self.learning and note and not quiet and r.verdict != "skip" and self._missed(r)
            if missed:
                say.append(f"Learning mode is off, so this does not count for your {missed.item.name}.")
            if self.learning and note and not quiet and r.verdict != "skip":
                rare = r.item.rarity == "Rare"
                if shop.find(self.shop, r.item, r.base):
                    say.append("Learning mode skips your own items.")
                elif rare and (r.unknown or not r.slot or not r.affixes):
                    say.append("Learning mode skips it: not every affix is known.")
                elif r.slot and not r.item.unidentified:
                    if rare:
                        self.kept = self.lessons.add_item(e, r.base, r.affixes, r.item, self._ex(*note))
                        r.reasons.append(f"Learning mode compares: {lessons.words(lessons.stats(e, r.base, r.affixes, r.item), r.affixes)}.")
                    say = self._counted(r)                  # about your item, not about this listing
            r.learn_line = " ".join(say)
            if say and not quiet:
                self._learning_page()
        except Exception:
            log_error()

    def _missed(self, r):
        """The item a listing would have counted for if learning mode were on: one of the same group you copied without a price just before."""
        if not r.slot or r.item.unidentified or shop.find(self.shop, r.item, r.base):
            return None
        group = self.lessons.group(self.engine, r.item, r.base)
        return next((x for x in reversed(self.pricing) if not x.deal and time.monotonic() - x.at < RECENT and self.lessons.group(self.engine, x.item, x.base) == group), None)

    def _wanted(self, r):
        """Are any listings of this item's group kept?"""
        return bool(r.slot and not r.item.unidentified and self.lessons.held(self.lessons.group(self.engine, r.item, r.base)))

    def _progress(self, r):
        """(what learning mode has for this item, keys of the listings that count, how many). Always worked out anew."""
        now = self.engine.evaluate(r.text)
        n, keys = self.lessons.bearing(self.engine, r.base, now.affixes, now.item)
        name, say = r.item.name, self.engine.say(now)
        if n < NEED:
            return f"For your {name}: {n} of {NEED} listings.", keys, n
        was = now.learned and self.engine.money(now.learned["was"]) if now.learned and now.learned["was"] else ""
        return f"Your {name}: {say} from {n} listings" + (f", {was} without them." if was and was != say else "."), keys, n

    def _mine(self, group):
        """The item a series of copied listings is for: the latest one that the first of them says something about. Then it stays the same."""
        near = [x for x in reversed(self.pricing) if self.lessons.group(self.engine, x.item, x.base) == group][:4]
        for x in near:
            if x.text == self.series.get(group):
                return x
        for x in near:
            if self.kept and self.kept[0] in self.lessons.bearing(self.engine, x.base, x.affixes, x.item)[1]:
                self.series[group] = x.text
                return x
        return near[0] if near else None

    def _counted(self, r):
        """What a copied listing did for the item you are pricing: the latest one of its group you copied without a price, or from your shop.
        So the count belongs to one item and does not start over with every other listing."""
        e, group = self.engine, self.lessons.group(self.engine, r.item, r.base)
        again = [] if self.kept and self.kept[1] else ["Had this one already."]
        mine = self._mine(group)
        if mine:
            text, keys, _ = self._progress(mine)
            return again + [text] + ([] if self.kept and self.kept[0] in keys else ["This one is too different."])
        if r.item.rarity == "Unique":
            n = self.lessons.held(group)
            return again + ([f"Learning mode: {n} of {NEED} listings of this unique."] if n < NEED else [self._learned_line(r)] if r.learned else ["Learning mode kept this price."])
        other = self._other_level(r, group)
        if other:
            return again + [other]
        what = {"Magic": "blue ", "Normal": "white "}.get(r.item.rarity, "rare ") + (r.base if r.item.rarity == "Normal" else e.v["slots"][r.slot]["title"].lower())
        return again + [f"Learning mode kept it, {self.lessons.held(group)} {what} so far. Copy your own item to see its price."]

    def _other_level(self, r, group):
        """Why a listing says nothing about the item similar ones are looked for: the same type, but a base from the other side of level 65."""
        mine = self.seeking
        if not mine or r.item.rarity != "Rare" or mine.item.rarity != "Rare" or lessons.kind(self.engine, mine.base).rpartition("|")[0] != group.rpartition("|")[0]:
            return ""
        low = self.engine.db.bases[mine.base]["l"] < EARLY
        return f"Does not count for your {mine.item.name}: this base is from level {EARLY} or higher, yours from below." if low else f"Does not count for your {mine.item.name}: this base is from below level {EARLY}, yours from higher."

    def progress(self):
        """[(line, enough)] of the items you are pricing, for the Learning page."""
        out = []
        for r in reversed(self.pricing):
            if len(out) < 6 and self._wanted(r):
                line, _, n = self._progress(r)
                if n:
                    out.append((line, n >= NEED))
        return out

    def _page_lesson(self, comps):
        if not self.learning:
            return ""
        try:
            rows = [c for c in comps if not shop.find(self.shop, c[5], c[1])]      # your own asking prices teach nothing
            n = self.lessons.add_page(self.engine, rows, f"{self.engine.v['slots'][rows[0][0]]['title']} page")
            return f" Learning mode kept {n}." + ("" if self.lessons.batches[-1]["page"] else " They count as single copies: the page is short or not sorted cheapest first.") if n else ""
        except Exception:
            log_error()
            return " Learning mode could not keep them."

    # -- your own shop ------------------------------------------------------------------
    def _deal(self, r, note=None, quiet=True):
        """Attaches what is remembered of this item. Trouble here must never stop a verdict."""
        r.deal, r.deal_line = None, ""
        try:
            if shop.keeps(r):
                r.deal = shop.find(self.shop, r.item, r.base)
                if r.deal and r.deal["status"] == "up" and note and not quiet:
                    ask = self._ex(*note)
                    if abs(ask - r.deal["ask"]) > .01 * ask:
                        shop.put(self.shop, r, r.text, ask)
                        self._save("shop.json", self.shop)
                if r.deal and r.deal["status"] == "up" and note and not quiet:
                    r.deal["seen"] = time.time()                # still for sale, so nobody bought it until now. Without a price it is not in the shop
                    self._save("shop.json", self.shop)
                if r.deal:
                    r.deal_line = shop.line(r.deal, self.engine.money, r.price)
        except Exception:
            log_error()
            r.deal, r.deal_line = None, ""

    def _memorize(self, text):
        """The same item copied twice in quick succession: it is in the user's shop, at the price written on it. True when that is settled."""
        r, note = self.last, note_price(text)
        if not r or r.text != text or not note and not shop.keeps(r):
            return False
        if not shop.keeps(r):
            r.deal_line = "Not memorized: My shop is for identified uniques, and for rare and magic gear with affixes the app knows."
            self._card(r)
            return True
        try:
            d = shop.find(self.shop, r.item, r.base)
            if d and d["status"] == "up":
                return False                                # known already. An ordinary copy with its price counts as: not sold yet
            if not note:                                    # without a price there is nothing to remember, and a guess would teach something false
                odd = strange_price(text)
                r.deal_line = f"Not memorized: the app does not know what {odd} is worth. Use exalted, chaos or divine." if odd else "Not memorized: there is no price on it. Copy it twice from your shop tab, or press Memorize."
                self._card(r)
                return True
            self._add(r, self._ex(*note))
        except Exception:
            log_error()
            return False
        return True

    def _add(self, r, ask):
        """Puts a priced item in My shop, after a double copy or a click on the popup."""
        d = shop.find(self.shop, r.item, r.base)
        if d and d["status"] == "sold":                     # it is still here, so it was not sold after all
            self.reopen(d)
        row = self._put(r, ask)
        r = self.evaluate(r.text, quiet=True)
        r.fresh = row is not d                              # so the popup offers Not mine
        r.deal_line = f"Memorized: in your shop for {self.engine.money(ask)}. Copy it there again any time and it counts as not sold yet."
        self._card(r)
        self._prices_changed(f"{row['name']} is in your shop for {self.engine.money(ask)}.")

    def add_offer(self, r):
        """The button on the popup of a priced item. An item without a price asks for one."""
        if not getattr(r, "offer", None):
            return self.record(r, "shop")
        try:
            self._add(r, r.offer)
        except Exception:
            log_error()

    def _card(self, r):
        if self.settings["overlay"]:
            self.overlay.show_result(r)

    def _put(self, r, ask):
        row = shop.put(self.shop, r, r.text, ask)
        row["seen"] = time.time()
        self._save("shop.json", self.shop)
        self.lessons.drop(lesson_key(r.item, r.base))       # your own asking price teaches nothing
        return row

    def undo(self, r):
        """Not mine: takes back a double copy."""
        if getattr(r, "deal", None):
            name = r.deal["name"]
            self.forget_deal(r.deal)
            self.evaluate(r.text, quiet=True)
            self.overlay.show_notice("Forgotten", [f"{name} is not in your shop list."], 3)

    def settle(self, d, status):
        """The item sold at its price, or it did not. Either way similar items learn from it."""
        if not d or d["status"] != "up" or d not in self.shop:
            return
        r = self.engine.evaluate(d["text"])
        d.update(status=status, closed=time.time())
        if r.item.rarity == "Unique":                       # priced by the live market, one sale of yours says nothing about that
            self._save("shop.json", self.shop)
            self._shop_changed(d, "Sold" if status == "sold" else "Did not sell", f"{d['name']} {'sold for' if status == 'sold' else 'did not sell at'} {self.engine.money(d['ask'])}. Uniques follow the live market, so no price changes.")
            return
        d["book"] = self._learn(r, d["ask"], "sold" if status == "sold" else "nosale", d["text"], shop.tries(d))["ts"]
        self._save("shop.json", self.shop)
        m = self.engine.money(d["ask"])
        was, now = self.engine.say(r), self.engine.say(self.engine.evaluate(d["text"]))
        what = f"The app now says {now} for one like it, it said {was}." if now != was else f"The app stays at {now} for one like it."
        self._shop_changed(d, "Sold" if status == "sold" else "Did not sell", f"{d['name']} {'sold for' if status == 'sold' else 'did not sell at'} {m}. {what}")

    def reopen(self, d):
        """Takes back Sold or Didn't sell, with what the app learned from it."""
        if d["status"] == "up" or d not in self.shop:
            return
        self.book.remove(d["book"])
        d.update(status="up", closed=None, book=None)
        self._save("shop.json", self.shop)
        self._shop_changed(d, "Taken back", f"{d['name']} is in your shop again.")

    def forget_deal(self, d):
        """Removes the row only. Prices already learned from it stay in the price book."""
        self.shop = [x for x in self.shop if x is not d]
        self._save("shop.json", self.shop)
        self._prices_changed("Removed from your shop list.")

    def _shop_changed(self, d, title, text):
        if shop.keeps(self.last) and shop.same(d, self.last.item, self.last.base):
            self.evaluate(self.last.text, quiet=True)
        if self.settings["overlay"] and self.overlay.isVisible():
            self.overlay.show_notice(title, [text], 5)
        self._prices_changed(text)

    def _learn(self, r, price, kind, text="", tries=None):
        return self.book.add(self.engine, r.slot, r.base, r.item.name, r.affixes, price, kind, r.plain, r.item, tries, text)

    def record(self, r, kind="sold"):
        if not r or not r.slot or r.item.rarity == "Unique" or not r.affixes:
            self.window.status.setText("Only magic and rare gear with known affixes can go in the price book.")
            return
        note = note_price(r.text)
        d = PriceDialog(self.window if self.window.isVisible() else None, f"{r.item.name}, {r.base}", self.engine, self._ex(*note) if note else r.ask[0] if r.ask else r.price, kind)
        d.setStyleSheet(T.QSS)
        if d.exec() and d.value()[0] > 0:
            price, kind = d.value()
            if kind == "shop":
                row = self._put(r, price)
                self._shop_changed(row, "Memorized", f"{row['name']} is in your shop for {self.engine.money(price)}. Mark it under My shop when it sells, or when it does not.")
                return
            deal = shop.find(self.shop, r.item, r.base)
            if deal and deal["status"] == "up" and kind in ("sold", "nosale"):
                shop.put(self.shop, r, r.text, price)
                self.settle(deal, "sold" if kind == "sold" else "unsold")
                return
            self._learn(r, price, kind, r.text)
            self.evaluate(r.text, quiet=True)
            self._prices_changed("Price saved.")

    def record_combo(self, row):
        c = row["combo"]
        d = PriceDialog(self.window, f"{c['name']}. " + ", ".join(f.text for f in row["affixes"]), self.engine, row["ex"])
        if d.exec() and d.value()[0] > 0:
            self.book.add(self.engine, c["slot"], row["base"], c["name"], row["affixes"], d.value()[0], d.value()[1])
            self._prices_changed("Reference saved.")

    def forget(self, ts):
        self.book.remove(ts)
        self._prices_changed("Price removed.")

    def _prices_changed(self, message):
        self.window.go(self.window.pages.currentIndex())
        self.window.status.setText(message)

    # -- updates --------------------------------------------------------------------
    def _minute(self):
        if self.settings["auto_refresh"]:
            self.refresh()
        if self.settings["updates"]:
            self.look_for_update()

    def look_for_update(self, manual=False):
        """Asks GitHub for the newest version number, once a day or by the button. Nothing is downloaded."""
        u = self.updates
        if self.looking or not self.network or not u.repo:
            return
        if not u.due(manual):
            if manual:
                self.window.fill_update("Just checked. Try again in half a minute.")
            return
        self.looking, u.tried = True, time.monotonic()

        def work():
            try:
                self.looked.emit(u.ask(), "", manual)
            except UpdateError as e:
                self.looked.emit("", str(e), manual)
            except Exception as e:
                self.looked.emit("", f"GitHub's answer could not be read ({type(e).__name__}).", manual)
        threading.Thread(target=work, daemon=True).start()

    def _looked(self, version, err, manual):
        self.looking = False
        if version:
            self.updates.keep(version)
        self.window.fill_update(err if manual else "")
        told = self.updates.tell()
        if told and not manual:             # who pressed the button sees the answer there
            self.news.emit(told)

    def open_update(self):
        if self.updates.repo:
            webbrowser.open(self.updates.page)

    def open_github(self):
        if self.updates.repo:
            webbrowser.open(self.updates.link)

    # -- market refresh -----------------------------------------------------------
    def refresh(self, manual=False):
        if self.refreshing or not self.network:
            return
        if not self.market.due(manual):
            if manual:
                self.window.status.setText("Just refreshed. New prices come once an hour.")
            return
        if not manual and self.market_error and time.time() - getattr(self, "tried", 0) < 900:
            return
        self.refreshing, self.tried = True, time.time()
        if self.window.pages.currentIndex() == 3:
            self.window.fill_market()

        def work(m=self.market):
            try:
                m.refresh()
                err = ""
            except MarketError as e:
                err = str(e)
            except Exception as e:          # never let a data surprise stop the evaluator
                err = f"The price data could not be read ({type(e).__name__}). Cached prices stay in use."
            self.fetched.emit(err)
        threading.Thread(target=work, daemon=True).start()

    def _fetched(self, err):
        self.refreshing, self.market_error = False, err
        if self.market.rates:
            self.engine.rates = dict(self.market.rates)
        self.engine.costs.update(self.market.state["costs"])
        self.engine.uniques = self.market.unique_index()
        if self.window.pages.currentIndex() in (2, 3, 6):
            self.window.go(self.window.pages.currentIndex())
        self._status()

    def _status(self):
        a = self.market.age
        self.window.status.setText(f"1 div = {self.engine.rates['ex']:.0f} ex\n1 chaos = {self.engine.chaos:.0f} ex\n" + ("Built-in rates" if a is None else "Rates are current" if a < 7200 else f"Rates are {a / 3600:.0f} h old") + ("\nLearning mode is on" if self.learning else "") + (f"\nMulti copy holds {len(self.stack.items)}" if self.stack.on else ""))

    # -- settings ---------------------------------------------------------------------
    def change(self, d):
        old = self.settings["league"]
        self.settings.update(d)
        self._save("settings.json", self.settings)
        self._apply()
        if self.settings["league"] != old and self.settings["league"]:
            self.market = Market(self.home, self.settings["league"], self.settings["contact"])
            self.engine.uniques, self.market_error = self.market.unique_index(), ""
            self._lessons()
            if self.market.rates:
                self.engine.rates = dict(self.market.rates)
            self.refresh(True)

    def _apply(self):
        s, o = self.settings, self.overlay
        self.engine.set.update(s)
        self.stack.items_only = bool(s["stack_items"])
        self.sounds.volume = int(s["volume"])
        o.alpha = s["opacity"] / 100
        o.animate = s["animate"]
        o.seconds.update(treasure=s["hold"], craft=s["hold"], market=min(9, s["hold"]))
        if s["pos"]:
            o.place(*s["pos"])
        elif not o.isVisible():
            o.place(-9999, -9999)
        o.update()

    def open_window(self, page=None):
        w = self.window
        if page is not None:
            w.go(page)
        w.showNormal() if w.isMinimized() else w.show()
        w.raise_()
        w.activateWindow()


def main():
    sys.excepthook = log_error
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ExilesAssay")
    qt = QApplication(sys.argv)
    qt.setApplicationName(APP)
    qt.setStyle("Fusion")
    qt.setQuitOnLastWindowClosed(False)
    T.load_fonts()
    qt.setFont(T.plain(15))
    icon = QIcon(str(T.ASSETS / "art" / "icon.ico"))
    qt.setWindowIcon(icon)
    HOME.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(HOME / "app.lock"))
    if not lock.tryLock(100):
        QMessageBox.information(None, APP, "Exile's Assay is already running. Look for the gold seal in the system tray.")
        return 0
    c = Controller(qt)
    tray, menu = QSystemTrayIcon(icon), QMenu()
    menu.setStyleSheet(T.QSS)
    for t, fn in (("Open", lambda: c.open_window()), ("My shop", lambda: c.open_window(5)), ("Learning", lambda: c.open_window(6)), ("Tier list", lambda: c.open_window(2)), ("Settings", lambda: c.open_window(4)), ("Quit", qt.quit)):
        a = QAction(t, menu)
        a.triggered.connect(lambda _=0, f=fn: f())
        menu.addAction(a)
    learn = QAction("Learning mode", menu)
    learn.setToolTip("Lets priced listings you copy change the prices of like items. The Learning page explains it.")
    menu.setToolTipsVisible(True)
    learn.setCheckable(True)
    learn.triggered.connect(c.set_learning)
    menu.insertAction(menu.actions()[-1], learn)
    multi = QAction("Multi copy", menu)
    multi.setToolTip("Holds everything you copy until you press Ctrl+V once. The Multi copy page shows what it holds.")
    multi.setCheckable(True)
    multi.triggered.connect(c.set_stack)
    menu.insertAction(menu.actions()[-1], multi)
    get, git = QAction("", menu), QAction("GitHub page", menu)
    get.triggered.connect(lambda _=0: c.open_update())
    git.triggered.connect(lambda _=0: c.open_github())
    menu.insertAction(menu.actions()[-1], git)
    menu.insertAction(menu.actions()[0], get)

    def fresh():
        learn.setChecked(c.learning), multi.setChecked(c.stack.on)
        get.setText(f"Get version {c.updates.new}"), get.setVisible(bool(c.updates.new)), git.setVisible(bool(c.updates.repo))
    fresh()
    menu.aboutToShow.connect(fresh)
    c.news.connect(lambda v: tray.showMessage(APP, f"Version {v} is out. Click here to see it on GitHub.", icon, 10000))
    tray.messageClicked.connect(c.open_update)
    tray.setContextMenu(menu)
    tray.setToolTip(APP)
    tray.activated.connect(lambda why: c.open_window() if why == QSystemTrayIcon.Trigger else None)
    tray.show()
    if not QSystemTrayIcon.isSystemTrayAvailable():
        qt.setQuitOnLastWindowClosed(True)
    c.open_window(0)
    return qt.exec()
