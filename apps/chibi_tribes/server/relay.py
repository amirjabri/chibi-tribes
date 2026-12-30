"""Lightweight pure-stdlib HTTP static server & JSON sync relay for Chibi Tribes.

Serves `web_client/` + `assets/` and exposes local-first sync endpoints:
  GET  /api/state           -> full clearing snapshot + recent comm_events
  POST /api/utterance       -> process 4-channel Glyphlang/crafting turn & persist to SQLite
  POST /api/custom_glyph    -> register content-addressed 16x16 custom pixel glyph
  POST /api/adopt           -> 1-click adopt custom slang glyph
  GET  /api/events          -> query comm_events research log
"""
from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..comm_store import CommStore
from ..sim_adapter import ChibiTribesSim

MODULE_ROOT = Path(__file__).resolve().parent.parent
WEB_ROOT = MODULE_ROOT / "web_client"
ASSETS_ROOT = MODULE_ROOT / "assets"
DATA_DIR = MODULE_ROOT / "data"


def make_handler(sim: ChibiTribesSim):
    class RelayHandler(SimpleHTTPRequestHandler):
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
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/state":
                self._send_json({
                    "state": sim.snapshot(),
                    "events": sim.store.query_recent(limit=30),
                })
                return
            if parsed.path == "/api/events":
                qs = parse_qs(parsed.query)
                limit = int(qs.get("limit", ["50"])[0])
                witness = qs.get("witness", [None])[0]
                self._send_json({"events": sim.store.query_recent(limit=limit, witness_id=witness)})
                return
            super().do_GET()

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            try:
                body = self._read_json()
                if parsed.path == "/api/utterance":
                    result = sim.handle_utterance(
                        speaker_id=body.get("speaker_id", "mira"),
                        glyph_seq=body.get("glyph_seq", []),
                        membrane_kind=body.get("membrane_kind", "AURA_SKIN"),
                        face_spec=body.get("face_spec"),
                        pose_id=body.get("pose_id", "GESTURE"),
                        target_id=body.get("target_id"),
                        pin_prop=body.get("pin_prop"),
                        items_used=body.get("items_used", []),
                        compose_ms=int(body.get("compose_ms", 0)),
                        predictive_hit=bool(body.get("predictive_hit", False)),
                        backspace_count=int(body.get("backspace_count", 0)),
                    )
                    self._send_json(result)
                    return

                if parsed.path == "/api/custom_glyph":
                    rec = sim.store.register_custom_glyph(
                        label=body.get("label", "Custom Slang"),
                        author_id=body.get("author_id", "mira"),
                        created_tick=sim.tick,
                        base_anchors=body.get("base_anchors", ["MEAL"]),
                        pixels=body.get("pixels", [0] * 256),
                        meaning_hint=body.get("meaning_hint", ""),
                    )
                    self._send_json({"custom_glyph": rec})
                    return

                if parsed.path == "/api/adopt":
                    rec = sim.store.adopt_custom_glyph(body["custom_id"])
                    if not rec:
                        self._send_json({"error": "custom_glyph not found"}, status=HTTPStatus.NOT_FOUND)
                        return
                    self._send_json({"custom_glyph": rec})
                    return

                self._send_json({"error": "unknown endpoint"}, status=HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)

        def log_message(self, fmt: str, *args) -> None:
            print(f"[relay] {self.address_string()} - {fmt % args}")

    return RelayHandler


def main() -> None:
    ap = argparse.ArgumentParser(description="Chibi Tribes local-first relay & web server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(DATA_DIR / "chibi_tribes.db"))
    args = ap.parse_args()

    store = CommStore(db_path=args.db, jsonl_path=DATA_DIR / "sim_archive.jsonl")
    sim = ChibiTribesSim(store=store)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(sim))
    print(f"Chibi Tribes relay running at http://{args.host}:{args.port} (DB: {args.db})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down relay.")
    finally:
        store.close()


if __name__ == "__main__":
    main()
