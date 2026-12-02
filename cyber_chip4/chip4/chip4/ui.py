"""Main Chip4 window: orb, chat history, input box and the conversation controller."""
from __future__ import annotations

import time
from collections import deque

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from . import claude_client, memory, screenshot, secrets, style, tools
from .claude_client import ClaudeWorker
from .openai_client import OpenAIWorker
from .conversation import Conversation
from .db import Database
from .face import FaceWidget
from .frame import FramePanel, decorate_tree, frame, set_accent
from .paths import ASSETS_DIR
from .permissions import ask as ask_permission
from .settings import Settings
from .settings_dialog import SettingsDialog
from .sounds import Sounds

NOTE_COLORS = {"ok": "#4fd8a8", "err": "#ff7a66", "warn": "#ffc24a", "info": "#6f8a92"}
TICK_MS = 25
CHAT_MIN = 80   # smallest height of the chat area (the window starts compact)


class InputBox(QPlainTextEdit):
    """Starts one line high and grows with the text (up to MAX_H, then scrolls)."""
    submitted = Signal()
    height_changed = Signal()
    MIN_H, MAX_H = 40, 170

    def __init__(self):
        super().__init__()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setFixedHeight(self.MIN_H)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, *_args):
        lines = max(1, int(round(self.document().size().height())))
        h = lines * self.fontMetrics().lineSpacing() + int(self.document().documentMargin() * 2) + 16
        h = max(self.MIN_H, min(self.MAX_H, h))
        if h != self.height():
            self.setFixedHeight(h)
            self.height_changed.emit()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (event.modifiers() & Qt.ShiftModifier):
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class ChatView(QScrollArea):
    BUBBLE_MAX = 340
    content_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setObjectName("chat")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(6, 6, 6, 6)
        self._lay.setSpacing(8)
        self._lay.addStretch(1)  # keeps messages anchored to the bottom
        self.setWidget(inner)
        self._follow = True
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self._on_range)
        bar.actionTriggered.connect(lambda *_: QTimer.singleShot(0, self._update_follow))

    def _on_range(self, _mn, mx):
        if self._follow:
            self.verticalScrollBar().setValue(mx)

    def _update_follow(self):
        bar = self.verticalScrollBar()
        self._follow = bar.value() >= bar.maximum() - 4

    def wheelEvent(self, event):  # noqa: N802
        super().wheelEvent(event)
        self._update_follow()

    def content_height(self) -> int:
        """Height needed to show every message without scrolling."""
        lay = self._lay
        w = max(60, self.viewport().width())
        h = lay.heightForWidth(w) if lay.hasHeightForWidth() else -1
        if h < 0:
            h = lay.sizeHint().height()
        return h

    def scroll_bottom(self):
        bar = self.verticalScrollBar()
        if self._follow:
            bar.setValue(bar.maximum())

    def force_bottom(self):
        self._follow = True
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(self.verticalScrollBar().maximum()))

    def add_message(self, role: str, text: str = "") -> QLabel:
        label = QLabel()
        user = role == "user"
        label.setObjectName("userBubble" if user else "botBubble")
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText if user else Qt.MarkdownText)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        label.setMaximumWidth(self.BUBBLE_MAX)
        label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        label.setText(text)
        frame(label, 8, 0, 150 if user else 80)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if user:
            row.addStretch(1)
            row.addWidget(label)
        else:
            row.addWidget(label)
            row.addStretch(1)
        self._lay.addLayout(row)
        self.scroll_bottom()
        self.content_changed.emit()
        return label

    def add_note(self, text: str, kind: str = "info") -> None:
        label = QLabel(text)
        label.setObjectName("noteLabel")
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText)
        label.setStyleSheet(f"color: {NOTE_COLORS.get(kind, NOTE_COLORS['info'])};")
        self._lay.addWidget(label)
        self.scroll_bottom()
        self.content_changed.emit()

    def clear(self) -> None:
        while self._lay.count() > 1:
            item = self._lay.takeAt(1)
            self._delete_item(item)
        self._follow = True
        self.content_changed.emit()

    def _delete_item(self, item) -> None:
        w = item.widget()
        if w is not None:
            w.deleteLater()
            return
        lay = item.layout()
        if lay is not None:
            while lay.count():
                self._delete_item(lay.takeAt(0))
            lay.deleteLater()


