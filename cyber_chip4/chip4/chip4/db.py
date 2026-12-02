"""SQLite storage for settings and conversation history."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from .paths import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT 'New chat',
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conv_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conv_id, id);
CREATE TABLE IF NOT EXISTS memory_facts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',
    pinned INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    updated REAL NOT NULL
);
"""


class Database:
    def __init__(self, path: Path | str = DB_PATH):
        path = Path(path)
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # ---- settings -------------------------------------------------------
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )

    # ---- conversations --------------------------------------------------
    def new_conversation(self, title: str = "New chat") -> int:
        now = time.time()
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO conversations(title, created, updated) VALUES(?, ?, ?)",
                (title, now, now),
            )
            return int(cur.lastrowid)

    def set_title(self, conv_id: int, title: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE conversations SET title=? WHERE id=?", (title[:80], conv_id))

    def latest_conversation(self) -> Optional[int]:
        with self._lock:
            row = self._conn.execute(
                "SELECT id FROM conversations ORDER BY updated DESC, id DESC LIMIT 1"
            ).fetchone()
        return int(row[0]) if row else None

    def list_conversations(self, limit: int = 15) -> list[tuple[int, str, float]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, updated FROM conversations ORDER BY updated DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [(int(r[0]), r[1], float(r[2])) for r in rows]

    def delete_conversation(self, conv_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM conversations WHERE id=?", (conv_id,))

    # ---- messages -------------------------------------------------------
    def add_message(self, conv_id: int, role: str, content: list) -> None:
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO messages(conv_id, role, content, ts) VALUES(?, ?, ?, ?)",
                (conv_id, role, json.dumps(content, ensure_ascii=False), now),
            )
            self._conn.execute("UPDATE conversations SET updated=? WHERE id=?", (now, conv_id))

    def load_messages(self, conv_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT role, content FROM messages WHERE conv_id=? ORDER BY id", (conv_id,)
            ).fetchall()
        out = []
        for role, content in rows:
            try:
                out.append({"role": role, "content": json.loads(content)})
            except json.JSONDecodeError:
                continue
        return out

    # ---- saved notes about the user (long-term memory)
    def add_fact(self, text: str, kind: str = "other", pinned: bool = False) -> int:
        now = time.time()
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO memory_facts(text, kind, pinned, created, updated) VALUES(?, ?, ?, ?, ?)",
                (text, kind, int(pinned), now, now))
            return int(cur.lastrowid)

    def update_fact(self, fact_id: int, text=None, kind=None, pinned=None) -> bool:
        sets, args = ["updated=?"], [time.time()]
        for col, val in (("text", text), ("kind", kind), ("pinned", None if pinned is None else int(pinned))):
            if val is not None:
                sets.append(f"{col}=?")
                args.append(val)
        with self._lock, self._conn:
            cur = self._conn.execute(f"UPDATE memory_facts SET {', '.join(sets)} WHERE id=?", (*args, fact_id))
            return cur.rowcount > 0

    def delete_fact(self, fact_id: int) -> bool:
        with self._lock, self._conn:
            return self._conn.execute("DELETE FROM memory_facts WHERE id=?", (fact_id,)).rowcount > 0

    def list_facts(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, text, kind, pinned, updated FROM memory_facts ORDER BY pinned DESC, updated DESC, id DESC"
            ).fetchall()
        return [{"id": r[0], "text": r[1], "kind": r[2], "pinned": bool(r[3]), "updated": r[4]} for r in rows]

    def clear_facts(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM memory_facts")

    def delete_all_conversations(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM conversations")

    def close(self) -> None:
        with self._lock:
            self._conn.close()
