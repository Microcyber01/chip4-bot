"""Settings dialog: provider (Claude or a free provider), keys (keyring), look, sounds, autostart."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QInputDialog, QListWidget, QListWidgetItem, QCheckBox, QColorDialog, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSlider, QSpinBox, QVBoxLayout,
)

from . import autostart, hotkey, memory, secrets, style
from .frame import FramedDialog
from .settings import MODELS, Settings

_HINT = "Shortcut: change it above." if sys.platform == "win32" else "Shortcut: Super + C (registered by install.sh)."

# name -> (base url, default model, hint). Models change often: edit the model field if one stops working.
PRESETS = {
    "Ollama - runs on your PC, free, offline": (
        "http://localhost:11434/v1", "qwen2.5-coder:7b",
        "Install Ollama (ollama.com), then run: ollama pull qwen2.5-coder:7b. No key needed. "
        "Use a model that supports tools (qwen2.5, llama3.1+) for file operations."),
    "Google Gemini - free tier": (
        "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash",
        "Get a free key at aistudio.google.com (no card needed) and paste it below. Free tier has daily limits."),
    "Groq - free tier": (
        "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile",
        "Get a free key at console.groq.com and paste it below. Free tier has rate limits."),
    "OpenRouter - free models": (
        "https://openrouter.ai/api/v1", "meta-llama/llama-3.3-70b-instruct:free",
        "Get a key at openrouter.ai and use a model whose name ends in :free."),
    "Puter (via local puter-proxy, experimental)": (
        "http://localhost:8000/v1", "gpt-4o-mini",
        "Unofficial: run the community 'puter-proxy' with your Puter token, then use any key (e.g. dummy). "
        "Tool support (file operations) may not work."),
    "Custom OpenAI-compatible server": ("", "", "Any server with a /chat/completions endpoint."),
}


class SettingsDialog(FramedDialog):
    def __init__(self, settings: Settings, parent=None, message: str = ""):
        super().__init__(parent, Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.settings = settings
        self.quit_requested = False
        self.chats_deleted = False
        self._name = settings.app_name()
        self.setWindowTitle(f"{self._name} - settings")
        self.setModal(True)
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        if message:
            m = QLabel(message)
            m.setObjectName("dlgDanger")
            m.setWordWrap(True)
            v.addWidget(m)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)

        # ---- which AI to use
        self.provider = QComboBox()
        self.provider.addItems(["Claude (Anthropic API, paid)", "Free / other provider (OpenAI-compatible)"])
        self.provider.setCurrentIndex(1 if settings.get("provider") == "openai" else 0)
        form.addRow("AI provider", self.provider)

        # ---- Claude
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.Password)
        stored = secrets.has_stored_key()
        self.key_edit.setPlaceholderText("saved in system keyring - leave empty to keep" if stored else "sk-ant-...")
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_edit, 1)
        self.clear_key_btn = QPushButton("Remove")
        self.clear_key_btn.setEnabled(stored)
        self.clear_key_btn.clicked.connect(self._remove_key)
        key_row.addWidget(self.clear_key_btn)
        form.addRow("Claude API key", key_row)

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems(MODELS)
        self.model.setCurrentText(settings.get("model"))
        form.addRow("Claude model", self.model)

        # ---- free / other provider
        self.preset = QComboBox()
        self.preset.addItem("Choose a preset...")
        self.preset.addItems(list(PRESETS))
        self.preset.activated.connect(self._apply_preset)
        form.addRow("Free provider", self.preset)

        self.base_url = QLineEdit(settings.get("oa_base_url"))
        self.base_url.setPlaceholderText("http://localhost:11434/v1")
        form.addRow("Base URL", self.base_url)
        self.oa_model = QLineEdit(settings.get("oa_model"))
        self.oa_model.setPlaceholderText("model name")
        form.addRow("Model", self.oa_model)
        self.oa_key = QLineEdit()
        self.oa_key.setEchoMode(QLineEdit.Password)
        oa_stored = secrets.has_stored_key(secrets.OA_ACCOUNT)
        self.oa_key.setPlaceholderText("saved in keyring - leave empty to keep" if oa_stored
                                       else "API key (empty for Ollama)")
        form.addRow("Provider key", self.oa_key)
        self.hint = QLabel("")
        self.hint.setObjectName("dlgReason")
        self.hint.setWordWrap(True)
        form.addRow("", self.hint)

        # ---- general
        self.max_tokens = QSpinBox()
        self.max_tokens.setRange(256, 64000)
        self.max_tokens.setSingleStep(256)
        self.max_tokens.setValue(settings.get_int("max_tokens"))
        form.addRow("Max reply tokens", self.max_tokens)

        self.cps = QSpinBox()
        self.cps.setRange(20, 1000)
        self.cps.setSuffix(" chars/s")
        self.cps.setValue(settings.get_int("typing_cps"))
        form.addRow("Typing speed", self.cps)

        self._color = QColor(settings.get("face_color"))
        if not self._color.isValid():
            self._color = QColor("#ffffff")
        self.color_btn = QPushButton()
        self.color_btn.setCursor(Qt.PointingHandCursor)
        self.color_btn.clicked.connect(self._pick_color)
        reset_color = QPushButton("White")
        reset_color.clicked.connect(lambda: self._set_color(QColor("#ffffff")))
        color_row = QHBoxLayout()
        color_row.addWidget(self.color_btn, 1)
        color_row.addWidget(reset_color)
        form.addRow("Face color", color_row)
        self._set_color(self._color)

        # ---- theme color + application name (applied live; saved with Save)
        self.theme_hex = QLineEdit(settings.theme_color())
        self.theme_hex.setMaxLength(7)
        self.theme_hex.setPlaceholderText("#RRGGBB")
        self.theme_hex.textEdited.connect(self._theme_text)
        self.theme_btn = QPushButton("Pick...")
        self.theme_btn.clicked.connect(self._pick_theme)
        theme_row = QHBoxLayout()
        theme_row.addWidget(self.theme_hex, 1)
        theme_row.addWidget(self.theme_btn)
        form.addRow("Theme Color", theme_row)
        self.name_edit = QLineEdit(settings.app_name())
        self.name_edit.setMaxLength(32)
        self.name_edit.setPlaceholderText("Chip4")
        form.addRow("Application Name", self.name_edit)
        reset_look = QPushButton("Reset to Default")
        reset_look.clicked.connect(self._reset_look)
        form.addRow("", reset_look)
        self._paint_theme_btn(settings.theme_color())

        self._hk_boxes: dict[str, QCheckBox] | None = None
        if sys.platform == "win32":  # global shortcut is handled by Chip4 itself on Windows
            try:
                cur_mods, cur_key = hotkey.split(settings.get("hotkey"))
            except ValueError:
                cur_mods, cur_key = hotkey.split(hotkey.DEFAULT)
            self._hk_boxes = {m: QCheckBox(m) for m in hotkey.MOD_ORDER}
            for m, box in self._hk_boxes.items():
                box.setChecked(m in cur_mods)
            self.hk_key = QComboBox()
            self.hk_key.addItems(hotkey.KEY_NAMES)
            self.hk_key.setCurrentText(cur_key)
            hk_row = QHBoxLayout()
            for box in self._hk_boxes.values():
                hk_row.addWidget(box)
            hk_row.addWidget(QLabel("+"))
            hk_row.addWidget(self.hk_key)
            hk_reset = QPushButton("Default")
            hk_reset.clicked.connect(self._reset_hotkey)
            hk_row.addWidget(hk_reset)
            form.addRow("Shortcut", hk_row)

        self.sounds = QCheckBox("Play retro beeps")
        self.sounds.setChecked(settings.get_bool("sounds"))
        form.addRow("Sounds", self.sounds)

        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(int(settings.get_float("volume") * 100))
        form.addRow("Volume", self.volume)

        self.confirm_reads = QCheckBox("Ask permission before reading files and listing folders too")
        self.confirm_reads.setChecked(settings.get_bool("confirm_reads"))
        form.addRow("Safety", self.confirm_reads)

        self.memory_facts = QCheckBox("Remember notes about me (preferences, projects)")
        self.memory_facts.setToolTip("The AI can save short notes and reuse the relevant ones. You can edit or delete them.")
        self.memory_facts.setChecked(settings.get_bool("memory_facts"))
        form.addRow("Notes", self.memory_facts)
        self.memory_confirm = QCheckBox("Ask me before saving or deleting a note")
        self.memory_confirm.setChecked(settings.get_bool("memory_confirm"))
        form.addRow("", self.memory_confirm)
        manage = QPushButton("Manage memory...")
        manage.clicked.connect(self._manage_memory)
        form.addRow("", manage)

        self.memory = QCheckBox("Remember previous chats")
        self.memory.setToolTip("Short excerpts of earlier chats are sent to your AI provider with new messages.")
        self.memory.setChecked(settings.get_bool("memory"))
        form.addRow("Memory", self.memory)

        self.screens = QCheckBox("Allow screenshots of my screen (I approve each one)")
        self.screens.setChecked(settings.get_bool("screenshots"))
        form.addRow("Screen", self.screens)

        self.admin = QCheckBox("Allow administrative commands (sudo). Each one needs my approval")
        self.admin.setChecked(settings.get_bool("admin_enabled"))
        self.admin.setToolTip("Every command is shown in full and you enter your password in a system window; "
                              "the AI never sees it. Commands are logged to admin.log in the data folder.")
        if sys.platform.startswith("linux"):
            form.addRow("Administrator", self.admin)

        self.autostart = QCheckBox(f"Start {self._name} automatically when I log in")
        self.autostart.setChecked(autostart.is_enabled())
        form.addRow("Autostart", self.autostart)
        v.addLayout(form)

        hint = QLabel(_HINT + " Changes to files, folders and commands "
                      "always need your approval.")
        hint.setWordWrap(True)
        hint.setObjectName("dlgReason")
        v.addWidget(hint)

        row = QHBoxLayout()
        quit_btn = QPushButton(f"Quit {self._name}")
        quit_btn.clicked.connect(self._quit)
        row.addWidget(quit_btn)
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Save")
        save.setObjectName("approve")
        save.setDefault(True)
        save.clicked.connect(self._save)
        row.addWidget(cancel)
        row.addWidget(save)
        v.addLayout(row)

    # ------------------------------------------------------------------
    def _apply_preset(self, index: int) -> None:
        if index <= 0:
            return
        url, model, hint = PRESETS[self.preset.currentText()]
        if url:
            self.base_url.setText(url)
        if model:
            self.oa_model.setText(model)
        self.hint.setText(hint)
        self.provider.setCurrentIndex(1)

    def _reset_hotkey(self) -> None:
        mods, key = hotkey.split(hotkey.DEFAULT)
        for m, box in (self._hk_boxes or {}).items():
            box.setChecked(m in mods)
        self.hk_key.setCurrentText(key)

    def _set_color(self, color: QColor) -> None:
        self._color = color
        text = "#000" if color.lightness() > 140 else "#fff"
        self.color_btn.setText(color.name())
        self.color_btn.setStyleSheet(
            f"background: {color.name()}; color: {text}; border: 1px solid #24424a; border-radius: 9px;")

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self._color, self, "Face color")
        if c.isValid():
            self._set_color(c)

    def _remove_key(self) -> None:
        secrets.delete_api_key()
        self.clear_key_btn.setEnabled(False)
        self.key_edit.setPlaceholderText("sk-ant-...")

    def _manage_memory(self) -> None:
        dlg = MemoryDialog(self.settings, self)
        dlg.exec()
        self.chats_deleted = self.chats_deleted or dlg.chats_deleted

    # ---- theme color / name helpers
    def _paint_theme_btn(self, color: str) -> None:
        eff = style.normalize_hex(color) or style.DEFAULT_ACCENT
        self.theme_btn.setStyleSheet(f"background: {eff}; color: {style._on(eff)}; border: 1px solid #888;")

    def _preview(self, color: str) -> None:
        QApplication.instance().setStyleSheet(style.build_qss(color))
        self._paint_theme_btn(color)

    def _theme_text(self, text: str) -> None:
        c = style.normalize_hex(text)
        if c and len(text.strip().lstrip("#")) == 6:
            self._preview(c)

    def _pick_theme(self) -> None:
        cur = style.normalize_hex(self.theme_hex.text()) or style.DEFAULT_ACCENT
        c = QColorDialog.getColor(QColor(cur), self, "Theme Color")
        if c.isValid():
            self.theme_hex.setText(c.name())
            self._preview(c.name())

    def _reset_look(self) -> None:
        self.theme_hex.setText(style.DEFAULT_ACCENT)
        self.name_edit.setText("Chip4")
        self._preview(style.DEFAULT_ACCENT)

    def reject(self) -> None:  # undo the live preview
        QApplication.instance().setStyleSheet(style.build_qss(self.settings.theme_color()))
        super().reject()

    def _quit(self) -> None:
        self.quit_requested = True
        self.accept()

    def _save(self) -> None:
        theme = style.normalize_hex(self.theme_hex.text())
        if theme is None:
            QMessageBox.warning(self, self._name, "Theme Color must be a HEX color like #19e6d0.")
            return
        new_hotkey = None
        if self._hk_boxes is not None:
            mods = [m for m, box in self._hk_boxes.items() if box.isChecked()]
            if not mods:
                QMessageBox.warning(self, self._name, "Pick at least one modifier (Ctrl, Alt, Shift or Win) "
                                                   "for the shortcut.")
                return
            new_hotkey = hotkey.format_shortcut(mods, self.hk_key.currentText())
        try:
            if self.key_edit.text().strip():
                secrets.set_api_key(self.key_edit.text())
            if self.oa_key.text().strip():
                secrets.set_api_key(self.oa_key.text(), secrets.OA_ACCOUNT)
        except secrets.SecretError as exc:
            QMessageBox.warning(self, self._name, str(exc))
            return
        s = self.settings
        s.set("provider", "openai" if self.provider.currentIndex() == 1 else "claude")
        s.set("oa_base_url", self.base_url.text().strip())
        s.set("oa_model", self.oa_model.text().strip())
        s.set("model", self.model.currentText().strip() or "claude-sonnet-5-5")
        s.set("max_tokens", self.max_tokens.value())
        s.set("typing_cps", self.cps.value())
        s.set("sounds", self.sounds.isChecked())
        s.set("volume", self.volume.value() / 100.0)
        s.set("confirm_reads", self.confirm_reads.isChecked())
        s.set("face_color", self._color.name())
        s.set("memory", self.memory.isChecked())
        s.set("memory_facts", self.memory_facts.isChecked())
        s.set("memory_confirm", self.memory_confirm.isChecked())
        s.set("theme_color", theme)
        s.set("app_name", " ".join(self.name_edit.text().split())[:32] or "Chip4")
        s.set("admin_enabled", self.admin.isChecked())
        s.set("screenshots", self.screens.isChecked())
        if new_hotkey:
            s.set("hotkey", new_hotkey)
        try:
            autostart.set_enabled(self.autostart.isChecked())
        except OSError as exc:
            QMessageBox.warning(self, self._name, f"Could not change autostart: {exc}")
        self.accept()


class MemoryDialog(FramedDialog):
    """View, add, edit, pin and delete the saved notes; wipe notes or chat history."""

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent, Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.db = settings.db
        self.chats_deleted = False
        self.setWindowTitle(f"{settings.app_name()} - memory")
        self.setMinimumSize(560, 460)
        v = QVBoxLayout(self)
        info = QLabel("Notes saved about you. The relevant ones are added to chats. You are in control: "
                      "edit or delete any of them.")
        info.setWordWrap(True)
        info.setObjectName("dlgReason")
        v.addWidget(info)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda *_: self._edit())
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        for text, slot in (("Add", self._add), ("Edit", self._edit), ("Pin / unpin", self._pin), ("Delete", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        v.addLayout(row)
        row2 = QHBoxLayout()
        wipe = QPushButton("Delete all notes")
        wipe.clicked.connect(self._wipe_notes)
        wipe_chats = QPushButton("Delete all chat history")
        wipe_chats.clicked.connect(self._wipe_chats)
        close = QPushButton("Close")
        close.setObjectName("approve")
        close.clicked.connect(self.accept)
        row2.addWidget(wipe)
        row2.addWidget(wipe_chats)
        row2.addStretch(1)
        row2.addWidget(close)
        v.addLayout(row2)
        self._reload()

    def _reload(self) -> None:
        self.list.clear()
        for f in self.db.list_facts():
            item = QListWidgetItem(f"{'* ' if f['pinned'] else ''}#{f['id']} [{f['kind']}] {f['text']}")
            item.setData(Qt.UserRole, f["id"])
            self.list.addItem(item)

    def _current(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _ask_text(self, title: str, text: str = ""):
        value, ok = QInputDialog.getMultiLineText(self, title, f"One fact, up to {memory.FACT_MAX} characters:", text)
        value = " ".join(value.split())
        if not ok or not value:
            return None
        if len(value) > memory.FACT_MAX or memory.looks_secret(value):
            QMessageBox.warning(self, title, "Too long, or it looks like a password/key (those are never stored).")
            return None
        return value

    def _add(self) -> None:
        text = self._ask_text("Add note")
        if text:
            self.db.add_fact(text, "other")
            self._reload()

    def _edit(self) -> None:
        fid = self._current()
        fact = next((f for f in self.db.list_facts() if f["id"] == fid), None)
        if fact:
            text = self._ask_text("Edit note", fact["text"])
            if text:
                self.db.update_fact(fid, text=text)
                self._reload()

    def _pin(self) -> None:
        fid = self._current()
        fact = next((f for f in self.db.list_facts() if f["id"] == fid), None)
        if fact:
            self.db.update_fact(fid, pinned=not fact["pinned"])
            self._reload()

    def _delete(self) -> None:
        fid = self._current()
        if fid is not None:
            self.db.delete_fact(fid)
            self._reload()

    def _confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "Confirm", text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def _wipe_notes(self) -> None:
        if self._confirm("Delete ALL saved notes about you?"):
            self.db.clear_facts()
            self._reload()

    def _wipe_chats(self) -> None:
        if self._confirm("Delete ALL saved chats? This also removes what is remembered from them."):
            self.db.delete_all_conversations()
            self.chats_deleted = True
