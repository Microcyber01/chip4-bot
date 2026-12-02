"""Application bootstrap: QApplication, single-instance server, global shortcut (Windows), tray icon."""
from __future__ import annotations

import hmac
import json
import secrets as _pysecrets
import signal
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import ipc, style
from .db import Database
from .paths import ASSETS_DIR, IPC_INFO
from .settings import Settings
from .sounds import Sounds
from .ui import MainWindow


def _start_ipc(app: QApplication, win: MainWindow):
    """Start the single-instance command server. Returns a cleanup function, or None on failure."""

    def dispatch(cmd: str) -> None:
        cmd = cmd.strip()
        if cmd == "toggle":
            win.toggle()
        elif cmd == "show":
            win.show_window()
        elif cmd == "hide":
            win.hide_window()
        elif cmd == "quit":
            app.quit()

    def attach(server, token: str | None) -> None:
        def on_connection() -> None:
            while server.hasPendingConnections():
                sock = server.nextPendingConnection()

                def on_ready(sock=sock) -> None:
                    for line in bytes(sock.readAll()).decode(errors="ignore").splitlines():
                        if token is not None:
                            given, _, line = line.partition(" ")
                            if not hmac.compare_digest(given, token):
                                continue
                        dispatch(line)
                    sock.write(b"ok\n")
                    sock.flush()
                    sock.disconnectFromServer()

                sock.readyRead.connect(on_ready)
                sock.disconnected.connect(sock.deleteLater)

        server.newConnection.connect(on_connection)

    if ipc.USE_TCP:  # Windows: loopback TCP + token stored in the user's profile
        from PySide6.QtNetwork import QHostAddress, QTcpServer
        server = QTcpServer()
        if not server.listen(QHostAddress.LocalHost, 0):
            print(f"Chip4: cannot listen: {server.errorString()}", file=sys.stderr)
            return None
        token = _pysecrets.token_hex(16)
        IPC_INFO.parent.mkdir(parents=True, exist_ok=True)
        IPC_INFO.write_text(json.dumps({"port": server.serverPort(), "token": token}), encoding="utf-8")
        attach(server, token)

        def cleanup() -> None:
            server.close()
            try:
                IPC_INFO.unlink()
            except OSError:
                pass
        return cleanup

    path = ipc.socket_path()  # Linux: unix socket
    QLocalServer.removeServer(path)  # clear a stale socket (a live one was ruled out by __main__)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(path):
        print(f"Chip4: cannot listen on {path}: {server.errorString()}", file=sys.stderr)
        return None
    attach(server, None)

    def cleanup() -> None:
        server.close()
        QLocalServer.removeServer(path)
    return cleanup


def run(show: bool = True) -> int:
    if sys.platform == "win32":
        try:  # gives the app its own taskbar identity / icon
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Chip4.Desktop.Assistant")
        except Exception:  # noqa: BLE001
            pass

    app = QApplication(sys.argv[:1])
    app.setApplicationName("Chip4")
    app.setDesktopFileName("chip4")
    app.setQuitOnLastWindowClosed(False)  # lives in the background
    icon_path = ASSETS_DIR / ("chip4.ico" if sys.platform == "win32" else "chip4.svg")
    if not icon_path.exists():
        icon_path = ASSETS_DIR / "chip4.svg"
    icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
    app.setWindowIcon(icon)

    db = Database()
    settings = Settings(db)
    app.setStyleSheet(style.build_qss(settings.theme_color()))
    sounds = Sounds(settings)
    win = MainWindow(db, settings, sounds)
    win.quit_requested.connect(app.quit)

    cleanup_ipc = _start_ipc(app, win)
    if cleanup_ipc is None:
        return 1

    # --- global shortcut: handled in-process on Windows; on Linux the desktop runs `chip4 --toggle`
    hk = None
    if sys.platform == "win32":
        from .hotkey_win import WinHotkey
        hk = WinHotkey(win.toggle)
        app.installNativeEventFilter(hk)

        def apply_hotkey() -> None:
            err = hk.register(settings.get("hotkey"))
            if err:
                win.notify(err, "err")

        win.hotkey_changed.connect(apply_hotkey)
        QTimer.singleShot(0, apply_hotkey)

    # --- tray icon (optional)
    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        tray = QSystemTrayIcon(icon, app)
        menu = QMenu()
        a_toggle = QAction(f"Show / hide {win.app_name()}", menu)
        a_toggle.triggered.connect(win.toggle)
        a_quit = QAction(f"Quit {win.app_name()}", menu)
        a_quit.triggered.connect(app.quit)
        menu.addAction(a_toggle)
        menu.addSeparator()
        menu.addAction(a_quit)
        tray.setContextMenu(menu)
        tray.setToolTip(win.app_name())
        tray.activated.connect(lambda reason: win.toggle() if reason == QSystemTrayIcon.Trigger else None)
        tray.show()

        def apply_branding() -> None:
            n = win.app_name()
            a_toggle.setText(f"Show / hide {n}")
            a_quit.setText(f"Quit {n}")
            tray.setToolTip(n)

        win.settings_saved.connect(apply_branding)

    def cleanup() -> None:
        win.shutdown()
        if hk is not None:
            hk.unregister()
        cleanup_ipc()
        db.close()

    app.aboutToQuit.connect(cleanup)

    # let Ctrl+C / SIGTERM stop the app cleanly (needs an occasional Python wake-up)
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    wake = QTimer()
    wake.start(1000)
    wake.timeout.connect(lambda: None)

    if show:
        win.show_window()
    return app.exec()
