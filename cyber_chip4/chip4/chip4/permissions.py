"""Permission dialog: shows exactly what Chip4 intends to do and waits for approval."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTextEdit, QVBoxLayout

from .frame import FramedDialog
from .tools import Plan


def _render(plan: Plan) -> str:
    parts = []
    if plan.detail:
        parts.append(f'<pre style="margin:0; color:#cfe; white-space:pre-wrap;">{html.escape(plan.detail)}</pre>')
    if plan.diff:
        lines = []
        for line in plan.diff.splitlines():
            esc = html.escape(line)
            if line.startswith("+++") or line.startswith("---"):
                color = "#8aa"
            elif line.startswith("@@"):
                color = "#6cf"
            elif line.startswith("+"):
                color = "#5f8"
            elif line.startswith("-"):
                color = "#f77"
            else:
                color = "#9ab"
            lines.append(f'<span style="color:{color}">{esc}</span>')
        parts.append('<pre style="margin:8px 0 0 0; white-space:pre-wrap;">' + "\n".join(lines) + "</pre>")
    return "".join(parts) or "<i>(no further details)</i>"


class PermissionDialog(FramedDialog):
    def __init__(self, plan: Plan, parent=None):
        super().__init__(parent, Qt.Dialog | Qt.WindowStaysOnTopHint)
        name = parent.app_name() if hasattr(parent, "app_name") else "Chip4"
        self.setWindowTitle(f"{name} - permission request")
        self.setModal(True)
        self.resize(640, 460)
        v = QVBoxLayout(self)
        v.setSpacing(8)

        head = QLabel(f"{name} wants to:")
        title = QLabel(plan.title)
        title.setObjectName("dlgTitle")
        title.setWordWrap(True)
        title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(head)
        v.addWidget(title)
        if plan.reason:
            reason = QLabel(plan.reason)
            reason.setObjectName("dlgReason")
            reason.setWordWrap(True)
            v.addWidget(reason)
        if plan.dangerous:
            warn = QLabel("This operation can be destructive. Review it carefully.")
            warn.setObjectName("dlgDanger")
            v.addWidget(warn)

        view = QTextEdit()
        view.setObjectName("detail")
        view.setReadOnly(True)
        view.setHtml(_render(plan))
        v.addWidget(view, 1)

        self._ack: QCheckBox | None = None
        if plan.confirm_text:
            self._ack = QCheckBox(plan.confirm_text)
            v.addWidget(self._ack)

        row = QHBoxLayout()
        row.addStretch(1)
        self.deny_btn = QPushButton(plan.deny_label)
        self.deny_btn.setDefault(True)
        self.approve_btn = QPushButton(plan.approve_label)
        self.approve_btn.setObjectName("danger" if plan.dangerous else "approve")
        self.approve_btn.setAutoDefault(False)
        if self._ack is not None:
            self.approve_btn.setEnabled(False)
            self._ack.toggled.connect(self.approve_btn.setEnabled)
        self.deny_btn.clicked.connect(self.reject)
        self.approve_btn.clicked.connect(self.accept)
        row.addWidget(self.deny_btn)
        row.addWidget(self.approve_btn)
        v.addLayout(row)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.reject)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        self.deny_btn.setFocus()


def ask(plan: Plan, parent=None) -> bool:
    """Show the dialog and return True only if the user explicitly approved."""
    dlg = PermissionDialog(plan, parent)
    if dlg.exec() != QDialog.Accepted:
        return False
    if plan.second_confirm:  # extra confirmation for destructive operations
        box = QMessageBox(QMessageBox.Warning, "Final confirmation", plan.second_confirm,
                          QMessageBox.Yes | QMessageBox.No, parent)
        box.setDefaultButton(QMessageBox.No)
        box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        return box.exec() == QMessageBox.Yes
    return True
