"""Runs on GitHub once an hour (.github/workflows/prices.yml), not on anybody's PC: gets the prices from poe.ninja and leaves one file per league.
Every copy of the app reads those files, so poe.ninja has one caller however many people use the app.   python -m assay.feed <folder>"""
import json
import sys
import tempfile
import time
from pathlib import Path

from .market import Market, MarketError, feed_name

LEAGUES = ("Conquerors of Wraeclast", "HC Conquerors of Wraeclast", "Standard", "Hardcore")          # the ones in Settings. A new league goes in both
KEEP = ("league", "at", "rates", "uniques", "costs", "etag")


def update(folder, league):
    """Gets one league. Returns what went wrong, if anything. The old file then stays."""
    file = Path(folder) / f"{feed_name(league)}.json"
    with tempfile.TemporaryDirectory() as tmp:
        if file.exists():
            (Path(tmp) / "market.json").write_bytes(file.read_bytes())                 # with its ETags, so unchanged pages are not sent again
        m, said = Market(Path(tmp), league, repo=""), ""
        before = m.state["at"]
        try:
            m.refresh()
        except MarketError as e:
            said = str(e)
        if m.rates and m.state["at"] != before:
            file.write_text(json.dumps({k: m.state[k] for k in KEEP}, separators=(",", ":")), encoding="utf-8")
    return said


def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for n, league in enumerate(LEAGUES):
        time.sleep(2 if n else 0)
        said = update(folder, league)
        print(f"{league}: {said or 'done'}")
    main_file = folder / f"{feed_name(LEAGUES[0])}.json"
    age = (time.time() - json.loads(main_file.read_text(encoding="utf-8"))["at"]) / 3600 if main_file.exists() else None
    return age is None or 24 <= age < 26           # GitHub mails the owner when a run fails. So: once a day has gone by, not every hour


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
