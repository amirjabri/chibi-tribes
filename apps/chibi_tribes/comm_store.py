"""Local-first SQLite + JSONL cultural & living-world store for Chibi Tribes v9.

Tables:
  1. comm_events         — Situational context + 4-channel utterance + witness fog-of-war
  2. tribal_culture      — Distilled motifs, inside jokes, Tribe Anthems, active camp norms
  3. custom_glyphs       — Content-addressed (SHA-256) 16x16 slang & Maker's Mark art tiles
  4. crafted_goods       — Signed hand-crafted items with Maker's Mark provenance
  5. world_items         — Persistent clearing items with Membrane Lock-Down & freshness demurrage
  6. actor_skills        — Classless 6-skill soft cap (<= 300 total) + earned reputation titles
  7. camp_zones          — Homestead membrane permissions & witness-driven Osmotic lockouts
  8. trade_offers        — Offline Hearth Keeper woven trade-mat listings & visitor guestbook notes
  9. satchel_lots        — Lightweight freshness-bucketed perishable inventory lots
 10. reciprocity_credits — Social Storage ledger tracking durable goodwill from sharing surplus
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Optional

from .glyph_ir import MANIFEST

SKILL_KEYS: list[str] = MANIFEST["skills"]["keys"]
SKILL_TOTAL_CAP: float = float(MANIFEST["skills"]["total_cap"])
SKILL_MAX_EACH: float = float(MANIFEST["skills"]["max_per_skill"])
MASTERY_TITLES: dict[str, str] = MANIFEST["skills"]["mastery_titles"]
SHELF_LIFE: dict[str, int] = MANIFEST["perishability"]["shelf_life"]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS comm_events (
    event_id        TEXT PRIMARY KEY,
    tick            INTEGER NOT NULL,
    speaker_id      TEXT NOT NULL,
    target_id       TEXT,
    location_tag    TEXT NOT NULL,
    speaker_state   TEXT NOT NULL,
    pair_trust      REAL,
    witness_ids     TEXT NOT NULL,
    active_motifs   TEXT,
    pose_id         TEXT NOT NULL,
    face_spec       TEXT NOT NULL,
    membrane_kind   TEXT NOT NULL,
    glyph_seq       TEXT NOT NULL,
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
    glyph_sig       TEXT NOT NULL,
    norm_kind       TEXT NOT NULL,
    salience        REAL DEFAULT 1.0,
    usage_count     INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS custom_glyphs (
    content_hash    TEXT PRIMARY KEY,
    custom_id       TEXT UNIQUE NOT NULL,
    label           TEXT NOT NULL,
    kind            TEXT DEFAULT 'SLANG',
    author_id       TEXT NOT NULL,
    created_tick    INTEGER NOT NULL,
    atlas_slot      INTEGER NOT NULL,
    base_anchors    TEXT NOT NULL,
    meaning_hint    TEXT DEFAULT '',
    pixels_json     TEXT NOT NULL,
    origin_tribe_id TEXT DEFAULT 'home_hearth',
    parent_hash     TEXT DEFAULT '',
    adopt_count     INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS crafted_goods (
    good_id         TEXT PRIMARY KEY,
    recipe_id       TEXT NOT NULL,
    maker_id        TEXT NOT NULL,
    owner_id        TEXT NOT NULL,
    created_tick    INTEGER NOT NULL,
    mark_custom_id  TEXT,
    quality         REAL DEFAULT 1.0,
    ecology_grade   TEXT NOT NULL DEFAULT 'NORMAL',
    uses_left       INTEGER NOT NULL DEFAULT 6,
    trade_history   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS world_items (
    item_id         TEXT PRIMARY KEY,
    biome           TEXT NOT NULL,
    x               REAL NOT NULL,
    y               REAL NOT NULL,
    recipe_id       TEXT NOT NULL,
    owner_id        TEXT NOT NULL,
    locked          INTEGER NOT NULL DEFAULT 0,
    mark_custom_id  TEXT,
    uses_left       INTEGER NOT NULL DEFAULT 2,
    freshness       INTEGER NOT NULL DEFAULT -1,
    created_tick    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS actor_skills (
    actor_id          TEXT PRIMARY KEY,
    botany            REAL NOT NULL DEFAULT 20.0,
    rivercraft        REAL NOT NULL DEFAULT 20.0,
    hunting_trapping  REAL NOT NULL DEFAULT 20.0,
    kiln_hearth       REAL NOT NULL DEFAULT 20.0,
    music_lore        REAL NOT NULL DEFAULT 20.0,
    craft_art         REAL NOT NULL DEFAULT 20.0,
    reputation_title  TEXT NOT NULL DEFAULT 'Camp Wanderer',
    notoriety_score   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS camp_zones (
    zone_id           TEXT PRIMARY KEY,
    biome             TEXT NOT NULL,
    label             TEXT NOT NULL,
    membrane_kind     TEXT NOT NULL,
    access_tier       TEXT NOT NULL,
    locked_out_actors TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS trade_offers (
    offer_id          TEXT PRIMARY KEY,
    seller_id         TEXT NOT NULL,
    keeper_id         TEXT NOT NULL,
    biome             TEXT NOT NULL,
    offer_recipe_id   TEXT NOT NULL,
    mark_custom_id    TEXT,
    want_item         TEXT NOT NULL,
    want_qty          INTEGER NOT NULL DEFAULT 2,
    status            TEXT NOT NULL DEFAULT 'OPEN',
    buyer_id          TEXT,
    guestbook_glyphs  TEXT NOT NULL DEFAULT '[]',
    created_tick      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS satchel_lots (
    owner_id          TEXT NOT NULL,
    item_key          TEXT NOT NULL,
    freshness         INTEGER NOT NULL,
    qty               INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (owner_id, item_key, freshness)
);

CREATE TABLE IF NOT EXISTS reciprocity_credits (
    creditor_id       TEXT NOT NULL,
    debtor_id         TEXT NOT NULL,
    credit            REAL NOT NULL DEFAULT 0.0,
    last_tick         INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (creditor_id, debtor_id)
);

CREATE TABLE IF NOT EXISTS ecology_relations (
    domain_id         TEXT PRIMARY KEY,
    reciprocity       REAL NOT NULL DEFAULT 0.70,
    mood              TEXT NOT NULL DEFAULT 'GENEROUS',
    herd_stock        REAL NOT NULL DEFAULT 0.75,
    collapse_cycles   INTEGER NOT NULL DEFAULT 0,
    last_gift_tick    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS disharmony_knots (
    actor_id          TEXT PRIMARY KEY,
    knot_kind         TEXT NOT NULL,           -- 'HUBRIS_BURNOUT', 'ECHO_GRIEF', 'TRICKSTER_TANGLE'
    clue_glyphs       TEXT NOT NULL,
    created_tick      INTEGER NOT NULL DEFAULT 0,
    resolved          INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS petroglyphs (
    stone_id          TEXT PRIMARY KEY,
    kind              TEXT NOT NULL,           -- 'ANTHEM', 'TRIBUNAL', 'OMEN', 'MAKERS_MARK'
    title             TEXT NOT NULL,
    glyph_sig         TEXT NOT NULL,
    instruments_used  TEXT NOT NULL DEFAULT '[]',
    season_stamp      TEXT NOT NULL,
    created_tick      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tribal_norms (
    norm_id           TEXT PRIMARY KEY,
    label             TEXT NOT NULL,
    set_by            TEXT NOT NULL,
    active            INTEGER NOT NULL DEFAULT 1,
    created_tick      INTEGER NOT NULL DEFAULT 0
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
        # Forward-migrate existing v3 databases if world_items lacks freshness
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(world_items)").fetchall()}
        if "freshness" not in cols:
            self.conn.execute("ALTER TABLE world_items ADD COLUMN freshness INTEGER NOT NULL DEFAULT -1")
        gcols = {r["name"] for r in self.conn.execute("PRAGMA table_info(crafted_goods)").fetchall()}
        if "ecology_grade" not in gcols:
            self.conn.execute("ALTER TABLE crafted_goods ADD COLUMN ecology_grade TEXT NOT NULL DEFAULT 'NORMAL'")
        if "uses_left" not in gcols:
            self.conn.execute("ALTER TABLE crafted_goods ADD COLUMN uses_left INTEGER NOT NULL DEFAULT 6")
        ecols = {r["name"] for r in self.conn.execute("PRAGMA table_info(ecology_relations)").fetchall()}
        if "herd_stock" not in ecols:
            self.conn.execute("ALTER TABLE ecology_relations ADD COLUMN herd_stock REAL NOT NULL DEFAULT 0.75")
        if "collapse_cycles" not in ecols:
            self.conn.execute("ALTER TABLE ecology_relations ADD COLUMN collapse_cycles INTEGER NOT NULL DEFAULT 0")
        cgcols = {r["name"] for r in self.conn.execute("PRAGMA table_info(custom_glyphs)").fetchall()}
        if "origin_tribe_id" not in cgcols:
            self.conn.execute("ALTER TABLE custom_glyphs ADD COLUMN origin_tribe_id TEXT DEFAULT 'home_hearth'")
        if "parent_hash" not in cgcols:
            self.conn.execute("ALTER TABLE custom_glyphs ADD COLUMN parent_hash TEXT DEFAULT ''")
        self.conn.commit()
        self._clocks: dict[str, int] = {}

    def next_event_id(self, author_id: str) -> str:
        c = self._clocks.get(author_id, 0) + 1
        self._clocks[author_id] = c
        return f"{author_id}:{c}"

    # ------------------------------------------------------------------
    # 1. comm_events & tribal_culture
    # ------------------------------------------------------------------
    def record_event(self, event: dict[str, Any]) -> str:
        event_id = event.get("event_id") or self.next_event_id(event["speaker_id"])
        row = {
            "event_id": event_id,
            "tick": int(event.get("tick", 0)),
            "speaker_id": event["speaker_id"],
            "target_id": event.get("target_id"),
            "location_tag": event.get("location_tag", "HOME_HEARTH"),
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
                norm_kind = CASE WHEN excluded.norm_kind = 'ANTHEM' THEN 'ANTHEM' ELSE tribal_culture.norm_kind END,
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

    # ------------------------------------------------------------------
    # 2. custom_glyphs & crafted_goods
    # ------------------------------------------------------------------
    def register_custom_glyph(
        self,
        label: str,
        author_id: str,
        created_tick: int,
        base_anchors: list[str],
        pixels: list[int],
        meaning_hint: str = "",
        kind: str = "SLANG",
        origin_tribe_id: str = "home_hearth",
        parent_hash: str = "",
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
              (content_hash, custom_id, label, kind, author_id, created_tick, atlas_slot, base_anchors, meaning_hint, pixels_json, origin_tribe_id, parent_hash, adopt_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (content_hash, custom_id, label, kind, author_id, created_tick, slot, json.dumps(base_anchors), meaning_hint, payload_str, origin_tribe_id, parent_hash),
        )
        self.conn.commit()
        return {
            "content_hash": content_hash,
            "custom_id": custom_id,
            "label": label,
            "kind": kind,
            "author_id": author_id,
            "created_tick": created_tick,
            "atlas_slot": slot,
            "base_anchors": base_anchors,
            "meaning_hint": meaning_hint,
            "pixels": pixels,
            "origin_tribe_id": origin_tribe_id,
            "parent_hash": parent_hash,
            "adopt_count": 1,
        }

    def get_custom_glyph(self, custom_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM custom_glyphs WHERE custom_id = ?", (custom_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["base_anchors"] = json.loads(d["base_anchors"])
        d["pixels"] = json.loads(d.pop("pixels_json"))
        return d

    def braid_hybrid_ikaro(
        self,
        pixels_a: list[int],
        pixels_b: list[int],
        label: str,
        author_id: str,
        created_tick: int,
        origin_tribe_id: str = "home_hearth",
        parent_hash: str = "",
    ) -> dict[str, Any]:
        """Interleave two 16x16 patterns into a new Hybrid Creole Ikaro (even rows A, odd rows B)."""
        a = (list(pixels_a) + [0] * 256)[:256]
        b = (list(pixels_b) + [0] * 256)[:256]
        braided: list[int] = []
        for y in range(16):
            for x in range(16):
                idx = y * 16 + x
                val = a[idx] if (y % 2 == 0) else (b[idx] if b[idx] != 0 else a[idx])
                braided.append(int(val))
        return self.register_custom_glyph(
            label=label,
            author_id=author_id,
            created_tick=created_tick,
            base_anchors=["RESONANCE", "PHASE_BRAID", "SUMMON"],
            pixels=braided,
            meaning_hint="Full Moon Hybrid Creole Ikaro",
            kind="IKARO_PATTERN",
            origin_tribe_id=origin_tribe_id,
            parent_hash=parent_hash,
        )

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

    @staticmethod
    def _decode_custom_glyph_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["base_anchors"] = json.loads(d["base_anchors"])
        d["pixels"] = json.loads(d.pop("pixels_json"))
        return d

    def list_top_memes(
        self,
        limit: int = 4,
        kinds: Optional[tuple[str, ...]] = None,
    ) -> list[dict[str, Any]]:
        """Return the most-adopted 16x16 meme stickers (hot-swappable slots 64..127)."""
        safe_limit = max(0, int(limit))
        if safe_limit == 0:
            return []
        if kinds:
            placeholders = ", ".join("?" for _ in kinds)
            cur = self.conn.execute(
                f"SELECT * FROM custom_glyphs WHERE kind IN ({placeholders}) "
                "ORDER BY adopt_count DESC, created_tick DESC, custom_id ASC LIMIT ?",
                (*[str(k) for k in kinds], safe_limit),
            )
        else:
            cur = self.conn.execute(
                "SELECT * FROM custom_glyphs "
                "ORDER BY adopt_count DESC, created_tick DESC, custom_id ASC LIMIT ?",
                (safe_limit,),
            )
        return [self._decode_custom_glyph_row(r) for r in cur.fetchall()]

    def latest_event_tick(self, pose_id: str) -> int:
        """Return the highest tick recorded for a given pose_id (e.g. ``PET_CUE``)."""
        row = self.conn.execute(
            "SELECT COALESCE(MAX(tick), 0) AS max_tick FROM comm_events WHERE pose_id = ?",
            (str(pose_id),),
        ).fetchone()
        return int(row["max_tick"] or 0) if row else 0

    def get_custom_glyph_by_content_hash(self, content_hash: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM custom_glyphs WHERE content_hash = ?",
            (str(content_hash),),
        ).fetchone()
        return self._decode_custom_glyph_row(row) if row else None

    def list_passport_imports(self) -> list[dict[str, Any]]:
        """Return persisted visitor records from PASSPORT_IMPORT comm_events rows."""
        cur = self.conn.execute(
            "SELECT * FROM comm_events WHERE pose_id = ? ORDER BY tick ASC, rowid ASC",
            ("PASSPORT_IMPORT",),
        )
        out: list[dict[str, Any]] = []
        for row in cur.fetchall():
            record = dict(row)
            try:
                state = json.loads(record.get("speaker_state") or "{}")
            except (TypeError, ValueError):
                state = {}
            if isinstance(state, dict) and isinstance(state.get("visitor"), dict):
                out.append(dict(state["visitor"]))
        return out

    def record_crafted_good(
        self,
        recipe_id: str,
        maker_id: str,
        created_tick: int,
        mark_custom_id: Optional[str] = None,
        quality: float = 1.0,
        ecology_grade: str = "NORMAL",
        uses_left: int = 6,
    ) -> dict[str, Any]:
        good_id = f"good_{maker_id}_{created_tick}_{recipe_id}"
        history = [f"Crafted by {maker_id} at tick {created_tick} ({ecology_grade})" + (f" with mark {mark_custom_id}" if mark_custom_id else "")]
        self.conn.execute(
            """
            INSERT OR REPLACE INTO crafted_goods
              (good_id, recipe_id, maker_id, owner_id, created_tick, mark_custom_id, quality, ecology_grade, uses_left, trade_history)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (good_id, recipe_id, maker_id, maker_id, created_tick, mark_custom_id, quality, ecology_grade, int(uses_left), json.dumps(history)),
        )
        self.conn.commit()
        return {
            "good_id": good_id,
            "recipe_id": recipe_id,
            "maker_id": maker_id,
            "owner_id": maker_id,
            "created_tick": created_tick,
            "mark_custom_id": mark_custom_id,
            "quality": quality,
            "ecology_grade": ecology_grade,
            "uses_left": int(uses_left),
            "trade_history": history,
        }

    def mend_crafted_good(self, good_id: str, max_uses: int = 6) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM crafted_goods WHERE good_id = ?", (good_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        hist = json.loads(d["trade_history"])
        hist.append(f"Mended to {max_uses} uses")
        self.conn.execute(
            "UPDATE crafted_goods SET uses_left = ?, trade_history = ? WHERE good_id = ?",
            (int(max_uses), json.dumps(hist), good_id),
        )
        self.conn.commit()
        d["uses_left"] = int(max_uses)
        d["trade_history"] = hist
        return d

    def shift_herd_stock(self, domain_id: str, delta: float, tick: int) -> dict[str, Any]:
        """Adjust ecological carrying capacity stock (0.0..1.0); trigger collapse below 0.25."""
        cur = self.ensure_ecology_domain(domain_id)
        old_stock = float(cur.get("herd_stock", 0.75))
        new_stock = max(0.0, min(1.0, round(old_stock + float(delta), 3)))
        collapse = int(cur.get("collapse_cycles", 0))
        if new_stock < 0.25:
            mood = "COLLAPSED"
            if collapse == 0:
                collapse = 2
        elif new_stock < 0.60:
            mood = "WARY"
        else:
            mood = "GENEROUS"
            collapse = 0
        self.conn.execute(
            "UPDATE ecology_relations SET herd_stock = ?, mood = ?, collapse_cycles = ?, last_gift_tick = ? WHERE domain_id = ?",
            (new_stock, mood, collapse, tick if delta > 0 else cur["last_gift_tick"], domain_id),
        )
        self.conn.commit()
        return self.ensure_ecology_domain(domain_id)

    def logistic_regen_herd_stock(self, domain_id: str, r: float = 0.35) -> dict[str, Any]:
        """Logistic breeding recovery dS = r * S * (1 - S) per season cycle."""
        cur = self.ensure_ecology_domain(domain_id)
        s = float(cur.get("herd_stock", 0.75))
        collapse = int(cur.get("collapse_cycles", 0))
        if collapse > 0:
            collapse -= 1
        # Very slow recovery when severely depleted (poaching hurts for multiple seasons!)
        s_eff = max(0.06, s)
        gain = r * s_eff * (1.0 - s_eff)
        new_s = min(1.0, round(s + gain, 3))
        if new_s < 0.25 or collapse > 0:
            mood = "COLLAPSED" if new_s < 0.25 else "WARY"
        elif new_s < 0.60:
            mood = "WARY"
        else:
            mood = "GENEROUS"
        self.conn.execute(
            "UPDATE ecology_relations SET herd_stock = ?, mood = ?, collapse_cycles = ? WHERE domain_id = ?",
            (new_s, mood, collapse, domain_id),
        )
        self.conn.commit()
        return self.ensure_ecology_domain(domain_id)

    def transfer_crafted_good(self, recipe_id: str, from_id: str, to_id: str, tick: int) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM crafted_goods WHERE recipe_id = ? AND owner_id = ? ORDER BY created_tick DESC LIMIT 1",
            (recipe_id, from_id),
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        hist = json.loads(d["trade_history"])
        hist.append(f"Bartered {from_id} -> {to_id} at tick {tick}")
        self.conn.execute(
            "UPDATE crafted_goods SET owner_id = ?, trade_history = ? WHERE good_id = ?",
            (to_id, json.dumps(hist), d["good_id"]),
        )
        self.conn.commit()
        d["owner_id"] = to_id
        d["trade_history"] = hist
        return d

    def list_crafted_goods(self, owner_id: Optional[str] = None) -> list[dict[str, Any]]:
        if owner_id:
            cur = self.conn.execute("SELECT * FROM crafted_goods WHERE owner_id = ? ORDER BY created_tick DESC", (owner_id,))
        else:
            cur = self.conn.execute("SELECT * FROM crafted_goods ORDER BY created_tick DESC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["trade_history"] = json.loads(d["trade_history"])
            out.append(d)
        return out

    # ------------------------------------------------------------------
    # 3. Persistent world_items (Membrane Lock-Down + Freshness Demurrage)
    # ------------------------------------------------------------------
    def place_world_item(
        self,
        biome: str,
        x: float,
        y: float,
        recipe_id: str,
        owner_id: str,
        locked: bool = False,
        mark_custom_id: Optional[str] = None,
        uses_left: int = 2,
        freshness: Optional[int] = None,
        created_tick: int = 0,
    ) -> dict[str, Any]:
        item_id = f"witem_{owner_id}_{created_tick}_{recipe_id}_{self.next_event_id(owner_id).split(':')[-1]}"
        fresh = SHELF_LIFE.get(recipe_id, -1) if freshness is None else int(freshness)
        self.conn.execute(
            """
            INSERT INTO world_items
              (item_id, biome, x, y, recipe_id, owner_id, locked, mark_custom_id, uses_left, freshness, created_tick)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, biome, round(x, 3), round(y, 3), recipe_id, owner_id, int(locked), mark_custom_id, int(uses_left), fresh, int(created_tick)),
        )
        self.conn.commit()
        return self.get_world_item(item_id)  # type: ignore[return-value]

    def get_world_item(self, item_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM world_items WHERE item_id = ?", (item_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["locked"] = bool(d["locked"])
        return d

    def list_world_items(self, biome: Optional[str] = None) -> list[dict[str, Any]]:
        if biome:
            cur = self.conn.execute("SELECT * FROM world_items WHERE biome = ? ORDER BY created_tick ASC", (biome,))
        else:
            cur = self.conn.execute("SELECT * FROM world_items ORDER BY created_tick ASC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["locked"] = bool(d["locked"])
            out.append(d)
        return out

    def toggle_world_item_lock(self, item_id: str, actor_id: str) -> Optional[dict[str, Any]]:
        item = self.get_world_item(item_id)
        if not item or item["owner_id"] != actor_id:
            return None
        new_locked = 0 if item["locked"] else 1
        self.conn.execute("UPDATE world_items SET locked = ? WHERE item_id = ?", (new_locked, item_id))
        self.conn.commit()
        return self.get_world_item(item_id)

    def age_world_item(self, item_id: str, decay: int) -> tuple[Optional[dict[str, Any]], bool]:
        """Decrement freshness on a perishable world_item. Returns (item, just_spoiled)."""
        item = self.get_world_item(item_id)
        if not item or item["freshness"] < 0 or decay <= 0:
            return item, False
        if item["freshness"] == 0:
            return item, False
        new_fresh = item["freshness"] - int(decay)
        if new_fresh <= 0:
            self.conn.execute(
                "UPDATE world_items SET recipe_id = 'spoiled_food', freshness = 0 WHERE item_id = ?",
                (item_id,),
            )
            self.conn.commit()
            return self.get_world_item(item_id), True
        self.conn.execute("UPDATE world_items SET freshness = ? WHERE item_id = ?", (new_fresh, item_id))
        self.conn.commit()
        return self.get_world_item(item_id), False

    def consume_or_remove_world_item(self, item_id: str, remove_all: bool = False) -> Optional[dict[str, Any]]:
        item = self.get_world_item(item_id)
        if not item:
            return None
        remaining = 0 if remove_all else (item["uses_left"] - 1)
        if remaining <= 0:
            self.conn.execute("DELETE FROM world_items WHERE item_id = ?", (item_id,))
            self.conn.commit()
            item["uses_left"] = 0
            return item
        self.conn.execute("UPDATE world_items SET uses_left = ? WHERE item_id = ?", (remaining, item_id))
        self.conn.commit()
        item["uses_left"] = remaining
        return item

    # ------------------------------------------------------------------
    # 4. Satchel Perishable Lots (Natural Demurrage)
    # ------------------------------------------------------------------
    def add_satchel_lot(self, owner_id: str, item_key: str, qty: int = 1, freshness: Optional[int] = None) -> None:
        if qty <= 0:
            return
        fresh = SHELF_LIFE.get(item_key, -1) if freshness is None else int(freshness)
        self.conn.execute(
            """
            INSERT INTO satchel_lots (owner_id, item_key, freshness, qty)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(owner_id, item_key, freshness) DO UPDATE SET qty = qty + excluded.qty
            """,
            (owner_id, item_key, fresh, int(qty)),
        )
        self.conn.commit()

    def take_satchel_lot(self, owner_id: str, item_key: str, qty: int = 1, prefer_freshest: bool = False) -> tuple[bool, int]:
        """Consume qty from satchel_lots. Returns (ok, freshness_of_taken_unit)."""
        order = "DESC" if prefer_freshest else "ASC"
        rows = self.conn.execute(
            f"SELECT freshness, qty FROM satchel_lots WHERE owner_id = ? AND item_key = ? AND qty > 0 ORDER BY freshness {order}",
            (owner_id, item_key),
        ).fetchall()
        total = sum(int(r["qty"]) for r in rows)
        if total < qty:
            return False, -1
        need = qty
        taken_fresh = int(rows[0]["freshness"])
        for r in rows:
            if need <= 0:
                break
            f = int(r["freshness"])
            avail = int(r["qty"])
            take = min(avail, need)
            new_q = avail - take
            if new_q <= 0:
                self.conn.execute(
                    "DELETE FROM satchel_lots WHERE owner_id = ? AND item_key = ? AND freshness = ?",
                    (owner_id, item_key, f),
                )
            else:
                self.conn.execute(
                    "UPDATE satchel_lots SET qty = ? WHERE owner_id = ? AND item_key = ? AND freshness = ?",
                    (new_q, owner_id, item_key, f),
                )
            need -= take
        self.conn.commit()
        return True, taken_fresh

    def get_satchel_totals_and_freshness(self, owner_id: str) -> tuple[dict[str, int], dict[str, int]]:
        rows = self.conn.execute(
            "SELECT item_key, freshness, qty FROM satchel_lots WHERE owner_id = ? AND qty > 0",
            (owner_id,),
        ).fetchall()
        totals: dict[str, int] = {}
        min_fresh: dict[str, int] = {}
        for r in rows:
            k = r["item_key"]
            f = int(r["freshness"])
            q = int(r["qty"])
            totals[k] = totals.get(k, 0) + q
            if f > 0:
                min_fresh[k] = min(min_fresh[k], f) if k in min_fresh else f
        return totals, min_fresh

    def age_satchel_lots(self, owner_id: str, decay: int) -> dict[str, Any]:
        """Decay all perishable lots for owner_id; expired lots flip into spoiled_food."""
        if decay <= 0:
            totals, min_fresh = self.get_satchel_totals_and_freshness(owner_id)
            return {"spoiled_total": 0, "spoiled_items": {}, "aging_warning": [k for k, f in min_fresh.items() if f == 1]}

        rows = self.conn.execute(
            "SELECT item_key, freshness, qty FROM satchel_lots WHERE owner_id = ? AND freshness > 0 AND qty > 0",
            (owner_id,),
        ).fetchall()
        self.conn.execute("DELETE FROM satchel_lots WHERE owner_id = ? AND freshness > 0", (owner_id,))

        spoiled_items: dict[str, int] = {}
        spoiled_total = 0
        for r in rows:
            k = r["item_key"]
            new_f = int(r["freshness"]) - int(decay)
            q = int(r["qty"])
            if new_f <= 0:
                spoiled_items[k] = spoiled_items.get(k, 0) + q
                spoiled_total += q
            else:
                self.conn.execute(
                    """
                    INSERT INTO satchel_lots (owner_id, item_key, freshness, qty)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(owner_id, item_key, freshness) DO UPDATE SET qty = qty + excluded.qty
                    """,
                    (owner_id, k, new_f, q),
                )

        if spoiled_total > 0:
            self.conn.execute(
                """
                INSERT INTO satchel_lots (owner_id, item_key, freshness, qty)
                VALUES (?, 'spoiled_food', -1, ?)
                ON CONFLICT(owner_id, item_key, freshness) DO UPDATE SET qty = qty + excluded.qty
                """,
                (owner_id, spoiled_total),
            )
        self.conn.commit()
        _, min_fresh = self.get_satchel_totals_and_freshness(owner_id)
        return {
            "spoiled_total": spoiled_total,
            "spoiled_items": spoiled_items,
            "aging_warning": [k for k, f in min_fresh.items() if f == 1],
        }

    # ------------------------------------------------------------------
    # 5. Social Storage Reciprocity Credits
    # ------------------------------------------------------------------
    def add_reciprocity_credit(self, creditor_id: str, debtor_id: str, amount: float, tick: int) -> float:
        self.conn.execute(
            """
            INSERT INTO reciprocity_credits (creditor_id, debtor_id, credit, last_tick)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(creditor_id, debtor_id) DO UPDATE SET
                credit = ROUND(reciprocity_credits.credit + excluded.credit, 3),
                last_tick = excluded.last_tick
            """,
            (creditor_id, debtor_id, round(float(amount), 3), int(tick)),
        )
        self.conn.commit()
        return self.get_reciprocity_credit(creditor_id, debtor_id)

    def spend_reciprocity_credit(self, creditor_id: str, debtor_id: str, amount: float, tick: int) -> float:
        cur_val = self.get_reciprocity_credit(creditor_id, debtor_id)
        new_val = max(0.0, round(cur_val - float(amount), 3))
        self.conn.execute(
            """
            INSERT INTO reciprocity_credits (creditor_id, debtor_id, credit, last_tick)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(creditor_id, debtor_id) DO UPDATE SET credit = excluded.credit, last_tick = excluded.last_tick
            """,
            (creditor_id, debtor_id, new_val, int(tick)),
        )
        self.conn.commit()
        return new_val

    def get_reciprocity_credit(self, creditor_id: str, debtor_id: str) -> float:
        row = self.conn.execute(
            "SELECT credit FROM reciprocity_credits WHERE creditor_id = ? AND debtor_id = ?",
            (creditor_id, debtor_id),
        ).fetchone()
        return float(row["credit"]) if row else 0.0

    def list_reciprocity_credits(self, creditor_id: Optional[str] = None) -> list[dict[str, Any]]:
        if creditor_id:
            cur = self.conn.execute(
                "SELECT * FROM reciprocity_credits WHERE creditor_id = ? ORDER BY credit DESC",
                (creditor_id,),
            )
        else:
            cur = self.conn.execute("SELECT * FROM reciprocity_credits ORDER BY credit DESC")
        return [dict(r) for r in cur.fetchall()]

    # ------------------------------------------------------------------
    # 6. Classless 6-Skill Soft Cap (<= 300 Total) & Witness Reputation
    # ------------------------------------------------------------------
    def ensure_actor_skills(self, actor_id: str, initial: Optional[dict[str, float]] = None) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM actor_skills WHERE actor_id = ?", (actor_id,)).fetchone()
        if row:
            return self._format_skills(dict(row))
        vals = {k: 20.0 for k in SKILL_KEYS}
        if initial:
            for k, v in initial.items():
                if k in vals:
                    vals[k] = float(v)
        self.conn.execute(
            """
            INSERT INTO actor_skills
              (actor_id, botany, rivercraft, hunting_trapping, kiln_hearth, music_lore, craft_art, reputation_title, notoriety_score)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Camp Wanderer', 0)
            """,
            (actor_id, *(vals[k] for k in SKILL_KEYS)),
        )
        self.conn.commit()
        return self.get_actor_skills(actor_id)

    def get_actor_skills(self, actor_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM actor_skills WHERE actor_id = ?", (actor_id,)).fetchone()
        if not row:
            return self.ensure_actor_skills(actor_id)
        return self._format_skills(dict(row))

    def list_all_skills(self) -> dict[str, dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM actor_skills")
        return {r["actor_id"]: self._format_skills(dict(r)) for r in cur.fetchall()}

    def _format_skills(self, row: dict[str, Any]) -> dict[str, Any]:
        skills = {k: round(float(row[k]), 2) for k in SKILL_KEYS}
        total = round(sum(skills.values()), 2)
        return {
            "actor_id": row["actor_id"],
            "skills": skills,
            "total": total,
            "cap": SKILL_TOTAL_CAP,
            "reputation_title": row["reputation_title"],
            "notoriety_score": int(row["notoriety_score"]),
        }

    def _compute_title(self, skills: dict[str, float], notoriety: int) -> str:
        if notoriety >= 2:
            return "Notorious Stew Thief"
        if notoriety == 1:
            return "Camp Trickster"
        top_key = max(SKILL_KEYS, key=lambda k: skills[k])
        if skills[top_key] >= 65.0:
            return MASTERY_TITLES.get(top_key, "Tribe Artisan")
        return "Camp Wanderer"

    def train_skill(self, actor_id: str, skill_key: str, delta: float) -> dict[str, Any]:
        if skill_key not in SKILL_KEYS:
            raise ValueError(f"Unknown skill: {skill_key}")
        rec = self.ensure_actor_skills(actor_id)
        skills = dict(rec["skills"])
        notoriety = rec["notoriety_score"]

        skills[skill_key] = min(SKILL_MAX_EACH, skills[skill_key] + max(0.0, float(delta)))
        excess = sum(skills.values()) - SKILL_TOTAL_CAP
        if excess > 1e-6:
            others = [k for k in SKILL_KEYS if k != skill_key and skills[k] > 0.0]
            for _ in range(4):
                if excess <= 1e-6 or not others:
                    break
                pool = sum(skills[k] for k in others)
                if pool <= 1e-6:
                    break
                drained = 0.0
                for k in list(others):
                    take = min(skills[k], excess * (skills[k] / pool))
                    skills[k] = max(0.0, skills[k] - take)
                    drained += take
                excess -= drained
                others = [k for k in SKILL_KEYS if k != skill_key and skills[k] > 0.0]

        total_now = sum(skills.values())
        if total_now > SKILL_TOTAL_CAP:
            skills[skill_key] = max(0.0, skills[skill_key] - (total_now - SKILL_TOTAL_CAP))

        title = self._compute_title(skills, notoriety)
        self.conn.execute(
            """
            UPDATE actor_skills
            SET botany=?, rivercraft=?, hunting_trapping=?, kiln_hearth=?, music_lore=?, craft_art=?, reputation_title=?
            WHERE actor_id=?
            """,
            (*(round(skills[k], 2) for k in SKILL_KEYS), title, actor_id),
        )
        self.conn.commit()
        return self.get_actor_skills(actor_id)

    def adjust_notoriety(self, actor_id: str, delta: int) -> dict[str, Any]:
        rec = self.ensure_actor_skills(actor_id)
        new_notoriety = max(0, rec["notoriety_score"] + int(delta))
        title = self._compute_title(rec["skills"], new_notoriety)
        self.conn.execute(
            "UPDATE actor_skills SET notoriety_score=?, reputation_title=? WHERE actor_id=?",
            (new_notoriety, title, actor_id),
        )
        self.conn.commit()
        return self.get_actor_skills(actor_id)

    # ------------------------------------------------------------------
    # 7. Camp Zones & Offline Hearth Keeper Trade Mat
    # ------------------------------------------------------------------
    def upsert_camp_zone(
        self,
        zone_id: str,
        biome: str,
        label: str,
        membrane_kind: str,
        access_tier: str,
        locked_out_actors: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        existing = self.get_camp_zone(zone_id)
        lockouts = locked_out_actors if locked_out_actors is not None else (existing["locked_out_actors"] if existing else [])
        self.conn.execute(
            """
            INSERT INTO camp_zones (zone_id, biome, label, membrane_kind, access_tier, locked_out_actors)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(zone_id) DO UPDATE SET
                membrane_kind=excluded.membrane_kind,
                access_tier=excluded.access_tier,
                locked_out_actors=excluded.locked_out_actors
            """,
            (zone_id, biome, label, membrane_kind, access_tier, json.dumps(sorted(set(lockouts)))),
        )
        self.conn.commit()
        return self.get_camp_zone(zone_id)  # type: ignore[return-value]

    def get_camp_zone(self, zone_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM camp_zones WHERE zone_id = ?", (zone_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["locked_out_actors"] = json.loads(d["locked_out_actors"])
        return d

    def list_camp_zones(self) -> list[dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM camp_zones ORDER BY zone_id ASC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["locked_out_actors"] = json.loads(d["locked_out_actors"])
            out.append(d)
        return out

    def set_zone_lockout(self, zone_id: str, actor_id: str, locked_out: bool) -> Optional[dict[str, Any]]:
        z = self.get_camp_zone(zone_id)
        if not z:
            return None
        cur_set = set(z["locked_out_actors"])
        if locked_out:
            cur_set.add(actor_id)
        else:
            cur_set.discard(actor_id)
        return self.upsert_camp_zone(
            z["zone_id"], z["biome"], z["label"], z["membrane_kind"], z["access_tier"], sorted(cur_set)
        )

    def post_trade_offer(
        self,
        seller_id: str,
        keeper_id: str,
        biome: str,
        offer_recipe_id: str,
        want_item: str,
        want_qty: int = 2,
        mark_custom_id: Optional[str] = None,
        created_tick: int = 0,
    ) -> dict[str, Any]:
        offer_id = f"offer_{seller_id}_{created_tick}_{self.next_event_id(seller_id).split(':')[-1]}"
        self.conn.execute(
            """
            INSERT INTO trade_offers
              (offer_id, seller_id, keeper_id, biome, offer_recipe_id, mark_custom_id, want_item, want_qty, status, buyer_id, guestbook_glyphs, created_tick)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', NULL, '[]', ?)
            """,
            (offer_id, seller_id, keeper_id, biome, offer_recipe_id, mark_custom_id, want_item, int(want_qty), int(created_tick)),
        )
        self.conn.commit()
        return self.get_trade_offer(offer_id)  # type: ignore[return-value]

    def get_trade_offer(self, offer_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM trade_offers WHERE offer_id = ?", (offer_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["guestbook_glyphs"] = json.loads(d["guestbook_glyphs"])
        return d

    def list_trade_offers(self, status: Optional[str] = None) -> list[dict[str, Any]]:
        if status:
            cur = self.conn.execute("SELECT * FROM trade_offers WHERE status = ? ORDER BY created_tick DESC", (status,))
        else:
            cur = self.conn.execute("SELECT * FROM trade_offers ORDER BY created_tick DESC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["guestbook_glyphs"] = json.loads(d["guestbook_glyphs"])
            out.append(d)
        return out

    def fill_trade_offer(self, offer_id: str, buyer_id: str, guestbook_glyphs: list[str]) -> Optional[dict[str, Any]]:
        row = self.get_trade_offer(offer_id)
        if not row or row["status"] != "OPEN":
            return None
        self.conn.execute(
            "UPDATE trade_offers SET status='FILLED', buyer_id=?, guestbook_glyphs=? WHERE offer_id=?",
            (buyer_id, json.dumps(guestbook_glyphs), offer_id),
        )
        self.conn.commit()
        return self.get_trade_offer(offer_id)


    # ------------------------------------------------------------------
    # 8. Animistic Ecology, Disharmony Knots & Petroglyph Stone (v5)
    # ------------------------------------------------------------------
    def ensure_ecology_domain(self, domain_id: str, reciprocity: float = 0.70) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM ecology_relations WHERE domain_id = ?", (domain_id,)).fetchone()
        if row:
            return dict(row)
        mood = self._mood_for_reciprocity(reciprocity)
        self.conn.execute(
            "INSERT INTO ecology_relations (domain_id, reciprocity, mood, last_gift_tick) VALUES (?, ?, ?, 0)",
            (domain_id, round(reciprocity, 3), mood),
        )
        self.conn.commit()
        return {"domain_id": domain_id, "reciprocity": round(reciprocity, 3), "mood": mood, "last_gift_tick": 0}

    def _mood_for_reciprocity(self, val: float) -> str:
        if val >= 0.55:
            return "GENEROUS"
        if val >= 0.25:
            return "WARY"
        return "SILENT"

    def shift_ecology(self, domain_id: str, delta: float, tick: int) -> dict[str, Any]:
        cur = self.ensure_ecology_domain(domain_id)
        new_val = max(0.0, min(1.0, round(float(cur["reciprocity"]) + float(delta), 3)))
        mood = self._mood_for_reciprocity(new_val)
        last_gift = tick if delta > 0 else cur["last_gift_tick"]
        self.conn.execute(
            "UPDATE ecology_relations SET reciprocity = ?, mood = ?, last_gift_tick = ? WHERE domain_id = ?",
            (new_val, mood, last_gift, domain_id),
        )
        self.conn.commit()
        return {"domain_id": domain_id, "reciprocity": new_val, "mood": mood, "last_gift_tick": last_gift}

    def list_ecology_relations(self) -> dict[str, dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM ecology_relations ORDER BY domain_id ASC")
        return {r["domain_id"]: dict(r) for r in cur.fetchall()}

    def set_disharmony_knot(self, actor_id: str, knot_kind: str, clue_glyphs: list[str], tick: int) -> dict[str, Any]:
        self.conn.execute(
            """
            INSERT INTO disharmony_knots (actor_id, knot_kind, clue_glyphs, created_tick, resolved)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(actor_id) DO UPDATE SET
                knot_kind = excluded.knot_kind,
                clue_glyphs = excluded.clue_glyphs,
                created_tick = excluded.created_tick,
                resolved = 0
            """,
            (actor_id, knot_kind, json.dumps(clue_glyphs), int(tick)),
        )
        self.conn.commit()
        return self.get_disharmony_knot(actor_id)  # type: ignore[return-value]

    def get_disharmony_knot(self, actor_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM disharmony_knots WHERE actor_id = ? AND resolved = 0", (actor_id,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["clue_glyphs"] = json.loads(d["clue_glyphs"])
        d["resolved"] = bool(d["resolved"])
        return d

    def resolve_disharmony_knot(self, actor_id: str) -> bool:
        cur = self.conn.execute("UPDATE disharmony_knots SET resolved = 1 WHERE actor_id = ? AND resolved = 0", (actor_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def list_disharmony_knots(self) -> list[dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM disharmony_knots WHERE resolved = 0 ORDER BY created_tick ASC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["clue_glyphs"] = json.loads(d["clue_glyphs"])
            d["resolved"] = bool(d["resolved"])
            out.append(d)
        return out

    def carve_petroglyph(
        self,
        kind: str,
        title: str,
        glyph_sig: list[str],
        season_stamp: str,
        tick: int,
        instruments_used: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        stone_id = f"stone_{kind.lower()}_{tick}_{self.next_event_id('stone').split(':')[-1]}"
        inst = list(instruments_used or [])
        self.conn.execute(
            """
            INSERT INTO petroglyphs (stone_id, kind, title, glyph_sig, instruments_used, season_stamp, created_tick)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (stone_id, kind, title, json.dumps(glyph_sig), json.dumps(inst), season_stamp, int(tick)),
        )
        self.conn.commit()
        return {
            "stone_id": stone_id,
            "kind": kind,
            "title": title,
            "glyph_sig": glyph_sig,
            "instruments_used": inst,
            "season_stamp": season_stamp,
            "created_tick": tick,
        }

    def list_petroglyphs(self) -> list[dict[str, Any]]:
        cur = self.conn.execute("SELECT * FROM petroglyphs ORDER BY created_tick DESC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["glyph_sig"] = json.loads(d["glyph_sig"])
            d["instruments_used"] = json.loads(d["instruments_used"])
            out.append(d)
        return out


    # ------------------------------------------------------------------
    # 9. Cultural Shaman Norms & Multi-Shaman Taboo Steering (v9)
    # ------------------------------------------------------------------
    def set_tribal_norm(self, norm_id: str, label: str, set_by: str, active: bool, tick: int) -> dict[str, Any]:
        self.conn.execute(
            """
            INSERT INTO tribal_norms (norm_id, label, set_by, active, created_tick)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(norm_id) DO UPDATE SET
                label = excluded.label,
                set_by = excluded.set_by,
                active = excluded.active,
                created_tick = excluded.created_tick
            """,
            (norm_id, label, set_by, int(active), int(tick)),
        )
        self.conn.commit()
        return {"norm_id": norm_id, "label": label, "set_by": set_by, "active": bool(active), "created_tick": int(tick)}

    def is_norm_active(self, norm_id: str) -> bool:
        row = self.conn.execute("SELECT active FROM tribal_norms WHERE norm_id = ?", (norm_id,)).fetchone()
        return bool(row and row["active"])

    def get_tribal_norm(self, norm_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute("SELECT * FROM tribal_norms WHERE norm_id = ?", (norm_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["active"] = bool(d["active"])
        return d

    def list_tribal_norms(self, active_only: bool = False) -> list[dict[str, Any]]:
        if active_only:
            cur = self.conn.execute("SELECT * FROM tribal_norms WHERE active = 1 ORDER BY created_tick DESC")
        else:
            cur = self.conn.execute("SELECT * FROM tribal_norms ORDER BY active DESC, created_tick DESC")
        out = []
        for r in cur.fetchall():
            d = dict(r)
            d["active"] = bool(d["active"])
            out.append(d)
        return out

    def build_cultural_context_packet(self, actor_a: str, actor_b: Optional[str] = None) -> dict[str, Any]:
        return {
            "recent_beats": self.query_recent(limit=10, witness_id=actor_a),
            "motifs": self.list_motifs()[:5],
            "skills": self.get_actor_skills(actor_a),
            "reciprocity_credits": self.list_reciprocity_credits(creditor_id=actor_a),
            "ecology_relations": self.list_ecology_relations(),
            "disharmony_knots": self.list_disharmony_knots(),
            "petroglyphs": self.list_petroglyphs()[:5],
            "tribal_norms": self.list_tribal_norms(active_only=True),
            "camp_zones": self.list_camp_zones(),
            "open_trade_offers": self.list_trade_offers(status="OPEN")[:5],
            "custom_slang": [
                {"id": g["custom_id"], "label": g["label"], "kind": g["kind"], "anchors": g["base_anchors"], "uses": g["adopt_count"]}
                for g in self.list_custom_glyphs()[:6]
            ],
            "crafted_goods": self.list_crafted_goods()[:6],
            "focus_pair": [actor_a, actor_b],
        }

    def close(self) -> None:
        self.conn.close()
