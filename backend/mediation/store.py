"""sqlite3 persistence for conversations and turns (stdlib only).

A conversation is small and append-only, so SQLite is the right shape: no server,
transactional appends, and a single file the operator can copy or delete.  The
database lives under ``.urp_cache/`` which is git-ignored.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional

from .models import Turn

ROOT = Path(__file__).resolve().parent.parent.parent
DB_PATH = ROOT / ".urp_cache" / "urp_mediation.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          TEXT PRIMARY KEY,
    topic       TEXT NOT NULL DEFAULT '',
    party_a     TEXT NOT NULL DEFAULT 'Person A',
    party_b     TEXT NOT NULL DEFAULT 'Person B',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
    conversation_id TEXT NOT NULL,
    idx             INTEGER NOT NULL,
    speaker         TEXT NOT NULL,
    text            TEXT NOT NULL,
    created_at      REAL NOT NULL,
    PRIMARY KEY (conversation_id, idx)
);
CREATE INDEX IF NOT EXISTS idx_turns_conv ON turns(conversation_id, idx);
"""


class ConversationNotFound(KeyError):
    """Raised when a conversation id does not exist."""


class Store:
    """Thin, explicit data access layer — no ORM, no hidden queries."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path or DB_PATH)
        self._shared: Optional[sqlite3.Connection] = None
        if str(self.path) == ":memory:":
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared.row_factory = sqlite3.Row
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            # One long-lived connection keeps an in-memory database alive across
            # calls (the tests use ``:memory:``).
            try:
                yield self._shared
                self._shared.commit()
            except Exception:
                self._shared.rollback()
                raise
            return
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # -- conversations ---------------------------------------------------
    def create(
        self, topic: str, party_a: str = "Person A", party_b: str = "Person B"
    ) -> dict:
        now = time.time()
        convo_id = uuid.uuid4().hex[:12]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, topic, party_a, party_b, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (convo_id, topic.strip(), party_a.strip(), party_b.strip(), now, now),
            )
        return self.get(convo_id)

    def get(self, conversation_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if row is None:
                raise ConversationNotFound(conversation_id)
            turns = conn.execute(
                "SELECT idx, speaker, text, created_at FROM turns"
                " WHERE conversation_id = ? ORDER BY idx",
                (conversation_id,),
            ).fetchall()
        return {
            "id": row["id"],
            "topic": row["topic"],
            "party_a": row["party_a"],
            "party_b": row["party_b"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "turns": [
                Turn(
                    index=t["idx"],
                    speaker=t["speaker"],
                    text=t["text"],
                    created_at=t["created_at"],
                )
                for t in turns
            ],
        }

    def list(self, limit: int = 20) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT c.id, c.topic, c.party_a, c.party_b, c.created_at, c.updated_at,"
                " (SELECT COUNT(*) FROM turns t WHERE t.conversation_id = c.id) AS n"
                " FROM conversations c ORDER BY c.updated_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "topic": r["topic"],
                "party_a": r["party_a"],
                "party_b": r["party_b"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "turn_count": r["n"],
            }
            for r in rows
        ]

    # -- turns -----------------------------------------------------------
    def append_turn(self, conversation_id: str, speaker: str, text: str) -> dict:
        now = time.time()
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if exists is None:
                raise ConversationNotFound(conversation_id)
            row = conn.execute(
                "SELECT COALESCE(MAX(idx), -1) AS last FROM turns WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            index = int(row["last"]) + 1
            conn.execute(
                "INSERT INTO turns (conversation_id, idx, speaker, text, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (conversation_id, index, speaker, text.strip(), now),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
        return self.get(conversation_id)

    def delete(self, conversation_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM conversations WHERE id = ?", (conversation_id,)
            )
            return cursor.rowcount > 0


__all__ = ["ConversationNotFound", "DB_PATH", "Store"]
