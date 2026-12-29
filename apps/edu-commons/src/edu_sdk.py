"""``edu_sdk`` — the tiny game <-> harness bridge (100% pure stdlib).

UPBGE 0.50 / Blender 5.0 bundles Python 3.11 and cannot ``pip install``
anything, so this module imports only the standard library. It is deliberately
*outside* the ``edu_commons`` package: a game script does

    from edu_sdk import GameBridge

and nothing else.

``GameBridge`` never blocks the game loop. Telemetry and director requests are
queued and shipped by one daemon thread; the game thread only touches a deque
and calls :meth:`GameBridge.poll` once per frame. Loopback only: the same
``airgap_enforced`` rule as the harness refuses any non-loopback server URL.

    bridge = GameBridge(student_id="demo", server_url="http://127.0.0.1:8000")
    bridge.emit_event("game.overpedal", overpedal_streak=4)
    bridge.ask_npc(speaker="harbor_director", context={...},
                   allowed_actions=["CHEER", "TAILWIND", "FALLOW_BREEZE"])
    for action in bridge.poll():          # once per frame, non-blocking
        ...
    bridge.kipu("fallow_locked")          # latest KIPU vitals from the harness
    bridge.close()
"""

from __future__ import annotations

import json
import math
import re
import threading
import urllib.parse
import urllib.request
from collections import deque
from typing import Any, Callable, Iterable, Mapping

#: Hosts the bridge is allowed to talk to (``airgap_enforced``).
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

#: The bounded director vocabulary shared with ``edu_commons.game_gateway``.
DEFAULT_ALLOWED_ACTIONS = (
    "CHEER",
    "TAILWIND",
    "GUST",
    "FISH_DROP",
    "TRICKSTER_BUMP",
    "FALLOW_BREEZE",
)

DEFAULT_TIMEOUT_S = 2.5
MAX_QUEUE = 64
MAX_SELF_NODE_KEYS = 10
MAX_SELF_NODE_STRING = 120
MAX_SELF_NODE_DELTA_KEYS = 3
_STUDENT_ID = re.compile(r"\A[A-Za-z0-9_-]{1,48}\Z")

#: Deterministic offline expected_delta defaults for mock director replies.
_MOCK_EXPECTED_DELTAS: dict[str, dict[str, str]] = {
    "TAILWIND": {"cadence": "up", "heat": "up", "speed": "up"},
    "GUST": {"heat": "down", "speed": "down", "wobble": "up"},
    "TRICKSTER_BUMP": {"speed": "down", "wobble": "up"},
    "FISH_DROP": {"reserves": "up", "speed": "stable"},
    "FALLOW_BREEZE": {"heat": "down", "reserves": "up", "speed": "down"},
    "CHEER": {"reserves": "stable", "wobble": "down"},
}

Transport = Callable[[str, Mapping[str, Any], float], Mapping[str, Any]]


class GameBridgeError(RuntimeError):
    """The bridge was configured with something it will not send."""


def sanitize_self_node(self_node: Any) -> dict[str, Any] | None:
    """Sanitize a ``self_node`` mapping into a flat, bounded, JSON-safe dict.

    At most :data:`MAX_SELF_NODE_KEYS` keys; values are scalars (bools/numbers/
    strings) or a mapping under ``expected_delta`` with at most
    :data:`MAX_SELF_NODE_DELTA_KEYS` string values; strings are truncated to
    :data:`MAX_SELF_NODE_STRING` chars. Returns ``None`` for non-mappings.
    """
    if not isinstance(self_node, Mapping):
        return None
    clean: dict[str, Any] = {}
    for key in sorted(self_node, key=str):
        if len(clean) >= MAX_SELF_NODE_KEYS:
            break
        name = str(key)
        value = self_node[key]
        if name == "expected_delta" and isinstance(value, Mapping):
            delta: dict[str, str] = {}
            for delta_key in sorted(value, key=str):
                if len(delta) >= MAX_SELF_NODE_DELTA_KEYS:
                    break
                delta[str(delta_key)[:64]] = str(value[delta_key])[
                    :MAX_SELF_NODE_STRING
                ]
            if delta:
                clean[name] = delta
            continue
        if isinstance(value, bool):
            clean[name] = value
        elif isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                continue
            clean[name] = value
        elif isinstance(value, str):
            clean[name] = value[:MAX_SELF_NODE_STRING]
    return clean


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def loopback_url_ok(url: str) -> bool:
    """True only for http(s) URLs on a loopback host."""
    if not isinstance(url, str):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and (parts.hostname or "") in LOOPBACK_HOSTS


