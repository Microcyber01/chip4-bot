"""The angular 'terminal' frame used across the UI: two chamfered corners, a thin border and L-shaped
corner brackets, drawn in the theme (accent) color. Used for the main window, dialogs, text boxes,
buttons and message bubbles."""
from __future__ import annotations

import weakref

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygon, QPolygonF, QRegion
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QComboBox, QDialog, QFrame, QLabel, QLineEdit, QListWidget,
    QPlainTextEdit, QPushButton, QTextEdit, QWidget,
)

_accent = QColor("#19e6d0")
_overlays: "weakref.WeakSet[FrameDecor]" = weakref.WeakSet()


def set_accent(color) -> None:
    """Change the frame color everywhere (called when the Theme Color changes)."""
    global _accent
    _accent = QColor(color)
    for o in list(_overlays):
        o.update()


def accent() -> QColor:
    return QColor(_accent)


def _polygon(w: float, h: float, c: float) -> QPolygonF:
    """Rectangle with the top-right and bottom-left corners cut."""
    return QPolygonF([QPointF(0, 0), QPointF(w - c, 0), QPointF(w, c),
                      QPointF(w, h), QPointF(c, h), QPointF(0, h - c)])


def paint_frame(p: QPainter, width: int, height: int, chamfer: int, bracket: int,
                fill: QColor | None = None, border_alpha: int = 100) -> None:
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(0.5, 0.5)
    w, h = width - 1, height - 1
    shape = _polygon(w, h, chamfer)
    if fill is not None:
        p.setPen(Qt.NoPen)
        p.setBrush(fill)
        p.drawPolygon(shape)
    p.setBrush(Qt.NoBrush)
    border = QColor(_accent)
    border.setAlpha(border_alpha)
    p.setPen(QPen(border, 1))
    p.drawPolygon(shape)
    if bracket:
        p.setPen(QPen(_accent, 2))
        p.drawLine(0, 0, bracket, 0)
        p.drawLine(0, 0, 0, bracket)
        p.drawLine(w, h, w - bracket, h)
        p.drawLine(w, h, w, h - bracket)


class FramePanel(QFrame):
    """Main window body (translucent black with the full frame)."""
    CHAMFER, BRACKET = 15, 25

    def __init__(self, parent=None):
        super().__init__(parent)
        self.accent = QColor("#19e6d0")

    def paintEvent(self, _event):  # noqa: N802
        p = QPainter(self)
        paint_frame(p, self.width(), self.height(), self.CHAMFER, self.BRACKET, QColor(0, 0, 0, 220))
        p.end()


class FrameDecor(QWidget):
    """Gives any widget the chamfered shape: the widget is clipped to the polygon (mask) and this transparent
    overlay draws the border (brighter on hover/focus) and optional corner brackets."""

    def __init__(self, target: QWidget, chamfer: int = 6, bracket: int = 0, alpha: int = 90):
        super().__init__(target)
        self.target, self.chamfer, self.bracket, self.alpha = target, chamfer, bracket, alpha
        self._hover = False
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        _overlays.add(self)
        target.installEventFilter(self)
        self._sync()

    def _cut(self) -> int:
        return max(2, min(self.chamfer, self.target.width() // 3, self.target.height() // 3))

    def _sync(self) -> None:
        t = self.target
        w, h = t.width(), t.height()
        self.setGeometry(0, 0, w, h)
        self.raise_()
        if w > 8 and h > 8:
            c = self._cut()
            t.setMask(QRegion(QPolygon([QPoint(0, 0), QPoint(w - c, 0), QPoint(w, c),
                                        QPoint(w, h), QPoint(c, h), QPoint(0, h - c)])))

    def eventFilter(self, obj, ev):  # noqa: N802
        if obj is self.target:
            t = ev.type()
            if t in (QEvent.Resize, QEvent.Show):
                self._sync()
            elif t in (QEvent.Enter, QEvent.Leave):
                self._hover = t == QEvent.Enter
                self.update()
            elif t in (QEvent.FocusIn, QEvent.FocusOut, QEvent.EnabledChange):
                self.update()
        return False

    def paintEvent(self, _event):  # noqa: N802
        t = self.target
        fw = QApplication.focusWidget()
        focused = fw is not None and (fw is t or t.isAncestorOf(fw))
        alpha = 40 if not t.isEnabled() else 255 if (focused or self._hover) else self.alpha
        p = QPainter(self)
        paint_frame(p, self.width(), self.height(), self._cut(), self.bracket, None, alpha)
        p.end()


def frame(widget: QWidget, chamfer: int = 6, bracket: int = 0, alpha: int = 90) -> None:
    """Give one widget the frame style (idempotent)."""
    if widget.property("framed"):
        return
    widget.setProperty("framed", True)
    FrameDecor(widget, chamfer, bracket, alpha)


_FRAMED_TYPES = (QPushButton, QLineEdit, QComboBox, QAbstractSpinBox, QPlainTextEdit, QTextEdit, QListWidget)
_COMPOSITE = (QComboBox, QAbstractSpinBox)


def decorate_tree(root: QWidget) -> None:
    """Frame every text box, button, list and drop-down below `root` (not the parts inside composites)."""
    for w in root.findChildren(QWidget):
        if not isinstance(w, _FRAMED_TYPES) or w.property("framed"):
            continue
        par = w.parent()
        if isinstance(par, _COMPOSITE) or (par is not None and isinstance(par.parent(), _COMPOSITE)):
            continue  # the line edit inside a combo box / spin box
        frame(w, 6 if min(w.height(), 40) < 40 else 8)


class FramedDialog(QDialog):
    """Frameless dialog with the full frame, a title, a close button and drag-to-move."""
    CHAMFER, BRACKET = 15, 25

    def __init__(self, parent=None, flags=Qt.Dialog):
        super().__init__(parent, flags | Qt.FramelessWindowHint)
        self.setObjectName("framed")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setContentsMargins(14, 44, 14, 14)
        self._title = QLabel("", self)
        self._title.setObjectName("brand")
        self._close = QPushButton("\u2715", self)
        self._close.setObjectName("iconBtn")
        self._close.setCursor(Qt.PointingHandCursor)
        self._close.clicked.connect(self.reject)
        self._decorated = False

    def setWindowTitle(self, title: str) -> None:  # noqa: N802
        super().setWindowTitle(title)
        self._title.setText(title.upper())
        self._title.adjustSize()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._title.move(24, 16)
        self._close.move(self.width() - 18 - self._close.width(), 12)
        self._close.raise_()

    def paintEvent(self, _event):  # noqa: N802
        p = QPainter(self)
        paint_frame(p, self.width(), self.height(), self.CHAMFER, self.BRACKET, QColor(0, 0, 0, 246))
        p.end()

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton and event.position().y() < 40 and self.windowHandle():
            self.windowHandle().startSystemMove()
            return
        super().mousePressEvent(event)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self._decorated:  # frame the controls once the subclass has built them
            self._decorated = True
            decorate_tree(self)
