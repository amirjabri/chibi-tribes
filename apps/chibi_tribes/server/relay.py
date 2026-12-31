"""Lightweight pure-stdlib HTTP static server, JSON API & live SSE room relay for Chibi Tribes v9.

Supports real-time 2+ phone multiplayer on LAN/VPS with ZERO external pip dependencies:
  GET  /api/stream        -> Server-Sent Events (SSE) live push of state updates & bonfire beats
  GET  /api/state         -> Full clearing snapshot + recent events (supports ?since=<rev>)
  POST /api/join          -> Claim a tribe seat (mira, kael, lina, zor)
  POST /api/utterance     -> 4-channel Glyphlang/crafting/sharing turn
  POST /api/bonfire_jam   -> Live Full Moon Bonfire instrument beat broadcast to all phones
  POST /api/fish_ripple   -> 2-second tactile fishing ripple catch
  POST /api/cold_hearth   -> Start or skip Cold Hearth progressive onboarding
  + all v6 endpoints (instrument, outfit, mend_outfit, spirit_sight, wildlife, move, ambient,
    tribunal, world_items, trade_offer, visit_overnight, advance_season, zone_policy, custom_glyph, adopt)
"""
from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import threading
from typing import Any, Optional
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

from ..comm_store import CommStore
from ..glyph_ir import CODE_TO_ID, MANIFEST
from ..sim_adapter import ChibiTribesSim, POSE_TO_MEMBRANE

MODULE_ROOT = Path(__file__).resolve().parent.parent
WEB_ROOT = MODULE_ROOT / "web_client"
ASSETS_ROOT = MODULE_ROOT / "assets"
DATA_DIR = MODULE_ROOT / "data"

