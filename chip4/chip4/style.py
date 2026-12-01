"""Application-wide dark, minimal 'terminal' stylesheet."""

ACCENT = "#19e6d0"

APP_QSS = """
* { font-family: "JetBrains Mono", "Consolas", "DejaVu Sans Mono", "Ubuntu Mono", monospace; font-size: 10pt; }
QToolTip { background: #0b1014; color: #bff; border: 1px solid #19e6d0; padding: 3px; }

QFrame#panel {
    background-color: rgba(10, 13, 17, 238);
    border: 1px solid rgba(25, 230, 208, 70);
    border-radius: 18px;
}
QLabel#status { color: #19e6d0; font-size: 8.5pt; letter-spacing: 1px; }
QLabel#brand { color: #19e6d0; font-size: 9pt; font-weight: bold; letter-spacing: 3px; }

QLabel#userBubble {
    background: #12303a; color: #e8fbff; border: 1px solid #1d5463;
    border-radius: 10px; padding: 7px 10px;
}
QLabel#botBubble {
    background: #141a21; color: #d6e6ea; border: 1px solid #243038;
    border-radius: 10px; padding: 7px 10px;
}
QLabel#noteLabel { color: #6f8a92; font-size: 8.5pt; padding: 0 4px; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #24424a; border-radius: 3px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #19e6d0; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

QPlainTextEdit#input {
    background: #0d1217; color: #e8fbff; border: 1px solid #24424a;
    border-radius: 10px; padding: 6px 8px; selection-background-color: #19e6d0; selection-color: #001;
}
QPlainTextEdit#input:focus { border: 1px solid #19e6d0; }

QPushButton {
    background: #101820; color: #bff; border: 1px solid #24424a;
    border-radius: 9px; padding: 6px 14px;
}
QPushButton:hover { border-color: #19e6d0; color: #fff; }
QPushButton:pressed { background: #0a2a30; }
QPushButton:disabled { color: #4a5a60; border-color: #1a2a30; }
QPushButton#sendBtn { background: #0f3a40; border-color: #19e6d0; font-weight: bold; }
QPushButton#stopBtn { background: #3a1a18; border-color: #ff6a50; color: #ffd8d0; font-weight: bold; }
QPushButton#danger { background: #4a1612; border-color: #ff5a40; color: #fff; font-weight: bold; }
QPushButton#danger:disabled { background: #1c1210; border-color: #3a2420; color: #6a4a44; }
QPushButton#approve { background: #0f3a40; border-color: #19e6d0; font-weight: bold; }

QPushButton#iconBtn {
    background: rgba(10, 13, 17, 215); border: 1px solid #24424a; border-radius: 13px;
    padding: 0; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; font-size: 11pt;
}
QPushButton#iconBtn:hover { border-color: #19e6d0; }

QDialog { background: #0b0f13; color: #d6e6ea; }
QDialog QLabel { color: #d6e6ea; }
QLabel#dlgTitle { color: #fff; font-size: 11pt; font-weight: bold; }
QLabel#dlgReason { color: #9ab; }
QLabel#dlgDanger { color: #ff8a70; font-weight: bold; }
QTextEdit#detail { background: #070a0d; color: #cfe; border: 1px solid #24424a; border-radius: 8px; }
QLineEdit, QComboBox, QSpinBox {
    background: #0d1217; color: #e8fbff; border: 1px solid #24424a; border-radius: 8px; padding: 5px 7px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #19e6d0; }
QComboBox QAbstractItemView { background: #0d1217; color: #e8fbff; selection-background-color: #0f3a40; }
QCheckBox { color: #d6e6ea; spacing: 8px; }
QSlider::groove:horizontal { height: 4px; background: #24424a; border-radius: 2px; }
QSlider::handle:horizontal { background: #19e6d0; width: 14px; margin: -6px 0; border-radius: 7px; }
QMenu { background: #0d1217; color: #d6e6ea; border: 1px solid #24424a; padding: 4px; }
QMenu::item { padding: 5px 18px; border-radius: 4px; }
QMenu::item:selected { background: #0f3a40; }
"""
