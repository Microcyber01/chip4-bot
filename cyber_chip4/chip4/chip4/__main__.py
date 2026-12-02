"""Entry point: `python -m chip4` / the `chip4` launcher.

Commands (sent to the running instance, or start it if needed):
  chip4 --toggle      open/close the window (what Super+C runs)
  chip4 --show        open the window (default)
  chip4 --hide        close the window
  chip4 --quit        stop Chip4
  chip4 --background  start hidden (used for autostart)
"""
import os
import sys

from . import ipc

USAGE = __doc__


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = None
    background = False
    for arg in argv:
        if arg in ("-h", "--help"):
            print(USAGE)
            return 0
        if arg in ("--toggle", "--show", "--hide", "--quit"):
            cmd = arg[2:]
        elif arg == "--background":
            background = True
        else:
            print(f"Unknown option: {arg}\n{USAGE}", file=sys.stderr)
            return 2

    if background:
        if ipc.send("ping"):
            return 0  # already running
        show = False
    else:
        cmd = cmd or "show"
        if ipc.send(cmd):
            return 0
        if cmd in ("hide", "quit"):
            print("Chip4 is not running.")
            return 0
        show = True

    # Qt on Wayland ignores "always on top" and window positions, so use XWayland.
    if (os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("QT_QPA_PLATFORM")
            and not os.environ.get("CHIP4_NATIVE_WAYLAND")):
        os.environ["QT_QPA_PLATFORM"] = "xcb"

    from .app import run  # imported late so `--toggle` stays instant
    return run(show=show)


if __name__ == "__main__":
    sys.exit(main())
