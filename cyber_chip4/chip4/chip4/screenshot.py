"""Screen capture for the screenshot tool. The picture lives in memory only: nothing is kept on disk
(the Wayland fallback uses a private temp folder that is deleted at once)."""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage

from .tools import ImageResult, ToolError

MAX_EDGE = 1568   # longest side sent to the AI (larger images only cost more and are resized anyway)
QUALITY = 80      # JPEG quality: small upload, text stays readable
_WAYLAND_TOOLS = [["gnome-screenshot", "-f", "{f}"], ["grim", "{f}"], ["spectacle", "-b", "-n", "-f", "-o", "{f}"]]


def _wayland() -> bool:
    return sys.platform.startswith("linux") and (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY")))


def _cli_capture() -> QImage:
    """Wayland does not let apps read the screen directly: use a helper tool that is allowed to."""
    tmp = tempfile.mkdtemp(prefix="chip4-shot-")
    path = os.path.join(tmp, "s.png")
    try:
        for argv in _WAYLAND_TOOLS:
            if not shutil.which(argv[0]):
                continue
            try:
                subprocess.run([a.replace("{f}", path) for a in argv], timeout=15, capture_output=True)
            except (OSError, subprocess.TimeoutExpired):
                continue
            img = QImage(path)
            if not img.isNull():
                return img
        raise ToolError("Could not capture the screen (Wayland blocks direct capture). "
                        "Install a screenshot tool: sudo apt install gnome-screenshot")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def grab(screen=None) -> ImageResult:
    """Capture the screen, shrink it and encode it as JPEG (base64) for the AI."""
    if _wayland():
        img = _cli_capture()
    else:
        screen = screen or QGuiApplication.primaryScreen()
        img = screen.grabWindow(0).toImage()
    if img.isNull():
        raise ToolError("The screen capture came back empty.")
    w, h = img.width(), img.height()
    if max(w, h) > MAX_EDGE:
        img = img.scaled(MAX_EDGE, MAX_EDGE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not img.convertToFormat(QImage.Format_RGB32).save(buf, "JPEG", QUALITY):
        raise ToolError("Could not encode the screenshot.")
    data = base64.b64encode(bytes(buf.data())).decode("ascii")
    return ImageResult(f"Screenshot of the screen ({w}x{h}, sent as {img.width()}x{img.height()}).",
                       "image/jpeg", data)
