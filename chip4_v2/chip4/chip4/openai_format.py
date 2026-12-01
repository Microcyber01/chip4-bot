"""Conversion helpers for OpenAI-compatible chat APIs (Ollama, Gemini, Groq, OpenRouter, Puter proxy...).

Chip4 stores conversations in Claude's block format; these helpers translate to and from the
OpenAI chat-completions format. Qt-free so they can be unit tested.

Gemini 3 "thinking" models attach a thought signature to each tool call (`extra_content`) and require
it to be sent back with the next request. It is kept on the stored tool_use block and sent back here.
"""
from __future__ import annotations

import copy
import json
import uuid

# Documented dummy value that tells Gemini to skip signature validation for calls it did not sign
# (used for old conversations whose tool calls were stored before signatures were kept).
GEMINI_DUMMY_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}


def to_openai_tools(schemas: list[dict]) -> list[dict]:
    return [{"type": "function",
             "function": {"name": s["name"], "description": s["description"], "parameters": s["input_schema"]}}
            for s in schemas]


def _result_text(content) -> str:
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
    return str(content if content is not None else "")


def to_openai_messages(system: str, messages: list[dict], gemini: bool = False) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}]
    for m in messages:
        blocks = m.get("content") or []
        if m["role"] == "user":
            for b in blocks:
                if b.get("type") == "tool_result":
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                                "content": _result_text(b.get("content")) or "(done)"})
            text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            if text:
                out.append({"role": "user", "content": text})
        else:
            text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = []
            for b in blocks:
                if b.get("type") != "tool_use":
                    continue
                call = {"id": b["id"], "type": "function",
                        "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                extra = b.get("extra_content")
                if extra:
                    call["extra_content"] = extra
                elif gemini:
                    call["extra_content"] = GEMINI_DUMMY_SIGNATURE
                calls.append(call)
            msg: dict = {"role": "assistant"}
            if text:
                msg["content"] = text
            if calls:
                msg["tool_calls"] = calls
            if text or calls:
                out.append(msg)
    return out


def strip_provider_extras(messages: list[dict]) -> list[dict]:
    """Copy of the history without provider-specific fields (so Claude's API accepts it)."""
    out = copy.deepcopy(messages)
    for m in out:
        for b in m.get("content") or []:
            if isinstance(b, dict):
                b.pop("extra_content", None)
    return out


class ToolCallAccumulator:
    """Collects streamed tool_call deltas into complete calls."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._slots: dict[int, int] = {}

    def feed(self, delta: dict) -> None:
        idx = delta.get("index") or 0
        tid = delta.get("id")
        fn = delta.get("function") or {}
        slot = self._slots.get(idx)
        # some providers reuse index 0 for every call: a new id means a new call
        if slot is not None and tid and self.calls[slot]["id"] and self.calls[slot]["id"] != tid:
            slot = None
        if slot is None:
            self.calls.append({"id": tid or "", "name": "", "args": "", "extra": None})
            slot = len(self.calls) - 1
            self._slots[idx] = slot
        call = self.calls[slot]
        if tid and not call["id"]:
            call["id"] = tid
        if fn.get("name"):
            call["name"] += fn["name"]
        args = fn.get("arguments")
        if isinstance(args, dict):
            call["args"] = json.dumps(args)
        elif args:
            call["args"] += args
        extra = delta.get("extra_content")
        if isinstance(extra, dict) and extra:
            merged = call["extra"] or {}
            for key, value in extra.items():
                if isinstance(value, dict) and isinstance(merged.get(key), dict):
                    merged[key].update(value)
                else:
                    merged[key] = value
            call["extra"] = merged

    def finish(self) -> list[dict]:
        blocks = []
        for c in self.calls:
            if not c["name"]:
                continue
            try:
                parsed = json.loads(c["args"]) if c["args"].strip() else {}
                if not isinstance(parsed, dict):
                    parsed = {}
            except json.JSONDecodeError:
                parsed = {}
            block = {"type": "tool_use", "id": c["id"] or f"call_{uuid.uuid4().hex[:12]}",
                     "name": c["name"], "input": parsed}
            if c["extra"]:
                block["extra_content"] = c["extra"]
            blocks.append(block)
        return blocks
