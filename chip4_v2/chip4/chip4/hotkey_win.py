"""Windows global shortcut using RegisterHotKey, delivered through Qt's native event filter.

Only imported on Windows. A WM_HOTKEY message arrives on the main thread, so no extra thread is needed.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer

from . import hotkey

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 0x4C4  # application-defined ids are 0x0000-0xBFFF
ERROR_HOTKEY_ALREADY_REGISTERED = 1409


class WinHotkey(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self._callback = callback
        self._registered = False
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
        self._user32.RegisterHotKey.restype = wt.BOOL
        self._user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
        self._user32.UnregisterHotKey.restype = wt.BOOL

    def register(self, shortcut: str) -> str | None:
        """(Re)register the shortcut. Returns an error message, or None on success."""
        self.unregister()
        try:
            flags, vk = hotkey.parse(shortcut)
        except ValueError as exc:
            return str(exc)
        if not self._user32.RegisterHotKey(None, HOTKEY_ID, flags | MOD_NOREPEAT, vk):
            code = ctypes.get_last_error()
            if code == ERROR_HOTKEY_ALREADY_REGISTERED:
                return (f"The shortcut {shortcut} is already used by Windows or another program. "
                        "Choose a different one in settings (for example Ctrl+Alt+C).")
            return f"Could not register the shortcut {shortcut} (Windows error {code}). Choose another one in settings."
        self._registered = True
        return None

    def unregister(self) -> None:
        if self._registered:
            self._user32.UnregisterHotKey(None, HOTKEY_ID)
            self._registered = False

    def nativeEventFilter(self, eventType, message):  # noqa: N802
        try:
            kind = bytes(eventType)
        except Exception:  # noqa: BLE001
            kind = b""
        if kind == b"windows_generic_MSG":
            msg = wt.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                QTimer.singleShot(0, self._callback)
                return True, 0
        return False, 0
