"""Local-first event-sourced SQLite + JSONL cultural memory store for Chibi Tribes.

Stores:
  1. comm_events    — Full situational context + 4-channel utterance + outcome + repair tracking
  2. tribal_culture — Distilled shared motifs, inside jokes, and active camp norms
  3. custom_glyphs  — Content-addressed (SHA-256) 16x16 custom user pixel glyphs & adoption counts
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Optional


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS comm_events (
    event_id        TEXT PRIMARY KEY,          -- Causal peer ID: "<author_id>:<lamport_clock>"
    tick            INTEGER NOT NULL,
    speaker_id      TEXT NOT NULL,
    target_id       TEXT,
    location_tag    TEXT NOT NULL,
    speaker_state   TEXT NOT NULL,             -- JSON telemetry snapshot
    pair_trust      REAL,
    witness_ids     TEXT NOT NULL,             -- JSON list of witnessing actor IDs
    active_motifs   TEXT,                      -- JSON list of motif IDs in scope
    pose_id         TEXT NOT NULL,
    face_spec       TEXT NOT NULL,             -- JSON {"eye":..,"brow":..,"mouth":..,"accent":..}
    membrane_kind   TEXT NOT NULL,
    glyph_seq       TEXT NOT NULL,             -- JSON list of glyph codes / pins / custom IDs
    compose_ms      INTEGER DEFAULT 0,
    predictive_hit  INTEGER DEFAULT 0,
    backspace_count INTEGER DEFAULT 0,
    reply_to_id     TEXT,
    was_repair      INTEGER DEFAULT 0,
    outcome_tag     TEXT,
    jepa_surprise   REAL DEFAULT 0.0
);

CREATE INDEX IF NOT EXISTS idx_comm_tick ON comm_events(tick);
CREATE INDEX IF NOT EXISTS idx_comm_speaker ON comm_events(speaker_id);

CREATE TABLE IF NOT EXISTS tribal_culture (
    motif_id        TEXT PRIMARY KEY,
    label           TEXT NOT NULL,
    origin_tick     INTEGER NOT NULL,
    glyph_sig       TEXT NOT NULL,             -- JSON list of anchor glyph codes
    norm_kind       TEXT NOT NULL,             -- 'INSIDE_JOKE', 'TABOO', 'PACT', 'RECIPE_LORE'
    salience        REAL DEFAULT 1.0,
    usage_count     INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS custom_glyphs (
    content_hash    TEXT PRIMARY KEY,          -- sha256[:12] of pixels + palette
    custom_id       TEXT UNIQUE NOT NULL,
    label           TEXT NOT NULL,
    author_id       TEXT NOT NULL,
    created_tick    INTEGER NOT NULL,
    atlas_slot      INTEGER NOT NULL,
    base_anchors    TEXT NOT NULL,             -- JSON list of 1-2 canonical glyph codes
    meaning_hint    TEXT DEFAULT '',
    pixels_json     TEXT NOT NULL,             -- Compact 16x16 palette-indexed payload
    adopt_count     INTEGER DEFAULT 1
);
"""


