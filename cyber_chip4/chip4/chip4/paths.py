"""Filesystem locations used by Chip4 (XDG on Linux, AppData on Windows)."""
import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    _roaming = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    _local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    DATA_DIR = _roaming / "Chip4"
    CACHE_DIR = _local / "Chip4" / "cache"
    IPC_INFO = _local / "Chip4" / "ipc.json"
else:
    def _xdg(var: str, fallback: str) -> Path:
        return Path(os.environ.get(var) or (Path.home() / fallback))

    DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / "chip4"
    CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache") / "chip4"
    IPC_INFO = DATA_DIR / "ipc.json"

DB_PATH = DATA_DIR / "chip4.db"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
