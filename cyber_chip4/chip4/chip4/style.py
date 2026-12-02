"""Application-wide dark, minimal 'terminal' stylesheet."""

ACCENT = "#19e6d0"

APP_QSS = """
* { font-family: "JetBrains Mono", "Consolas", "DejaVu Sans Mono", "Ubuntu Mono", monospace; font-size: 10pt; }
QToolTip { background: #0b1014; color: #bff; border: 1px solid #19e6d0; padding: 3px; }

QFrame#panel { background: transparent; border: none; }
QLabel#status { color: #19e6d0; font-size: 8.5pt; letter-spacing: 1px; }
QLabel#brand { color: #19e6d0; font-size: 9pt; font-weight: bold; letter-spacing: 3px; }

QLabel#userBubble {
    background: #12303a; color: #e8fbff; border: 1px solid #1d5463;
    border-radius: 0px; padding: 7px 10px;
}
QLabel#botBubble {
    background: #141a21; color: #d6e6ea; border: 1px solid #243038;
    border-radius: 0px; padding: 7px 10px;
}
QLabel#noteLabel { color: #6f8a92; font-size: 8.5pt; padding: 0 4px; }

QScrollArea { background: transparent; border: none; }
QScrollArea#chat { background-color: rgba(0, 0, 0, 150); border: 1px solid rgba(25, 230, 208, 85); }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #24424a; border-radius: 3px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #19e6d0; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

QPlainTextEdit#input {
    background: #0d1217; color: #e8fbff; border: 1px solid #24424a;
    border-radius: 0px; padding: 6px 8px; selection-background-color: #19e6d0; selection-color: #001;
}
QPlainTextEdit#input:focus { border: 1px solid #19e6d0; }

QPushButton {
    background: #101820; color: #bff; border: 1px solid #24424a;
    border-radius: 0px; padding: 6px 14px;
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
    background: rgba(10, 13, 17, 215); border: 1px solid #24424a; border-radius: 0px;
    padding: 0; min-width: 26px; max-width: 26px; min-height: 26px; max-height: 26px; font-size: 11pt;
}
QPushButton#iconBtn:hover { border-color: #19e6d0; }

QDialog { background: #0b0f13; color: #d6e6ea; }
QDialog#framed { background: transparent; }
QDialog QLabel { color: #d6e6ea; }
QLabel#dlgTitle { color: #fff; font-size: 11pt; font-weight: bold; }
QLabel#dlgReason { color: #9ab; }
QLabel#dlgDanger { color: #ff8a70; font-weight: bold; }
QTextEdit#detail { background: #070a0d; color: #cfe; border: 1px solid #24424a; border-radius: 0px; }
QLineEdit, QComboBox, QSpinBox {
    background: #0d1217; color: #e8fbff; border: 1px solid #24424a; border-radius: 0px; padding: 5px 7px;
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


# ---------------------------------------------------------------- theme colour
import colorsys  # noqa: E402
import re  # noqa: E402

DEFAULT_ACCENT = "#19e6d0"
_PANEL = (10, 13, 17)  # panel background, used to keep the accent readable


def normalize_hex(value: str):
    """'#RGB', 'RRGGBB' or '#RRGGBB' -> '#rrggbb', or None when invalid."""
    v = (value or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", v):
        v = "".join(c * 2 for c in v)
    return "#" + v.lower() if re.fullmatch(r"[0-9a-fA-F]{6}", v) else None


def _to_rgb(h: str):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _lum(rgb) -> float:
    def f(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = map(f, rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def effective_accent(color: str) -> str:
    """The chosen colour, lightened if needed so it stays readable (4.5:1) on the dark panel."""
    h = normalize_hex(color) or DEFAULT_ACCENT
    r, g, b = (c / 255 for c in _to_rgb(h))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    while light < 1.0 and _contrast(tuple(round(c * 255) for c in colorsys.hls_to_rgb(hue, light, sat)), _PANEL) < 4.5:
        light += 0.02
    return "#%02x%02x%02x" % tuple(round(c * 255) for c in colorsys.hls_to_rgb(hue, min(light, 1.0), sat))


def _on(color: str) -> str:
    """Black or white text, whichever reads better on `color`."""
    return "#000000" if _contrast(_to_rgb(color), (0, 0, 0)) > _contrast(_to_rgb(color), (255, 255, 255)) else "#ffffff"


def build_qss(accent: str = DEFAULT_ACCENT) -> str:
    """Stylesheet for the chosen theme colour. Every teal tone of the default look is re-tinted to the new
    hue (keeping its lightness, so darker/lighter variants and text contrast stay balanced)."""
    new = effective_accent(accent)
    if new == DEFAULT_ACCENT:
        return APP_QSS
    d_h, _l, d_s = colorsys.rgb_to_hls(*(c / 255 for c in _to_rgb(DEFAULT_ACCENT)))
    n_h, _nl, n_s = colorsys.rgb_to_hls(*(c / 255 for c in _to_rgb(new)))
    k = min(1.25, n_s / d_s) if d_s else 1.0

    def retint(rgb):
        h, l, sat = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
        if sat < 0.12 or min(abs(h - d_h), 1 - abs(h - d_h)) > 0.1:
            return None  # neutral or non-theme colour (reds, greys): leave untouched
        return tuple(round(c * 255) for c in colorsys.hls_to_rgb(n_h, l, min(1.0, sat * k)))

    def hex_sub(m):
        t = m.group(0)
        full = t if len(t) == 7 else "#" + "".join(c * 2 for c in t[1:])
        if full.lower() == DEFAULT_ACCENT:
            return new
        rgb = retint(_to_rgb(full.lower()))
        return "#%02x%02x%02x" % rgb if rgb else t

    def rgba_sub(m):
        r, g, b, a = (int(x) for x in m.groups())
        rgb = (r, g, b) if (r, g, b) != _to_rgb(DEFAULT_ACCENT) else _to_rgb(new)
        if (r, g, b) != _to_rgb(DEFAULT_ACCENT):
            rgb = retint(rgb) or rgb
        return f"rgba({rgb[0]}, {rgb[1]}, {rgb[2]}, {a})"

    out = APP_QSS.replace("selection-color: #001;", f"selection-color: {_on(new)};")
    out = re.sub(r"rgba\((\d+), (\d+), (\d+), (\d+)\)", rgba_sub, out)
    return re.sub(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", hex_sub, out)
