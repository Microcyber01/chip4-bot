"""Tools Claude can call, plus the planning layer that powers the permission system.

Every tool call is first turned into a `Plan` by `prepare()`. A plan describes exactly
what would happen (title, details, diff) and carries a `run` callable that performs it.
Nothing touches the disk until the UI has shown the plan and the user approved it.
Plans are Qt-free so they can be tested headlessly.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

MAX_READ_BYTES = 200_000
MAX_LIST_ENTRIES = 300
MAX_DIFF_LINES = 400
MAX_PREVIEW_LINES = 200
CMD_TIMEOUT = 60
MAX_OUTPUT_CHARS = 20_000


IS_WIN = sys.platform == "win32"
SHELL_NAME = "PowerShell" if IS_WIN else "bash -c"
TRASH_NAME = "Recycle Bin" if IS_WIN else "Trash"
_SUBPROC_KW = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}


def _shell_argv(cmd: str) -> list[str]:
    if IS_WIN:
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd]
    return ["bash", "-c", cmd]


def _is_system_path(p: Path) -> bool:
    """Windows system folders that must never be deleted."""
    if not IS_WIN:
        return False
    roots = [os.environ.get(v) for v in ("WINDIR", "ProgramFiles", "ProgramFiles(x86)", "ProgramData")]
    low = str(p).lower()
    return any(r and (low == r.lower() or low.startswith(r.lower() + os.sep)) for r in roots)


@dataclass
class ImageResult:
    """A tool result that carries a picture (the screenshot tool)."""
    text: str
    media_type: str
    data: str  # base64


def image_blocks(img: "ImageResult") -> list[dict]:
    """Claude-format tool_result content for a picture."""
    return [{"type": "image", "source": {"type": "base64", "media_type": img.media_type, "data": img.data}},
            {"type": "text", "text": img.text}]


class ToolError(Exception):
    """A problem to report back to Claude (shown as an error tool result)."""


@dataclass
class Plan:
    kind: str                      # read | create | edit | mkdir | move | delete | command
    title: str                     # one-line description of the operation
    run: Callable[[], str]         # performs the operation, returns text for Claude
    reason: str = ""               # Claude's explanation (optional)
    detail: str = ""               # extra text shown in the permission dialog
    diff: str = ""                 # unified diff (edits / overwrites)
    needs_permission: bool = True
    dangerous: bool = False
    approve_label: str = "Approve"
    confirm_text: str = ""         # if set, the user must tick a box with this text
    deny_label: str = "Deny"
    second_confirm: str = ""       # if set, a final yes/no question follows the approval
    command: str = ""              # the exact command (administrative plans), for the audit log

    def execute(self) -> str:
        return self.run()


# --------------------------------------------------------------------------- paths
SENSITIVE_DIRS = [
    ".ssh", ".gnupg", ".aws", ".kube", ".password-store",
    ".config/gcloud", ".local/share/keyrings",
    "AppData/Roaming/Microsoft/Credentials", "AppData/Roaming/Microsoft/Protect",
]
SENSITIVE_NAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", ".netrc", "credentials"}
SENSITIVE_ABS = ["/etc/shadow", "/etc/gshadow", "/etc/sudoers"]


def resolve_path(raw) -> Path:
    if not isinstance(raw, str) or not raw.strip():
        raise ToolError("A path is required.")
    p = Path(raw.strip()).expanduser()
    if not p.is_absolute():
        p = Path.home() / p
    return Path(os.path.normpath(str(p)))


def pretty(p: Path) -> str:
    home = Path.home()
    try:
        if p == home:
            return "~"
        return "~/" + str(p.relative_to(home))
    except ValueError:
        return str(p)


def is_sensitive(p: Path) -> bool:
    home = Path.home()
    candidates = {p, Path(os.path.realpath(str(p)))}
    for c in candidates:
        s = str(c)
        if s in SENSITIVE_ABS or c.name in SENSITIVE_NAMES:
            return True
        if c.name == ".env" or c.name.startswith(".env."):
            return True
        for d in SENSITIVE_DIRS:
            base = home / d
            if c == base or base in c.parents:
                return True
    return False


def _size(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return f"{int(f)} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return f"{n} B"


def _read_text_file(p: Path, limit: int = MAX_READ_BYTES) -> tuple[str, bool]:
    """Read a text file. Returns (text, truncated). Raises ToolError for binary/unreadable."""
    try:
        with open(p, "rb") as fh:
            data = fh.read(limit + 1)
    except FileNotFoundError:
        raise ToolError(f"File not found: {pretty(p)}")
    except IsADirectoryError:
        raise ToolError(f"{pretty(p)} is a folder, not a file.")
    except PermissionError:
        raise ToolError(f"Permission denied reading {pretty(p)}.")
    except OSError as exc:
        raise ToolError(f"Could not read {pretty(p)}: {exc}")
    if b"\0" in data[:8192]:
        raise ToolError(f"{pretty(p)} looks like a binary file; refusing to treat it as text.")
    truncated = len(data) > limit
    return data[:limit].decode("utf-8", errors="replace"), truncated


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _unified_diff(old: str, new: str, name: str) -> str:
    lines = list(difflib.unified_diff(
        old.splitlines(), new.splitlines(),
        fromfile=f"{name} (current)", tofile=f"{name} (proposed)", lineterm="", n=3,
    ))
    if len(lines) > MAX_DIFF_LINES:
        extra = len(lines) - MAX_DIFF_LINES
        lines = lines[:MAX_DIFF_LINES] + [f"... ({extra} more diff lines not shown)"]
    return "\n".join(lines)


def _preview(text: str) -> str:
    lines = text.splitlines()
    if len(lines) > MAX_PREVIEW_LINES:
        extra = len(lines) - MAX_PREVIEW_LINES
        lines = lines[:MAX_PREVIEW_LINES] + [f"... ({extra} more lines not shown)"]
    return "\n".join(lines)


def _atomic_write(p: Path, text: str, like: Path | None = None) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".chip4-", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        if like is not None and like.exists():
            shutil.copymode(like, tmp)
        else:
            os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _reason(a: dict) -> str:
    r = a.get("reason")
    return r.strip() if isinstance(r, str) else ""


def _str_arg(a: dict, key: str, allow_empty: bool = False) -> str:
    v = a.get(key)
    if not isinstance(v, str):
        raise ToolError(f"Missing or invalid argument '{key}' (expected text).")
    if not allow_empty and v == "":
        raise ToolError(f"Argument '{key}' must not be empty.")
    return v


# --------------------------------------------------------------------------- tools
def _prep_list(a: dict, confirm_reads: bool) -> Plan:
    p = resolve_path(a.get("path") or "~")
    show_hidden = bool(a.get("show_hidden", False))

    def run() -> str:
        if not p.exists():
            raise ToolError(f"Not found: {pretty(p)}")
        if not p.is_dir():
            raise ToolError(f"{pretty(p)} is a file, not a folder.")
        try:
            entries = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        except PermissionError:
            raise ToolError(f"Permission denied listing {pretty(p)}.")
        lines: list[str] = []
        for e in entries:
            if not show_hidden and e.name.startswith("."):
                continue
            try:
                if e.is_dir():
                    lines.append(f"[dir]  {e.name}/")
                else:
                    lines.append(f"[file] {e.name}  ({_size(e.stat().st_size)})")
            except OSError:
                lines.append(f"[?]    {e.name}")
            if len(lines) >= MAX_LIST_ENTRIES:
                lines.append("... (list truncated)")
                break
        if not lines:
            return f"{pretty(p)} is empty."
        return f"{pretty(p)}:\n" + "\n".join(lines)

    return Plan("read", f"List folder {pretty(p)}", run, reason=_reason(a),
                needs_permission=confirm_reads or is_sensitive(p))


def _prep_read(a: dict, confirm_reads: bool) -> Plan:
    p = resolve_path(a.get("path"))

    def run() -> str:
        text, truncated = _read_text_file(p)
        if truncated:
            text += f"\n\n[... truncated after {MAX_READ_BYTES} bytes]"
        return text if text else "(empty file)"

    sens = is_sensitive(p)
    return Plan("read", f"Read file {pretty(p)}", run, reason=_reason(a),
                detail="This looks like a sensitive file (keys / credentials)." if sens else "",
                needs_permission=confirm_reads or sens, dangerous=sens)


def _prep_write(a: dict, _confirm_reads: bool) -> Plan:
    p = resolve_path(a.get("path"))
    _guard_path(p)
    content = _str_arg(a, "content", allow_empty=True)
    if p.is_dir():
        raise ToolError(f"{pretty(p)} is a folder.")
    exists = p.exists()
    old_text = None
    old_digest = None
    if exists:
        old_text, trunc = _read_text_file(p, limit=5_000_000)
        if trunc:
            raise ToolError(f"{pretty(p)} is too large to overwrite safely.")
        old_digest = _digest(old_text)
    missing: list[Path] = []
    for parent in p.parents:
        if parent.exists():
            break
        missing.append(parent)

    def run() -> str:
        if exists:
            current, _ = _read_text_file(p, limit=5_000_000)
            if _digest(current) != old_digest:
                raise ToolError(f"{pretty(p)} changed after the preview. Please read it again and retry.")
        elif p.exists():
            raise ToolError(f"{pretty(p)} was created after the preview. Please check it and retry.")
        try:
            _atomic_write(p, content, like=p if exists else None)
        except PermissionError:
            raise ToolError(f"Permission denied writing {pretty(p)}.")
        except OSError as exc:
            raise ToolError(f"Could not write {pretty(p)}: {exc}")
        return f"{'Overwrote' if exists else 'Created'} {pretty(p)} ({len(content.encode('utf-8'))} bytes)."

    notes = []
    if missing:
        notes.append("Will also create folder(s): " + ", ".join(pretty(m) for m in reversed(missing)))
    if exists:
        diff = _unified_diff(old_text or "", content, pretty(p))
        if not diff:
            notes.append("The new content is identical to the current file (no changes).")
        return Plan("edit", f"Overwrite existing file {pretty(p)}", run, reason=_reason(a),
                    detail="\n".join(notes), diff=diff)
    notes.append(f"New file, {len(content.splitlines())} lines, {len(content.encode('utf-8'))} bytes.")
    notes.append("")
    notes.append(_preview(content))
    return Plan("create", f"Create file {pretty(p)}", run, reason=_reason(a), detail="\n".join(notes))


def _prep_edit(a: dict, _confirm_reads: bool) -> Plan:
    p = resolve_path(a.get("path"))
    _guard_path(p)
    old = _str_arg(a, "old_str")
    new = _str_arg(a, "new_str", allow_empty=True)
    replace_all = bool(a.get("replace_all", False))
    text, trunc = _read_text_file(p, limit=5_000_000)
    if trunc:
        raise ToolError(f"{pretty(p)} is too large to edit safely.")
    count = text.count(old)
    if count == 0:
        raise ToolError("old_str was not found in the file. Read the file again and copy the text exactly.")
    if count > 1 and not replace_all:
        raise ToolError(f"old_str appears {count} times. Add more surrounding context or set replace_all=true.")
    new_text = text.replace(old, new) if replace_all else text.replace(old, new, 1)
    before = _digest(text)

    def run() -> str:
        current, _ = _read_text_file(p, limit=5_000_000)
        if _digest(current) != before:
            raise ToolError(f"{pretty(p)} changed after the preview. Please read it again and retry.")
        try:
            _atomic_write(p, new_text, like=p)
        except PermissionError:
            raise ToolError(f"Permission denied writing {pretty(p)}.")
        except OSError as exc:
            raise ToolError(f"Could not write {pretty(p)}: {exc}")
        return f"Edited {pretty(p)} ({count if replace_all else 1} replacement(s))."

    return Plan("edit", f"Edit file {pretty(p)}", run, reason=_reason(a),
                diff=_unified_diff(text, new_text, pretty(p)))


def _prep_mkdir(a: dict, _confirm_reads: bool) -> Plan:
    p = resolve_path(a.get("path"))
    _guard_path(p)
    if p.exists():
        raise ToolError(f"{pretty(p)} already exists.")
    missing = [x for x in reversed(p.parents) if not x.exists()] + [p]

    def run() -> str:
        try:
            p.mkdir(parents=True, exist_ok=False)
        except PermissionError:
            raise ToolError(f"Permission denied creating {pretty(p)}.")
        except OSError as exc:
            raise ToolError(f"Could not create {pretty(p)}: {exc}")
        return f"Created folder {pretty(p)}."

    return Plan("mkdir", f"Create folder {pretty(p)}", run, reason=_reason(a),
                detail="Folders to create:\n" + "\n".join("  " + pretty(m) for m in missing))


def _prep_move(a: dict, _confirm_reads: bool) -> Plan:
    src = resolve_path(a.get("source"))
    dst = resolve_path(a.get("destination"))
    _guard_path(src)
    _guard_path(dst)
    if not os.path.lexists(src):
        raise ToolError(f"Source not found: {pretty(src)}")
    if dst.is_dir() and not os.path.islink(dst):
        dst = dst / src.name  # moving into an existing folder
    if os.path.lexists(dst):
        raise ToolError(f"Destination already exists: {pretty(dst)}. Choose another name.")
    if not dst.parent.is_dir():
        raise ToolError(f"Destination folder does not exist: {pretty(dst.parent)}. Create it first.")
    if src.is_dir() and (dst == src or src in dst.parents):
        raise ToolError("Cannot move a folder into itself.")
    rename = src.parent == dst.parent

    def run() -> str:
        if os.path.lexists(dst):
            raise ToolError(f"Destination already exists: {pretty(dst)}.")
        try:
            shutil.move(str(src), str(dst))
        except PermissionError:
            raise ToolError("Permission denied.")
        except OSError as exc:
            raise ToolError(f"Move failed: {exc}")
        return f"{'Renamed' if rename else 'Moved'} {pretty(src)} -> {pretty(dst)}."

    verb = "Rename" if rename else "Move"
    return Plan("move", f"{verb} {pretty(src)}  ->  {pretty(dst)}", run, reason=_reason(a),
                detail=f"From: {pretty(src)}\nTo:   {pretty(dst)}")


def _trash(p: Path) -> None:
    """Move to the Trash / Recycle Bin. Never deletes permanently."""
    if IS_WIN:
        try:
            from send2trash import send2trash
        except ImportError:
            raise ToolError("Cannot use the Recycle Bin: 'send2trash' is not installed. Nothing was deleted.")
        try:
            send2trash(str(p))
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"Could not move to the Recycle Bin: {exc}. Nothing was deleted.")
        return
    if not shutil.which("gio"):
        raise ToolError("Cannot move to Trash: the 'gio' tool is not installed. Nothing was deleted.")
    try:
        res = subprocess.run(["gio", "trash", "--", str(p)], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise ToolError("Moving to Trash timed out. Nothing was deleted.")
    if res.returncode != 0:
        msg = (res.stderr or res.stdout).strip() or "unknown error"
        raise ToolError(f"Could not move to Trash: {msg}. Nothing was deleted.")


def _prep_delete(a: dict, _confirm_reads: bool) -> Plan:
    p = resolve_path(a.get("path"))
    _guard_path(p)
    if not os.path.lexists(p):
        raise ToolError(f"Not found: {pretty(p)}")
    home = Path.home()
    if p == home or p in home.parents or p.parent == p or _is_system_path(p):
        raise ToolError("Refusing to delete your home folder or a system root folder.")
    is_dir = p.is_dir() and not os.path.islink(p)
    detail = [f"Target: {pretty(p)}  ({'folder' if is_dir else 'file'})",
              f"It will be moved to the {TRASH_NAME} (recoverable)."]
    if is_dir:
        n_files = n_dirs = 0
        for _root, dirs, files in os.walk(p):
            n_dirs += len(dirs)
            n_files += len(files)
            if n_files + n_dirs > 5000:
                break
        detail.append(f"Contains at least {n_files} file(s) and {n_dirs} sub-folder(s).")
        shown = sorted(os.listdir(p))[:15]
        if shown:
            detail.append("Contents:\n" + "\n".join("  " + s for s in shown))

    def run() -> str:
        _trash(p)
        return f"Moved {pretty(p)} to the {TRASH_NAME}."

    return Plan("delete", f"DELETE {pretty(p)}", run, reason=_reason(a), detail="\n".join(detail),
                dangerous=True, approve_label=f"Move to {TRASH_NAME}",
                confirm_text="Yes, I want to delete this.")


def _prep_command(a: dict, _confirm_reads: bool) -> Plan:
    cmd = _str_arg(a, "command")
    _guard_command(cmd)
    if _SUDO_RE.search(cmd):
        raise ToolError("Administrative commands (sudo, su, pkexec, doas) must use the run_admin_command tool.")
    cwd = resolve_path(a.get("working_directory") or "~")
    if not cwd.is_dir():
        raise ToolError(f"Working directory does not exist: {pretty(cwd)}")

    def run() -> str:
        try:
            res = subprocess.run(
                _shell_argv(cmd), cwd=str(cwd), capture_output=True, text=True,
                timeout=CMD_TIMEOUT, stdin=subprocess.DEVNULL, errors="replace", **_SUBPROC_KW,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or b"")
            out = out.decode(errors="replace") if isinstance(out, bytes) else out
            return f"Command timed out after {CMD_TIMEOUT}s and was stopped.\n{out[-2000:]}"
        out = ""
        if res.stdout:
            out += res.stdout
        if res.stderr:
            out += ("\n" if out else "") + "[stderr]\n" + res.stderr
        if len(out) > MAX_OUTPUT_CHARS:
            out = out[:MAX_OUTPUT_CHARS] + "\n[... output truncated]"
        return f"exit code {res.returncode}\n{out}".rstrip()

    return Plan("command", "Run a terminal command", run, reason=_reason(a),
                detail=f"$ {cmd}\n\n(working directory: {pretty(cwd)})\n\n"
                       "A command can do anything your user account can do. Read it carefully.",
                dangerous=True, approve_label="Run command")


# --------------------------------------------------------------------------- administrative commands (sudo)
ADMIN_TOOL_NAME = "run_admin_command"
ADMIN_TIMEOUT = 600
APP_ROOT = Path(__file__).resolve().parent.parent
_SUDO_RE = re.compile(r"(?:^|[;&|(`]|\$\()\s*(?:\w+=\S*\s+)*(?:sudo|pkexec|doas|su)\b")

# Never allowed, even with approval: changing who may use sudo, authentication, or wiping the system.
_ADMIN_FORBIDDEN = [
    (r"sudoers|visudo|nopasswd", "changing sudo rules"),
    (r"pkexec|polkit", "bypassing or changing the authentication system"),
    (r"/etc/(pam\.d|security)\b", "changing authentication settings"),
    (r"\b(usermod|adduser|gpasswd)\b[^;&|]*\b(sudo|admin|root|wheel)\b", "adding accounts to administrator groups"),
    (r"\brm\b(?=[^;&|]*\s-\w*[rR])[^;&|]*\s(/|/\*|~|\$HOME|/(etc|usr|bin|sbin|lib\w*|boot|var|home|root))/?(\s|$|[;&|])",
     "wiping the system or home folder"),
    (r":\(\)\s*\{", "a fork bomb"),
]
# Allowed only with extra confirmation.
_DESTRUCTIVE = [
    (r"\brm\b(?=[^;&|]*\s-\w*[rRf])", "deletes files recursively or by force"),
    (r"\b(dd|mkfs\S*|wipefs|shred|fdisk|sfdisk|sgdisk|parted|cryptsetup)\b", "can erase or reformat disks"),
    (r"\b(apt|apt-get|aptitude)\b[^;&|]*\b(remove|purge|autoremove|autopurge)\b", "removes software"),
    (r"\bdpkg\b[^;&|]*\s(-r|-P|--remove|--purge)\b", "removes software"),
    (r"\bsnap\s+remove\b", "removes software"),
    (r"\b(userdel|deluser|groupdel|passwd|chpasswd|usermod)\b", "changes or deletes user accounts"),
    (r"\b(chmod|chown|chgrp)\b[^;&|]*\s-\w*R", "changes permissions recursively"),
    (r"\b(reboot|shutdown|poweroff|halt)\b|\binit\s+[06]\b|systemctl\s+(reboot|poweroff|halt)", "restarts or shuts down the computer"),
    (r"\bsystemctl\b[^;&|]*\b(disable|mask|stop)\b", "stops or disables services"),
    (r"\bufw\s+(disable|reset)\b|\biptables\s+-F|\bnft\s+flush", "weakens the firewall"),
    (r"\b(kill|pkill|killall)\b", "kills processes"),
    (r"\btruncate\b|>\s*/(etc|boot|dev/sd|dev/nvme)", "overwrites system files or disks"),
    (r"\bcrontab\s+-r\b", "deletes scheduled jobs"),
    (r"\b(curl|wget)\b[^;&|]*\|\s*(ba)?sh\b", "runs a downloaded script"),
]


def _protected_roots() -> list[Path]:
    from .paths import DATA_DIR
    return [APP_ROOT, DATA_DIR]


def is_protected(p: Path) -> bool:
    """True for Chip4's own program files and data (settings, audit log, helper scripts)."""
    for c in {p, Path(os.path.realpath(str(p)))}:
        for root in _protected_roots():
            r = Path(os.path.realpath(str(root)))
            if c == r or r in c.parents:
                return True
    return False