# ---- Optional OpenRouter Campfire Director (Milestone 5, pure stdlib) ----
OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_DIRECTOR_MODEL = "openai/gpt-4o-mini"
DIRECTOR_SURPRISE_THRESHOLD = 0.7
DIRECTOR_TIMEOUT_S = 6.0
DIRECTOR_MAX_RESPONSE_BYTES = 65536
DIRECTOR_MAX_PROMPT_CHARS = 4000
DIRECTOR_MAX_TOKENS = 120
DIRECTOR_ALLOWED_POSES = tuple(sorted(set(POSE_TO_MEMBRANE) | {"GESTURE", "IDLE", "REACT"}))
DIRECTOR_ALLOWED_FACES = tuple(p["name"] for p in MANIFEST.get("face_presets", []))
DIRECTOR_FALLBACK_GLYPHS = ("RESONANCE", "HEARTH", "CLOWN", "MEND", "SIDE_EYE")
_DIRECTOR_SYSTEM_PROMPT = (
    "You are the Campfire Director for Chibi Tribes, a cozy tribal shamanic sandbox. "
    "Reply with ONLY a compact JSON object: "
    '{"glyph_seq": ["CODE", ...], "pose_id": "OPEN", "face_preset": "Neutral", '
    '"comedy_highlight": false}. '
    "glyph_seq must contain 1 to 3 codes chosen ONLY from this lexicon: "
    + ", ".join(sorted(CODE_TO_ID))
    + ". pose_id must be one of: "
    + ", ".join(DIRECTOR_ALLOWED_POSES)
    + ". face_preset must be one of: "
    + ", ".join(DIRECTOR_ALLOWED_FACES)
    + "."
)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out or out in (float("inf"), float("-inf")):
        return default
    return out


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _director_post_json(url: str, request_body: dict, headers: dict, timeout: float) -> dict:
    """Single pure-stdlib OpenRouter call with a bounded response read cap."""
    req = urllib.request.Request(
        url,
        data=json.dumps(request_body, separators=(",", ":")).encode("utf-8"),
        headers=dict(headers),
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
        raw = resp.read(DIRECTOR_MAX_RESPONSE_BYTES + 1)
    if len(raw) > DIRECTOR_MAX_RESPONSE_BYTES:
        raise ValueError("director response too large")
    return json.loads(raw.decode("utf-8", errors="replace"))


def _extract_director_json(text: Any) -> Optional[dict]:
    if isinstance(text, dict):
        return text
    if not isinstance(text, str):
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    snippet = cleaned[start:end + 1]
    if len(snippet) > DIRECTOR_MAX_RESPONSE_BYTES:
        return None
    try:
        parsed = json.loads(snippet)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _validate_director_reply(content: Any, payload: dict) -> Optional[dict]:
    if not isinstance(content, dict):
        return None
    glyph_raw = content.get("glyph_seq")
    if not isinstance(glyph_raw, (list, tuple)):
        return None
    glyphs: list[str] = []
    for item in glyph_raw[:4]:
        if not isinstance(item, str):
            return None
        code = item.strip().upper()
        if code not in CODE_TO_ID:
            return None
        glyphs.append(code)
    if not 1 <= len(glyphs) <= 3:
        return None
    pose = str(content.get("pose_id") or "OPEN").strip().upper()
    if pose not in DIRECTOR_ALLOWED_POSES:
        pose = "OPEN"
    face = "Neutral"
    face_raw = content.get("face_preset", "Neutral")
    if isinstance(face_raw, str):
        candidate = face_raw.strip()
        if candidate in DIRECTOR_ALLOWED_FACES:
            face = candidate
    elif isinstance(face_raw, int) and not isinstance(face_raw, bool):
        if 0 <= face_raw < len(DIRECTOR_ALLOWED_FACES):
            face = DIRECTOR_ALLOWED_FACES[face_raw]
    return {
        "glyph_seq": glyphs,
        "pose_id": pose,
        "face_preset": face,
        "comedy_highlight": bool(content.get("comedy_highlight", False)),
    }


def _trim_director_context(
    sim: Any,
    actor_id: str,
    target_id: Optional[str],
    beat: dict,
    context_packet: Optional[dict] = None,
) -> str:
    packet = (
        context_packet
        if isinstance(context_packet, dict)
        else sim.store.build_cultural_context_packet(actor_id, target_id)
    )
    recent_beats = []
    for item in (packet.get("recent_beats") or [])[-4:]:
        if not isinstance(item, dict):
            continue
        recent_beats.append({
            "tick": _safe_int(item.get("tick"), 0),
            "speaker": str(item.get("speaker_id") or "mira")[:24],
            "glyphs": [str(g)[:24] for g in (item.get("glyph_seq") or [])[:4]],
            "outcome": str(item.get("outcome_tag") or "SPOKE")[:48],
            "surprise": round(_safe_float(item.get("jepa_surprise"), 0.0), 2),
        })
    ecology: dict[str, str] = {}
    for dom, rel in (packet.get("ecology_relations") or {}).items():
        if isinstance(rel, dict):
            ecology[str(dom)[:16]] = str(rel.get("mood") or "GENEROUS")[:12]
    bounded: dict[str, Any] = {
        "focus_pair": [actor_id, target_id],
        "beat": {
            "tick": _safe_int(beat.get("tick"), 0),
            "speaker": actor_id,
            "target": target_id,
            "glyph_seq": [str(g)[:24] for g in (beat.get("glyph_seq") or [])[:4]],
            "pose_id": str(beat.get("pose_id") or "GESTURE")[:16],
            "outcome_tag": str(beat.get("outcome_tag") or "SPOKE")[:48],
            "jepa_surprise": round(_safe_float(beat.get("jepa_surprise"), 0.0), 3),
        },
        "recent_beats": recent_beats,
        "ecology": ecology,
        "norms": [
            str(n.get("norm_id"))[:24]
            for n in (packet.get("tribal_norms") or [])[:3]
            if isinstance(n, dict)
        ],
        "slang": [
            {
                "label": str(g.get("label") or "")[:24],
                "anchors": [str(a)[:16] for a in (g.get("anchors") or [])[:2]],
            }
            for g in (packet.get("custom_slang") or [])[:4]
            if isinstance(g, dict)
        ],
        "knots": [
            {"actor": str(k.get("actor_id") or "")[:16], "kind": str(k.get("knot_kind") or "")[:24]}
            for k in (packet.get("disharmony_knots") or [])[:2]
            if isinstance(k, dict)
        ],
    }
    for key in ("slang", "knots", "recent_beats", "norms"):
        raw = json.dumps(bounded, separators=(",", ":"), ensure_ascii=False)
        if len(raw) <= DIRECTOR_MAX_PROMPT_CHARS:
            break
        if isinstance(bounded.get(key), list) and bounded[key]:
            bounded[key] = []
    raw = json.dumps(bounded, separators=(",", ":"), ensure_ascii=False)
    return raw[:DIRECTOR_MAX_PROMPT_CHARS]


def _director_fallback(speaker_id: str, target_id: Optional[str], tick: int, reason: str) -> dict:
    speaker = speaker_id or "mira"
    idx = (_safe_int(tick, 0) + len(speaker)) % len(DIRECTOR_FALLBACK_GLYPHS)
    glyphs = [
        DIRECTOR_FALLBACK_GLYPHS[idx],
        DIRECTOR_FALLBACK_GLYPHS[(idx + 2) % len(DIRECTOR_FALLBACK_GLYPHS)],
    ]
    if target_id in ("kael", "lina", "zor"):
        reply_speaker = target_id
    else:
        reply_speaker = "lina" if speaker == "zor" else "zor"
    return {
        "source": "fallback",
        "reason": reason,
        "speaker_id": reply_speaker,
        "target_id": speaker,
        "glyph_seq": glyphs,
        "pose_id": "OPEN",
        "face_preset": "Smug" if reply_speaker == "zor" else "Warm",
        "comedy_highlight": reply_speaker == "zor",
        "model": None,
        "tick": _safe_int(tick, 0),
    }


def generate_director_beat(
    sim: Any,
    beat: dict,
    *,
    post_json: Any = None,
    api_key: Optional[str] = None,
    environ: Optional[dict] = None,
    context_packet: Optional[dict] = None,
) -> dict:
    """Opt-in Campfire Director beat. Read-only: never mutates Kula, SQLite lore, or state_rev."""
    env = environ if isinstance(environ, dict) else os.environ
    beat = beat if isinstance(beat, dict) else {}
    speaker_id = str(beat.get("speaker_id") or "mira")
    if not hasattr(sim, "actors") or speaker_id not in sim.actors:
        speaker_id = "mira"
    target_raw = beat.get("target_id")
    target_id = str(target_raw) if target_raw in ("kael", "lina", "zor", "mira") else None
    tick = _safe_int(beat.get("tick"), 0)
    surprise = _safe_float(beat.get("jepa_surprise"), 0.0)
    if surprise < DIRECTOR_SURPRISE_THRESHOLD:
        return _director_fallback(speaker_id, target_id, tick, "below_threshold")
    key = (api_key if api_key is not None else str(env.get("OPENROUTER_API_KEY") or "")).strip()
    if not key:
        return _director_fallback(speaker_id, target_id, tick, "no_api_key")
    prompt = _trim_director_context(sim, speaker_id, target_id, beat, context_packet)
    model = str(env.get("OPENROUTER_MODEL") or DEFAULT_DIRECTOR_MODEL)
    url = str(env.get("OPENROUTER_CHAT_URL") or OPENROUTER_CHAT_URL)
    request_body = {
        "model": model,
        "temperature": 0.7,
        "max_tokens": DIRECTOR_MAX_TOKENS,
        "messages": [
            {"role": "system", "content": _DIRECTOR_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "X-Title": "Chibi Tribes Campfire Director",
    }
    poster = post_json or _director_post_json
    try:
        data = poster(url, request_body, headers, DIRECTOR_TIMEOUT_S)
    except Exception:
        return _director_fallback(speaker_id, target_id, tick, "network_error")
    content: Any = None
    if isinstance(data, dict):
        choices = data.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if isinstance(msg, dict):
                content = msg.get("content")
    parsed = _extract_director_json(content)
    if parsed is None:
        return _director_fallback(speaker_id, target_id, tick, "malformed_response")
    validated = _validate_director_reply(parsed, beat)
    if validated is None:
        return _director_fallback(speaker_id, target_id, tick, "invalid_glyph_codes")
    reply_speaker = (
        target_id
        if target_id in ("kael", "lina", "zor")
        else ("lina" if speaker_id == "zor" else "zor")
    )
    return {
        "source": "openrouter",
        "reason": "",
        "speaker_id": reply_speaker,
        "target_id": speaker_id,
        "glyph_seq": validated["glyph_seq"],
        "pose_id": validated["pose_id"],
        "face_preset": validated["face_preset"],
        "comedy_highlight": validated["comedy_highlight"],
        "model": model,
        "tick": tick,
    }


class RoomBroadcaster:
    """Thread-safe pure-stdlib SSE fan-out hub for multi-phone live clearing sync."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._clients: list[queue.Queue[str]] = []

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._lock:
            self._clients.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def broadcast(self, event_name: str, payload: dict) -> int:
        frame = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        dead: list[queue.Queue[str]] = []
        sent = 0
        with self._lock:
            for q in self._clients:
                try:
                    q.put_nowait(frame)
                    sent += 1
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._clients.remove(q)
        return sent


def make_handler(sim: ChibiTribesSim, hub: RoomBroadcaster | None = None):
    broadcaster = hub or RoomBroadcaster()
    sim_lock = threading.RLock()

    class RelayHandler(SimpleHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def translate_path(self, path: str) -> str:
            parsed = urlparse(path).path
            if parsed.startswith("/assets/"):
                rel = parsed[len("/assets/"):].lstrip("/")
                return str(ASSETS_ROOT / rel)
            rel = "index.html" if parsed in ("", "/") else parsed.lstrip("/")
            return str(WEB_ROOT / rel)

        def _send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def _push_sync(self, kind: str, extra: dict | None = None) -> None:
            payload = {
                "kind": kind,
                "state_rev": sim.state_rev,
                "state": sim.snapshot(),
                "events": sim.store.query_recent(limit=20),
            }
            if extra:
                payload.update(extra)
            broadcaster.broadcast("sync", payload)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/stream":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                q = broadcaster.subscribe()
                try:
                    with sim_lock:
                        hello = json.dumps({"kind": "hello", "state_rev": sim.state_rev}, ensure_ascii=False)
                    self.wfile.write(f"event: hello\ndata: {hello}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    while True:
                        try:
                            frame = q.get(timeout=15.0)
                            self.wfile.write(frame.encode("utf-8"))
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    broadcaster.unsubscribe(q)
                return

            if parsed.path == "/api/passport":
                with sim_lock:
                    self._send_json(sim.export_cultural_passport())
                return

            if parsed.path == "/api/state":
                qs = parse_qs(parsed.query)
                since = int(qs.get("since", ["0"])[0])
                with sim_lock:
                    if since and since >= sim.state_rev:
                        self._send_json({"unchanged": True, "state_rev": sim.state_rev})
                        return
                    self._send_json({
                        "unchanged": False,
                        "state_rev": sim.state_rev,
                        "state": sim.snapshot(),
                        "events": sim.store.query_recent(limit=30),
                    })
                return

            if parsed.path == "/api/events":
                qs = parse_qs(parsed.query)
                limit = int(qs.get("limit", ["50"])[0])
                witness = qs.get("witness", [None])[0]
                with sim_lock:
                    self._send_json({"events": sim.store.query_recent(limit=limit, witness_id=witness)})
                return

            super().do_GET()

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            try:
                body = self._read_json()
                if parsed.path == "/api/director/beat":
                    beat = body.get("beat", body)
                    if not isinstance(beat, dict):
                        beat = {}
                    actor = str(beat.get("speaker_id") or "mira")
                    with sim_lock:
                        actor = actor if actor in sim.actors else "mira"
                        context_packet = sim.store.build_cultural_context_packet(
                            actor, beat.get("target_id")
                        )
                    # Network call happens OUTSIDE sim_lock so slow LLM replies never block phones.
                    res = generate_director_beat(sim, beat, context_packet=context_packet)
                    self._send_json(res)
                    return
                with sim_lock:
                    if parsed.path == "/api/join":
                        res = sim.join_seat(body.get("actor_id", "mira"), body.get("client_name", "Player"))
                        self._push_sync("join", {"actor_id": res["actor_id"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/utterance":
                        result = sim.handle_utterance(
                            speaker_id=body.get("speaker_id", "mira"),
                            glyph_seq=body.get("glyph_seq", []),
                            membrane_kind=body.get("membrane_kind"),
                            face_spec=body.get("face_spec"),
                            pose_id=body.get("pose_id", "GESTURE"),
                            target_id=body.get("target_id"),
                            pin_prop=body.get("pin_prop"),
                            items_used=body.get("items_used", []),
                            compose_ms=int(body.get("compose_ms", 0)),
                            predictive_hit=bool(body.get("predictive_hit", False)),
                            backspace_count=int(body.get("backspace_count", 0)),
                            is_flare=bool(body.get("is_flare", False)),
                        )
                        self._push_sync("utterance", {
                            "speaker_id": body.get("speaker_id", "mira"),
                            "glyph_seq": body.get("glyph_seq", []),
                            "membrane_kind": result.get("membrane_kind"),
                            "pose_id": result.get("pose_id", body.get("pose_id", "GESTURE")),
                            "face_spec": body.get("face_spec"),
                            "is_flare": bool(result.get("is_flare", body.get("is_flare", False))),
                            "embodied_tone": result.get("embodied_tone"),
                            "witness_ids": result.get("witness_ids", []),
                            "outcome_tag": result["outcome_tag"],
                            "jepa_surprise": result.get("jepa_surprise", 0.0),
                            "comedy_highlight": bool(result.get("comedy_highlight", False)),
                            "npc_replies": result.get("npc_replies", []),
                        })
                        self._send_json(result)
                        return

                    if parsed.path == "/api/pet_cue":
                        res = sim.emit_pet_cue(
                            actor_id=body.get("actor_id", "mira"),
                            root=body.get("root"),
                            stance=body.get("stance"),
                        )
                        self._push_sync("pet_cue", {
                            "actor_id": body.get("actor_id", "mira"),
                            "suggested_root": res["suggested_root"],
                            "suggested_pose": res["suggested_pose"],
                            "pet_state": res["pet_state"],
                            "pet_cue": res["pet_cue"],
                        })
                        self._send_json(res)
                        return



                    if parsed.path == "/api/passport/import":
                        packet = body.get("passport", body)
                        res = sim.import_cultural_passport(packet)
                        visitor = res.get("visitor") or {}
                        self._push_sync("passport_imported", {
                            "outcome_tag": res["outcome_tag"],
                            "passport_hash": res.get("passport_hash"),
                            "origin_tribe_id": visitor.get("origin_tribe_id"),
                            "already_docked": bool(res.get("already_docked", False)),
                            "braided_ikaro_id": res.get("braided_ikaro_id"),
                            "rejected_items": res.get("rejected_items", []),
                            "lineage_warnings": res.get("lineage_warnings", []),
                        })
                        self._send_json(res)
                        return

                    if parsed.path == "/api/norm":
                        res = sim.set_cultural_norm(
                            actor_id=body.get("actor_id", "mira"),
                            norm_id=body["norm_id"],
                            active=bool(body.get("active", True)),
                        )
                        self._push_sync("norm", {"norm": res["norm"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/ikaro":
                        res = sim.set_active_ikaro(body["custom_id"])
                        self._push_sync("ikaro", {"active_ikaro_id": res["active_ikaro_id"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/bonfire_jam":
                        res = sim.play_bonfire_jam_beat(
                            actor_id=body.get("actor_id", "mira"),
                            instrument_id=body.get("instrument_id"),
                            note_glyph=body.get("note_glyph", "RESONANCE"),
                            face_spec=body.get("face_spec"),
                            is_trickster_clunker=bool(body.get("is_trickster_clunker", False)),
                        )
                        self._push_sync("bonfire_jam", {
                            "actor_id": body.get("actor_id", "mira"),
                            "instrument": res["instrument"],
                            "note_glyph": body.get("note_glyph", "RESONANCE"),
                            "is_trickster_clunker": bool(body.get("is_trickster_clunker", False)),
                            "outcome_tag": res.get("outcome_tag"),
                            "jepa_surprise": res.get("jepa_surprise", 0.0),
                            "comedy_highlight": bool(res.get("comedy_highlight", False)),
                            "npc_replies": res.get("npc_replies", []),
                        })
                        self._send_json(res)
                        return

                    if parsed.path == "/api/fish_ripple":
                        res = sim.resolve_fishing_ripple(
                            actor_id=body.get("actor_id", "mira"),
                            golden_hit=bool(body.get("golden_hit", False)),
                        )
                        self._push_sync("fish_ripple", {"actor_id": body.get("actor_id", "mira"), "golden_hit": res["golden_hit"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/outfit":
                        res = sim.equip_outfit(
                            actor_id=body.get("actor_id", "mira"),
                            recipe_id=body["recipe_id"],
                            pattern_id=body.get("pattern_id"),
                        )
                        self._push_sync("outfit", {"actor_id": res["actor_id"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/mend_outfit":
                        res = sim.mend_outfit(
                            actor_id=body.get("actor_id", "mira"),
                            good_id=body["good_id"],
                        )
                        self._push_sync("mend_outfit")
                        self._send_json(res)
                        return

                    if parsed.path == "/api/instrument":
                        res = sim.equip_instrument(
                            actor_id=body.get("actor_id", "mira"),
                            instrument_id=body["instrument_id"],
                        )
                        self._push_sync("instrument", {"actor_id": res["actor_id"], "instrument": res["instrument"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/spirit_sight":
                        res = sim.toggle_spirit_sight(
                            active=body.get("active"),
                            consume_tea=bool(body.get("consume_tea", False)),
                        )
                        self._push_sync("spirit_sight")
                        self._send_json(res)
                        return

                    if parsed.path == "/api/wildlife":
                        res = sim.interact_wildlife(
                            wildlife_id=body["wildlife_id"],
                            face_spec=body.get("face_spec"),
                            offer_item=body.get("offer_item"),
                        )
                        self._push_sync("wildlife")
                        self._send_json(res)
                        return

                    if parsed.path == "/api/move":
                        res = sim.move_actor(
                            actor_id=body.get("actor_id", "mira"),
                            x=float(body["x"]),
                            y=float(body["y"]),
                        )
                        self._push_sync("move", {"actor_id": res["actor_id"], "x": res["x"], "y": res["y"]})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/ambient":
                        res = sim.run_ambient_heartbeat()
                        self._push_sync("ambient", {"banter": res.get("banter")})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/tribunal":
                        res = sim.run_winter_fools_tribunal()
                        self._push_sync("tribunal", {"npc_replies": res.get("npc_replies", [])})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/cold_hearth":
                        if "stage" in body:
                            res = sim.set_cold_hearth_stage(int(body["stage"]))
                        else:
                            res = sim.start_cold_hearth_intro()
                        self._push_sync("cold_hearth")
                        self._send_json(res)
                        return

                    if parsed.path == "/api/world_items":
                        op = body.get("op", "place")
                        if op == "place":
                            res = sim.place_item_in_world(
                                actor_id=body.get("actor_id", "mira"),
                                recipe_id=body["recipe_id"],
                                locked=bool(body.get("locked", False)),
                                x=body.get("x"),
                                y=body.get("y"),
                            )
                        else:
                            res = sim.interact_world_item(
                                actor_id=body.get("actor_id", "mira"),
                                item_id=body["item_id"],
                                action=op,
                                stealth=bool(body.get("stealth", False)),
                            )
                        self._push_sync("world_items", {"npc_replies": res.get("npc_replies", [])})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/trade_offer":
                        res = sim.post_hearth_keeper_offer(
                            seller_id=body.get("seller_id", "mira"),
                            offer_recipe_id=body["offer_recipe_id"],
                            want_item=body.get("want_item", "fish"),
                            want_qty=int(body.get("want_qty", 2)),
                        )
                        self._push_sync("trade_offer")
                        self._send_json(res)
                        return

                    if parsed.path == "/api/visit_overnight":
                        res = sim.simulate_overnight_visitors()
                        self._push_sync("visit_overnight", {"npc_replies": res.get("visitor_beats", [])})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/advance_season":
                        res = sim.advance_cycle()
                        self._push_sync("advance_season", {"npc_replies": res.get("npc_replies", [])})
                        self._send_json(res)
                        return

                    if parsed.path == "/api/zone_policy":
                        z = sim.store.get_camp_zone(body["zone_id"])
                        if not z:
                            self._send_json({"error": "zone not found"}, status=HTTPStatus.NOT_FOUND)
                            return
                        updated = sim.store.upsert_camp_zone(
                            z["zone_id"], z["biome"], z["label"],
                            body.get("membrane_kind", z["membrane_kind"]),
                            body.get("access_tier", z["access_tier"]),
                        )
                        sim.bump_rev()
                        self._push_sync("zone_policy")
                        self._send_json({"zone": updated, "state": sim.snapshot()})
                        return

                    if parsed.path == "/api/custom_glyph":
                        kind = body.get("kind", "SLANG")
                        rec = sim.store.register_custom_glyph(
                            label=body.get("label", "Custom Art"),
                            author_id=body.get("author_id", "mira"),
                            created_tick=sim.tick,
                            base_anchors=body.get("base_anchors", ["MEAL"]),
                            pixels=body.get("pixels", [0] * 256),
                            meaning_hint=body.get("meaning_hint", ""),
                            kind=kind,
                        )
                        if kind == "MAKERS_MARK":
                            sim.active_mark_id = rec["custom_id"]
                        elif kind == "OUTFIT_PATTERN":
                            sim.active_outfit_pattern_id = rec["custom_id"]
                        elif kind == "IKARO_PATTERN":
                            sim.active_ikaro_id = rec["custom_id"]
                        sim.bump_rev()
                        self._push_sync("custom_glyph")
                        self._send_json({"custom_glyph": rec, "state": sim.snapshot()})
                        return

                    if parsed.path == "/api/adopt":
                        rec = sim.store.adopt_custom_glyph(body["custom_id"])
                        if not rec:
                            self._send_json({"error": "custom_glyph not found"}, status=HTTPStatus.NOT_FOUND)
                            return
                        sim.bump_rev()
                        self._push_sync("adopt")
                        self._send_json({"custom_glyph": rec})
                        return

                    self._send_json({"error": "unknown endpoint"}, status=HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        def log_message(self, fmt: str, *args) -> None:
            print(f"[relay] {self.address_string()} - {fmt % args}")

    return RelayHandler


def main() -> None:
    ap = argparse.ArgumentParser(description="Chibi Tribes v9 live multi-phone SSE relay & web server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(DATA_DIR / "chibi_tribes.db"))
    args = ap.parse_args()

    store = CommStore(db_path=args.db, jsonl_path=DATA_DIR / "sim_archive.jsonl")
    sim = ChibiTribesSim(store=store)
    hub = RoomBroadcaster()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(sim, hub))
    print(f"Chibi Tribes v9 live relay running at http://{args.host}:{args.port} (DB: {args.db})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down relay.")
    finally:
        store.close()


if __name__ == "__main__":
    main()
