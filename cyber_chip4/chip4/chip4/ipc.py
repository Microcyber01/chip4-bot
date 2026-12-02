"""Tiny single-instance IPC (stdlib only, so `chip4 --toggle` / `--show` start instantly).

Linux:   a unix socket in $XDG_RUNTIME_DIR.
Windows: a TCP port on 127.0.0.1 plus a random token; both are stored in a file inside the user's
         profile (ipc.json), so only programs running as this user can talk to Chip4.
"""
from __future__ import annotations

import json
import os
import socket
import sys

USE_TCP = sys.platform == "win32"


def socket_path() -> str:
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(base, f"chip4-{os.getuid()}.sock")


def info_path() -> str:
    from .paths import IPC_INFO
    return str(IPC_INFO)


def _send_unix(command: str, timeout: float, path: str) -> bool:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall((command + "\n").encode())
        s.recv(16)  # wait for the ack
        return True
    except OSError:
        return False
    finally:
        s.close()


def _send_tcp(command: str, timeout: float, info_file: str) -> bool:
    try:
        with open(info_file, "r", encoding="utf-8") as fh:
            info = json.load(fh)
        port, token = int(info["port"]), str(info["token"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    try:
        s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    except OSError:
        return False
    try:
        s.settimeout(timeout)
        s.sendall(f"{token} {command}\n".encode())
        return s.recv(16).startswith(b"ok")
    except OSError:
        return False
    finally:
        s.close()


def send(command: str, timeout: float = 1.5, path: str | None = None) -> bool:
    """Send a command to a running instance. Returns False if none is running.

    `path` overrides the unix socket path (Linux) or the info file (Windows)."""
    if USE_TCP:
        return _send_tcp(command, timeout, path or info_path())
    return _send_unix(command, timeout, path or socket_path())
