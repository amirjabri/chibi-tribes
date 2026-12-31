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
from pathlib import Path
import queue
import threading
from urllib.parse import parse_qs, urlparse

from ..comm_store import CommStore
from ..sim_adapter import ChibiTribesSim

MODULE_ROOT = Path(__file__).resolve().parent.parent
WEB_ROOT = MODULE_ROOT / "web_client"
ASSETS_ROOT = MODULE_ROOT / "assets"
DATA_DIR = MODULE_ROOT / "data"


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