class CommStore:
    def __init__(self, db_path: str | Path = ":memory:", jsonl_path: Optional[str | Path] = None):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = Path(jsonl_path) if jsonl_path else None
        if self.jsonl_path:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)

        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()
        self._clocks: dict[str, int] = {}

    def next_event_id(self, author_id: str) -> str:
        c = self._clocks.get(author_id, 0) + 1
        self._clocks[author_id] = c
        return f"{author_id}:{c}"

    def record_event(self, event: dict[str, Any]) -> str:
        event_id = event.get("event_id") or self.next_event_id(event["speaker_id"])
        row = {
            "event_id": event_id,
            "tick": int(event.get("tick", 0)),
            "speaker_id": event["speaker_id"],
            "target_id": event.get("target_id"),
            "location_tag": event.get("location_tag", "CLEARING"),
            "speaker_state": json.dumps(event.get("speaker_state", {})),
            "pair_trust": event.get("pair_trust"),
            "witness_ids": json.dumps(event.get("witness_ids", [])),
            "active_motifs": json.dumps(event.get("active_motifs", [])),
            "pose_id": event.get("pose_id", "IDLE"),
            "face_spec": json.dumps(event.get("face_spec", {"eye": 0, "brow": 0, "mouth": 0, "accent": 0})),
            "membrane_kind": event.get("membrane_kind", "AURA_SKIN"),
            "glyph_seq": json.dumps(event.get("glyph_seq", [])),
            "compose_ms": int(event.get("compose_ms", 0)),
            "predictive_hit": int(bool(event.get("predictive_hit", False))),
            "backspace_count": int(event.get("backspace_count", 0)),
            "reply_to_id": event.get("reply_to_id"),
            "was_repair": int(bool(event.get("was_repair", False))),
            "outcome_tag": event.get("outcome_tag"),
            "jepa_surprise": float(event.get("jepa_surprise", 0.0)),
        }
        cols = ", ".join(row.keys())
        placeholders = ", ".join(f":{k}" for k in row.keys())
        self.conn.execute(f"INSERT OR REPLACE INTO comm_events ({cols}) VALUES ({placeholders})", row)
        self.conn.commit()

        if self.jsonl_path:
            with self.jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"kind": "comm_event", **event, "event_id": event_id}, ensure_ascii=False) + "\n")
        return event_id

    def query_recent(self, limit: int = 25, witness_id: Optional[str] = None) -> list[dict[str, Any]]:
        """Fetch recent events, optionally filtered to what a specific actor witnessed (Fog of War)."""
        cur = self.conn.execute("SELECT * FROM comm_events ORDER BY tick DESC, rowid DESC LIMIT ?", (limit * 4,))
        out: list[dict[str, Any]] = []
        for r in cur.fetchall():
            d = dict(r)
            for k in ("speaker_state", "witness_ids", "active_motifs", "face_spec", "glyph_seq"):
                if d.get(k):
                    d[k] = json.loads(d[k])
            if witness_id is None or witness_id in d["witness_ids"] or d["speaker_id"] == witness_id:
                out.append(d)
                if len(out) >= limit:
                    break
        return list(reversed(out))

    def upsert_motif(
        self,
        motif_id: str,
        label: str,
        origin_tick: int,
        glyph_sig: list[str],
        norm_kind: str = "INSIDE_JOKE",
        salience: float = 1.0,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO tribal_culture (motif_id, label, origin_tick, glyph_sig, norm_kind, salience, usage_count)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(motif_id) DO UPDATE SET
                usage_count = usage_count + 1,
                salience = MAX(salience, excluded.salience)
            """,
            (motif_id, label, origin_tick, json.dumps(glyph_sig), norm_kind, salience),
        )
        self.conn.commit()

    def list_motifs(self) -> list[dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM tribal_culture ORDER BY salience DESC, usage_count DESC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["glyph_sig"] = json.loads(d["glyph_sig"])
            out.append(d)
        return out

    def register_custom_glyph(
        self,
        label: str,
        author_id: str,
        created_tick: int,
        base_anchors: list[str],
        pixels: list[int],
        meaning_hint: str = "",
    ) -> dict[str, Any]:
        payload_str = json.dumps(pixels, separators=(",", ":"))
        content_hash = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()[:12]

        existing = self.conn.execute(
            "SELECT * FROM custom_glyphs WHERE content_hash = ?", (content_hash,)
        ).fetchone()
        if existing:
            self.conn.execute(
                "UPDATE custom_glyphs SET adopt_count = adopt_count + 1 WHERE content_hash = ?",
                (content_hash,),
            )
            self.conn.commit()
            d = dict(existing)
            d["base_anchors"] = json.loads(d["base_anchors"])
            d["pixels"] = json.loads(d.pop("pixels_json"))
            d["adopt_count"] += 1
            return d

        count = self.conn.execute("SELECT COUNT(*) FROM custom_glyphs").fetchone()[0]
        slot = 64 + (count % 64)
        custom_id = f"usr_{content_hash[:6]}"
        self.conn.execute(
            """
            INSERT INTO custom_glyphs
              (content_hash, custom_id, label, author_id, created_tick, atlas_slot, base_anchors, meaning_hint, pixels_json, adopt_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (content_hash, custom_id, label, author_id, created_tick, slot, json.dumps(base_anchors), meaning_hint, payload_str),
        )
        self.conn.commit()
        return {
            "content_hash": content_hash,
            "custom_id": custom_id,
            "label": label,
            "author_id": author_id,
            "created_tick": created_tick,
            "atlas_slot": slot,
            "base_anchors": base_anchors,
            "meaning_hint": meaning_hint,
            "pixels": pixels,
            "adopt_count": 1,
        }

    def adopt_custom_glyph(self, custom_id: str) -> Optional[dict[str, Any]]:
        self.conn.execute("UPDATE custom_glyphs SET adopt_count = adopt_count + 1 WHERE custom_id = ?", (custom_id,))
        self.conn.commit()
        row = self.conn.execute("SELECT * FROM custom_glyphs WHERE custom_id = ?", (custom_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["base_anchors"] = json.loads(d["base_anchors"])
        d["pixels"] = json.loads(d.pop("pixels_json"))
        return d

    def list_custom_glyphs(self) -> list[dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM custom_glyphs ORDER BY adopt_count DESC, created_tick DESC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["base_anchors"] = json.loads(d["base_anchors"])
            d["pixels"] = json.loads(d.pop("pixels_json"))
            out.append(d)
        return out

    def build_cultural_context_packet(self, actor_a: str, actor_b: Optional[str] = None) -> dict[str, Any]:
        """Compact summary packet for an optional LLM director or JEPA sidecar."""
        return {
            "recent_beats": self.query_recent(limit=10, witness_id=actor_a),
            "motifs": self.list_motifs()[:5],
            "custom_slang": [
                {"id": g["custom_id"], "label": g["label"], "anchors": g["base_anchors"], "uses": g["adopt_count"]}
                for g in self.list_custom_glyphs()[:6]
            ],
            "focus_pair": [actor_a, actor_b],
        }

    def close(self) -> None:
        self.conn.close()
