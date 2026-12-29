#!/usr/bin/env python3
"""Loopback-only OpenAI/llama-server proxy to a cloud API for dev testing."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import urllib.error
import urllib.request

HOST = os.environ.get("CLOUD_BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("CLOUD_BRIDGE_PORT", "8080"))
UPSTREAM = os.environ.get("CLOUD_BASE_URL", "https://openrouter.ai/api/v1/chat/completions")
MODEL = os.environ.get("CLOUD_MODEL", "deepseek/deepseek-chat")
API_KEY = os.environ.get("CLOUD_API_KEY") or os.environ.get("OPENROUTER_API_KEY", "")
TIMEOUT_S = float(os.environ.get("CLOUD_TIMEOUT_S", "20.0"))


def forward_chat(messages: list, max_tokens: int, temperature: float) -> dict:
    if not API_KEY:
        raise RuntimeError("Missing OPENROUTER_API_KEY or CLOUD_API_KEY in environment")
    body = json.dumps({
        "model": MODEL,
        "messages": messages,
        "max_tokens": min(int(max_tokens or 180), 512),
        "temperature": float(temperature if temperature is not None else 0.4),
    }).encode("utf-8")
    req = urllib.request.Request(
        UPSTREAM,
        data=body,
        headers={
            "Authorization": f"Bearer {API_KEY}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://127.0.0.1:8000",
            "X-Title": "cybernetic_harness",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


class BridgeHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            self._send(200, {"status": "ok", "model": MODEL, "key_loaded": bool(API_KEY)})
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        data = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        path = self.path.rstrip("/")
        try:
            if path == "/v1/chat/completions":
                out = forward_chat(
                    data.get("messages", []),
                    data.get("max_tokens", 180),
                    data.get("temperature", 0.4),
                )
                self._send(200, out)
            elif path == "/completion":
                out = forward_chat(
                    [{"role": "user", "content": data.get("prompt", "")}],
                    data.get("n_predict", data.get("max_tokens", 180)),
                    data.get("temperature", 0.4),
                )
                text = out.get("choices", [{}])[0].get("message", {}).get("content", "")
                self._send(200, {"content": text, "choices": out.get("choices", [])})
            else:
                self._send(404, {"error": f"unsupported_path:{path}"})
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            self._send(exc.code, {"error": "upstream_http_error", "detail": detail})
        except Exception as exc:
            self._send(502, {"error": str(exc)})


if __name__ == "__main__":
    if HOST not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing to bind cloud_bridge to non-loopback address")
    print(f"[cloud_bridge] http://{HOST}:{PORT} -> {MODEL} (key_loaded={bool(API_KEY)})", flush=True)
    ThreadingHTTPServer((HOST, PORT), BridgeHandler).serve_forever()
