# Chip4 on Windows

Same app as on Ubuntu: the dot-matrix orb, the chat, the permission system, free/other AI providers.
Only the system parts differ:

| | Ubuntu | Windows |
|---|---|---|
| Shortcut | GNOME shortcut (Super+C) | registered by Chip4 itself, **editable in settings** (default Win+C) |
| Deleting | Trash | Recycle Bin |
| Terminal commands | bash | PowerShell |
| API keys | GNOME Keyring | Windows Credential Manager |
| Autostart | `~/.config/autostart` | registry `Run` entry |
| Data | `~/.local/share/chip4` | `%APPDATA%\Chip4` |

> This Windows version could not be tested on a real Windows PC while it was written. If something
> misbehaves, note the exact message and report it.

## Install

1. Install **Python 3.12** from <https://www.python.org/downloads/> and tick **"Add python.exe to PATH"**.
   (Python 3.9 to 3.13 work; the Microsoft Store version of Python may not.)
2. Unzip `chip4.zip` anywhere.
3. Double-click **`install.bat`** (or run `install.bat --autostart` to also start Chip4 at login).
   It needs no administrator rights. It creates a private Python environment, installs the packages and adds a
   **Chip4** entry to the Start Menu.
4. If Windows SmartScreen asks about the script, choose *More info* > *Run anyway* (the file is plain text; you can read it).

## First start

1. Chip4 opens after the install. Next time use the Start Menu entry **Chip4**, or the shortcut.
2. Click the **gear** icon and set up the AI: a Claude API key, or a free provider (Gemini, Groq, Ollama...).
3. Press the shortcut to hide and show Chip4.

## Changing the shortcut

Gear icon > **Shortcut**: tick the modifiers (Ctrl, Alt, Shift, Win), choose the key (A-Z, 0-9, F1-F12, Space) and
press **Save**. It takes effect immediately. **Default** restores Win+C.

If Chip4 says the shortcut is already used, Windows or another program owns it (Win+C may belong to
Copilot or Windows Search on some versions). Pick another combination, for example **Ctrl+Alt+C**.
Shortcuts with the Win key reserved by Windows (such as Win+L or Win+D) can never work.

## Stop, autostart, uninstall

- Stop: gear icon > **Quit Chip4**, or the tray icon menu (the arrow near the clock).
- Autostart: tick the box in settings (or `install.bat --autostart`).
- Uninstall: run `uninstall.bat` (`uninstall.bat --purge` also deletes chats, settings and saved keys).
- Command line (optional): `%LOCALAPPDATA%\Chip4\chip4.cmd --quit`, `--show`, `--toggle`.

## Troubleshooting

- **"Python was not found"**: reinstall Python with *Add python.exe to PATH* ticked, then run `install.bat` again.
- **Package install fails**: PySide6 needs 64-bit Python 3.9 to 3.13. Check with `python --version`.
- **Nothing happens on the shortcut**: it may be taken (see above); change it in settings.
- **The window does not get keyboard focus**: click once inside it.
- **Reset everything**: `uninstall.bat --purge`.
