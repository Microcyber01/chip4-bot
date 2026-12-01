#!/usr/bin/env python3
"""Register (or remove) the GNOME custom keyboard shortcut Super+C -> `chip4 --toggle`.

Works on Ubuntu's GNOME desktop under both X11 and Wayland, because the shortcut is
handled by the desktop itself and simply runs `chip4 --toggle`.

Usage: set_hotkey.py [--remove] [--binding '<Super>c'] [--command /path/to/chip4]
"""
import argparse
import ast
import os
import subprocess
import sys

LIST_SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
ITEM_SCHEMA = LIST_SCHEMA + ".custom-keybinding"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
SLOT = "chip4"
CONFLICT_SCHEMAS = [
    "org.gnome.desktop.wm.keybindings", "org.gnome.shell.keybindings",
    "org.gnome.mutter.keybindings", "org.gnome.mutter.wayland.keybindings", LIST_SCHEMA,
]


def gs(*args):
    return subprocess.run(["gsettings", *args], capture_output=True, text=True)


def get_list():
    out = gs("get", LIST_SCHEMA, "custom-keybindings").stdout.strip()
    if out.startswith("@as"):
        out = out[3:].strip()
    try:
        return list(ast.literal_eval(out))
    except (ValueError, SyntaxError):
        return []


def set_list(items):
    gs("set", LIST_SCHEMA, "custom-keybindings", repr(items))


def find_conflicts(binding):
    found = []
    for schema in CONFLICT_SCHEMAS:
        res = gs("list-recursively", schema)
        for line in res.stdout.splitlines():
            if f"'{binding}'" in line and "chip4" not in line:
                found.append(line.strip())
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--binding", default="<Super>c")
    ap.add_argument("--command", default=os.path.expanduser("~/.local/bin/chip4"))
    a = ap.parse_args()

    if subprocess.run(["which", "gsettings"], capture_output=True).returncode != 0:
        print("gsettings not found: this is not a GNOME desktop. Bind your shortcut manually to:")
        print(f"    {a.command} --toggle")
        return 1

    path = f"{BASE}{SLOT}/"
    items = get_list()
    if a.remove:
        if path in items:
            items.remove(path)
            set_list(items)
        gs("reset-recursively", f"{ITEM_SCHEMA}:{path}")
        print("Removed the Chip4 shortcut.")
        return 0

    conflicts = find_conflicts(a.binding)
    if conflicts:
        print(f"Warning: {a.binding} is already used by:")
        for c in conflicts:
            print("   ", c)
        print("Chip4's shortcut is registered anyway; change one of them in Settings > Keyboard.")

    if path not in items:
        items.append(path)
        set_list(items)
    target = f"{ITEM_SCHEMA}:{path}"
    gs("set", target, "name", "Chip4")
    gs("set", target, "command", f"{a.command} --toggle")
    gs("set", target, "binding", a.binding)
    print(f"Shortcut registered: {a.binding} -> {a.command} --toggle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
