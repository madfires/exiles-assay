"""Four sounds, played with Windows' own player. Drop replacement .wav files into assets/sounds to change them."""
import array
import sys
import wave
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "assets" / "sounds"


class Sounds:
    def __init__(self, cache: Path):
        self.cache, self.volume, self.muted, self.last = Path(cache), 75, False, None

    def _file(self, name, soft=False):
        volume = self.volume // 3 if soft else self.volume
        src = SRC / f"{name}.wav"          # the curve below is part of the cached name, so an update never plays an old copy
        if volume >= 100 or not src.exists():
            return src
        out = self.cache / f"{name}_{volume}_{src.stat().st_size}_{int(src.stat().st_mtime)}_b.wav"
        if not out.exists():
            with wave.open(str(src)) as w:
                p, data = w.getparams(), array.array("h", w.readframes(w.getnframes()))
            if p.sampwidth != 2:
                return src
            k = (volume / 100) ** 1.3
            self.cache.mkdir(parents=True, exist_ok=True)
            with wave.open(str(out), "wb") as w:
                w.setparams(p)
                w.writeframes(array.array("h", (int(x * k) for x in data)).tobytes())
        return out

    def warm(self):
        for n in ("vendor", "market", "treasure", "craft"):
            self._file(n)
        self._file("market", True)

    def play(self, name, soft=False):
        self.last = name
        if self.muted or self.volume <= 0 or name == "skip" or sys.platform != "win32":
            return
        import winsound
        try:
            winsound.PlaySound(str(self._file(name, soft)), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass
