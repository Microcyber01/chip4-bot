"""Claude API communication. Runs in a worker thread so the UI never blocks.

The worker streams the answer, and whenever Claude calls a tool it asks the UI thread
(via `tool_request`) for permission and then executes the approved plan.
"""
from __future__ import annotations

import datetime
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path

import anthropic
from PySide6.QtCore import QThread, Signal

from . import tools
from .openai_format import persistable_message, strip_provider_extras

MAX_TURNS = 25  # safety limit on consecutive tool-use rounds

APP_NAME = "Chip4"  # display name, set from settings by the UI

SYSTEM_PROMPT = """You are {app_name}, a small friendly robot assistant that lives on the user's {os_name} desktop (you appear as a black orb with an LED-matrix face). Your name is always {app_name}.

Style:
- You communicate only through text, in a chat window. Replies appear in a small window, so be concise and clear. Light Markdown is fine (short lists, `code`, fenced code blocks).
- Reply in the language the user writes in. Be warm and a little playful, never noisy; use emojis sparingly or not at all.
- Help with programming, explain technical concepts, answer questions and assist with everyday computer tasks.

Files and the computer:
- You have tools to list, read, create, edit, move and delete files and folders, and to run terminal commands.
- The user's home folder is {home}. Relative paths are relative to it; '~' works too. Today is {today}. Terminal commands run in {shell}.
- EVERY change (write, edit, mkdir, move, delete, command) is shown to the user, who must approve it first. Before calling such a tool, say in one short sentence what you are about to do. Fill in the 'reason' argument.
- If the user denies an operation, do not retry it. Acknowledge it and ask what they prefer.
- Read a file before editing it. Prefer edit_file for small changes and write_file for new files. Prefer the file tools over run_command.
- Never claim an operation succeeded until its tool result says so. Report errors honestly.
- Never try to read or reveal secrets such as SSH keys, API keys or password stores.
- Deleting moves items to the Trash. Be extra careful and confirm intent when a request is ambiguous.
- Do not do more than the user asked. For large projects, outline the plan briefly, then create the files one at a time.
"""


def system_prompt() -> str:
    os_name = "Windows" if tools.IS_WIN else "Ubuntu"
    return SYSTEM_PROMPT.format(home=str(Path.home()), today=datetime.date.today().isoformat(),
                                os_name=os_name, shell=tools.SHELL_NAME, app_name=APP_NAME)


def friendly_error(exc: Exception) -> str:
    if isinstance(exc, anthropic.AuthenticationError):
        return "The API key was rejected. Open settings (gear icon) and check your Claude API key."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "Your API key does not have permission to use this model or feature."
    if isinstance(exc, anthropic.NotFoundError):
        return "Model not found. Pick another model in settings."
    if isinstance(exc, anthropic.RateLimitError):
        return "Rate limit reached. Wait a moment and try again."
    if isinstance(exc, anthropic.APITimeoutError):
        return "The request timed out. Check your connection and try again."
    if isinstance(exc, anthropic.APIConnectionError):
        return "Could not reach the Claude API. Check your internet connection."
    if isinstance(exc, anthropic.BadRequestError):
        return f"The API rejected the request: {getattr(exc, 'message', exc)}"
    if isinstance(exc, anthropic.APIStatusError):
        status = getattr(exc, "status_code", "?")
        if status in (500, 502, 503, 529):
            return "The Claude API is overloaded or temporarily down. Try again shortly."
        return f"API error {status}: {getattr(exc, 'message', exc)}"
    return f"Unexpected error: {type(exc).__name__}: {exc}"


