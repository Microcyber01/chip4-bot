# Chip4

<img width="473" height="371" alt="image" src="https://github.com/user-attachments/assets/087d1cca-de19-4587-9f5f-36736aa031c1" /> <img width="473" height="344" alt="Screenshot From 2026-12-02 21-10-56" src="https://github.com/user-attachments/assets/2bbc6f6f-7153-4779-a7de-2726cbb81919" />


> Windows user? See **README-WINDOWS.md** (`install.bat`). The rest of this file describes Ubuntu.

A small, black, LED-faced robot that lives on your Ubuntu desktop and talks to you through
text and retro beeps. Powered by the Anthropic Claude API. It can read, create, edit, move
and delete files for you, but **only after you explicitly approve each operation**.

## Install

```bash
cd chip4
./install.sh                 # add --autostart to start at login
```

The installer (no root needed except for `apt` packages):

1. installs the system libraries Qt needs (`--no-apt` skips this),
2. copies Chip4 to `~/.local/share/chip4/app` and builds a private virtualenv,
3. creates the launcher `~/.local/bin/chip4`, an app-menu entry and icon,
4. registers **Super + C** as a GNOME keyboard shortcut running `chip4 --toggle`.

## Configure the Claude API key

1. Create a key at <https://console.anthropic.com>.
2. Press **Super + C**, click the **gear** icon and paste the key into *Claude API key*, then **Save**.

The key is saved in the Ubuntu keyring (Secret Service / GNOME Keyring), never in a file or in
the source code. If that is unavailable, the `ANTHROPIC_API_KEY` environment variable is used as a fallback.
The model (default `claude-sonnet-5-5`) can be changed in settings.

## No paid API? Use a free provider

The Claude API has no free plan (a claude.ai subscription does not include API access). Chip4 can instead
use any **OpenAI-compatible** provider: open settings, set *AI provider* to *Free / other*, pick a preset and
paste the key if one is needed.

| Preset | Cost | Notes |
|---|---|---|
| Ollama | free, runs on your PC, offline | install from ollama.com, `ollama pull qwen2.5-coder:7b`, no key |
| Google Gemini | free tier with daily limits | key from aistudio.google.com |
| Groq | free tier with rate limits | key from console.groq.com |
| OpenRouter | models ending in `:free` | key from openrouter.ai |
| Puter | free with a Puter account | unofficial: needs the community *puter-proxy* running locally; file tools may not work |

File operations need a model with tool support; Chip4 tells you if the model has none. The permission system works
the same with every provider. Model names change often: edit the *Model* field if a preset stops working.

## Use it

| Action | How |
|---|---|
| Open / close | **Super + C** (or the tray icon, or `chip4 --toggle`) |
| Send a message | Enter (Shift+Enter = new line) |
| Stop a response | the **Stop** button (it replaces Send while Chip4 works) |
| Move the window | drag the orb or the top area |
| New chat / history | **+** and the **☰** buttons |
| Hide | **✕** or Esc (Chip4 keeps running in the background) |

Try: *"Create a Python script that calculates Pi in ~/Projects"*, *"Open ~/notes.txt and explain it"*,
*"Fix the errors in ~/app.py"*, *"Create a README for ~/Projects/myapp"*, *"Organize the files in ~/Downloads"*.

## Memory of previous chats

Chip4 remembers earlier chats, including after a restart or a **+** new chat. Try: *"What were we working on last time?"*

- Each message is sent with short notes on up to 8 recent chats (about 3,000 characters at most).
- For details or older chats Chip4 searches and reads the saved chats (shown in the chat as *done: Search earlier
  chats...*). This needs a model with tool support; without it only the short notes are available.
- Only chat text is carried over, not the raw file contents or command output returned by tools.
- **Privacy:** these excerpts go to the AI provider you selected, including text from chats you had with a different
  provider. Untick *Remember previous chats* in settings to turn this off.
- To forget a chat, open it from **☰** and choose *Delete this chat*. If it was already mentioned in another
  chat (in a reply, or in the results of a memory lookup), the saved copy of that other chat still contains it.

## Start, stop, autostart

```bash
chip4                 # start (or show) Chip4
chip4 --toggle        # open/close (what Super+C runs)
chip4 --quit          # stop Chip4   (also: settings > Quit Chip4, or the tray menu)
chip4 --background    # start hidden
```