class MainWindow(QWidget):
    quit_requested = Signal()
    hotkey_changed = Signal()
    settings_saved = Signal()
    W, H = 440, 680

    def __init__(self, db: Database, settings: Settings, sounds: Sounds):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Chip4")
        icon = ASSETS_DIR / "chip4.svg"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.db, self.settings, self.sounds = db, settings, sounds
        self.conv = Conversation(db)
        self._workers: set[ClaudeWorker] = set()
        self._worker: ClaudeWorker | None = None
        self._busy = False
        self._finishing = False
        self._cancelled = False
        self._error = False
        self._queue: deque[dict] = deque()
        self._cur: dict | None = None
        self._last_tick_sound = 0.0
        self._tick_accum = 0
        self._greeted = False
        self._fit_pending = False

        self.face = FaceWidget(self)
        self._apply_face_color()
        self.panel = FramePanel(self)
        self.panel.setObjectName("panel")
        self._build_panel()
        self._build_header()
        frame(self.chat, 10, 14, 90)
        decorate_tree(self)  # same angular frame on the input box, buttons and icons
        self.setFixedWidth(self.W)
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(self.W, min(self.H, geo.height() - 40))
        self._restore_position()

        self._type_timer = QTimer(self)
        self._type_timer.setInterval(TICK_MS)
        self._type_timer.timeout.connect(self._type_tick)

        self.conv.load_latest()
        self._render_history()
        self.apply_branding()
        self.apply_theme()
        self._fit_height()

    # ------------------------------------------------------------------ building
    def _build_panel(self) -> None:
        v = QVBoxLayout(self.panel)
        v.setContentsMargins(12, 58, 12, 12)
        v.setSpacing(8)
        self.status = QLabel("ready")
        self.status.setObjectName("status")
        self.status.setAlignment(Qt.AlignCenter)
        v.addWidget(self.status)
        self.chat = ChatView()
        v.addWidget(self.chat, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.input = InputBox()
        self.input.setObjectName("input")
        self.input.setPlaceholderText(f"Message {self.app_name()}...  (Enter = send, Shift+Enter = new line)")
        self.input.submitted.connect(self._send_or_stop)
        self.input.height_changed.connect(self._schedule_fit)
        self.chat.content_changed.connect(self._schedule_fit)
        self.chat.verticalScrollBar().rangeChanged.connect(self._schedule_fit)
        self.input.textChanged.connect(self._on_typing)
        row.addWidget(self.input, 1)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("sendBtn")
        self.send_btn.setFixedHeight(40)
        self.send_btn.clicked.connect(self._send_or_stop)
        row.addWidget(self.send_btn, 0, Qt.AlignBottom)
        v.addLayout(row)

    def _build_header(self) -> None:
        self.brand = QLabel(self.app_name().upper(), self)
        self.brand.setObjectName("brand")
        self.brand.adjustSize()
        self._btns = []
        for glyph, tip, slot in (
            ("\u2630", "Chat history", self._history_menu),
            ("+", "New chat", self._new_chat),
            ("\u2699", "Settings", lambda: self._open_settings()),
            ("\u2715", "Hide (Super+C)", self.hide_window),
        ):
            b = QPushButton(glyph, self)
            b.setObjectName("iconBtn")
            b.setToolTip(tip)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            self._btns.append(b)
        self.history_btn = self._btns[0]

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        w, h = self.width(), self.height()
        top = self._panel_top()
        self.panel.setGeometry(0, top, w, h - top)
        self.face.move((w - self.face.width()) // 2, 0)
        self.face.raise_()
        self.brand.move(18, top + 17)
        x = w - 16
        for b in reversed(self._btns):
            x -= b.width()
            b.move(x, top + 12)
            x -= 6
            b.raise_()

    # ------------------------------------------------------------------ compact window that grows
    def _panel_top(self) -> int:
        return int(self.face.height() * 0.62)

    def _max_height(self) -> int:
        screen = self.screen() or QGuiApplication.primaryScreen()
        return min(self.H, screen.availableGeometry().height() - 40)

    def _schedule_fit(self, *_args) -> None:
        if not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(16, self._fit_height)

    def _fit_height(self) -> None:
        """Window height = orb area + fixed parts + chat content, between compact and full size."""
        self._fit_pending = False
        lay = self.panel.layout()
        m = lay.contentsMargins()
        fixed = (m.top() + m.bottom() + self.status.sizeHint().height()
                 + max(self.input.height(), self.send_btn.height()) + 2 * lay.spacing())
        top = self._panel_top()
        max_chat = max(CHAT_MIN, self._max_height() - top - fixed)
        chat_h = max(CHAT_MIN, min(max_chat, self.chat.content_height() + 2))
        new_h = top + fixed + chat_h
        if new_h != self.height():
            self.resize(self.W, new_h)
            self._keep_on_screen()

    def _keep_on_screen(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        if self.y() + self.height() > geo.bottom():
            self.move(self.x(), max(geo.top(), geo.bottom() - self.height()))

    # ------------------------------------------------------------------ window behaviour
    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton and event.position().y() < self.panel.y() + 40:
            handle = self.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.hide_window()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):  # noqa: N802
        event.ignore()
        self.hide_window()

    def toggle(self) -> None:
        if self.isVisible():
            self.hide_window()
        else:
            self.show_window()

    def show_window(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
        self.chat.force_bottom()
        self._schedule_fit()
        if self._busy or self._queue:
            self._type_timer.start()
        if not self._greeted:
            self._greeted = True
            self._greet()

    def hide_window(self) -> None:
        if self.isVisible():
            self.settings.set("win_x", self.x())
            self.settings.set("win_y", self.y())
        self.hide()

    def _restore_position(self) -> None:
        try:
            x, y = int(self.settings.get("win_x")), int(self.settings.get("win_y"))
            if QGuiApplication.screenAt(QPoint(x + 60, y + 60)) is not None:
                self.move(x, y)
                return
        except ValueError:
            pass
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - self.width() - 24, geo.bottom() - self._max_height() - 24)

    def _greet(self) -> None:
        if self.conv.messages:
            return
        self.chat.add_note(f"Hi, I'm {self.app_name()}. Ask me anything, or tell me what to do with your files. "
                           "I always ask before I change anything.", "info")
        if self.settings.get("provider") != "openai" and not secrets.has_stored_key():
            self.chat.add_note("First, open settings (gear icon): add a Claude API key, or choose a free provider.", "warn")

    def notify(self, text: str, kind: str = "info") -> None:
        """Show an important message in the chat (opens the window if needed)."""
        self.show_window()
        self.chat.add_note(text, kind)

    # ------------------------------------------------------------------ history
    def _render_history(self) -> None:
        self.chat.clear()
        for msg in self.conv.messages:
            blocks = msg.get("content") or []
            if msg["role"] == "user":
                text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
                if text:
                    self.chat.add_message("user", text)
            else:
                for b in blocks:
                    if b.get("type") == "text":
                        self.chat.add_message("bot", b["text"])
                    elif b.get("type") == "tool_use":
                        self.chat.add_note(f"used tool: {b.get('name')}", "info")
        self.chat.force_bottom()

    def _new_chat(self) -> None:
        if self._busy:
            return
        self.conv.start_new()
        self._render_history()
        self._greeted = False
        self._greet()
        self._greeted = True
        self.input.setFocus()

    def _history_menu(self) -> None:
        menu = QMenu(self)
        convs = self.db.list_conversations(15)
        if not convs:
            menu.addAction("(no saved chats)").setEnabled(False)
        for cid, title, updated in convs:
            when = time.strftime("%d %b %H:%M", time.localtime(updated))
            act = menu.addAction(f"{title[:34]}  -  {when}")
            act.triggered.connect(lambda _=False, c=cid: self._load_conversation(c))
        if self.conv.id is not None:
            menu.addSeparator()
            menu.addAction("Delete this chat").triggered.connect(self._delete_current)
        menu.exec(self.history_btn.mapToGlobal(QPoint(0, self.history_btn.height())))

    def _load_conversation(self, cid: int) -> None:
        if self._busy:
            return
        self.conv.load(cid)
        self._render_history()

    def _delete_current(self) -> None:
        if self._busy or self.conv.id is None:
            return
        self.db.delete_conversation(self.conv.id)
        self.conv.load_latest()
        self._render_history()

    def app_name(self) -> str:
        return self.settings.app_name()

    def apply_branding(self) -> None:
        """Show the configured application name (window title, header, input hint)."""
        name = self.app_name()
        claude_client.APP_NAME = name
        self.setWindowTitle(name)
        self.brand.setText(name.upper())
        self.brand.adjustSize()
        self.input.setPlaceholderText(f"Message {name}...  (Enter = send, Shift+Enter = new line)")

    def apply_theme(self) -> None:
        QApplication.instance().setStyleSheet(style.build_qss(self.settings.theme_color()))
        self.panel.accent = QColor(style.effective_accent(self.settings.theme_color()))
        set_accent(self.panel.accent)
        self.panel.update()
        self._schedule_fit()

    def _capture_screen(self):
        """Hide this window, grab the screen (this window's monitor), show the window again."""
        import time
        was_visible = self.isVisible()
        if was_visible:
            self.hide()
            QApplication.processEvents()
            time.sleep(0.3)  # let the compositor repaint without the window
            QApplication.processEvents()
        try:
            return screenshot.grab(self.screen())
        finally:
            if was_visible:
                self.show_window()

    def _last_user_text(self) -> str:
        for m in reversed(self.conv.messages):
            if m.get("role") == "user":
                text = " ".join(b.get("text", "") for b in m.get("content") or [] if b.get("type") == "text")
                if text.strip():
                    return text
        return ""

    def _admin_on(self) -> bool:
        return tools.admin_available() and self.settings.get_bool("admin_enabled")

    def _apply_face_color(self) -> None:
        c = QColor(self.settings.get("face_color"))
        self.face.set_color(c if c.isValid() else QColor("#ffffff"))

    def _open_settings(self, message: str = "") -> None:
        dlg = SettingsDialog(self.settings, self, message)
        accepted = dlg.exec()
        self._apply_face_color()
        self.apply_theme()
        self.apply_branding()
        if dlg.chats_deleted:  # history was wiped from the memory manager
            self.conv.start_new()
            self._render_history()
        if accepted:
            self.hotkey_changed.emit()
            self.settings_saved.emit()
        if accepted and dlg.quit_requested:
            self.quit_requested.emit()

    # ------------------------------------------------------------------ sending
    def _on_typing(self) -> None:
        if not self._busy and self.input.toPlainText():
            self.face.flash("listening", 1200)

    def _send_or_stop(self) -> None:
        if self._busy:
            self._stop()
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        other = self.settings.get("provider") == "openai"
        try:
            if other:
                if not self.settings.get("oa_base_url").strip() or not self.settings.get("oa_model").strip():
                    self._open_settings("Choose a provider preset and a model first.")
                    return
                key = secrets.get_api_key(secrets.OA_ACCOUNT, env_fallback=False) or ""
            else:
                key = secrets.get_api_key()
        except secrets.SecretError as exc:
            self.chat.add_note(str(exc), "err")
            return
        if not key and not other:
            self._open_settings("Add your Claude API key to start chatting.")
            return
        self.input.clear()
        self.chat.add_message("user", text)
        self.chat.force_bottom()
        self.conv.add({"role": "user", "content": [{"type": "text", "text": text}]})
        self._start_worker(key)

    def _start_worker(self, key: str) -> None:
        self._reap_workers()
        self._busy, self._finishing, self._cancelled, self._error = True, False, False, False
        self._queue.clear()
        self._cur = None
        if self.settings.get("provider") == "openai":
            w = OpenAIWorker(key, self.settings.get("oa_model").strip(), self.settings.get_int("max_tokens"),
                             self.conv.api_messages(), self.settings.get("oa_base_url").strip(), self)
        else:
            w = ClaudeWorker(key, self.settings.get("model"), self.settings.get_int("max_tokens"),
                             self.conv.api_messages(), self)
        chats, notes = self.settings.get_bool("memory"), self.settings.get_bool("memory_facts")
        if chats or notes:
            try:
                w.enable_memory(memory.digest(self.db, self.conv.id, self._last_user_text(), facts=notes, chats=chats),
                                (memory.TOOL_SCHEMAS if chats else []) + (memory.FACT_SCHEMAS if notes else []))
            except Exception as exc:  # noqa: BLE001 - chatting must work even if memory fails
                self.chat.add_note(f"Could not load earlier chats: {exc}", "warn")
        if self._admin_on():
            w.add_tools([tools.ADMIN_SCHEMA], tools.ADMIN_PROMPT)
        if self.settings.get_bool("screenshots"):
            w.add_tools([tools.SCREENSHOT_SCHEMA], tools.SCREENSHOT_PROMPT)
        w.turn_started.connect(self._on_turn_started)
        w.text_delta.connect(self._on_text_delta)
        w.message_added.connect(self._on_message_added)
        w.tool_request.connect(self._on_tool_request)
        w.note.connect(self._on_note)
        w.failed.connect(self._on_failed)
        w.succeeded.connect(self._on_succeeded)
        self._workers.add(w)
        w.finished.connect(self._reap_workers)
        self._worker = w
        self._set_busy_ui(True)
        self.face.set_state("thinking")
        self._set_status("thinking...")
        self.sounds.play("start")
        self._type_timer.start()
        w.start()

    def _on_message_added(self, msg: dict) -> None:
        self.conv.add(msg)

    def _reap_workers(self) -> None:
        self._workers = {w for w in self._workers if not w.isFinished()}

    def _stop(self) -> None:
        if self._worker is None:
            return
        self._cancelled = True
        self._worker.cancel()
        self._queue.clear()
        self._cur = None
        self.send_btn.setEnabled(False)
        self._set_status("stopping...")

    def _set_busy_ui(self, busy: bool) -> None:
        self.send_btn.setEnabled(True)
        self.send_btn.setText("Stop" if busy else "Send")
        self.send_btn.setObjectName("stopBtn" if busy else "sendBtn")
        self.send_btn.style().unpolish(self.send_btn)
        self.send_btn.style().polish(self.send_btn)

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    # ------------------------------------------------------------------ worker signals
    def _close_current(self) -> None:
        if self._cur is not None:
            self._cur["closed"] = True
            self._cur = None

    def _on_turn_started(self) -> None:
        self._close_current()

    def _on_text_delta(self, text: str) -> None:
        if self._cancelled:
            return
        if self._cur is None:
            self._cur = {"kind": "text", "target": "", "shown": 0, "bubble": None, "closed": False}
            self._queue.append(self._cur)
        self._cur["target"] += text
        self._type_timer.start()

    def _enqueue_note(self, text: str, style: str) -> None:
        if self._cancelled:
            return
        self._close_current()
        self._queue.append({"kind": "note", "text": text, "style": style})
        self._type_timer.start()

    def _on_note(self, text: str, style: str) -> None:
        self._enqueue_note(text, style)

    def _on_failed(self, message: str) -> None:
        self._error = True
        self._enqueue_note(message, "err")
        self._begin_finish()

    def _on_succeeded(self) -> None:
        if self._cancelled:
            self.chat.add_note("Stopped.", "warn")
        self._begin_finish()

    def _begin_finish(self) -> None:
        self._close_current()
        self._finishing = True
        self._type_timer.start()

    # ------------------------------------------------------------------ typewriter
    def _type_tick(self) -> None:
        typed = False
        budget = max(1, int(self.settings.get_int("typing_cps") * TICK_MS / 1000))
        while self._queue:
            item = self._queue[0]
            if item["kind"] == "note":
                self.chat.add_note(item["text"], item["style"])
                self._queue.popleft()
                continue
            if item["bubble"] is None and item["target"]:
                item["bubble"] = self.chat.add_message("bot")
            remaining = len(item["target"]) - item["shown"]
            if remaining > 0:
                n = min(remaining, max(budget, remaining // 25))
                item["shown"] += n
                item["bubble"].setText(item["target"][:item["shown"]])
                self.chat.scroll_bottom()
                self._schedule_fit()
                self._tick_sound(n)
                typed = True
                if item["closed"] and item["shown"] >= len(item["target"]):
                    self._queue.popleft()
                break
            if item["closed"]:
                self._queue.popleft()
                continue
            break

        if self._busy and not self._cancelled:
            self.face.set_state("typing" if typed else "thinking")
            self._set_status("typing..." if typed else "thinking...")
        if not self._queue and self._finishing:
            self._finalize()
        elif not self._queue and not self._busy:
            self._type_timer.stop()

    def _tick_sound(self, n: int) -> None:
        self._tick_accum += n
        now = time.monotonic()
        if self._tick_accum >= 5 and now - self._last_tick_sound > 0.07:
            self._tick_accum = 0
            self._last_tick_sound = now
            self.sounds.play("tick")

    def _finalize(self) -> None:
        self._finishing = False
        self._busy = False
        self._cur = None
        self._worker = None
        self._type_timer.stop()
        self._set_busy_ui(False)
        self._set_status("ready")
        self.face.set_state("idle")
        if self._cancelled:
            return
        if self._error:
            self.face.flash("error", 3500)
            self.sounds.play("error")
        else:
            self.face.flash("happy", 1800)
            self.sounds.play("done")

    # ------------------------------------------------------------------ tools (permission system)
    def _on_tool_request(self, name: str, args: dict, fut) -> None:
        """Runs in the UI thread. Builds the plan, asks the user, answers the worker's Future.

        The worker executes the plan only if this method returns ("plan", plan)."""
        try:
            if name == tools.SCREENSHOT_TOOL_NAME and not self.settings.get_bool("screenshots"):
                raise tools.ToolError("Screenshots are turned off in settings.")
            if name == tools.ADMIN_TOOL_NAME and not self._admin_on():
                raise tools.ToolError("Administrative commands are turned off in settings.")
            if name in memory.TOOL_NAMES:
                if not self.settings.get_bool("memory_facts" if name in memory.FACT_TOOL_NAMES else "memory"):
                    raise tools.ToolError("This kind of memory is turned off in settings.")
                plan = memory.prepare(self.db, name, args, self.conv.id, self.settings.get_bool("memory_confirm"))
            else:
                plan = tools.prepare(name, args, self.settings.get_bool("confirm_reads"))
            if plan.needs_permission:
                if not self.isVisible():
                    self.show_window()
                self._set_status("waiting for your approval...")
                self.face.set_state("listening")
                self.sounds.play("ask")
                approved = ask_permission(plan, self)
                self.face.set_state("thinking")
                self._set_status("working...")
                if not approved:
                    self._enqueue_note(f"denied: {plan.title}", "warn")
                    if plan.kind == "admin":
                        tools.admin_log("REJECTED", plan.command)
                    fut.set_result(("denied", "The user DENIED this operation. Nothing was changed. "
                                              "Do not retry it; ask what they would like instead."))
                    return
            self._set_status("working...")
            if name == tools.SCREENSHOT_TOOL_NAME:
                shot = self._capture_screen()  # raises ToolError on failure
                plan.run = lambda shot=shot: shot
            fut.set_result(("plan", plan))
        except tools.ToolError as exc:
            self._enqueue_note(f"rejected: {exc}", "err")
            fut.set_result(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001 - never leave the worker waiting
            fut.set_result(("error", f"Internal error: {type(exc).__name__}: {exc}"))

    # ------------------------------------------------------------------ shutdown
    def shutdown(self) -> None:
        for w in list(self._workers):
            w.cancel()
        for w in list(self._workers):
            w.wait(3000)
