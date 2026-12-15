"""Zero-dependency HTTP transport for the URP cyber-harness.

Serves the dashboard and exposes the telemetry API:

======================  ==================================================
``GET /``               interactive dashboard (``frontend/index.html``)
``GET /api/health``     liveness + active harness backend
``GET /api/telemetry``  full pipeline output for ``u1``, ``u2``, ``u3``
``GET /api/hso``        telemetry plus the base64url HSO token
``GET /api/consensus``  proposals, linear/nonlinear paths, margins
``GET /api/tree``       nested depth-4 fractal tree
``POST /api/verify``    decode and validate an HSO token
======================  ==================================================

Run with ``python -m backend --serve``.  CORS is open so the dashboard also
works when opened directly from disk (``file://``).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from .harness import TORCH_AVAILABLE
from .hso import HolographicStateObject
from .pipeline import URPPipeline

ROOT = Path(__file__).resolve().parents[2]
INDEX_PATH = ROOT / "frontend" / "legacy" / "index_v1.html"
_EVALUATE_LOCK = threading.Lock()


def _number(params: Dict[str, list], name: str, default: float) -> float:
    try:
        return float(params.get(name, [default])[0])
    except (TypeError, ValueError):
        return float(default)


class URPRequestHandler(BaseHTTPRequestHandler):
    """Minimal JSON + static-file handler."""

    pipeline: URPPipeline
    server_version = "URP-CyberHarness/1.0"

    # -- helpers --------------------------------------------------------
    def _common_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._common_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_index(self) -> None:
        if not INDEX_PATH.exists():
            self._send_json({"error": f"missing {INDEX_PATH}"}, status=500)
            return
        body = INDEX_PATH.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._common_headers()
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400) -> None:
        self._send_json({"ok": False, "error": message}, status=status)

    # -- HTTP verbs -----------------------------------------------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._common_headers()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"
        params = parse_qs(parsed.query)

        if route in ("/", "/index.html"):
            self._send_index()
            return
        if route == "/api/health":
            self._send_json(
                {
                    "ok": True,
                    "service": "urp-cyber-harness",
                    "d_model": self.pipeline.d_model,
                    "torch_available": TORCH_AVAILABLE,
                    "basins": 8,
                }
            )
            return
        if route in ("/api/telemetry", "/api/hso", "/api/consensus", "/api/tree"):
            u1 = _number(params, "u1", 0.62)
            u2 = _number(params, "u2", 0.55)
            u3 = _number(params, "u3", 0.48)
            level = params.get("lens", [None])[0]
            include_token = route == "/api/hso"
            with _EVALUATE_LOCK:
                payload = self.pipeline.evaluate(
                    u1, u2, u3, include_token=include_token, level=level
                )
            if route == "/api/consensus":
                self._send_json(
                    {
                        "ok": True,
                        "inputs": payload["inputs"],
                        "phase": payload["phase"],
                        "consensus": payload["consensus"],
                        "safety": payload["safety"],
                        "barrier": payload["barrier"],
                        "render": payload["render"],
                    }
                )
                return
            if route == "/api/tree":
                self._send_json(
                    {
                        "ok": True,
                        "inputs": payload["inputs"],
                        "tree": payload["tree"],
                        "graph": payload["graph"],
                    }
                )
                return
            self._send_json({"ok": True, **payload})
            return
        self._error("not found", status=404)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.rstrip("/") != "/api/verify":
            self._error("not found", status=404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            token = str(body.get("token", ""))
            hso = HolographicStateObject.decode(token, verify=True)
        except Exception as exc:  # noqa: BLE001 - wire boundary
            self._error(f"invalid HSO: {exc}", status=422)
            return
        issues = hso.validate()
        self._send_json(
            {"ok": not issues, "issues": issues, "hso": hso.summary()},
            status=200 if not issues else 422,
        )

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        print(f"[urp] {self.address_string()} {fmt % args}")


def build_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    d_model: int = 128,
    session: str = "urp-local",
    pipeline: Optional[URPPipeline] = None,
) -> ThreadingHTTPServer:
    """Create (but do not start) the threaded HTTP server."""
    handler = type(
        "BoundURPHandler",
        (URPRequestHandler,),
        {"pipeline": pipeline or URPPipeline(d_model=d_model, session=session)},
    )
    return ThreadingHTTPServer((host, int(port)), handler)


def run(host: str = "127.0.0.1", port: int = 8765, d_model: int = 128) -> None:
    server = build_server(host=host, port=port, d_model=d_model)
    print(f"URP cyber-harness serving http://{host}:{port}")
    print(f"  dashboard : http://{host}:{port}/")
    print(f"  telemetry : http://{host}:{port}/api/telemetry?u1=0.62&u2=0.55&u3=0.48")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[urp] shutting down")
    finally:
        server.server_close()

