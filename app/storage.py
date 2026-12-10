"""SQLite storage: conversation history, handoffs, unanswered questions, feedback.

The unanswered / handoff log is how the owner learns what to add to the
manual knowledge folder. Text is stored with phone/email/card masked.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from app.guardrails import mask_pii

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  conv_id TEXT, tenant TEXT, role TEXT, content TEXT, ts REAL
);
CREATE INDEX IF NOT EXISTS ix_msg_conv ON messages(conv_id, ts);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, tenant TEXT, conv_id TEXT, kind TEXT,
  question TEXT, detail TEXT, ts REAL
);
CREATE INDEX IF NOT EXISTS ix_ev ON events(tenant, kind, ts);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._lock = threading.Lock()

    def history(self, conv_id: str, limit_turns: int) -> list[dict]:
        rows = self._db.execute(
            "SELECT role, content FROM messages WHERE conv_id=? ORDER BY ts DESC LIMIT ?",
            (conv_id, limit_turns * 2),
        ).fetchall()
        return [{"role": r, "content": c} for r, c in reversed(rows)]

    def add_turn(self, conv_id: str, tenant: str, user: str, assistant: str) -> None:
        now = time.time()
        with self._lock:
            self._db.executemany(
                "INSERT INTO messages VALUES (?,?,?,?,?)",
                [(conv_id, tenant, "user", mask_pii(user), now), (conv_id, tenant, "assistant", assistant, now + 0.001)],
            )
            self._db.commit()

    def log_event(self, tenant: str, conv_id: str, kind: str, question: str, detail: dict | None = None) -> str:
        eid = uuid.uuid4().hex[:12]
        with self._lock:
            self._db.execute(
                "INSERT INTO events VALUES (?,?,?,?,?,?,?)",
                (eid, tenant, conv_id, kind, mask_pii(question), json.dumps(detail or {}, ensure_ascii=False), time.time()),
            )
            self._db.commit()
        return eid

    def events(self, tenant: str, kind: str | None = None, limit: int = 100) -> list[dict]:
        q = "SELECT id, conv_id, kind, question, detail, ts FROM events WHERE tenant=?"
        args: list = [tenant]
        if kind:
            q += " AND kind=?"
            args.append(kind)
        q += " ORDER BY ts DESC LIMIT ?"
        args.append(limit)
        return [
            {"id": i, "conversation_id": c, "kind": k, "question": qu, "detail": json.loads(d),
             "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))}
            for i, c, k, qu, d, ts in self._db.execute(q, args).fetchall()
        ]

    def conversation(self, conv_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT role, content, ts FROM messages WHERE conv_id=? ORDER BY ts", (conv_id,)
        ).fetchall()
        return [{"role": r, "content": c, "at": ts} for r, c, ts in rows]