def urllib_transport(
    url: str, payload: Mapping[str, Any], timeout_s: float = DEFAULT_TIMEOUT_S
) -> Mapping[str, Any]:
    """POST ``payload`` as JSON and decode the reply (proxies disabled)."""
    body = json.dumps(payload, sort_keys=True).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=timeout_s) as response:
        raw = response.read().decode("utf-8", "replace")
    decoded = json.loads(raw)
    if not isinstance(decoded, dict):
        raise GameBridgeError("harness reply was not a JSON object")
    return decoded


class GameBridge:
    """Fire-and-forget telemetry + async director requests for a game loop."""

    def __init__(
        self,
        student_id: str = "demo",
        server_url: str = "http://127.0.0.1:8000",
        *,
        mock_mode: bool = False,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        transport: Transport | None = None,
    ) -> None:
        if not isinstance(student_id, str) or _STUDENT_ID.match(student_id) is None:
            raise GameBridgeError(
                "student_id %r must match %s" % (student_id, _STUDENT_ID.pattern)
            )
        if not mock_mode and not loopback_url_ok(server_url):
            raise GameBridgeError(
                "airgap_enforced: refusing to send student work to %r" % (server_url,)
            )
        self.student_id = student_id
        self.server_url = server_url.rstrip("/")
        self.mock_mode = bool(mock_mode)
        self.timeout_s = float(timeout_s)
        self.transport: Transport = transport or urllib_transport

        self._lock = threading.Lock()
        self._outbox: deque = deque()
        self._inbox: deque = deque()
        self._kipu: dict[str, Any] = {
            "reserves": 0.5,
            "heat": 0.5,
            "fallow_locked": False,
            "posture": "NOMINAL",
        }
        self._stats: dict[str, Any] = {
            "events_sent": 0,
            "events_failed": 0,
            "npc_sent": 0,
            "npc_failed": 0,
            "last_error": "",
        }
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if not self.mock_mode:
            self._thread = threading.Thread(
                target=self._loop, name="edu-sdk-bridge", daemon=True
            )
            self._thread.start()

    # -- game-thread API -------------------------------------------------
    def emit_event(
        self,
        kind: str,
        *,
        self_node: Mapping[str, Any] | None = None,
        **fields: Any,
    ) -> None:
        """Queue one telemetry event (never blocks the caller)."""
        if not isinstance(kind, str) or not kind.strip():
            raise GameBridgeError("event kind must be a non-empty string")
        event = {"kind": kind.strip()}
        event.update(fields)
        clean_self_node = sanitize_self_node(self_node)
        if self.mock_mode:
            self._mock_event(event)
            return
        payload: dict[str, Any] = {"student_id": self.student_id, "event": event}
        if clean_self_node is not None:
            payload["self_node"] = clean_self_node
        with self._lock:
            if len(self._outbox) < MAX_QUEUE:
                self._outbox.append(("event", payload))

    def ask_npc(
        self,
        speaker: str = "harbor_director",
        context: Mapping[str, Any] | None = None,
        player_action: str = "",
        allowed_actions: Iterable[str] | None = None,
        self_node: Mapping[str, Any] | None = None,
    ) -> None:
        """Queue a bounded director request (never blocks the caller)."""
        actions = list(allowed_actions or DEFAULT_ALLOWED_ACTIONS)
        payload: dict[str, Any] = {
            "student_id": self.student_id,
            "speaker": str(speaker),
            "context": dict(context or {}),
            "player_action": str(player_action or ""),
            "allowed_actions": actions,
        }
        clean_self_node = sanitize_self_node(self_node)
        if clean_self_node is not None:
            payload["self_node"] = clean_self_node
        if self.mock_mode:
            self._inbox.append(self._mock_decision(payload))
            return
        with self._lock:
            if len(self._outbox) < MAX_QUEUE:
                self._outbox.append(("npc", payload))

    def poll(self) -> list[dict[str, Any]]:
        """Drain every reply that arrived since the last call (non-blocking)."""
        with self._lock:
            items = list(self._inbox)
            self._inbox.clear()
        return items

    def kipu(self, name: str, default: Any = False) -> Any:
        """Latest KIPU value the harness reported, e.g. ``kipu("fallow_locked")``."""
        with self._lock:
            return self._kipu.get(str(name), default)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            snapshot = dict(self._stats)
            snapshot["queued"] = len(self._outbox)
            snapshot["inbox"] = len(self._inbox)
        snapshot["mock_mode"] = self.mock_mode
        snapshot["student_id"] = self.student_id
        return snapshot

    def pending(self) -> int:
        with self._lock:
            return len(self._outbox) + len(self._inbox)

    def close(self, timeout: float = 1.0) -> None:
        """Stop the worker thread and wait for it (idempotent)."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout)
        self._thread = None

    def __enter__(self) -> "GameBridge":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # -- worker thread ---------------------------------------------------
    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                item = self._outbox.popleft() if self._outbox else None
            if item is None:
                self._stop.wait(0.03)
                continue
            kind, payload = item
            path = "/api/game/event" if kind == "event" else "/api/game/npc"
            try:
                reply = self.transport(self.server_url + path, payload, self.timeout_s)
            except Exception as exc:  # offline harness must never crash the game
                with self._lock:
                    self._stats["events_failed" if kind == "event" else "npc_failed"] += 1
                    self._stats["last_error"] = "%s: %s" % (type(exc).__name__, exc)
                continue
            self._absorb(kind, reply)

    def _absorb(self, kind: str, reply: Mapping[str, Any]) -> None:
        with self._lock:
            if kind == "event":
                self._stats["events_sent"] += 1
                kipu = reply.get("kipu")
                if isinstance(kipu, Mapping):
                    for key, value in kipu.items():
                        self._kipu[str(key)] = value
                return
            self._stats["npc_sent"] += 1
            if reply.get("action"):
                self._inbox.append(dict(reply))

    # -- offline mock ----------------------------------------------------
    def _mock_event(self, event: Mapping[str, Any]) -> None:
        """Deterministic local stand-in for the harness (no sockets)."""
        kind = str(event.get("kind", ""))
        with self._lock:
            heat = float(self._kipu.get("heat", 0.5))
            reserves = float(self._kipu.get("reserves", 0.5))
            if kind in ("game.overpedal", "game.jump"):
                heat = min(1.0, heat + 0.10)
                reserves = max(0.0, reserves - 0.03)
            elif kind in ("game.rest", "game.fallow_breeze"):
                heat = max(0.0, heat - 0.12)
                reserves = min(1.0, reserves + 0.03)
            elif kind == "game.fish":
                reserves = min(1.0, reserves + 0.05)
            self._kipu["heat"] = round(heat, 4)
            self._kipu["reserves"] = round(reserves, 4)
            if heat >= 0.75 or reserves <= 0.30:
                self._kipu["fallow_locked"] = True
            self._kipu["posture"] = (
                "FALLOW_LOCK" if self._kipu["fallow_locked"] else "NOMINAL"
            )
            self._stats["events_sent"] += 1

    def _mock_decision(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        allowed = list(payload.get("allowed_actions", DEFAULT_ALLOWED_ACTIONS))
        context = dict(payload.get("context") or {})
        with self._lock:
            self._stats["npc_sent"] += 1
        heat = _safe_float(context.get("heat"), 0.5)
        reserves = _safe_float(context.get("reserves"), 0.5)
        speed = _safe_float(context.get("speed"), 0.0)
        wobble = _safe_float(context.get("wobble"), 0.0)
        fallow = bool(context.get("fallow_locked"))
        if fallow and "FALLOW_BREEZE" in allowed:
            action = "FALLOW_BREEZE"
        elif allowed:
            action = allowed[0]
        else:
            action = "CHEER"
        if fallow or action == "FALLOW_BREEZE":
            regime = "FALLOW_GLIDE"
        elif heat >= 0.70 or speed >= 8.0:
            regime = "OVERPEDAL_SPIRAL"
        elif wobble >= 0.50:
            regime = "WOBBLE_INSTABILITY"
        elif speed < 1.0:
            regime = "STALLED_IDLE"
        else:
            regime = "CRUISING_FLOW"
        expected = _MOCK_EXPECTED_DELTAS.get(
            action, {"reserves": "stable", "speed": "stable"}
        )
        return {
            "action": action,
            "line": "offline mock director",
            "source": "offline",
            "speaker": payload.get("speaker", "harbor_director"),
            "mood": "calm" if regime == "FALLOW_GLIDE" else "steady",
            "belief_update": "offline mock: holding %s in %s" % (action, regime),
            "expected_delta": {key: expected[key] for key in sorted(expected)},
            "surprise_l2": round(
                min(1.0, abs(heat - 0.5) + abs(reserves - 0.5)), 4
            ),
            "prev_hypothesis_verdict": "NONE",
            "regime": regime,
        }


__all__ = [
    "DEFAULT_ALLOWED_ACTIONS",
    "GameBridge",
    "GameBridgeError",
    "loopback_url_ok",
    "sanitize_self_node",
    "urllib_transport",
]

