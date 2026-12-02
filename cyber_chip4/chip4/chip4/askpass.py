"""Password prompt used by `sudo -A` (SUDO_ASKPASS).

Runs as its own short-lived process: the password goes from this window straight to sudo's pipe.
It never reaches the Chip4 main process, the chat, the log or the AI.
"""
from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit

    from . import style
    from .db import Database
    from .settings import Settings

    app = QApplication(sys.argv[:1])
    name = "Chip4"
    try:
        s = Settings(Database())
        name = s.app_name()
        app.setStyleSheet(style.build_qss(s.theme_color()))
    except Exception:  # noqa: BLE001 - the prompt must work even without settings
        pass
    text, ok = QInputDialog.getText(
        None, f"{name} - administrator password",
        "sudo is asking for your password.\nIt goes straight to sudo; "
        f"{name} and the AI never see it.",
        QLineEdit.Password, "", Qt.WindowStaysOnTopHint)
    if not ok:
        return 1
    sys.stdout.write(text + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
