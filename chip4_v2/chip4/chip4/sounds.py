"""Subtle retro beeps. WAV files are synthesised once into ~/.cache/chip4/sounds."""
from __future__ import annotations

import math
import random
import shutil
import struct
import subprocess
import wave
from pathlib import Path

from .paths import CACHE_DIR
from .settings import Settings

RATE = 22050
VERSION = "v1"


def _tone(freq: float, ms: int, vol: float = 0.5, shape: str = "square", end_freq: float | None = None) -> list[int]:
    n = int(RATE * ms / 1000)
    out = []
    phase = 0.0
    attack = max(1, int(RATE * 0.004))
    release = max(1, int(n * 0.35))
    for i in range(n):
        f = freq if end_freq is None else freq + (end_freq - freq) * i / max(1, n - 1)
        phase += f / RATE
        frac = phase % 1.0
        if shape == "square":
            s = 1.0 if frac < 0.5 else -1.0
        elif shape == "saw":
            s = 2.0 * frac - 1.0
        else:
            s = math.sin(2 * math.pi * frac)
        env = min(1.0, i / attack) * min(1.0, (n - i) / release)
        out.append(int(32767 * vol * env * s))
    return out


def _silence(ms: int) -> list[int]:
    return [0] * int(RATE * ms / 1000)


def _write(path: Path, samples: list[int]) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", max(-32768, min(32767, s))) for s in samples))


def _definitions() -> dict[str, list[int]]:
    gap = _silence(25)
    d = {
        "start": _tone(784, 55, 0.35) + gap + _tone(1175, 80, 0.35),
        "done": _tone(1175, 60, 0.35) + gap + _tone(880, 60, 0.35) + gap + _tone(659, 120, 0.35),
        "error": _tone(220, 140, 0.4, "saw") + gap + _tone(147, 260, 0.4, "saw"),
        "ask": _tone(988, 55, 0.35) + _silence(60) + _tone(988, 55, 0.35),
    }
    for i, f in enumerate((1500, 1900, 2300, 1700)):
        d[f"tick{i}"] = _tone(f, 16, 0.22, "square")
    return d


class Sounds:
    """Plays sounds through QSoundEffect (falls back to `paplay`)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._dir = CACHE_DIR / "sounds"
        self._effects: dict[str, object] = {}
        self._ready = False
        self._qt_ok = True

    def _ensure_files(self) -> None:
        if self._ready:
            return
        self._dir.mkdir(parents=True, exist_ok=True)
        for name, samples in _definitions().items():
            p = self._dir / f"{VERSION}_{name}.wav"
            if not p.exists():
                _write(p, samples)
        self._ready = True

    def _effect(self, name: str):
        eff = self._effects.get(name)
        if eff is None:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QSoundEffect
            eff = QSoundEffect()
            eff.setSource(QUrl.fromLocalFile(str(self._dir / f"{VERSION}_{name}.wav")))
            self._effects[name] = eff
        eff.setVolume(max(0.0, min(1.0, self.settings.get_float("volume"))))
        return eff

    def play(self, name: str) -> None:
        if not self.settings.get_bool("sounds"):
            return
        if name == "tick":
            name = f"tick{random.randint(0, 3)}"
        try:
            self._ensure_files()
            if self._qt_ok:
                try:
                    self._effect(name).play()
                    return
                except Exception:
                    self._qt_ok = False
            if shutil.which("paplay"):
                subprocess.Popen(
                    ["paplay", f"--volume={int(65536 * self.settings.get_float('volume'))}",
                     str(self._dir / f"{VERSION}_{name}.wav")],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
        except Exception:
            pass  # sound must never break the app
