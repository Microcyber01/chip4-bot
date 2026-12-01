"""Typed access to Chip4 settings (stored in SQLite)."""
from __future__ import annotations

from .db import Database

DEFAULTS = {
    "model": "claude-sonnet-5-5",
    "max_tokens": "4096",
    "sounds": "1",
    "volume": "0.35",
    "typing_cps": "110",
    "confirm_reads": "0",
    "face_color": "#ffffff",
    "hotkey": "Win+C",
    "provider": "claude",
    "oa_base_url": "",
    "oa_model": "",
    "win_x": "",
    "win_y": "",
}

MODELS = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]


class Settings:
    def __init__(self, db: Database):
        self._db = db

    def get(self, key: str) -> str:
        return self._db.get_setting(key, DEFAULTS.get(key, "")) or DEFAULTS.get(key, "")

    def get_bool(self, key: str) -> bool:
        return self.get(key).strip().lower() in ("1", "true", "yes", "on")

    def get_int(self, key: str) -> int:
        try:
            return int(float(self.get(key)))
        except ValueError:
            return int(float(DEFAULTS[key]))

    def get_float(self, key: str) -> float:
        try:
            return float(self.get(key))
        except ValueError:
            return float(DEFAULTS[key])

    def set(self, key: str, value) -> None:
        if isinstance(value, bool):
            value = "1" if value else "0"
        self._db.set_setting(key, str(value))
