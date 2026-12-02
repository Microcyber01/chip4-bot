"""Typed access to Chip4 settings (stored in SQLite)."""
from __future__ import annotations

from . import style
from .db import Database

DEFAULTS = {
    "model": "claude-sonnet-5-5",
    "max_tokens": "4096",
    "sounds": "1",
    "volume": "0.35",
    "typing_cps": "110",
    "confirm_reads": "0",
    "memory": "1",
    "face_color": "#ffffff",
    "app_name": "Chip4",
    "theme_color": "#19e6d0",
    "admin_enabled": "1",
    "screenshots": "1",
    "memory_facts": "1",
    "memory_confirm": "0",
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

    @property
    def db(self) -> Database:
        return self._db

    def app_name(self) -> str:
        """Display name (default 'Chip4'): printable characters only, at most 32."""
        name = " ".join("".join(ch for ch in self.get("app_name") if ch.isprintable()).split())[:32]
        return name or DEFAULTS["app_name"]

    def theme_color(self) -> str:
        return style.normalize_hex(self.get("theme_color")) or DEFAULTS["theme_color"]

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