Autostart: tick **Start Chip4 automatically when I log in** in settings, or run `./install.sh --autostart`.
Turn it off by unticking the box (it manages `~/.config/autostart/chip4.desktop`).

## How the permission system works

Claude can only act on your computer through eight tools (the two memory tools only read Chip4's own saved chats). Each call becomes a *plan* that is shown to
you in a dialog **before anything happens**:

| Operation | What you see | Needs approval |
|---|---|---|
| Create file / folder | full content preview, folders that will be created | always |
| Edit / overwrite file | colored unified **diff** | always |
| Move / rename | from → to | always |
| Delete | target and contents, a "Yes, I want to delete this" checkbox, moved to the **Trash** (recoverable) | always, explicit |
| Terminal command | the exact command and folder, red *Run command* button | always |
| Read file / list folder | (shown in chat) | only for sensitive paths (`~/.ssh`, `.env`, keyrings…), or always if you enable *Ask permission before reading* in settings |

Extra safeguards: an edit is refused if the file changed after you saw the diff; deleting your home folder
is refused outright; commands time out after 60 s; if you deny something, Claude is told not to retry it.
Every action is also logged as a line in the chat.

## Face states

idle (relaxed, blinking, gaze drifting) · listening (you are typing) · thinking (eyes scan, dots) ·
typing (squints and an equaliser mouth while the answer appears) · happy (when done) · error (X eyes).
The orb only animates while the window is visible, so it costs no CPU in the background.

## Sounds

Short synthesized beeps (cached in `~/.cache/chip4/sounds`): start thinking, soft ticks while text is typed,
finished, error and "permission needed". Turn them off or adjust the volume in settings.

## Project layout

```
chip4/
├── install.sh / uninstall.sh
├── requirements.txt
├── assets/chip4.svg               app icon
├── scripts/set_hotkey.py          registers/removes Super+C (GNOME gsettings)
├── tests/test_core.py             headless tests (file ops, permissions plans, DB, IPC)
└── chip4/
    ├── __main__.py                CLI entry (--toggle, --quit, ...), fast single-instance check
    ├── app.py                     QApplication, tray icon, local socket server
    ├── ui.py                      window, chat view, typewriter, conversation controller
    ├── face.py                    LED-matrix orb and animations
    ├── claude_client.py           streaming Claude API + tool loop (worker thread)
    ├── openai_client.py / openai_format.py   free/other providers (OpenAI-compatible)
    ├── tools.py                   tool schemas + plans (all file operations, Qt-free)
    ├── permissions.py             approval dialog with diffs
    ├── conversation.py            message history and API validation
    ├── memory.py                  memory of previous chats (notes, search, read)
    ├── db.py / settings.py        SQLite storage / typed settings
    ├── secrets.py                 API key in the system keyring
    ├── sounds.py                  synthesized beeps
    ├── settings_dialog.py         settings window
    ├── autostart.py               XDG autostart entry
    ├── ipc.py                     single-instance socket (stdlib only)
    ├── paths.py, style.py
```

Run the tests with `python3 -m unittest discover -s tests`.

## Troubleshooting

- **Super+C does nothing**: run `chip4` once, then `chip4 --toggle`. Check *Settings > Keyboard > Custom shortcuts*
  for a "Chip4" entry; another shortcut may use the same keys (`install.sh` prints a warning if so).
  Non-GNOME desktops: bind any key to `~/.local/bin/chip4 --toggle`.
- **Wayland**: Chip4 runs through XWayland (set automatically) so that "always on top" and positioning work.
  Set `CHIP4_NATIVE_WAYLAND=1` to force native Wayland.
- **Window opens but the cursor is not in the input**: click it once (some desktops limit focus stealing).
- **"Could not read the system keyring"**: log in to your desktop session normally (GNOME Keyring unlocks at login), or export `ANTHROPIC_API_KEY`.
- **No sound**: `sudo apt install pulseaudio-utils`; Chip4 falls back to `paplay` if Qt audio is unavailable.
- **Qt error "could not load the Qt platform plugin xcb"**: `sudo apt install libxcb-cursor0` (the installer does this).
- **Delete says "Nothing was deleted"**: the Trash needs the `gio` tool (`libglib2.0-bin`) and a trash folder on that drive.
- Reset everything: `./uninstall.sh --purge`.
