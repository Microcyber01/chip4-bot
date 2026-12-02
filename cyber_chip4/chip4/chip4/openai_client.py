"""Worker for OpenAI-compatible providers (free options: Ollama, Gemini, Groq, OpenRouter, Puter proxy).

Same signals and permission flow as ClaudeWorker; only the network protocol differs.
Temporary provider problems (overload 503, brief rate limits, dropped connections) are
retried automatically with a growing delay before an error is shown.
"""
from __future__ import annotations

import json
import time

import httpx

from .claude_client import MAX_TURNS, ClaudeWorker, friendly_error
from .openai_format import ToolCallAccumulator, persistable_message, to_openai_messages, to_openai_tools

RETRY_STATUS = {500, 502, 503, 504, 529}
MAX_ATTEMPTS = 5          # total tries for overload errors
MAX_RATE_RETRIES = 2      # extra tries for 429 (a per-minute limit clears fast; a daily one will not)
MAX_NET_RETRIES = 2       # extra tries for dropped connections / timeouts
MAX_WAIT = 30.0           # seconds


class ProviderError(Exception):
    def __init__(self, message: str, status: int = 0, retry_after: float | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def status_message(code: int, raw: str) -> str:
    snippet = " ".join(raw.split())[:220]
    if code == 400 and "image" in raw.lower():
        return ("This model could not read the screenshot (it may not support images). "
                "Choose a vision-capable model in settings.")
    if code in (401, 403):
        return f"The provider rejected the API key (HTTP {code}). Check it in settings."
    if code == 404:
        return f"Model or URL not found (HTTP 404). Check the base URL and model name in settings. {snippet}"
    if code == 429:
        return "Rate limit or free quota reached. Wait a little and try again."
    if code >= 500:
        return (f"The provider is overloaded or down (HTTP {code}). I retried several times. "
                "Try again in a minute, or pick a lighter model in settings.")
    return f"The provider rejected the request (HTTP {code}): {snippet}"


_NO_TOOLS_HINTS = (
    "does not support tool", "doesn't support tool", "does not support function", "tools are not supported",
    "tool use is not supported", "tool calling is not supported", "function calling is not supported",
)


def tools_unsupported(raw: str) -> bool:
    """True only when the provider says the MODEL has no tool support (not for any error mentioning tools)."""
    low = raw.lower()
    return "thought_signature" not in low and any(h in low for h in _NO_TOOLS_HINTS)


def retry_wait(attempt: int, retry_after: float | None) -> float:
    """Seconds to wait before retry number `attempt` (1-based): 2, 4, 8, 16... or the server's hint."""
    if retry_after is not None and retry_after > 0:
        return min(MAX_WAIT, retry_after)
    return min(MAX_WAIT, 2.0 * (2 ** (attempt - 1)))


class OpenAIWorker(ClaudeWorker):
    def __init__(self, api_key: str, model: str, max_tokens: int, messages: list[dict],
                 base_url: str, parent=None):
        super().__init__(api_key, model, max_tokens, messages, parent)
        self._base_url = base_url.rstrip("/")
        self._use_tools = True
        self._streamed = False  # True once any output of the current request reached the UI

    def describe_error(self, exc: Exception) -> str:
        if isinstance(exc, ProviderError):
            return str(exc)
        if isinstance(exc, httpx.ConnectError):
            return f"Could not connect to {self._base_url}. Is the server running and the address correct?"
        if isinstance(exc, httpx.TimeoutException):
            return "The provider timed out. Try again."
        if isinstance(exc, httpx.HTTPError):
            return f"Network error: {exc}"
        return friendly_error(exc)

    def _loop(self) -> None:
        url = f"{self._base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self._api_key and self._api_key.lower() != "none":
            headers["Authorization"] = f"Bearer {self._api_key}"
        messages = self._messages
        with httpx.Client(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
            for _ in range(MAX_TURNS):
                if self._cancel:
                    return
                self.turn_started.emit()
                result = self._request(client, url, headers, messages)
                if result is None:
                    return
                text, calls, finish = result
                content = []
                if text.strip():
                    content.append({"type": "text", "text": text})
                content += calls
                if not content:
                    content = [{"type": "text", "text": "(empty response)"}]
                assistant = {"role": "assistant", "content": content}
                messages.append(assistant)
                self.message_added.emit(assistant)
                if calls:
                    results = [self._run_tool(b) for b in calls]
                    user = {"role": "user", "content": results}
                    messages.append(user)
                    self.message_added.emit(persistable_message(user))
                    continue
                if finish == "length":
                    self.note.emit("The answer was cut off (token limit). Say 'continue' to go on.", "warn")
                return
        self.note.emit("Stopped after too many consecutive tool steps.", "warn")

    # ------------------------------------------------------------------ retry wrapper
    def _sleep(self, seconds: float) -> bool:
        """Sleep in small steps. Returns False if the user cancelled meanwhile."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self._cancel:
                return False
            time.sleep(0.1)
        return not self._cancel

    def _request(self, client: httpx.Client, url: str, headers: dict, messages: list[dict]):
        """Request with automatic retries. Returns (text, tool_use_blocks, finish) or None if cancelled."""
        attempt = 0
        while True:
            attempt += 1
            self._streamed = False
            error: Exception
            retry_after = None
            try:
                return self._request_once(client, url, headers, messages)
            except ProviderError as exc:
                error, retry_after = exc, exc.retry_after
                if exc.status in RETRY_STATUS:
                    retryable = attempt < MAX_ATTEMPTS
                elif exc.status == 429:
                    retryable = attempt <= MAX_RATE_RETRIES
                else:
                    retryable = False
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                    httpx.RemoteProtocolError, httpx.ReadError) as exc:
                error = exc
                retryable = attempt <= MAX_NET_RETRIES
            # never retry after output was already shown (it would duplicate text)
            if self._streamed or not retryable or self._cancel:
                raise error
            wait = retry_wait(attempt, retry_after)
            why = f"HTTP {error.status}" if isinstance(error, ProviderError) else "connection problem"
            self.note.emit(f"Provider busy ({why}). Retrying in {int(wait)}s (try {attempt + 1})...", "warn")
            if not self._sleep(wait):
                return None

    # ------------------------------------------------------------------ one streamed request
    def _request_once(self, client: httpx.Client, url: str, headers: dict, messages: list[dict]):
        for attempt in (0, 1):
            body = {
                "model": self._model,
                "messages": to_openai_messages(
                    self._system(), messages,
                    gemini="generativelanguage.googleapis.com" in self._base_url),
                "stream": True,
                "max_tokens": self._max_tokens,
            }
            if self._use_tools:
                body["tools"] = to_openai_tools(self._tools)
            text: list[str] = []
            acc = ToolCallAccumulator()
            finish = None
            with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    raw = resp.text
                    if resp.status_code == 400 and self._use_tools and attempt == 0 and tools_unsupported(raw):
                        self._use_tools = False
                        self.note.emit("This model does not support tools, so file operations are off "
                                       "for this reply. Pick a model with tool support to use them.", "warn")
                        continue
                    hint = None
                    try:
                        hint = float(resp.headers.get("retry-after", ""))
                    except ValueError:
                        pass
                    raise ProviderError(status_message(resp.status_code, raw), resp.status_code, hint)
                for line in resp.iter_lines():
                    if self._cancel:
                        return None
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(chunk, dict) and chunk.get("error"):
                        raise ProviderError(f"The provider reported an error: {chunk['error']}")
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0]
                    delta = choice.get("delta") or {}
                    piece = delta.get("content")
                    if piece:
                        text.append(piece)
                        self._streamed = True
                        self.text_delta.emit(piece)
                    for tc in delta.get("tool_calls") or []:
                        acc.feed(tc)
                    if choice.get("finish_reason"):
                        finish = choice["finish_reason"]
            return "".join(text), acc.finish(), finish
        return "", [], None
