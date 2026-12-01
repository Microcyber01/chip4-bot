"""The Chip4 orb: a flat black circle with a simple dot-matrix face.

Look: plain dots in one colour, no glow, no unlit dots (like the desktop dot-matrix clock).
The colour is customisable in settings. Only animates while the window is visible.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

COLS, ROWS = 17, 11
ERROR_COLOR = QColor(255, 80, 60)
GAZE = [0, 0, 0, -1, 0, 0, 1, 0]

Pixels = set


def _eye_rect(x0: int, y0: int, w: int, h: int) -> Pixels:
    pts = set()
    for dy in range(h):
        for dx in range(w):
            if w >= 3 and h >= 3 and dy in (0, h - 1) and dx in (0, w - 1):
                continue  # rounded corners
            pts.add((x0 + dx, y0 + dy))
    return pts


def _eyes(dx: int = 0, dy: int = 0, h: int = 5, w: int = 4) -> Pixels:
    y0 = 4 - h // 2 + dy
    return _eye_rect(3 + dx, y0, w, h) | _eye_rect(10 + dx, y0, w, h)


def face_pixels(state: str, t: float) -> Pixels:
    if state == "idle":
        blink = (t % 4.3) < 0.14 or (t % 7.1) < 0.12
        dx = GAZE[int(t / 1.9) % len(GAZE)]
        pts = _eyes(dx, 0, 1 if blink else 5)
        pts |= {(6, 8), (10, 8), (7, 9), (8, 9), (9, 9)}  # little smile
        return pts
    if state == "listening":
        return _eyes(0, 1, 6) | {(7, 9), (8, 9), (9, 9)}
    if state == "thinking":
        dx = int(round(2 * math.sin(t * 2.4)))
        pts = _eyes(dx, 0, 4)
        for i in range(int(t * 3.5) % 4):
            if i < 3:
                pts.add((6 + 2 * i, 9))
        return pts
    if state == "typing":
        phase = int(t * 2.2) % 5
        if phase == 2:
            pts = _eyes(0, 0, 2)          # quick squint / blink
        elif phase == 4:
            pts = _eyes(0, 1, 5)          # glance down at the keys
        else:
            pts = _eyes(0, 0, 5)
        seed = int(t * 9)
        for c in range(5, 12):            # mouth equaliser
            hh = 1 + (seed * (c + 2) * 7 + c * 13) % 3
            for r in range(hh):
                pts.add((c, 9 - r))
        return pts
    if state == "happy":
        bounce = 1 if int(t * 6) % 2 else 0
        pts = set()
        for x0 in (2, 10):
            for i, off in enumerate((2, 1, 0, 1, 2)):  # ^ shape
                pts.add((x0 + i, 3 + bounce + off))
        pts |= {(5, 8), (11, 8)} | {(x, 9) for x in range(6, 11)}  # big smile
        return pts
    if state == "error":
        shift = 1 if int(t * 8) % 5 == 0 else 0  # glitch
        pts = set()
        for x0 in (2, 10):
            for i in range(5):
                pts.add((x0 + i + shift, 2 + i))
                pts.add((x0 + 4 - i + shift, 2 + i))
        pts |= {(x, 9) for x in range(6, 11)} | {(5, 10), (11, 10)}  # frown
        return pts
    return set()


class FaceWidget(QWidget):
    SIZE = 210

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._color = QColor(255, 255, 255)
        self._base = "idle"
        self._override: tuple[str, float] | None = None
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(40)  # 25 fps
        self._timer.timeout.connect(self.update)

    # ---- colour / state API ---------------------------------------------
    def set_color(self, color: QColor) -> None:
        if color.isValid():
            self._color = QColor(color)
            self.update()

    def set_state(self, state: str) -> None:
        self._base = state

    def flash(self, state: str, ms: int) -> None:
        """Show `state` for a while, then fall back to the base state."""
        self._override = (state, time.monotonic() + ms / 1000.0)

    def current_state(self) -> str:
        if self._override and time.monotonic() < self._override[1]:
            return self._override[0]
        self._override = None
        return self._base

    # ---- animation lifecycle (no CPU use while hidden) -------------------
    def showEvent(self, event):  # noqa: N802
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event):  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    # ---- painting -------------------------------------------------------
    def paintEvent(self, _event):  # noqa: N802
        state = self.current_state()
        t = time.monotonic() - self._t0
        color = ERROR_COLOR if state == "error" else self._color
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2
        R = self.width() * 0.36

        # flat black orb with a thin rim
        rim = QColor(color)
        rim.setAlpha(70)
        p.setBrush(QColor(6, 6, 7))
        p.setPen(QPen(rim, 1.5))
        p.drawEllipse(QPointF(cx, cy), R, R)

        # dots: lit ones only, flat, same colour
        pitch = R * 1.45 / COLS
        ox = cx - COLS * pitch / 2 + pitch / 2
        oy = cy - ROWS * pitch / 2 + pitch / 2
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for (x, y) in face_pixels(state, t):
            if 0 <= x < COLS and 0 <= y < ROWS:
                p.drawEllipse(QPointF(ox + x * pitch, oy + y * pitch), pitch * 0.42, pitch * 0.42)
        p.end()
