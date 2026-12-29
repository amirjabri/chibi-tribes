"""UPBGE 0.50 Python Component: 2.5D Spatial Tribal Clearing.

Two layers, like the pelican demo:

* :class:`ClearingSimState` — pure Python 60 Hz steering, gift targeting,
  tribal reconciliation, smoothing, beacons, node energy and the 4-line HUD.
  It has no ``bpy``/``bge`` dependency and is exercised by the unit tests.
* :class:`ClearingRuntime` / :class:`ClearingTelemetryComponent` — the thin
  ``bge``/``blf``/MATERIAL adapter. Material colours and emission are updated
  strictly through ``bpy.data.materials[...]``; lighting through
  ``bpy.data.lights["HearthLight"]``; lite viewport settings through
  ``bpy.context.scene``.

Controls: WASD / arrow keys walk, ``G`` gifts the nearest organism.
"""

from __future__ import annotations

import math
import os
import sys
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

try:  # only present inside the UPBGE player; absent in --background and CPython
    import bge
except ImportError:  # pragma: no cover - exercised by every non-game import
    bge = None


def _ensure_sdk_on_path() -> None:
    candidates: list[str] = []
    env_src = os.environ.get("EDU_COMMONS_SRC")
    if env_src:
        candidates.append(env_src)
    here = Path(__file__).resolve()
    if len(here.parents) >= 2:
        candidates.append(str(here.parents[1] / "src"))
    if len(here.parents) >= 4:
        candidates.append(str(here.parents[3]))
    for candidate in candidates:
        if candidate and candidate not in sys.path and Path(candidate).is_dir():
            sys.path.insert(0, candidate)


_ensure_sdk_on_path()

from edu_sdk import DEFAULT_TIMEOUT_S, GameBridge  # noqa: E402

ARENA_RADIUS = 10.0
HANDOFF_RADIUS = 3.5
HEARING_RADIUS = 6.5
HEARTH_RADIUS = 2.6
PLAYER_MAX_SPEED = 4.2
PLAYER_START = (0.0, -2.2)
PLAYER_Z = 0.55
ORGANISM_Z = 0.65
BEACON_Z = 2.1
HEARING_RING_Z = 0.06
MAX_HUD_LINE = 68
CLEARING_DEFAULT_TIMEOUT_S = 20.0
DEFAULT_POLL_INTERVAL_S = 1.5

ORGANISM_IDS = ("harbor_keeper", "tide_weaver", "seat6_trickster")
ORGANISM_SHORT = {
    "harbor_keeper": "HAR",
    "tide_weaver": "TID",
    "seat6_trickster": "S6",
}
SPAWN_POSITIONS = {
    "harbor_keeper": (2.2, 0.0),
    "tide_weaver": (-1.6, 1.6),
    "seat6_trickster": (-1.6, -1.6),
}
NODE_LAYOUT = (
    ("node_N", 0.0, 6.5),
    ("node_S", 0.0, -6.5),
    ("node_E", 6.5, 0.0),
    ("node_W", -6.5, 0.0),
)

GLYPH_BEACON_COLORS: dict[str, tuple[float, float, float]] = {
    "FLOW_TAILWIND": (0.38, 0.85, 0.98),
    "CROSSWIND_GUST": (0.38, 0.85, 0.98),
    "PACE_CHEER": (0.38, 0.85, 0.98),
    "KULA_OFFER": (1.00, 0.84, 0.36),
    "KULA_CIRCULATE": (1.00, 0.84, 0.36),
    "TIDE_DROP": (1.00, 0.84, 0.36),
    "SEAT6_DAMP": (0.92, 0.35, 0.98),
    "KINTSUGI_MEND": (0.92, 0.35, 0.98),
    "FALLOW_HUSH": (0.50, 0.72, 1.00),
}

