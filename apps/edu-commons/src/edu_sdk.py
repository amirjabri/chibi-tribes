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
_STUDENT_ID = re.compile(r"\A[A-Za-z0-9_-]{1,48}\Z")

Transport = Callable[[str, Mapping[str, Any], float], Mapping[str, Any]]


class GameBridgeError(RuntimeError):
    """The bridge was configured with something it will not send."""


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
    def emit_event(self, kind: str, **fields: Any) -> None:
        """Queue one telemetry event (never blocks the caller)."""
        if not isinstance(kind, str) or not kind.strip():
            raise GameBridgeError("event kind must be a non-empty string")
        event = {"kind": kind.strip()}
        event.update(fields)
        if self.mock_mode:
            self._mock_event(event)
            return
        payload = {"student_id": self.student_id, "event": event}
        with self._lock:
            if len(self._outbox) < MAX_QUEUE:
                self._outbox.append(("event", payload))

    def ask_npc(
        self,
        speaker: str = "harbor_director",
        context: Mapping[str, Any] | None = None,
        player_action: str = "",
        allowed_actions: Iterable[str] | None = None,
    ) -> None:
        """Queue a bounded director request (never blocks the caller)."""
        actions = list(allowed_actions or DEFAULT_ALLOWED_ACTIONS)
        payload = {
            "student_id": self.student_id,
            "speaker": str(speaker),
            "context": dict(context or {}),
            "player_action": str(player_action or ""),
            "allowed_actions": actions,
        }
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
        if context.get("fallow_locked") and "FALLOW_BREEZE" in allowed:
            action = "FALLOW_BREEZE"
        elif allowed:
            action = allowed[0]
        else:
            action = "CHEER"
        return {
            "action": action,
            "line": "offline mock director",
            "source": "offline",
            "speaker": payload.get("speaker", "harbor_director"),
        }


__all__ = [
    "DEFAULT_ALLOWED_ACTIONS",
    "GameBridge",
    "GameBridgeError",
    "loopback_url_ok",
    "urllib_transport",
]

