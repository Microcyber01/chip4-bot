#!/usr/bin/env bash
# Removes Chip4. Add --purge to also delete chat history, settings and the saved API key.
set -uo pipefail
PURGE=0; [ "${1:-}" = "--purge" ] && PURGE=1
PREFIX="${XDG_DATA_HOME:-$HOME/.local/share}/chip4"
BIN="$HOME/.local/bin"

[ -x "$BIN/chip4" ] && "$BIN/chip4" --quit 2>/dev/null
[ -f "$PREFIX/app/scripts/set_hotkey.py" ] && python3 "$PREFIX/app/scripts/set_hotkey.py" --remove

if [ "$PURGE" -eq 1 ] && [ -x "$PREFIX/venv/bin/python" ]; then
  "$PREFIX/venv/bin/python" - <<'PY'
try:
    import keyring
    keyring.delete_password("chip4", "anthropic-api-key")
    print("Removed the API key from the keyring.")
except Exception as exc:
    print("No API key removed:", exc)
PY
fi

rm -f "$BIN/chip4" \
      "${XDG_DATA_HOME:-$HOME/.local/share}/applications/chip4.desktop" \
      "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps/chip4.svg" \
      "$HOME/.config/autostart/chip4.desktop"
rm -rf "$PREFIX/app" "$PREFIX/venv" "${XDG_CACHE_HOME:-$HOME/.cache}/chip4"
if [ "$PURGE" -eq 1 ]; then rm -rf "$PREFIX"; echo "Deleted all Chip4 data."; else echo "Kept chat history in $PREFIX (use --purge to delete it)."; fi
echo "Chip4 removed."
