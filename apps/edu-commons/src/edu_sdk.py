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

_TRIBE_IDS = ("harbor_keeper", "tide_weaver", "seat6_trickster")
_TRIBE_ACTORS = ("player", "harbor_keeper", "tide_weaver", "seat6_trickster", "world_commons")
_TRIBE_ROLES = {
    "harbor_keeper": "STEWARD",
    "tide_weaver": "BROKER",
    "seat6_trickster": "SEAT6_AUDIT",
}
_TRIBE_LEGACY = {
    "harbor_keeper": "TAILWIND",
    "tide_weaver": "FISH_DROP",
    "seat6_trickster": "TRICKSTER_BUMP",
}
_TRIBE_GLYPH = {
    "harbor_keeper": "FLOW_TAILWIND",
    "tide_weaver": "KULA_CIRCULATE",
    "seat6_trickster": "SEAT6_DAMP",
}
_TRIBE_SCOPE = {
    "harbor_keeper": "world.wind",
    "tide_weaver": "world.kula",
    "seat6_trickster": "world.phase",
}

_SPATIAL_HEARING_RADIUS = 6.5
_SPATIAL_HANDOFF_RADIUS = 3.5
_SPATIAL_HEARTH_RADIUS = 2.6
_SPATIAL_ARENA_RADIUS = 10.0
_SPATIAL_PLAYER_DEFAULT = (0.0, -2.2)
_SPATIAL_NODE_LAYOUT = (
    ("node_N", 0.0, 6.5),
    ("node_S", 0.0, -6.5),
    ("node_E", 6.5, 0.0),
    ("node_W", -6.5, 0.0),
)
_SPATIAL_ORBIT_RADII = {
    "harbor_keeper": 2.8,
    "tide_weaver": 3.4,
    "seat6_trickster": 4.0,
}
_MOCK_CLEARING_LINES = (
    "The clearing hums in mock orbit.",
    "Mock lanterns turn with the wind.",
    "Witnesses lean toward the speaker.",
    "The ring settles into a gentle pulse.",
)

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


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _point2(value: Any, default: tuple[float, float]) -> list[float]:
    if isinstance(value, (list, tuple)) and len(value) == 2:
        x = _safe_float(value[0], default[0])
        y = _safe_float(value[1], default[1])
        if math.isfinite(x) and math.isfinite(y):
            return [round(x, 4), round(y, 4)]
    return [float(default[0]), float(default[1])]


def _mock_organism_positions(turn: int) -> dict[str, list[float]]:
    positions: dict[str, list[float]] = {}
    for index, organism_id in enumerate(_TRIBE_IDS):
        angle = 0.45 * float(turn) + index * (2.0 * math.pi / 3.0)
        radius = _SPATIAL_ORBIT_RADII[organism_id]
        positions[organism_id] = [
            round(radius * math.cos(angle), 4),
            round(radius * math.sin(angle), 4),
        ]
    return positions


def _mock_node_energies(turn: int) -> dict[str, float]:
    energies: dict[str, float] = {}
    for index, (node_id, _x, _y) in enumerate(_SPATIAL_NODE_LAYOUT):
        energy = 0.55 + 0.30 * math.sin(0.55 * float(turn) + index * 1.5708)
        energies[node_id] = round(_clamp(energy, 0.15, 1.0), 4)
    return energies