_GATE_TAGS = {
    "PASS": "PASS",
    "MOCK": "MOCK",
    "WAIT": "WAIT",
    "OFFLINE_FALLBACK": "FALLBACK",
    "UNPARSEABLE_REPLY": "UNREADABLE",
    "CLAMPED": "CLAMPED",
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def _clamp01(value: float) -> float:
    return _clamp(value, 0.0, 1.0)


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float(default)
    return number if math.isfinite(number) else float(default)


def _state_get(state: Any, name: str, default: Any = None) -> Any:
    if isinstance(state, Mapping):
        return state.get(name, default)
    return getattr(state, name, default)


def _clip_line(text: Any, limit: int = MAX_HUD_LINE) -> str:
    value = str(text if text is not None else "")
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"


def _gate_tag(gate: Any) -> str:
    name = str(gate or "WAIT").strip().upper()
    if name in _GATE_TAGS:
        return _GATE_TAGS[name]
    return name[:12] or "WAIT"


def _gift_tag(state: Any) -> str:
    value = _state_get(state, "gift_tag", "")
    if callable(value):
        value = value()
    if value:
        return str(value)
    pending = _state_get(state, "pending_kula_gift_to", None)
    if pending:
        code = ORGANISM_SHORT.get(str(pending), str(pending)[:3].upper())
        amount = _safe_float(_state_get(state, "pending_kula_gift_amount", 0.0), 0.0)
        return "%s %.1f" % (code, amount)
    status = str(_state_get(state, "player_gift_status", "none") or "none")
    if status == "delivered":
        return "DELIVERED"
    if status == "out_of_handoff_range":
        return "TOO FAR"
    if status not in ("", "none"):
        return status.upper()[:16]
    balances = _state_get(state, "kula_balances", {}) or {}
    player_balance = (
        _safe_float(balances.get("player", 0.0), 0.0)
        if isinstance(balances, Mapping)
        else 0.0
    )
    if player_balance < 0.5:
        return "LOW"
    return "READY"


def compute_hearth_light(
    state: Any, elapsed_s: float
) -> tuple[tuple[float, float, float], float]:
    """Return ``(colour_rgb, energy)`` for the clearing's HearthLight."""
    organisms = _state_get(state, "organisms", {}) or {}
    fallow_flags: list[bool] = []
    for organism_id in ORGANISM_IDS:
        item = (
            organisms.get(organism_id)
            if isinstance(organisms, Mapping)
            else getattr(organisms, organism_id, None)
        )
        fallow_flags.append(
            bool(_state_get(item, "fallow_locked", False))
            if item is not None
            else False
        )
    if all(fallow_flags):
        return ((0.50, 0.72, 1.00), 18.0)
    if bool(_state_get(state, "seat6_audit_active", False)):
        return (
            (0.92, 0.35, 0.98),
            42.0 + 10.0 * math.sin(float(elapsed_s) * 6.0),
        )
    order = _clamp01(_safe_float(_state_get(state, "order_param_R", 0.0), 0.0))
    colour = (1.00, 0.68, 0.36)
    pulse = _clamp01(_safe_float(_state_get(state, "kula_pulse_timer", 0.0), 0.0))
    if pulse > 0.0:
        gold = (1.00, 0.84, 0.36)
        colour = (
            round(colour[0] + (gold[0] - colour[0]) * pulse, 4),
            round(colour[1] + (gold[1] - colour[1]) * pulse, 4),
            round(colour[2] + (gold[2] - colour[2]) * pulse, 4),
        )
    return (colour, round(24.0 + 26.0 * order, 4))


def format_clearing_hud(state: Any) -> list[str]:
    """Render the four compact HUD lines; every line is <= 68 characters."""
    balances = _state_get(state, "kula_balances", {}) or {}

    def balance(actor: str) -> float:
        if isinstance(balances, Mapping):
            return _safe_float(balances.get(actor, 0.0), 0.0)
        return _safe_float(getattr(balances, actor, 0.0), 0.0)

    order = _clamp01(_safe_float(_state_get(state, "order_param_R", 0.0), 0.0))
    line1 = (
        "R=%.2f | KULA P:%.1f H:%.1f T:%.1f S:%.1f | [G] %s"
        % (
            order,
            balance("player"),
            balance("harbor_keeper"),
            balance("tide_weaver"),
            balance("seat6_trickster"),
            _gift_tag(state),
        )
    )
    broker = str(_state_get(state, "active_broker", "") or "")
    broker_short = ORGANISM_SHORT.get(broker, broker[:3].upper() if broker else "---")
    broker_tag = broker_short + (
        "*" if bool(_state_get(state, "preempted_by_seat6", False)) else ""
    )
    glyph = str(_state_get(state, "last_glyph", "") or "NONE")
    gate_tag = _gate_tag(_state_get(state, "last_gate", "WAIT"))
    heard = _state_get(state, "last_heard_by", []) or []
    heard_tags = [
        ORGANISM_SHORT.get(str(item), str(item)[:3].upper())
        for item in heard
        if str(item)
    ]
    heard_short = ",".join(heard_tags) if heard_tags else "-"
    audit = " AUDIT!" if bool(_state_get(state, "seat6_audit_active", False)) else ""
    line2 = "SPK[%s] %s | %s | H:%s%s" % (
        broker_tag,
        glyph,
        gate_tag,
        heard_short,
        audit,
    )
    line3 = "SAY: %s" % (_state_get(state, "last_line", "") or "")
    line4 = "BEL: %s" % (_state_get(state, "last_belief_update", "") or "")
    return [_clip_line(line) for line in (line1, line2, line3, line4)]


@dataclass
class OrganismVisualState:
    """Smoothed visual + authoritative state for one organism."""

    organism_id: str
    x: float = 0.0
    y: float = 0.0
    target_x: float = 0.0
    target_y: float = 0.0
    intent: str = "SWARMALATOR_ORBIT"
    reserves: float = 0.5
    heat: float = 0.5
    fallow_locked: bool = False
    in_hearth: bool = False
    heard_last_decree: bool = False
    peer_reputation: dict[str, float] = field(default_factory=dict)
    beacon_timer: float = 0.0
    beacon_glyph: str = ""
    heard_pulse_timer: float = 0.0

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def to_dict(self) -> dict[str, Any]:
        return {
            "beacon_glyph": self.beacon_glyph,
            "beacon_timer": round(self.beacon_timer, 4),
            "fallow_locked": bool(self.fallow_locked),
            "heard_last_decree": bool(self.heard_last_decree),
            "heard_pulse_timer": round(self.heard_pulse_timer, 4),
            "heat": round(self.heat, 4),
            "in_hearth": bool(self.in_hearth),
            "intent": self.intent,
            "peer_reputation": dict(self.peer_reputation),
            "pos": [round(self.x, 4), round(self.y, 4)],
            "reserves": round(self.reserves, 4),
            "target_pos": [round(self.target_x, 4), round(self.target_y, 4)],
        }


@dataclass
class NodeVisualState:
    """Smoothed visual energy for one resource node."""

    node_id: str
    x: float = 0.0
    y: float = 0.0
    energy: float = 0.85
    target_energy: float = 0.85

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def to_dict(self) -> dict[str, Any]:
        return {
            "energy": round(self.energy, 4),
            "node_id": self.node_id,
            "target_energy": round(self.target_energy, 4),
            "x": self.x,
            "y": self.y,
        }


def _initial_kula_balances() -> dict[str, float]:
    return {
        "harbor_keeper": 3.0,
        "player": 3.0,
        "seat6_trickster": 3.0,
        "tide_weaver": 3.0,
        "world_commons": 0.0,
    }


def _initial_organism_states() -> dict[str, OrganismVisualState]:
    states: dict[str, OrganismVisualState] = {}
    for organism_id in ORGANISM_IDS:
        x, y = SPAWN_POSITIONS[organism_id]
        reputation = {
            peer: 0.5
            for peer in ("player",) + ORGANISM_IDS
            if peer != organism_id
        }
        states[organism_id] = OrganismVisualState(
            organism_id=organism_id,
            x=x,
            y=y,
            target_x=x,
            target_y=y,
            peer_reputation=reputation,
        )
    return states


def _initial_node_states() -> dict[str, NodeVisualState]:
    return {
        node_id: NodeVisualState(node_id=node_id, x=x, y=y)
        for node_id, x, y in NODE_LAYOUT
    }


@dataclass
class ClearingSimState:
    """Pure-Python 60 Hz steering, reconciliation and HUD state."""

    bridge: Any = None
    student_id: str = "clearing_demo"
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_S
    mock_mode: bool = False

    player_x: float = PLAYER_START[0]
    player_y: float = PLAYER_START[1]
    speed: float = 0.0
    cadence: float = 0.0
    wobble: float = 0.0
    player_action: str = "idle"

    last_gate: str = "WAIT"
    last_source: str = ""
    last_model_id: str = ""
    last_line: str = "Walking into the clearing..."
    last_belief_update: str = "Awaiting first tribal turn."

    active_broker: str = ""
    last_glyph: str = "NONE"
    order_param_R: float = 0.0
    preempted_by_seat6: bool = False
    seat6_audit_active: bool = False
    last_heard_by: list[str] = field(default_factory=list)
    kula_balances: dict[str, float] = field(default_factory=_initial_kula_balances)
    player_gift_status: str = "none"
    last_decree: dict[str, Any] = field(default_factory=dict)
    last_kula_gift: dict[str, Any] = field(default_factory=dict)

    organisms: dict[str, OrganismVisualState] = field(
        default_factory=_initial_organism_states
    )
    nodes: dict[str, NodeVisualState] = field(default_factory=_initial_node_states)

    hearing_ring_pos: list[float] = field(
        default_factory=lambda: [0.0, 0.0]
    )
    hearing_ring_timer: float = 0.0
    kula_pulse_timer: float = 0.0
    pending_kula_gift_to: str | None = None
    pending_kula_gift_amount: float = 0.0
    gift_cooldown: float = 0.0
    poll_timer: float = 0.0
    elapsed_s: float = 0.0
    asks: int = 0

    def __post_init__(self) -> None:
        self.poll_interval_s = max(
            0.05, _safe_float(self.poll_interval_s, DEFAULT_POLL_INTERVAL_S)
        )
        self.kula_balances = {
            str(key): _safe_float(value, 0.0)
            for key, value in dict(self.kula_balances).items()
        }
        for key, value in _initial_kula_balances().items():
            self.kula_balances.setdefault(key, value)
        for organism_id in ORGANISM_IDS:
            if organism_id not in self.organisms:
                self.organisms[organism_id] = _initial_organism_states()[organism_id]
        for node_id, x, y in NODE_LAYOUT:
            if node_id not in self.nodes:
                self.nodes[node_id] = NodeVisualState(node_id=node_id, x=x, y=y)
        self.resource_nodes = self.nodes

    @property
    def last_player_gift_status(self) -> str:
        return self.player_gift_status

    @last_player_gift_status.setter
    def last_player_gift_status(self, value: str) -> None:
        self.player_gift_status = str(value or "none")

    @property
    def gift_tag(self) -> str:
        if self.pending_kula_gift_to:
            code = ORGANISM_SHORT.get(
                self.pending_kula_gift_to, self.pending_kula_gift_to[:3].upper()
            )
            return "%s %.1f" % (code, self.pending_kula_gift_amount)
        if self.player_gift_status == "delivered":
            return "DELIVERED"
        if self.player_gift_status == "out_of_handoff_range":
            return "TOO FAR"
        if self.player_gift_status not in ("", "none"):
            return self.player_gift_status.upper()[:16]
        if self.kula_balances.get("player", 0.0) < 0.5:
            return "LOW"
        return "READY"

    def hud_lines(self) -> list[str]:
        return format_clearing_hud(self)

    def _nearest_organism(self) -> str:
        return min(
            ORGANISM_IDS,
            key=lambda organism_id: (
                math.hypot(
                    self.organisms[organism_id].x - self.player_x,
                    self.organisms[organism_id].y - self.player_y,
                ),
                organism_id,
            ),
        )

    def apply_tribal_reply(self, reply: Mapping[str, Any]) -> None:
        """Reconcile one normalized tribal reply into visual and HUD state."""
        if not isinstance(reply, Mapping):
            return
        organisms_raw = reply.get("organisms")
        organisms = (
            {
                str(key): dict(value)
                for key, value in organisms_raw.items()
                if isinstance(value, Mapping)
            }
            if isinstance(organisms_raw, Mapping)
            else {}
        )
        spatial_raw = reply.get("spatial")
        spatial = dict(spatial_raw) if isinstance(spatial_raw, Mapping) else {}
        spatial_organisms_raw = spatial.get("organisms")
        spatial_organisms = (
            {
                str(key): dict(value)
                for key, value in spatial_organisms_raw.items()
                if isinstance(value, Mapping)
            }
            if isinstance(spatial_organisms_raw, Mapping)
            else {}
        )
        decree_raw = reply.get("decree")
        decree = dict(decree_raw) if isinstance(decree_raw, Mapping) else {}
        active = str(reply.get("active_broker") or self.active_broker or "")
        active_org = organisms.get(active, {})
        self.active_broker = active
        self.last_gate = str(reply.get("gate") or "OFFLINE_FALLBACK")
        self.last_source = str(reply.get("source") or "")
        self.last_model_id = str(reply.get("model_id") or "")
        self.last_line = str(reply.get("line") or "")
        self.last_belief_update = str(
            reply.get("belief_update") or active_org.get("active_belief") or ""
        )
        self.order_param_R = _clamp01(_safe_float(reply.get("order_param_R"), 0.0))
        self.preempted_by_seat6 = bool(reply.get("preempted_by_seat6", False))
        self.seat6_audit_active = bool(reply.get("seat6_audit_active", False))
        glyph = str(decree.get("glyph") or self.last_glyph or "NONE")
        self.last_glyph = glyph
        self.last_decree = decree
        heard_raw = decree.get("heard_by")
        heard_by = (
            [str(item) for item in heard_raw]
            if isinstance(heard_raw, (list, tuple))
            else []
        )
        self.last_heard_by = heard_by
        kula_raw = reply.get("kula")
        kula = dict(kula_raw) if isinstance(kula_raw, Mapping) else {}
        old_balances = dict(self.kula_balances)
        if isinstance(kula.get("balances"), Mapping):
            for actor, value in kula["balances"].items():
                self.kula_balances[str(actor)] = round(_safe_float(value, 0.0), 4)
        for actor, value in _initial_kula_balances().items():
            self.kula_balances.setdefault(actor, value)
        gift_raw = reply.get("kula_gift")
        if isinstance(gift_raw, Mapping):
            self.last_kula_gift = dict(gift_raw)
        self.player_gift_status = str(
            reply.get("player_gift_status")
            or spatial.get("player_gift_status")
            or (gift_raw.get("status") if isinstance(gift_raw, Mapping) else "")
            or "none"
        )
        positive_transfer = any(
            self.kula_balances.get(actor, 0.0)
            > old_balances.get(actor, 0.0) + 0.0001
            for actor in self.kula_balances
        )
        transfer_raw = reply.get("kula_transfer")
        transfer_amount = 0.0
        if isinstance(transfer_raw, Mapping):
            transfer_amount = _safe_float(transfer_raw.get("amount"), 0.0)
        elif isinstance(transfer_raw, (int, float)):
            transfer_amount = _safe_float(transfer_raw, 0.0)
        if isinstance(gift_raw, Mapping):
            transfer_amount = max(
                transfer_amount, _safe_float(gift_raw.get("amount"), 0.0)
            )
        demurrage = (
            reply.get("settled_demurrage_events")
            or kula.get("demurrage_events")
            or kula.get("demurrage")
            or []
        )
        if positive_transfer or transfer_amount > 0.0 or bool(demurrage):
            self.kula_pulse_timer = 1.0
        for organism_id in ORGANISM_IDS:
            visual = self.organisms[organism_id]
            raw_org = organisms.get(organism_id, {})
            raw_spatial = spatial_organisms.get(organism_id, {})
            pos = raw_spatial.get("pos")
            if not (isinstance(pos, (list, tuple)) and len(pos) == 2):
                pos = raw_org.get("pos")
            if not (isinstance(pos, (list, tuple)) and len(pos) == 2):
                if "x" in raw_org and "y" in raw_org:
                    pos = [raw_org.get("x"), raw_org.get("y")]
            if isinstance(pos, (list, tuple)) and len(pos) == 2:
                visual.target_x = round(_safe_float(pos[0], visual.target_x), 4)
                visual.target_y = round(_safe_float(pos[1], visual.target_y), 4)
            visual.intent = str(
                raw_spatial.get("intent")
                or raw_org.get("intent")
                or visual.intent
            )
            if "reserves" in raw_org:
                visual.reserves = _clamp01(
                    _safe_float(raw_org.get("reserves"), visual.reserves)
                )
            if "heat" in raw_org:
                visual.heat = _clamp01(_safe_float(raw_org.get("heat"), visual.heat))
            if "fallow_locked" in raw_org:
                visual.fallow_locked = bool(raw_org.get("fallow_locked"))
            if "in_hearth" in raw_spatial:
                visual.in_hearth = bool(raw_spatial.get("in_hearth"))
            elif "in_hearth" in raw_org:
                visual.in_hearth = bool(raw_org.get("in_hearth"))
            raw_rep = raw_spatial.get("peer_reputation")
            if not isinstance(raw_rep, Mapping):
                raw_rep = raw_org.get("peer_reputation")
            if isinstance(raw_rep, Mapping):
                visual.peer_reputation = {
                    str(peer): round(_clamp01(_safe_float(value, 0.5)), 4)
                    for peer, value in raw_rep.items()
                }
            visual.heard_last_decree = bool(
                organism_id in heard_by
                or bool(raw_spatial.get("heard_last_decree", False))
            )
            if organism_id == active:
                visual.beacon_timer = 1.8
                visual.beacon_glyph = glyph
            if organism_id in heard_by:
                visual.heard_pulse_timer = 1.2
        nodes_raw = spatial.get("nodes")
        if isinstance(nodes_raw, Mapping):
            for node_id, node in self.nodes.items():
                raw_node = nodes_raw.get(node_id)
                if isinstance(raw_node, Mapping) and "energy" in raw_node:
                    node.target_energy = _clamp01(
                        _safe_float(raw_node.get("energy"), node.target_energy)
                    )
        issuer_pos = decree.get("issuer_pos")
        if isinstance(issuer_pos, (list, tuple)) and len(issuer_pos) == 2:
            self.hearing_ring_pos = [
                round(_safe_float(issuer_pos[0], 0.0), 4),
                round(_safe_float(issuer_pos[1], 0.0), 4),
            ]
        elif active and active in self.organisms:
            visual = self.organisms[active]
            self.hearing_ring_pos = [visual.target_x, visual.target_y]
        self.hearing_ring_timer = 1.4

    def step_60hz(
        self,
        dt: float,
        move_x: float,
        move_y: float,
        gift_pressed: bool,
        bridge: Any = None,
    ) -> None:
        """Advance steering, gifts, reply reconciliation and the ask cadence."""
        dt = _clamp(_safe_float(dt, 1.0 / 60.0), 0.0, 0.25)
        mx = _safe_float(move_x, 0.0)
        my = _safe_float(move_y, 0.0)
        magnitude = math.hypot(mx, my)
        if magnitude > 1.0:
            mx /= magnitude
            my /= magnitude
            magnitude = 1.0
        if dt > 0.0 and magnitude > 1e-9:
            nx = self.player_x + mx * PLAYER_MAX_SPEED * dt
            ny = self.player_y + my * PLAYER_MAX_SPEED * dt
            radius = math.hypot(nx, ny)
            if radius > ARENA_RADIUS:
                scale = ARENA_RADIUS / radius
                nx *= scale
                ny *= scale
            self.player_x = round(nx, 4)
            self.player_y = round(ny, 4)
            self.speed = round(PLAYER_MAX_SPEED * magnitude, 4)
            self.cadence = round(self.speed / PLAYER_MAX_SPEED * 1.5, 4)
            self.wobble = round(min(1.0, 0.06 + 0.22 * abs(mx - my)), 4)
            self.player_action = (
                "cruising_steady" if self.speed >= 2.5 else "walking"
            )
        else:
            self.speed = 0.0
            self.cadence = 0.0
            self.wobble = 0.0
            self.player_action = "idle"

        self.gift_cooldown = max(0.0, self.gift_cooldown - dt)
        if (
            gift_pressed
            and self.gift_cooldown <= 0.0
            and self.kula_balances.get("player", 0.0) >= 0.5
        ):
            nearest = self._nearest_organism()
            self.pending_kula_gift_to = nearest
            self.pending_kula_gift_amount = 0.5
            self.gift_cooldown = 1.5

        active_bridge = bridge if bridge is not None else self.bridge
        if bridge is not None:
            self.bridge = bridge
        if active_bridge is not None:
            try:
                replies = active_bridge.poll()
            except Exception:
                replies = []
            for reply in replies or []:
                if not isinstance(reply, Mapping):
                    continue
                if (
                    reply.get("is_tribal")
                    or "active_broker" in reply
                    or "gate" in reply
                ):
                    self.apply_tribal_reply(reply)

        if dt > 0.0:
            alpha = 1.0 - math.exp(-6.0 * dt)
            for organism in self.organisms.values():
                organism.x = round(
                    organism.x + (organism.target_x - organism.x) * alpha, 6
                )
                organism.y = round(
                    organism.y + (organism.target_y - organism.y) * alpha, 6
                )
                organism.beacon_timer = max(0.0, organism.beacon_timer - dt)
                organism.heard_pulse_timer = max(
                    0.0, organism.heard_pulse_timer - dt
                )
            for node in self.nodes.values():
                node.energy = round(
                    node.energy + (node.target_energy - node.energy) * alpha, 6
                )
            self.hearing_ring_timer = max(0.0, self.hearing_ring_timer - dt)
            self.kula_pulse_timer = max(0.0, self.kula_pulse_timer - dt)
            self.elapsed_s = round(self.elapsed_s + dt, 6)

        self.poll_timer += dt
        if active_bridge is not None and self.poll_timer >= self.poll_interval_s:
            gift_to = self.pending_kula_gift_to
            gift_amount = self.pending_kula_gift_amount if gift_to else 0.0
            context = {
                "cadence": round(self.cadence, 3),
                "fallow_locked": bool(
                    any(org.fallow_locked for org in self.organisms.values())
                ),
                "speed": round(self.speed, 3),
                "wobble": round(self.wobble, 3),
            }
            try:
                active_bridge.ask_tribe(
                    context,
                    self.player_action,
                    spatial_mode=True,
                    player_pos=[round(self.player_x, 3), round(self.player_y, 3)],
                    kula_gift_to=gift_to,
                    kula_gift_amount=gift_amount,
                )
                self.asks += 1
            except Exception:
                pass
            finally:
                self.pending_kula_gift_to = None
                self.pending_kula_gift_amount = 0.0
            self.poll_timer = 0.0


def _env_bool(value: Any) -> bool | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return None


def resolve_clearing_config(
    args: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve component args with ``EDU_GAME_TIMEOUT_S`` / mock env overrides."""
    settings = dict(args or {})
    timeout_s = _safe_float(
        settings.get("timeout_s", CLEARING_DEFAULT_TIMEOUT_S),
        CLEARING_DEFAULT_TIMEOUT_S,
    )
    if timeout_s <= 0.0:
        timeout_s = CLEARING_DEFAULT_TIMEOUT_S
    env_timeout = os.environ.get("EDU_GAME_TIMEOUT_S")
    if env_timeout not in (None, ""):
        try:
            candidate = float(env_timeout)
        except (TypeError, ValueError):
            candidate = 0.0
        if math.isfinite(candidate) and candidate > 0.0:
            timeout_s = candidate
    mock_mode = bool(settings.get("mock_mode", False))
    env_mock = _env_bool(os.environ.get("EDU_CLEARING_MOCK"))
    if env_mock is not None:
        mock_mode = env_mock
    poll_interval = _safe_float(
        settings.get("poll_interval_s", DEFAULT_POLL_INTERVAL_S),
        DEFAULT_POLL_INTERVAL_S,
    )
    if poll_interval <= 0.0:
        poll_interval = DEFAULT_POLL_INTERVAL_S
    return {
        "mock_mode": mock_mode,
        "poll_interval_s": poll_interval,
        "server_url": str(
            settings.get("server_url")
            or os.environ.get("EDU_SERVER_URL")
            or "http://127.0.0.1:8000"
        ),
        "student_id": str(settings.get("student_id") or "clearing_demo"),
        "timeout_s": float(timeout_s),
    }


def _delta_time() -> float:
    if bge is None:
        return 1.0 / 60.0
    try:
        getter = getattr(bge.logic, "getDeltaTime", None)
        if getter is not None:
            dt = float(getter())
            if dt > 0.0:
                return min(0.25, dt)
    except Exception:
        pass
    return 1.0 / 60.0


def _draw_hud_line(blf: Any, x: float, y: float, text: str) -> None:
    try:
        blf.size(0, 18)
    except Exception:
        try:
            blf.size(18, 72)
        except Exception:
            pass
    try:
        blf.color(0, 1.0, 0.96, 0.86, 1.0)
    except Exception:
        try:
            blf.color(1.0, 0.96, 0.86, 1.0)
        except Exception:
            pass
    try:
        blf.position(0, x, y, 0.0)
        blf.draw(0, text)
    except Exception:
        pass


_BEACON_MATERIALS = {
    "harbor_keeper": "Mat_Beacon_HarborKeeper",
    "tide_weaver": "Mat_Beacon_TideWeaver",
    "seat6_trickster": "Mat_Beacon_Seat6Trickster",
}
_ORGANISM_MATERIALS = {
    "harbor_keeper": "Mat_Org_HarborKeeper",
    "tide_weaver": "Mat_Org_TideWeaver",
    "seat6_trickster": "Mat_Org_Seat6Trickster",
}
_NODE_MATERIALS = {
    "node_N": "Mat_Node_N",
    "node_S": "Mat_Node_S",
    "node_E": "Mat_Node_E",
    "node_W": "Mat_Node_W",
}
_ORGANISM_OBJECTS = {
    "harbor_keeper": "Org_HarborKeeper",
    "tide_weaver": "Org_TideWeaver",
    "seat6_trickster": "Org_Seat6Trickster",
}
_BEACON_OBJECTS = {
    "harbor_keeper": "Beacon_HarborKeeper",
    "tide_weaver": "Beacon_TideWeaver",
    "seat6_trickster": "Beacon_Seat6Trickster",
}
_NODE_OBJECTS = {
    "node_N": "Node_N",
    "node_S": "Node_S",
    "node_E": "Node_E",
    "node_W": "Node_W",
}


def _set_material_colour(
    name: str,
    colour: tuple[float, float, float],
    emission_strength: float | None = None,
) -> None:
    try:
        import bpy

        material = bpy.data.materials[name]
        if material is None:
            return
        if material.node_tree is None:
            material.use_nodes = True
        principled = next(
            (
                node
                for node in material.node_tree.nodes
                if node.bl_idname == "ShaderNodeBsdfPrincipled"
            ),
            None,
        )
        if principled is not None:
            principled.inputs["Base Color"].default_value = (
                colour[0],
                colour[1],
                colour[2],
                1.0,
            )
            if emission_strength is not None:
                principled.inputs["Emission Color"].default_value = (
                    colour[0],
                    colour[1],
                    colour[2],
                    1.0,
                )
                principled.inputs["Emission Strength"].default_value = float(
                    emission_strength
                )
        try:
            material.diffuse_color = (colour[0], colour[1], colour[2], 1.0)
        except Exception:
            pass
    except Exception:
        pass


class ClearingRuntime:
    """Owns one :class:`ClearingSimState` and paints it into the UPBGE scene."""

    def __init__(self, owner: Any, args: Mapping[str, Any] | None = None) -> None:
        self.owner = owner
        self.scene = getattr(owner, "scene", None)
        self.settings = dict(args or {})
        self.config = resolve_clearing_config(self.settings)
        self.hud_registered = False
        mock_mode = bool(self.config["mock_mode"])
        try:
            self.bridge = GameBridge(
                student_id=str(self.config["student_id"]),
                server_url=str(self.config["server_url"]),
                mock_mode=mock_mode,
                timeout_s=float(self.config["timeout_s"]),
            )
        except Exception as exc:
            print("[clearing] bridge disabled (%s) — running in mock mode" % exc)
            self.bridge = GameBridge(student_id="clearing_demo", mock_mode=True)
            mock_mode = True
        self.sim = ClearingSimState(
            bridge=self.bridge,
            student_id=str(self.config["student_id"]),
            poll_interval_s=float(self.config["poll_interval_s"]),
            mock_mode=mock_mode,
        )

    def start(self) -> None:
        scene = self.scene
        if scene is not None:
            try:
                scene.post_draw = [self.draw]
                self.hud_registered = True
            except Exception:
                self.hud_registered = False
            try:
                camera = self._find("ClearingCamera")
                if (
                    camera is not None
                    and getattr(scene, "active_camera", None) is not camera
                ):
                    scene.active_camera = camera
            except Exception:
                pass
        self._apply_lite_viewport()

    def _apply_lite_viewport(self) -> None:
        """Apply 800x450 lite defaults through the bpy scene (never KX props)."""
        try:
            import bpy

            bpy_scene = bpy.context.scene
            if bpy_scene is None:
                return
            render = getattr(bpy_scene, "render", None)
            if render is not None:
                render.resolution_x = 800
                render.resolution_y = 450
                render.resolution_percentage = 100
                render.fps = 60
            game_settings = getattr(bpy_scene, "game_settings", None)
            if game_settings is not None and hasattr(game_settings, "fps"):
                game_settings.fps = 60
            if hasattr(bpy_scene, "jump_in_game_cam"):
                bpy_scene.jump_in_game_cam = True
        except Exception:
            pass

    def dispose(self) -> None:
        scene = self.scene
        if scene is not None and self.hud_registered:
            try:
                scene.post_draw = []
            except Exception:
                pass
        self.hud_registered = False
        if self.bridge is not None:
            try:
                self.bridge.close()
            except Exception:
                pass

    def _find(self, name: str) -> Any:
        scene = self.scene
        if scene is None:
            return None
        objects = getattr(scene, "objects", None)
        if objects is None:
            return None
        try:
            found = objects.get(name)
            if found is not None:
                return found
        except Exception:
            pass
        try:
            return objects[name]
        except Exception:
            pass
        try:
            for obj in objects:
                if getattr(obj, "name", None) == name:
                    return obj
        except Exception:
            pass
        return None

    def read_inputs(self) -> tuple[float, float, bool]:
        if bge is None:
            return (0.0, 0.0, False)
        try:
            events = bge.logic.keyboard.events
            active_states = (
                bge.logic.KX_INPUT_ACTIVE,
                bge.logic.KX_INPUT_JUST_ACTIVATED,
            )
            just_active = getattr(bge.logic, "KX_INPUT_JUST_ACTIVATED", None)
            just_states = (just_active,) if just_active is not None else active_states

            def down(names: tuple[str, ...], states: tuple[int, ...]) -> bool:
                for name in names:
                    key = getattr(bge.events, name, None)
                    if key is not None and events[key] in states:
                        return True
                return False

            move_x = float(
                down(("DKEY", "RIGHTARROWKEY"), active_states)
            ) - float(down(("AKEY", "LEFTARROWKEY"), active_states))
            move_y = float(
                down(("WKEY", "UPARROWKEY"), active_states)
            ) - float(down(("SKEY", "DOWNARROWKEY"), active_states))
            gift = down(("GKEY",), just_states)
            return (move_x, move_y, gift)
        except Exception:
            return (0.0, 0.0, False)

    def update(self) -> None:
        move_x, move_y, gift_pressed = self.read_inputs()
        self.sim.step_60hz(
            _delta_time(), move_x, move_y, gift_pressed, self.bridge
        )
        self.apply_visuals()

    @staticmethod
    def _set_position(obj: Any, x: float, y: float, z: float) -> None:
        if obj is None:
            return
        try:
            obj.worldPosition.x = float(x)
            obj.worldPosition.y = float(y)
            obj.worldPosition.z = float(z)
        except Exception:
            pass

    @staticmethod
    def _set_scale(obj: Any, scale: float) -> None:
        if obj is None:
            return
        value = float(scale)
        try:
            obj.localScale = (value, value, value)
        except Exception:
            pass

    def apply_visuals(self) -> None:
        sim = self.sim
        self._set_position(
            self._find("PlayerEntity"), sim.player_x, sim.player_y, PLAYER_Z
        )
        for organism_id, visual in sim.organisms.items():
            self._set_position(
                self._find(_ORGANISM_OBJECTS.get(organism_id, "")),
                visual.x,
                visual.y,
                ORGANISM_Z,
            )
            beacon = self._find(_BEACON_OBJECTS.get(organism_id, ""))
            active = visual.beacon_timer > 0.0
            self._set_position(beacon, visual.x, visual.y, BEACON_Z)
            self._set_scale(beacon, 1.0 if active else 0.01)
            beacon_colour = (
                GLYPH_BEACON_COLORS.get(
                    visual.beacon_glyph, (0.38, 0.85, 0.98)
                )
                if active
                else (0.20, 0.22, 0.28)
            )
            _set_material_colour(
                _BEACON_MATERIALS.get(organism_id, ""),
                beacon_colour,
                4.0 if active else 0.1,
            )
        for node_id, node in sim.nodes.items():
            obj = self._find(_NODE_OBJECTS.get(node_id, ""))
            self._set_position(obj, node.x, node.y, 0.55)
            self._set_scale(obj, 0.55 + 0.55 * _clamp01(node.energy))
            energy = _clamp01(node.energy)
            _set_material_colour(
                _NODE_MATERIALS.get(node_id, ""),
                (0.30 + 0.45 * energy, 0.42 + 0.45 * energy, 0.30 + 0.25 * energy),
                0.4 + 2.0 * energy,
            )
        ring = self._find("HearingRing")
        ring_scale = (
            max(0.01, min(1.0, sim.hearing_ring_timer / 1.4))
            if sim.hearing_ring_timer > 0.0
            else 0.01
        )
        self._set_position(
            ring,
            sim.hearing_ring_pos[0],
            sim.hearing_ring_pos[1],
            HEARING_RING_Z,
        )
        self._set_scale(ring, ring_scale)
        _set_material_colour(
            "Mat_HearingRing",
            (1.00, 0.82, 0.38),
            1.0 if sim.hearing_ring_timer > 0.0 else 0.05,
        )
        self.apply_hearth_light()

    def apply_hearth_light(self) -> None:
        colour, energy = compute_hearth_light(self.sim, self.sim.elapsed_s)
        try:
            import bpy

            light_data = bpy.data.lights["HearthLight"]
        except Exception:
            light_data = None
        if light_data is not None:
            try:
                light_data.color = colour
                light_data.energy = float(energy)
            except Exception:
                pass
        _set_material_colour("Mat_Hearth", colour, min(8.0, float(energy) / 10.0))

    def hud_lines(self) -> list[str]:
        return format_clearing_hud(self.sim)

    def draw(self) -> None:
        try:
            import blf
        except Exception:
            return
        try:
            height = int(bge.render.getWindowHeight())
        except Exception:
            height = 450
        y = height - 24
        for index, line in enumerate(self.hud_lines()):
            _draw_hud_line(blf, 16, y - index * 23, line)


_RUNTIME: ClearingRuntime | None = None

if bge is not None:
    _COMPONENT_BASE: Any = bge.types.KX_PythonComponent
else:
    _COMPONENT_BASE = object


def ensure_runtime(
    owner: Any, args: Mapping[str, Any] | None = None
) -> ClearingRuntime:
    global _RUNTIME
    if _RUNTIME is None:
        _RUNTIME = ClearingRuntime(owner, args)
        _RUNTIME.start()
    return _RUNTIME


def shutdown_runtime() -> None:
    global _RUNTIME
    if _RUNTIME is not None:
        _RUNTIME.dispose()
        _RUNTIME = None


class ClearingTelemetryComponent(_COMPONENT_BASE):
    """UPBGE Python Component attached to ``PlayerEntity``."""

    args = OrderedDict(
        [
            ("server_url", "http://127.0.0.1:8000"),
            ("student_id", "clearing_demo"),
            ("timeout_s", CLEARING_DEFAULT_TIMEOUT_S),
            ("mock_mode", False),
            ("poll_interval_s", DEFAULT_POLL_INTERVAL_S),
        ]
    )

    def start(self, args: Any = None) -> None:
        try:
            settings = dict(args or {})
        except Exception:
            settings = {}
        self._runtime = ensure_runtime(self.object, settings)

    def update(self) -> None:
        runtime = getattr(self, "_runtime", None) or _RUNTIME
        if runtime is not None:
            runtime.update()

    def dispose(self) -> None:
        runtime = getattr(self, "_runtime", None) or _RUNTIME
        if runtime is not None:
            runtime.dispose()
        self._runtime = None
        globals()["_RUNTIME"] = None


__all__ = [
    "ARENA_RADIUS",
    "BEACON_Z",
    "CLEARING_DEFAULT_TIMEOUT_S",
    "ClearingRuntime",
    "ClearingSimState",
    "ClearingTelemetryComponent",
    "DEFAULT_POLL_INTERVAL_S",
    "GLYPH_BEACON_COLORS",
    "HEARING_RADIUS",
    "HANDOFF_RADIUS",
    "MAX_HUD_LINE",
    "NODE_LAYOUT",
    "ORGANISM_IDS",
    "OrganismVisualState",
    "NodeVisualState",
    "compute_hearth_light",
    "ensure_runtime",
    "format_clearing_hud",
    "resolve_clearing_config",
    "shutdown_runtime",
]