def _guard_path(p: Path) -> None:
    if is_protected(p):
        raise ToolError(f"{pretty(p)} is part of this application (program, settings or logs) and is protected. "
                        "I am not allowed to change my own files or permission rules.")


def _guard_command(cmd: str) -> None:
    marks = [str(r) for r in _protected_roots()] + [".local/share/chip4", "chip4.db", "admin.log", "askpass.sh"]
    if any(m and m in cmd for m in marks):
        raise ToolError("This command touches the application's own program or settings files, which I am "
                        "not allowed to access through commands.")


def admin_available() -> bool:
    return sys.platform.startswith("linux") and shutil.which("sudo") is not None


def admin_log(event: str, command: str, extra: str = "") -> None:
    """Append one line to the audit log (owner-only file). Raises OSError if it cannot be written."""
    import datetime
    from .paths import DATA_DIR
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    line = f"{stamp} | {event} | {command.encode('unicode_escape').decode()} | {extra}\n"
    fd = os.open(str(DATA_DIR / "admin.log"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(line)


def _askpass_script() -> str:
    """Wrapper that opens Chip4's own password window. sudo calls it; the password never reaches Chip4."""
    from .paths import DATA_DIR
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / "askpass.sh"
    body = (f"#!/bin/sh\nexport PYTHONPATH={shlex.quote(str(APP_ROOT))}\n"
            f"exec {shlex.quote(sys.executable)} -m chip4.askpass \"$@\"\n")
    if not path.exists() or path.read_text() != body:
        path.write_text(body)
    os.chmod(path, 0o700)
    return str(path)


def _admin_argv(cmd: str) -> list[str]:
    # -A: ask through the askpass window.  -k: ignore cached credentials, so EVERY command asks again.
    return ["sudo", "-A", "-k", "--", "bash", "-c", cmd]


def _prep_admin(a: dict, _confirm_reads: bool) -> Plan:
    if not admin_available():
        raise ToolError("Administrative commands need Ubuntu/Linux with sudo installed.")
    cmd = _str_arg(a, "command").strip()
    cmd = re.sub(r"^sudo\s+", "", cmd)  # Chip4 adds sudo itself
    if not cmd:
        raise ToolError("The command is empty.")
    cwd = resolve_path(a.get("working_directory") or "~")
    if not cwd.is_dir():
        raise ToolError(f"Working directory does not exist: {pretty(cwd)}")
    for pattern, why in _ADMIN_FORBIDDEN:
        if re.search(pattern, cmd, re.I):
            raise ToolError(f"Refused: this command involves {why}. I am never allowed to do that.")
    _guard_command(cmd)
    risky = sorted({why for pattern, why in _DESTRUCTIVE if re.search(pattern, cmd, re.I)})

    def run() -> str:
        try:
            admin_log("EXECUTING", cmd, f"cwd={cwd}" + (f" destructive={';'.join(risky)}" if risky else ""))
        except OSError as exc:
            raise ToolError(f"Could not write the audit log ({exc}); the command was NOT run.")
        env = dict(os.environ)
        env["SUDO_ASKPASS"] = _askpass_script()
        try:
            res = subprocess.run(_admin_argv(cmd), cwd=str(cwd), env=env, capture_output=True, text=True,
                                 timeout=ADMIN_TIMEOUT, stdin=subprocess.DEVNULL, errors="replace")
        except subprocess.TimeoutExpired:
            admin_log("RESULT", cmd, f"timeout after {ADMIN_TIMEOUT}s")
            return f"The command did not finish within {ADMIN_TIMEOUT}s and was stopped."
        err = "\n".join(l for l in (res.stderr or "").splitlines() if not l.startswith("[sudo]"))
        admin_log("RESULT", cmd, f"exit {res.returncode}")
        if res.returncode == 1 and re.search(r"no password was provided|incorrect password|a password is required",
                                             err, re.I):
            return "Administrator authentication failed or was cancelled by the user. Nothing was run."
        out = (res.stdout or "") + (("\n[stderr]\n" + err) if err.strip() else "")
        if len(out) > MAX_OUTPUT_CHARS:
            out = out[:MAX_OUTPUT_CHARS] + "\n[... output truncated]"
        return f"exit code {res.returncode}\n{out}".rstrip()

    one_line = " ".join(cmd.split())
    detail = [f"Runs as ADMINISTRATOR (root) through sudo, in {pretty(cwd)}:", "",
              "$ sudo bash -c " + shlex.quote(cmd), "", "Full command text:", cmd, "",
              "You will enter your password in a separate system window. It goes straight to sudo; "
              "this application and the AI never see it. Every execution is logged."]
    plan = Plan("admin", "Run as administrator: " + (one_line if len(one_line) <= 90 else one_line[:87] + "..."),
                run, reason=_reason(a), detail="\n".join(detail), dangerous=True,
                approve_label="Approve", deny_label="Reject", command=cmd)
    if risky:
        plan.detail += "\n\nFLAGGED AS DESTRUCTIVE: " + "; ".join(risky) + "."
        plan.confirm_text = "I understand this can delete data or break my system."
        plan.second_confirm = ("Final confirmation.\n\nThis administrator command is flagged as destructive "
                               f"({'; '.join(risky)}):\n\n{one_line}\n\nRun it?")
    return plan


SCREENSHOT_TOOL_NAME = "screenshot"


def _prep_screenshot(a: dict, _confirm_reads: bool) -> Plan:
    def run() -> str:  # the UI captures the screen after approval and replaces this
        raise ToolError("The screenshot was not captured.")

    return Plan("screen", "Take a screenshot of your screen", run, reason=_reason(a),
                detail=("One picture of your screen will be taken (this window is hidden first), shrunk, and sent "
                        "to your AI provider so it can answer. It stays in memory only: it is not saved to a file "
                        "and not kept in your chat history.\n\nEverything visible will be included. Close "
                        "anything private (passwords, messages) before approving."),
                approve_label="Take screenshot")


_PREPARERS = {
    "screenshot": _prep_screenshot,
    "run_admin_command": _prep_admin,
    "list_directory": _prep_list,
    "read_file": _prep_read,
    "write_file": _prep_write,
    "edit_file": _prep_edit,
    "make_directory": _prep_mkdir,
    "move_path": _prep_move,
    "delete_path": _prep_delete,
    "run_command": _prep_command,
}


def prepare(name: str, args: dict, confirm_reads: bool = False) -> Plan:
    """Validate a tool call and build its plan. Raises ToolError for invalid calls."""
    fn = _PREPARERS.get(name)
    if fn is None:
        raise ToolError(f"Unknown tool: {name}")
    if not isinstance(args, dict):
        raise ToolError("Tool arguments must be an object.")
    return fn(args, confirm_reads)


# --------------------------------------------------------------------------- schemas
_REASON = {
    "type": "string",
    "description": "One short plain-language sentence telling the user why you want to do this.",
}


def _schema(name: str, desc: str, props: dict, required: list[str], reason: bool = True) -> dict:
    props = dict(props)
    if reason:
        props["reason"] = _REASON
    return {"name": name, "description": desc,
            "input_schema": {"type": "object", "properties": props, "required": required}}


TOOL_SCHEMAS = [
    _schema("list_directory", "List the files and folders inside a directory on the user's computer.",
            {"path": {"type": "string", "description": "Folder path. '~' is the home folder."},
             "show_hidden": {"type": "boolean", "description": "Include dotfiles (default false)."}},
            ["path"]),
    _schema("read_file", "Read a text file. Large files are truncated.",
            {"path": {"type": "string", "description": "File path (absolute, ~/..., or relative to home)."}},
            ["path"]),
    _schema("write_file",
            "Create a new file, or completely overwrite an existing one, with the given content. "
            "Parent folders are created automatically. The user must approve every write. "
            "For small changes to an existing file prefer edit_file.",
            {"path": {"type": "string"},
             "content": {"type": "string", "description": "The complete new file content."}},
            ["path", "content"]),
    _schema("edit_file",
            "Replace exact text in an existing file. old_str must match exactly once (unless replace_all). "
            "The user sees a diff and must approve. Read the file first.",
            {"path": {"type": "string"},
             "old_str": {"type": "string", "description": "Exact existing text to replace."},
             "new_str": {"type": "string", "description": "Replacement text (may be empty to delete)."},
             "replace_all": {"type": "boolean", "description": "Replace every occurrence (default false)."}},
            ["path", "old_str", "new_str"]),
    _schema("make_directory", "Create a folder (and any missing parent folders).",
            {"path": {"type": "string"}}, ["path"]),
    _schema("move_path",
            "Move or rename a file or folder. If destination is an existing folder, the item is moved into it. "
            "Fails if the destination already exists.",
            {"source": {"type": "string"}, "destination": {"type": "string"}},
            ["source", "destination"]),
    _schema("delete_path",
            "Delete a file or folder by moving it to the Trash. The user must explicitly confirm.",
            {"path": {"type": "string"}}, ["path"]),
    _schema("run_command",
            "Run a shell command (" + SHELL_NAME + ") and return its output. Use only when the file tools are not "
            "enough (e.g. running a script, installing a package, git). The user reviews every command. "
            "60 second timeout, no interactive input.",
            {"command": {"type": "string"},
             "working_directory": {"type": "string", "description": "Defaults to the home folder."}},
            ["command"]),
]


ADMIN_SCHEMA = _schema(
    ADMIN_TOOL_NAME,
    "Run a shell command as administrator (root) with sudo on Ubuntu. The user sees the complete command, must "
    "approve it, and types their password in a system window that you never see. Use only for tasks that really "
    "need root (apt, systemctl, system files). Do not include 'sudo' in the command. Never change sudo rules, "
    "authentication settings or this application's own files; such commands are refused. Prefer non-interactive "
    "flags (e.g. apt -y). 10 minute timeout, no interactive input.",
    {"command": {"type": "string"},
     "working_directory": {"type": "string", "description": "Defaults to the home folder."}},
    ["command"])

ADMIN_PROMPT = """

Administrative commands:
- You also have run_admin_command (sudo). Every use shows the user the full command and needs their explicit approval and password, which you never see. Use it only when root is truly required, after explaining in one sentence what it will do.
- Never try to change sudo rules, authentication settings or this application's own files and settings. If a command is rejected, refused or authentication fails, do not retry or look for a workaround; ask the user.
- Destructive commands need extra confirmation from the user; prefer the safest command that achieves the goal.
"""


SCREENSHOT_SCHEMA = _schema(
    SCREENSHOT_TOOL_NAME,
    "Take one screenshot of the user's screen and look at it. Use it when the user asks you to look at, "
    "read or analyse what is on their screen. The user must approve every screenshot.",
    {}, [])

SCREENSHOT_PROMPT = """

Screenshots:
- When the user asks you to look at or analyse their screen, call the screenshot tool (they approve each one). Describe only what is actually visible; say so if something is unreadable. Do not take another screenshot unless asked.
"""