def _normalize_tribe_reply(reply: Any) -> dict[str, Any]:
    """Normalize one tribal reply and preserve the ff65fed decision fields."""
    raw = dict(reply) if isinstance(reply, Mapping) else {}
    organisms_raw = raw.get("organisms")
    organisms: dict[str, dict[str, Any]] = {}
    if isinstance(organisms_raw, Mapping):
        for key, value in organisms_raw.items():
            organisms[str(key)] = dict(value) if isinstance(value, Mapping) else {}
    active = str(raw.get("active_broker") or "")
    active_org = organisms.get(active, {})

    def pick(name: str, default: str = "") -> str:
        value = raw.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            value = active_org.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            return default
        return str(value)

    gate = pick("gate", "OFFLINE_FALLBACK")
    line = pick("line", "")
    belief = pick("belief_update", "")
    if not belief and active_org.get("active_belief") not in (None, ""):
        belief = str(active_org.get("active_belief"))
    source = pick("source", "")
    model_id = pick("model_id", "")

    spatial_raw = raw.get("spatial")
    spatial = dict(spatial_raw) if isinstance(spatial_raw, Mapping) else {}
    spatial_orgs_raw = spatial.get("organisms")
    spatial_orgs: dict[str, dict[str, Any]] = {}
    if isinstance(spatial_orgs_raw, Mapping):
        for key, value in spatial_orgs_raw.items():
            spatial_orgs[str(key)] = dict(value) if isinstance(value, Mapping) else {}
    for organism_id in _TRIBE_IDS:
        entry = spatial_orgs.setdefault(organism_id, {})
        org = organisms.get(organism_id, {})
        if not entry.get("intent") and org.get("intent"):
            entry["intent"] = str(org["intent"])
        entry.setdefault("intent", "SWARMALATOR_ORBIT")
        entry["in_hearth"] = bool(entry.get("in_hearth", org.get("in_hearth", False)))
        entry["heard_last_decree"] = bool(
            entry.get("heard_last_decree", org.get("heard_last_decree", False))
        )
        if not isinstance(entry.get("peer_reputation"), Mapping):
            raw_rep = org.get("peer_reputation")
            entry["peer_reputation"] = (
                dict(raw_rep) if isinstance(raw_rep, Mapping) else {}
            )
        if not isinstance(entry.get("pos"), (list, tuple)) or len(entry["pos"]) != 2:
            pos = org.get("pos")
            if not isinstance(pos, (list, tuple)) or len(pos) != 2:
                pos = [
                    _safe_float(org.get("x"), 0.0),
                    _safe_float(org.get("y"), 0.0),
                ]
            entry["pos"] = [_safe_float(pos[0], 0.0), _safe_float(pos[1], 0.0)]
        entry["pos"] = [
            round(_safe_float(entry["pos"][0], 0.0), 4),
            round(_safe_float(entry["pos"][1], 0.0), 4),
        ]
        org.setdefault("x", entry["pos"][0])
        org.setdefault("y", entry["pos"][1])
        org.setdefault("intent", entry["intent"])
        org.setdefault("in_hearth", entry["in_hearth"])
        org.setdefault("heard_last_decree", entry["heard_last_decree"])
        if not isinstance(org.get("peer_reputation"), Mapping):
            org["peer_reputation"] = dict(entry["peer_reputation"])

    nodes_raw = spatial.get("nodes")
    nodes: dict[str, dict[str, Any]] = {}
    if isinstance(nodes_raw, Mapping):
        for key, value in nodes_raw.items():
            nodes[str(key)] = dict(value) if isinstance(value, Mapping) else {}
    if not nodes:
        for node_id, x, y in _SPATIAL_NODE_LAYOUT:
            nodes[node_id] = {
                "energy": 0.85,
                "harvest_yield": 0.22,
                "max_energy": 1.0,
                "node_id": node_id,
                "regen_rate": 0.035,
                "x": x,
                "y": y,
            }
    spatial.setdefault(
        "hearth",
        {"radius": _SPATIAL_HEARTH_RADIUS, "x": 0.0, "y": 0.0},
    )
    spatial["nodes"] = nodes
    spatial["organisms"] = spatial_orgs
    spatial["player_pos"] = _point2(
        spatial.get("player_pos", raw.get("player_pos")), _SPATIAL_PLAYER_DEFAULT
    )
    spatial["player_gift_status"] = str(
        spatial.get("player_gift_status")
        or raw.get("player_gift_status")
        or "none"
    )
    spatial["active"] = bool(
        spatial.get("active", spatial.get("spatial_mode", raw.get("spatial_mode", False)))
    )
    spatial["spatial_mode"] = bool(
        spatial.get("spatial_mode", spatial.get("active", False))
    )

    decree_raw = raw.get("decree")
    decree = dict(decree_raw) if isinstance(decree_raw, Mapping) else {}
    decree.setdefault("glyph", "")
    decree.setdefault("cbf_proof", "")
    decree.setdefault("cbf_reason", "")
    decree.setdefault("legacy_action", "")
    decree.setdefault("params", {})
    heard_raw = decree.get("heard_by")
    decree["heard_by"] = (
        [str(item) for item in heard_raw]
        if isinstance(heard_raw, (list, tuple))
        else []
    )
    issuer_raw = decree.get("issuer_pos")
    if isinstance(issuer_raw, (list, tuple)) and len(issuer_raw) == 2:
        decree["issuer_pos"] = [
            round(_safe_float(issuer_raw[0], 0.0), 4),
            round(_safe_float(issuer_raw[1], 0.0), 4),
        ]
    elif active in spatial_orgs:
        decree["issuer_pos"] = list(spatial_orgs[active]["pos"])
    else:
        decree.setdefault("issuer_pos", None)

    kula_raw = raw.get("kula")
    kula = dict(kula_raw) if isinstance(kula_raw, Mapping) else {}
    if not isinstance(kula.get("balances"), Mapping):
        kula["balances"] = {}
    kula["balances"] = {
        str(actor): round(_safe_float(value, 0.0), 4)
        for actor, value in kula["balances"].items()
    }
    kula.setdefault(
        "total",
        round(sum(_safe_float(v, 0.0) for v in kula["balances"].values()), 4),
    )
    kula.setdefault("demurrage_events", [])

    normalized = dict(raw)
    normalized.update(
        {
            "active_broker": active or None,
            "belief_update": belief,
            "decree": decree,
            "gate": gate,
            "is_tribal": True,
            "kula": kula,
            "line": line,
            "model_id": model_id,
            "organisms": organisms,
            "order_param_R": round(_safe_float(raw.get("order_param_R"), 0.0), 4),
            "player_gift_status": str(
                raw.get("player_gift_status")
                or spatial.get("player_gift_status")
                or "none"
            ),
            "preempted_by_seat6": bool(raw.get("preempted_by_seat6", False)),
            "seat6_audit_active": bool(raw.get("seat6_audit_active", False)),
            "source": source,
            "spatial": spatial,
            "spatial_mode": bool(
                raw.get("spatial_mode", spatial.get("active", False))
            ),
        }
    )
    return normalized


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
            "tribe_sent": 0,
            "tribe_failed": 0,
            "last_error": "",
        }
        self._tribe_turn = 0
        self._tribe_state: dict[str, Any] | None = None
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

    def ask_tribe(
        self,
        context: Mapping[str, Any] | None,
        player_action: str,
        *,
        spatial_mode: bool = False,
        player_pos: list[float] | tuple[float, float] | None = None,
        kula_gift_to: str | None = None,
        kula_gift_amount: float = 0.0,
    ) -> None:
        """Queue one spatial tribal step on the latest-wins bridge outbox."""
        payload: dict[str, Any] = {
            "context": dict(context or {}),
            "kula_gift_amount": _safe_float(kula_gift_amount, 0.0),
            "kula_gift_to": (
                str(kula_gift_to) if kula_gift_to is not None else None
            ),
            "player_action": str(player_action or ""),
            "spatial_mode": bool(spatial_mode),
            "student_id": self.student_id,
        }
        if player_pos is not None:
            payload["player_pos"] = _point2(player_pos, _SPATIAL_PLAYER_DEFAULT)
        if self.mock_mode:
            reply = self._mock_tribe_step(payload)
            with self._lock:
                self._inbox.append(_normalize_tribe_reply(reply))
            return
        with self._lock:
            kept = [item for item in self._outbox if item[0] != "tribe"]
            while len(kept) >= MAX_QUEUE:
                kept.pop(0)
            kept.append(("tribe", payload))
            self._outbox = deque(kept)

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

    def step_tribe(
        self,
        context: Mapping[str, Any] | None = None,
        player_action: str = "",
        kula_gift_to: str | None = None,
        kula_gift_amount: float = 0.0,
        student_id: str | None = None,
    ) -> dict[str, Any]:
        """Synchronous helper for one shared 3-organism tribal tick."""
        target_student = str(student_id or self.student_id)
        payload = {
            "context": dict(context or {}),
            "kula_gift_amount": _safe_float(kula_gift_amount, 0.0),
            "kula_gift_to": kula_gift_to,
            "player_action": str(player_action or ""),
            "student_id": target_student,
        }
        if self.mock_mode:
            return self._mock_tribe_step(payload)
        try:
            reply = self.transport(
                self.server_url + "/api/tribe/step", payload, self.timeout_s
            )
            if isinstance(reply, Mapping):
                return dict(reply)
        except Exception:
            pass
        return self._mock_tribe_step(payload)

    def tribe_state(self, student_id: str | None = None) -> dict[str, Any]:
        """Fetch the shared tribal state (deterministic offline mock fallback)."""
        target_student = str(student_id or self.student_id)
        if self.mock_mode:
            if self._tribe_state is not None:
                return dict(self._tribe_state)
            return self._initial_mock_tribe_state(self.student_id)
        try:
            reply = self.transport(
                self.server_url + "/api/tribe/state",
                {"student_id": target_student},
                self.timeout_s,
            )
            if isinstance(reply, Mapping):
                return dict(reply)
        except Exception:
            pass
        url = "%s/api/tribe/state?student_id=%s" % (
            self.server_url,
            urllib.parse.quote(target_student),
        )
        try:
            request = urllib.request.Request(
                url, headers={"Accept": "application/json"}, method="GET"
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=self.timeout_s) as response:
                decoded = json.loads(response.read().decode("utf-8", "replace"))
            if isinstance(decoded, dict):
                return decoded
        except Exception:
            pass
        return self._initial_mock_tribe_state(target_student)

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
            paths = {
                "event": "/api/game/event",
                "npc": "/api/game/npc",
                "tribe": "/api/tribe/step",
            }
            path = paths.get(kind, "/api/game/npc")
            try:
                reply = self.transport(self.server_url + path, payload, self.timeout_s)
            except Exception as exc:  # offline harness must never crash the game
                with self._lock:
                    failure_key = {
                        "event": "events_failed",
                        "npc": "npc_failed",
                        "tribe": "tribe_failed",
                    }.get(kind, "npc_failed")
                    self._stats[failure_key] += 1
                    self._stats["last_error"] = "%s: %s" % (type(exc).__name__, exc)
                    if kind == "tribe":
                        self._inbox.append(
                            _normalize_tribe_reply(
                                {
                                    "active_broker": None,
                                    "belief_update": "",
                                    "gate": "OFFLINE_FALLBACK",
                                    "line": "",
                                    "model_id": "offline-director",
                                    "source": "offline",
                                }
                            )
                        )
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
            if kind == "tribe":
                self._stats["tribe_sent"] += 1
                self._inbox.append(_normalize_tribe_reply(reply))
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

    # -- deterministic mock tribal circle --------------------------------
    def _initial_mock_tribe_state(self, student_id: str) -> dict[str, Any]:
        balances = {
            "player": 3.0,
            "harbor_keeper": 3.0,
            "tide_weaver": 3.0,
            "seat6_trickster": 3.0,
            "world_commons": 0.0,
        }
        organisms: dict[str, Any] = {}
        for organism_id in _TRIBE_IDS:
            node = {
                "active_belief": "",
                "expected_delta": {},
                "fallow_locked": False,
                "heat": 0.5,
                "last_action": "",
                "last_mood": "",
                "last_peer_decree": None,
                "peer_decree": None,
                "reserves": 0.5,
                "ticks_since_action": 0,
            }
            organisms[organism_id] = {
                "active_belief": "",
                "allowed_actions": list(DEFAULT_ALLOWED_ACTIONS),
                "drifted_dims": [],
                "expected_delta": {},
                "fallow_locked": False,
                "heat": 0.5,
                "jepa": {
                    "drifted_dims": [],
                    "last_hypothesis_verdict": "NONE",
                    "regime": "",
                    "surprise_l2": 0.0,
                },
                "kipu": {
                    "fallow_locked": False,
                    "heat": 0.5,
                    "posture": "NOMINAL",
                    "reserves": 0.5,
                    "tick": 0,
                },
                "learned_priors": [],
                "organism_id": organism_id,
                "peer_decree": None,
                "regime": "",
                "reserves": 0.5,
                "role": _TRIBE_ROLES[organism_id],
                "self_node": node,
                "surprise_l2": 0.0,
                "was_broker": False,
            }
        return {
            "active_broker": None,
            "kula": {
                "balances": balances,
                "demurrage_events": [],
                "hoard_share": {"actor": "player", "share": 0.25},
                "total": 12.0,
            },
            "ok": True,
            "order_param_R": 0.2516,
            "organisms": organisms,
            "preempted_by_seat6": False,
            "recent_decrees": [],
            "seat6_audit_active": False,
            "student_id": student_id,
        }

    def _mock_tribe_organisms(
        self,
        active: str,
        fallow: bool,
        wobble: float,
        turn: int,
        recent: list[dict[str, Any]],
        legacy: str,
    ) -> dict[str, Any]:
        organisms: dict[str, Any] = {}
        for organism_id in _TRIBE_IDS:
            is_broker = organism_id == active
            heat = round(
                min(
                    1.0,
                    max(
                        0.0,
                        0.5
                        + 0.02 * turn
                        + (0.02 if organism_id == "seat6_trickster" else 0.0)
                        + (0.05 if wobble >= 0.6 else 0.0),
                    ),
                ),
                4,
            )
            reserves = round(
                max(
                    0.0,
                    min(
                        1.0,
                        0.5
                        - 0.01 * turn
                        + (0.03 if organism_id == "tide_weaver" else 0.0),
                    ),
                ),
                4,
            )
            peer = next(
                (item for item in reversed(recent) if item["issuer"] != organism_id),
                None,
            )
            surprise = round(
                abs(heat - 0.5) + abs(reserves - 0.5) + 0.05 * turn, 4
            )
            regime = (
                "FALLOW_GLIDE"
                if fallow
                else ("OVERPEDAL_SPIRAL" if heat >= 0.7 else "CRUISING_FLOW")
            )
            expected = {"heat": "down" if heat >= 0.6 else "stable"}
            node = {
                "active_belief": "mock %s"
                % ("broker" if is_broker else "autonomic"),
                "expected_delta": expected,
                "fallow_locked": fallow,
                "heat": heat,
                "last_action": legacy if is_broker else "CHEER",
                "last_mood": "calm" if fallow else "steady",
                "last_peer_decree": peer,
                "peer_decree": peer,
                "reserves": reserves,
                "ticks_since_action": 0 if is_broker else 1,
            }
            organisms[organism_id] = {
                "active_belief": node["active_belief"],
                "allowed_actions": list(DEFAULT_ALLOWED_ACTIONS),
                "drifted_dims": ["heat"] if surprise > 0.25 else [],
                "expected_delta": expected,
                "fallow_locked": fallow,
                "heat": heat,
                "jepa": {
                    "drifted_dims": ["heat"] if surprise > 0.25 else [],
                    "last_hypothesis_verdict": "NONE",
                    "regime": regime,
                    "surprise_l2": surprise,
                },
                "kipu": {
                    "fallow_locked": fallow,
                    "heat": heat,
                    "posture": "FALLOW_LOCK" if fallow else "NOMINAL",
                    "reserves": reserves,
                    "tick": turn,
                },
                "learned_priors": [],
                "organism_id": organism_id,
                "peer_decree": peer,
                "regime": regime,
                "reserves": reserves,
                "role": _TRIBE_ROLES[organism_id],
                "self_node": node,
                "surprise_l2": surprise,
                "was_broker": is_broker,
            }
        return organisms

    def _mock_tribe_step(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._tribe_turn += 1
            turn = self._tribe_turn
            student_id = str(payload.get("student_id", self.student_id))
            previous = (
                self._tribe_state
                if self._tribe_state is not None
                else self._initial_mock_tribe_state(student_id)
            )
            balances = {
                actor: float(previous["kula"]["balances"].get(actor, 0.0))
                for actor in _TRIBE_ACTORS
            }
            context = dict(payload.get("context") or {})
            wobble = _safe_float(context.get("wobble"), 0.0)
            fallow = bool(context.get("fallow_locked"))
            spatial_active = bool(
                payload.get("spatial_mode") or payload.get("player_pos") is not None
            )
            player_pos = _point2(payload.get("player_pos"), _SPATIAL_PLAYER_DEFAULT)
            radius = math.hypot(player_pos[0], player_pos[1])
            if radius > _SPATIAL_ARENA_RADIUS:
                scale = _SPATIAL_ARENA_RADIUS / radius
                player_pos = [
                    round(player_pos[0] * scale, 4),
                    round(player_pos[1] * scale, 4),
                ]
            positions = _mock_organism_positions(turn)
            gift_to = payload.get("kula_gift_to")
            gift_amount = _safe_float(payload.get("kula_gift_amount"), 0.0)
            gift_actual = 0.0
            player_gift_status = "none"
            if gift_to in balances and gift_to != "player" and gift_amount > 0.0:
                blocked = False
                if spatial_active and gift_to in positions:
                    target_pos = positions[gift_to]
                    if math.hypot(
                        player_pos[0] - target_pos[0],
                        player_pos[1] - target_pos[1],
                    ) > _SPATIAL_HANDOFF_RADIUS:
                        blocked = True
                        player_gift_status = "out_of_handoff_range"
                if not blocked:
                    actual = min(gift_amount, balances["player"])
                    if actual > 0.0:
                        balances["player"] = round(balances["player"] - actual, 4)
                        balances[gift_to] = round(balances[gift_to] + actual, 4)
                        gift_actual = actual
                        player_gift_status = "delivered"
            demurrage: list[dict[str, Any]] = []
            for actor in _TRIBE_IDS + ("player",):
                if balances[actor] <= 4.0:
                    continue
                amount = round((balances[actor] - 4.0) * 0.15, 4)
                if amount <= 0.0:
                    continue
                receiver = min(
                    (name for name in _TRIBE_ACTORS if name != actor),
                    key=lambda name: (
                        balances[name],
                        0 if name == "world_commons" else 1,
                        _TRIBE_ACTORS.index(name),
                    ),
                )
                balances[actor] = round(balances[actor] - amount, 4)
                balances[receiver] = round(balances[receiver] + amount, 4)
                demurrage.append(
                    {
                        "amount": amount,
                        "from": actor,
                        "kind": "demurrage",
                        "to": receiver,
                    }
                )
            circulating = sum(
                balances[actor]
                for actor in _TRIBE_ACTORS
                if actor != "world_commons"
            )
            top_actor = max(
                ("player",) + _TRIBE_IDS,
                key=lambda name: (balances[name], -_TRIBE_ACTORS.index(name)),
            )
            top_share = (
                round(balances[top_actor] / circulating, 4)
                if circulating > 0.0
                else 0.0
            )
            seat6_audit = bool(top_share >= 0.60)
            if seat6_audit:
                active = "seat6_trickster"
                preempted = True
            else:
                active = _TRIBE_IDS[(turn - 1) % len(_TRIBE_IDS)]
                preempted = False
            if fallow:
                glyph, legacy, proof = "FALLOW_HUSH", "FALLOW_BREEZE", "CLAMPED"
                scope, role = "world.hush", "FALLOW_GUARD"
            else:
                glyph = _TRIBE_GLYPH[active]
                legacy = _TRIBE_LEGACY[active]
                proof = "PASS"
                scope = _TRIBE_SCOPE[active]
                role = _TRIBE_ROLES[active]
            coupling = (
                0.0
                if fallow
                else (
                    0.35
                    if active == "harbor_keeper"
                    else (-0.65 if active == "seat6_trickster" else 0.25)
                )
            )
            decree = {
                "cbf_proof": proof,
                "cbf_reason": (
                    "fallow_locked forces FALLOW_HUSH"
                    if fallow
                    else (
                        "seat6_negative_coupling"
                        if active == "seat6_trickster"
                        else ""
                    )
                ),
                "glyph": glyph,
                "issuer": active,
                "legacy_action": legacy,
                "params": {
                    "coupling": coupling,
                    "intensity": 0.5,
                    "kula_delta": 0.0,
                },
                "scope": scope,
                "seq": turn,
                "shamanic_role": role,
                "target": "player",
            }
            recent = list(previous.get("recent_decrees") or [])[-7:] + [decree]
            organisms = self._mock_tribe_organisms(
                active, fallow, wobble, turn, recent, legacy
            )
            previous_spatial = previous.get("spatial") if isinstance(previous, Mapping) else None
            previous_spatial_orgs = (
                previous_spatial.get("organisms")
                if isinstance(previous_spatial, Mapping)
                else None
            ) or {}
            peer_reps: dict[str, dict[str, float]] = {}
            for organism_id in _TRIBE_IDS:
                prev_spatial_org = previous_spatial_orgs.get(organism_id)
                raw_rep = (
                    prev_spatial_org.get("peer_reputation")
                    if isinstance(prev_spatial_org, Mapping)
                    else None
                )
                if not isinstance(raw_rep, Mapping):
                    raw_rep = organisms.get(organism_id, {}).get("peer_reputation")
                rep: dict[str, float] = {}
                for peer in ("player",) + _TRIBE_IDS:
                    if peer == organism_id:
                        continue
                    initial = raw_rep.get(peer) if isinstance(raw_rep, Mapping) else 0.5
                    rep[peer] = round(_clamp(_safe_float(initial, 0.5), 0.0, 1.0), 4)
                peer_reps[organism_id] = rep
            if player_gift_status == "delivered" and gift_to in peer_reps:
                peer_reps[gift_to]["player"] = round(
                    min(1.0, peer_reps[gift_to]["player"] + 0.12), 4
                )
            for organism_id in _TRIBE_IDS:
                pos = positions[organism_id]
                organisms[organism_id]["x"] = pos[0]
                organisms[organism_id]["y"] = pos[1]
                organisms[organism_id]["intent"] = "SWARMALATOR_ORBIT"
                organisms[organism_id]["peer_reputation"] = dict(peer_reps[organism_id])
                organisms[organism_id]["heard_last_decree"] = False
                organisms[organism_id]["in_hearth"] = bool(
                    math.hypot(pos[0], pos[1]) <= _SPATIAL_HEARTH_RADIUS
                )
            issuer_pos = positions[active]
            heard_by = [
                organism_id
                for organism_id in _TRIBE_IDS
                if organism_id != active
                and math.hypot(
                    issuer_pos[0] - positions[organism_id][0],
                    issuer_pos[1] - positions[organism_id][1],
                ) <= _SPATIAL_HEARING_RADIUS
            ]
            for organism_id in heard_by:
                organisms[organism_id]["heard_last_decree"] = True
            decree["issuer_pos"] = [issuer_pos[0], issuer_pos[1]]
            decree["heard_by"] = list(heard_by)
            node_energies = _mock_node_energies(turn)
            spatial_nodes: dict[str, dict[str, Any]] = {}
            for node_id, x, y in _SPATIAL_NODE_LAYOUT:
                spatial_nodes[node_id] = {
                    "energy": node_energies[node_id],
                    "harvest_yield": 0.22,
                    "max_energy": 1.0,
                    "node_id": node_id,
                    "regen_rate": 0.035,
                    "x": x,
                    "y": y,
                }
            spatial_organisms = {
                organism_id: {
                    "heard_last_decree": organism_id in heard_by,
                    "in_hearth": organisms[organism_id]["in_hearth"],
                    "intent": organisms[organism_id]["intent"],
                    "peer_reputation": dict(peer_reps[organism_id]),
                    "pos": list(positions[organism_id]),
                }
                for organism_id in _TRIBE_IDS
            }
            spatial = {
                "active": spatial_active,
                "arena_radius": _SPATIAL_ARENA_RADIUS,
                "handoff_radius": _SPATIAL_HANDOFF_RADIUS,
                "harvest_radius": 1.6,
                "hearing_radius": _SPATIAL_HEARING_RADIUS,
                "hearth": {
                    "radius": _SPATIAL_HEARTH_RADIUS,
                    "x": 0.0,
                    "y": 0.0,
                },
                "nodes": spatial_nodes,
                "organisms": spatial_organisms,
                "player_gift_status": player_gift_status,
                "player_pos": list(player_pos),
                "spatial_mode": spatial_active,
            }
            line = _MOCK_CLEARING_LINES[(turn - 1) % len(_MOCK_CLEARING_LINES)]
            belief_update = "Mock turn %d: %s heard by %d." % (
                turn,
                glyph,
                len(heard_by),
            )
            if fallow:
                line = "The clearing rests in mock fallow."
            snapshot = {
                "active_broker": active,
                "belief_update": belief_update,
                "decree": decree,
                "gate": "MOCK",
                "line": line,
                "model_id": "mock-director",
                "player_gift_status": player_gift_status,
                "settled_demurrage_events": demurrage,
                "source": "mock",
                "spatial": spatial,
                "spatial_mode": spatial_active,
                "kula_gift": {
                    "amount": gift_actual,
                    "from": "player",
                    "status": player_gift_status,
                    "to": gift_to,
                },
                "kula": {
                    "balances": {
                        actor: round(balances[actor], 4) for actor in _TRIBE_ACTORS
                    },
                    "demurrage_events": demurrage,
                    "hoard_share": {"actor": top_actor, "share": top_share},
                    "total": round(sum(balances.values()), 4),
                },
                "ok": True,
                "order_param_R": round(max(0.05, 0.72 - 0.04 * turn), 4),
                "organisms": organisms,
                "preempted_by_seat6": preempted,
                "recent_decrees": recent,
                "seat6_audit_active": seat6_audit,
                "student_id": student_id,
            }
            self._tribe_state = snapshot
            return snapshot


__all__ = [
    "DEFAULT_ALLOWED_ACTIONS",
    "GameBridge",
    "GameBridgeError",
    "loopback_url_ok",
    "sanitize_self_node",
    "urllib_transport",
]

