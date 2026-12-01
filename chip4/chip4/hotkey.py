"""Global shortcut description: parsing, formatting and validation (Qt-free, used by settings)."""
from __future__ import annotations

MOD_ORDER = ["Ctrl", "Alt", "Shift", "Win"]
MOD_FLAGS = {"Alt": 0x1, "Ctrl": 0x2, "Shift": 0x4, "Win": 0x8}  # Windows RegisterHotKey values
_ALIASES = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift",
            "win": "Win", "windows": "Win", "super": "Win", "meta": "Win"}
KEY_NAMES = ([chr(c) for c in range(ord("A"), ord("Z") + 1)] + [str(d) for d in range(10)]
             + [f"F{n}" for n in range(1, 13)] + ["Space"])
DEFAULT = "Win+C"


def split(shortcut: str) -> tuple[list[str], str]:
    """'ctrl+alt+c' -> (['Ctrl', 'Alt'], 'C'). Raises ValueError when invalid."""
    tokens = [t.strip() for t in (shortcut or "").split("+") if t.strip()]
    if len(tokens) < 2:
        raise ValueError("A shortcut needs at least one modifier (Ctrl, Alt, Shift or Win) and a key.")
    mods: list[str] = []
    for tok in tokens[:-1]:
        name = _ALIASES.get(tok.lower())
        if name is None:
            raise ValueError(f"Unknown modifier: {tok}")
        if name not in mods:
            mods.append(name)
    raw = tokens[-1]
    key = {k.lower(): k for k in KEY_NAMES}.get(raw.lower())
    if key is None:
        raise ValueError(f"Unsupported key: {raw}")
    return [m for m in MOD_ORDER if m in mods], key


def format_shortcut(mods: list[str], key: str) -> str:
    ordered = [m for m in MOD_ORDER if m in mods]
    return "+".join(ordered + [key])


def normalize(shortcut: str) -> str:
    mods, key = split(shortcut)
    return format_shortcut(mods, key)


def virtual_key(key: str) -> int:
    if key == "Space":
        return 0x20
    if key.startswith("F") and key[1:].isdigit():
        return 0x70 + int(key[1:]) - 1
    return ord(key)  # letters and digits: the virtual-key code equals the ASCII code


def parse(shortcut: str) -> tuple[int, int]:
    """Return (modifier flags, virtual key code) for Windows RegisterHotKey."""
    mods, key = split(shortcut)
    flags = 0
    for m in mods:
        flags |= MOD_FLAGS[m]
    return flags, virtual_key(key)