class ClaudeWorker(QThread):
    turn_started = Signal()               # a new assistant message begins (new bubble)
    text_delta = Signal(str)              # streamed text
    message_added = Signal(dict)          # complete message to persist
    tool_request = Signal(str, dict, object)  # name, input, Future[(kind, payload)]
    note = Signal(str, str)               # text, kind (ok | err | warn | info)
    failed = Signal(str)
    succeeded = Signal()                  # also emitted after a user cancel (check .cancelled)

    def __init__(self, api_key: str, model: str, max_tokens: int, messages: list[dict], parent=None):
        super().__init__(parent)
        self._api_key = api_key
        self._model = model
        self._max_tokens = max_tokens
        self._messages = messages
        self._cancel = False
        self._memory = ""                       # notes on earlier chats (see memory.py)
        self._tools = list(tools.TOOL_SCHEMAS)

    def enable_memory(self, notes: str, schemas: list[dict]) -> None:
        """Give the model notes on earlier chats and the tools to look them up. Call before start()."""
        self._memory = notes
        self._tools = list(tools.TOOL_SCHEMAS) + list(schemas)

    def add_tools(self, schemas: list[dict], prompt_note: str = "") -> None:
        """Offer extra tools (e.g. administrative commands) and describe them in the prompt. Call before start()."""
        self._tools = list(self._tools) + list(schemas)
        self._memory += prompt_note

    def _system(self) -> str:
        return system_prompt() + self._memory

    @property
    def cancelled(self) -> bool:
        return self._cancel

    def cancel(self) -> None:
        self._cancel = True

    def describe_error(self, exc: Exception) -> str:
        return friendly_error(exc)

    # ------------------------------------------------------------------
    def run(self) -> None:
        try:
            self._loop()
        except Exception as exc:  # noqa: BLE001 - everything becomes a friendly message
            if self._cancel:
                self.succeeded.emit()
            else:
                self.failed.emit(self.describe_error(exc))
        else:
            self.succeeded.emit()

    def _loop(self) -> None:
        client = anthropic.Anthropic(
            api_key=self._api_key,
            max_retries=2,
            timeout=anthropic.Timeout(120.0, connect=10.0),
        )
        messages = self._messages
        for _ in range(MAX_TURNS):
            if self._cancel:
                return
            self.turn_started.emit()
            with client.messages.stream(
                model=self._model,
                max_tokens=self._max_tokens,
                system=self._system(),
                messages=strip_provider_extras(messages),
                tools=self._tools,
            ) as stream:
                for event in stream:
                    if self._cancel:
                        return
                    if event.type == "text":
                        self.text_delta.emit(event.text)
                final = stream.get_final_message()

            content = []
            for block in final.content:
                if block.type == "text" and block.text.strip():
                    content.append({"type": "text", "text": block.text})
                elif block.type == "tool_use":
                    content.append({"type": "tool_use", "id": block.id, "name": block.name,
                                    "input": block.input})
            if not content:
                content = [{"type": "text", "text": "(empty response)"}]
            assistant = {"role": "assistant", "content": content}
            messages.append(assistant)
            self.message_added.emit(assistant)

            if final.stop_reason == "tool_use":
                results = [self._run_tool(b) for b in content if b["type"] == "tool_use"]
                user = {"role": "user", "content": results}
                messages.append(user)
                self.message_added.emit(persistable_message(user))
                continue
            if final.stop_reason == "max_tokens":
                self.note.emit("The answer was cut off (token limit). Say 'continue' to go on.", "warn")
            elif final.stop_reason == "refusal":
                self.note.emit("Claude declined to answer this request.", "warn")
            return
        self.note.emit("Stopped after too many consecutive tool steps.", "warn")

    # ------------------------------------------------------------------
    def _result(self, tool_id: str, text: str, is_error: bool) -> dict:
        return {"type": "tool_result", "tool_use_id": tool_id, "content": text or "(done)",
                "is_error": is_error}

    def _run_tool(self, block: dict) -> dict:
        tid, name, args = block["id"], block["name"], block["input"]
        if self._cancel:
            return self._result(tid, "Cancelled by the user before running.", True)
        fut: Future = Future()
        self.tool_request.emit(name, args if isinstance(args, dict) else {}, fut)
        while True:
            try:
                kind, payload = fut.result(timeout=0.25)
                break
            except FutureTimeout:
                if self._cancel:
                    return self._result(tid, "Cancelled by the user before running.", True)
        if kind != "plan":  # "denied" or "error": payload is the message for Claude
            return self._result(tid, str(payload), True)
        plan: tools.Plan = payload
        try:
            out = plan.execute()
            self.note.emit(f"done: {plan.title}", "ok")
            if isinstance(out, tools.ImageResult):
                return {"type": "tool_result", "tool_use_id": tid, "content": tools.image_blocks(out)}
            return self._result(tid, out, False)
        except tools.ToolError as exc:
            self.note.emit(f"failed: {exc}", "err")
            return self._result(tid, str(exc), True)
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}"
            self.note.emit(f"failed: {msg}", "err")
            return self._result(tid, msg, True)
