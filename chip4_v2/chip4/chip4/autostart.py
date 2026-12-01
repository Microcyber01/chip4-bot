"""Enable / disable starting Chip4 with the desktop session.

Linux: XDG autostart entry.  Windows: HKCU\\...\\Run registry value.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "Chip4"


# ---------------------------------------------------------------- Linux
def autostart_file() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "autostart" / "chip4.desktop"


def launcher_command() -> str:
    p = Path.home() / ".local" / "bin" / "chip4"
    if p.exists():
        return f'"{p}"' if " " in str(p) else str(p)
    return f"{sys.executable} -m chip4"


# ---------------------------------------------------------------- Windows
def _windows_command() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    launcher = Path(__file__).resolve().parent.parent / "chip4_launcher.pyw"
    return f'"{pythonw if pythonw.exists() else exe}" "{launcher}" --background'


def is_enabled() -> bool:
    if IS_WINDOWS:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, RUN_NAME)
            return True
        except OSError:
            return False
    return autostart_file().exists()


def set_enabled(enabled: bool) -> None:
    if IS_WINDOWS:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, _windows_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_NAME)
                except FileNotFoundError:
                    pass
        return
    f = autostart_file()
    if enabled:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Chip4\n"
            "Comment=Chip4 AI desktop assistant\n"
            f"Exec={launcher_command()} --background\n"
            "Icon=chip4\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
    else:
        try:
            f.unlink()
        except FileNotFoundError:
            pass
