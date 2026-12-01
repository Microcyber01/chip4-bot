"""Conversation state: keeps the message list and validates it for the API."""
from __future__ import annotations

import copy
from typing import Optional

from .db import Database

MAX_MESSAGES = 60  # context window guard; older messages are dropped from API calls


def _blocks(msg: dict) -> list:
    c = msg.get("content")
    return c if isinstance(c, list) else []


def _is_user_text(msg: dict) -> bool:
    return msg.get("role") == "user" and any(b.get("type") == "text" for b in _blocks(msg))


def _tool_use_ids(msg: dict) -> set:
    return {b["id"] for b in _blocks(msg) if b.get("type") == "tool_use"}


def _tool_result_ids(msg: dict) -> set:
    return {b.get("tool_use_id") for b in _blocks(msg) if b.get("type") == "tool_result"}


def sanitize(messages: list[dict], max_messages: int = MAX_MESSAGES) -> list[dict]:
    """Return a copy that is safe to send to the API.

    Removes dangling tool_use / tool_result pairs (e.g. after an interrupted run),
    trims very long histories and makes sure the list starts with a user text message.
    """
    msgs = copy.deepcopy(messages[-max_messages:])
    while msgs and not _is_user_text(msgs[0]):
        msgs.pop(0)

    # pass 1: drop assistant tool_use messages that are not answered by matching results
    cleaned: list[dict] = []
    for i, m in enumerate(msgs):
        ids = _tool_use_ids(m) if m.get("role") == "assistant" else set()
        if ids:
            nxt = msgs[i + 1] if i + 1 < len(msgs) else None
            if not (nxt and nxt.get("role") == "user" and ids <= _tool_result_ids(nxt)):
                continue
        cleaned.append(m)

    # pass 2: drop tool_result messages whose tool_use is gone
    out: list[dict] = []
    for m in cleaned:
        rids = _tool_result_ids(m) if m.get("role") == "user" else set()
        if rids:
            prev = out[-1] if out else None
            if not (prev and prev.get("role") == "assistant" and rids <= _tool_use_ids(prev)):
                continue
        out.append(m)
    while out and not _is_user_text(out[0]):
        out.pop(0)
    return out


class Conversation:
    def __init__(self, db: Database):
        self.db = db
        self.id: Optional[int] = None
        self.messages: list[dict] = []

    def start_new(self) -> None:
        """Begin a fresh conversation (the DB row is created lazily on first message)."""
        self.id = None
        self.messages = []

    def load(self, conv_id: int) -> None:
        self.id = conv_id
        self.messages = self.db.load_messages(conv_id)

    def load_latest(self) -> None:
        cid = self.db.latest_conversation()
        if cid is None:
            self.start_new()
        else:
            self.load(cid)

    def add(self, msg: dict) -> None:
        if self.id is None:
            self.id = self.db.new_conversation()
        self.db.add_message(self.id, msg["role"], msg["content"])
        self.messages.append(msg)
        if len(self.messages) == 1 and _is_user_text(msg):
            text = next(b["text"] for b in _blocks(msg) if b.get("type") == "text")
            self.db.set_title(self.id, " ".join(text.split())[:60] or "New chat")

    def api_messages(self) -> list[dict]:
        return sanitize(self.messages)
