"""Says when a newer version is on GitHub. It asks for the newest release once a day and never downloads or installs anything.
Off for good while REPO in __init__.py is empty."""
from __future__ import annotations
import json
import math
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import REPO, VERSION

EVERY, AGAIN, MANUAL = 86400, 3600, 30      # seconds between two checks: by itself, after one that failed, by the button


class UpdateError(Exception):
    pass


def numbers(version):
    """'v1.36.0' as (1, 36), to compare. None for a name that is no version."""
    m = re.fullmatch(r"\s*v?(\d{1,5}(?:\.\d{1,5}){0,3})\s*", version if isinstance(version, str) else "", re.I)
    if not m:
        return None
    n = [int(x) for x in m[1].split(".")]
    while n and not n[-1]:
        n.pop()
    return tuple(n)


class Updates:
    def __init__(self, folder: Path, repo=None):
        repo = REPO if repo is None else repo
        self.repo = repo if re.fullmatch(r"[\w-]+/[\w.-]+", repo) else ""
        self.path, self.tried = Path(folder) / "update.json", None
        self.state = {"repo": self.repo, "at": 0, "version": "", "told": ""}
        try:
            old = json.loads(self.path.read_text(encoding="utf-8"))
            if old["repo"] == self.repo and isinstance(old["at"], (int, float)):
                self.state.update({k: old[k] for k in self.state})
        except (OSError, ValueError, KeyError, TypeError):
            pass

    # Made here and not taken from the answer, so the app opens no other address than the one built in.
    @property
    def link(self):
        return f"https://github.com/{self.repo}" if self.repo else ""

    @property
    def page(self):
        return self.link and self.link + "/releases/latest"

    @property
    def new(self):
        """The version that is out, if it is newer than this one."""
        n = numbers(self.state["version"])
        return self.state["version"] if self.repo and n and n > numbers(VERSION) else ""

    def due(self, manual=False):
        if not self.repo:
            return False
        waited = time.monotonic() - self.tried if self.tried is not None else math.inf
        return waited > MANUAL if manual else waited > AGAIN and not 0 <= time.time() - self.state["at"] < EVERY

    def ask(self):
        """The newest version on GitHub, such as '1.37.0'. Blocking. Run it off the interface thread."""
        head = {"User-Agent": f"ExilesAssay/{VERSION}", "Accept": "application/vnd.github+json"}
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{self.repo}/releases/latest", headers=head), timeout=20) as r:
                tag = json.loads(r.read(2_000_000))["tag_name"]
        except urllib.error.HTTPError as e:
            e.close()
            raise UpdateError({404: "There is no release on GitHub yet.", 403: "GitHub asked for a pause. Try again later.", 429: "GitHub asked for a pause. Try again later."}.get(e.code, f"GitHub answered with error {e.code}.")) from None
        except (KeyError, TypeError, ValueError):
            raise UpdateError("GitHub's answer could not be read.") from None
        except OSError:
            raise UpdateError("Could not reach GitHub.") from None
        if not numbers(tag):
            raise UpdateError("The newest release on GitHub has no version number.")
        return tag.strip().lstrip("vV")

    def keep(self, version):
        self.state.update(version=version, at=time.time())
        self._save()

    def tell(self):
        """The new version, if it was not announced yet. Once for each version."""
        v = self.new
        if not v or v == self.state["told"]:
            return ""
        self.state["told"] = v
        self._save()
        return v

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        tmp.replace(self.path)
