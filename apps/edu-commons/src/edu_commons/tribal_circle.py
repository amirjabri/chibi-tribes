"""Three-organism cybernetic tribal circle (pure stdlib).

Shared physics, isolated minds: three organisms share one Kuramoto phase
circle, one conserved Kula ledger and one bounded Glyphlang broadcast bus, yet
each maintains its own KIPU reducer, its own ``SelfReferentialWorldModel``, its
own ``sim_archive.jsonl`` and its own dream-cycle priors. Every turn all three
metabolize and predict in microseconds, but only one rotating cortical broker
may call the LLM (Seat-6 can preempt on rigid phase-lock or Kula hoarding).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from core.harness.canonical import canonical_json, quantize
from core.harness.charter import CharterViolation, require

from .dream_cycle import (
    extract_jepa_transitions,
    load_learned_priors,
    run_dream_cycle,
)
from .edu_kipu_reducer import (
    POSTURE_FALLOW,
    EduKipuReducer,
    EventSchemaError,
    HearthConfig,
)
from .game_gateway import (
    default_expected_delta,
    grade_expected_delta,
    handle_npc_turn,
)
from .glyph_bus import (
    GLYPH_SCOPES,
    GLYPH_TO_LEGACY_ACTION,
    ORGANISM_IDS,
    GlyphBus,
    GlyphDecree,
    glyph_for_legacy_action,
    verify_glyph_decree,
)
from .jepa_advisory import SelfReferentialWorldModel
from .manifest_schema import EduCartridgeManifest, load_manifest
from .profile_store import STUDENT_ID_PATTERN, atomic_write_text
from .sim_archive import ARCHIVE_FILENAME, SimArchive

TWO_PI = 2.0 * math.pi
ORGANISM_ROSTER: tuple[str, ...] = ("harbor_keeper", "tide_weaver", "seat6_trickster")
KULA_ACTORS: tuple[str, ...] = (
    "player",
    "harbor_keeper",
    "tide_weaver",
    "seat6_trickster",
    "world_commons",
)
KULA_CIRCULATING_ACTORS: tuple[str, ...] = (
    "player",
    "harbor_keeper",
    "tide_weaver",
    "seat6_trickster",
)
TOTAL_KULA = 12.0
SOFT_CAP = 4.0
DEMURRAGE_RATE = 0.15
HOARD_SHARE_THRESHOLD = 0.60
SEAT6_AUDIT_R_THRESHOLD = 0.88
K_POSITIVE = 0.35
K_SEAT6_NEGATIVE = -0.65
K_SEAT6_MILD = 0.15
SEAT6_SYMMETRY_BREAK = 0.45
BROKER_ROTATION = ORGANISM_ROSTER
ORGANISMS_SUBDIR = "organisms"
TRIBAL_CHRONICLE_FILENAME = "TRIBAL_CHRONICLE.md"

#: 2D tribal clearing geometry and survival parameters.
ARENA_RADIUS = 10.0
HEARTH_POS = (0.0, 0.0)
HEARTH_RADIUS = 2.6
HEARING_RADIUS = 6.5
HANDOFF_RADIUS = 3.5
HARVEST_RADIUS = 1.6
PLAYER_DEFAULT_POS = (0.0, -2.2)
DEFAULT_SPAWN_POSITIONS: dict[str, tuple[float, float]] = {
    "player": PLAYER_DEFAULT_POS,
    "harbor_keeper": (2.2, 0.0),
    "tide_weaver": (-1.6, 1.6),
    "seat6_trickster": (-1.6, -1.6),
}
DEFAULT_MAX_SPEEDS: dict[str, float] = {
    "harbor_keeper": 1.10,
    "tide_weaver": 1.35,
    "seat6_trickster": 1.25,
}
DEFAULT_RESOURCE_NODE_LAYOUT: tuple[tuple[str, float, float], ...] = (
    ("node_N", 0.0, 6.5),
    ("node_S", 0.0, -6.5),
    ("node_E", 6.5, 0.0),
    ("node_W", -6.5, 0.0),
)
SPATIAL_BASAL_BURN = 0.015
SPATIAL_HEARTH_BASAL_BURN = 0.005
SPATIAL_LOCOMOTION_RESERVE_BURN = 0.025
SPATIAL_LOCOMOTION_HEAT_GAIN = 0.020
SPATIAL_BROADCAST_BURN = 0.015
SPATIAL_HEARTH_RESERVE_RECOVERY = 0.04
SPATIAL_HEARTH_HEAT_COOLING = 0.05
SPATIAL_HARVEST_HEAT_GAIN = 0.02
SPATIAL_ORBIT_RADIUS = 3.2
PEER_REPUTATION_INITIAL = 0.50
PEER_REPUTATION_DECAY = 0.005


@dataclass
class ResourceNode:
    """One regenerating foraging node in the 2D clearing."""

    node_id: str
    x: float
    y: float
    energy: float = 0.85
    max_energy: float = 1.0
    regen_rate: float = 0.035
    harvest_yield: float = 0.22

    def to_dict(self) -> dict[str, Any]:
        return {
            "energy": round(_clamp01(self.energy, 0.0), 4),
            "harvest_yield": round(_as_float(self.harvest_yield), 4),
            "max_energy": round(_as_float(self.max_energy, 1.0), 4),
            "node_id": str(self.node_id),
            "regen_rate": round(_as_float(self.regen_rate), 4),
            "x": round(_as_float(self.x), 4),
            "y": round(_as_float(self.y), 4),
        }


def _distance(a: Sequence[float], b: Sequence[float]) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def _coerce_point(value: Any, name: str) -> tuple[float, float]:
    if (
        isinstance(value, (str, bytes))
        or not isinstance(value, Sequence)
        or len(value) != 2
    ):
        raise ValueError("%s must be a two-element [x, y] sequence" % name)
    coords: list[float] = []
    for item in value:
        try:
            number = float(item)
        except (TypeError, ValueError) as exc:
            raise ValueError("%s values must be finite numbers" % name) from exc
        if not math.isfinite(number):
            raise ValueError("%s values must be finite numbers" % name)
        coords.append(number)
    return coords[0], coords[1]


def _clamp_to_arena(x: float, y: float) -> tuple[float, float]:
    x = _as_float(x)
    y = _as_float(y)
    radius = math.hypot(x, y)
    if radius > ARENA_RADIUS:
        scale = ARENA_RADIUS / radius
        x *= scale
        y *= scale
    return round(x, 4), round(y, 4)


@dataclass(frozen=True)
class OrganismProfile:
    """Immutable blueprint for one organism's role in the tribal circle."""

    organism_id: str
    role: str
    omega: float
    init_phase: float
    init_kula: float
    allowed_actions: tuple[str, ...]
    persona_hint: str


DEFAULT_ORGANISMS: tuple[OrganismProfile, ...] = (
    OrganismProfile(
        organism_id="harbor_keeper",
        role="STEWARD",
        omega=1.00,
        init_phase=0.20,
        init_kula=3.0,
        allowed_actions=("CHEER", "TAILWIND", "GUST", "FALLOW_BREEZE"),
        persona_hint="Steward of steady riding cadence and flow momentum.",
    ),
    OrganismProfile(
        organism_id="tide_weaver",
        role="BROKER",
        omega=1.15,
        init_phase=2.30,
        init_kula=3.0,
        allowed_actions=("FISH_DROP", "CHEER", "GUST", "FALLOW_BREEZE"),
        persona_hint=(
            "Weaver of Kula circulation, ecological balance, and shared reserves."
        ),
    ),
    OrganismProfile(
        organism_id="seat6_trickster",
        role="SEAT6_AUDIT",
        omega=0.85,
        init_phase=4.40,
        init_kula=3.0,
        allowed_actions=("TRICKSTER_BUMP", "GUST", "CHEER", "FALLOW_BREEZE"),
        persona_hint=(
            "Seat-6 negative-coupling Trickster auditing rigid phase-lock and hoarding."
        ),
    ),
)
ORGANISM_PROFILES: dict[str, OrganismProfile] = {
    profile.organism_id: profile for profile in DEFAULT_ORGANISMS
}

#: Role-specific KIPU metabolic sensitivity (divergent internal metabolisms).
ROLE_KIPU_WEIGHTS: dict[str, dict[str, float]] = {
    "STEWARD": {
        "tinker_step": 1.00,
        "idle": 1.00,
        "recall": 0.80,
        "remix": 0.90,
        "peer_sync": 0.70,
        "kula_pulse": 0.80,
    },
    "BROKER": {
        "tinker_step": 0.80,
        "idle": 0.90,
        "recall": 1.15,
        "remix": 1.10,
        "peer_sync": 1.00,
        "kula_pulse": 1.20,
    },
    "SEAT6_AUDIT": {
        "tinker_step": 1.05,
        "idle": 0.85,
        "recall": 0.90,
        "remix": 0.90,
        "peer_sync": 1.30,
        "kula_pulse": 0.90,
    },
}
ROLE_BASELINE_EVENTS: dict[str, tuple[str, float]] = {
    "STEWARD": ("recall", 0.06),
    "BROKER": ("recall", 0.16),
    "SEAT6_AUDIT": ("recall", 0.10),
}


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp01(value: Any, default: float = 0.0) -> float:
    return _clamp(_as_float(value, default), 0.0, 1.0)


def validate_student_id(student_id: str) -> str:
    """Validate a student id as a single safe filename component."""
    require(
        isinstance(student_id, str)
        and STUDENT_ID_PATTERN.match(student_id) is not None,
        "student_id %r must match %s" % (student_id, STUDENT_ID_PATTERN.pattern),
    )
    return student_id


def organism_root(saves_dir: Path | str, student_id: str) -> Path:
    """Contained ``<saves>/<student>/organisms`` root directory."""
    validate_student_id(student_id)
    root = Path(saves_dir).resolve()
    candidate = (Path(saves_dir) / student_id / ORGANISMS_SUBDIR).resolve()
    require(
        candidate.is_relative_to(root),
        "organisms root %s escapes saves_dir %s" % (candidate, root),
    )
    return candidate


def organism_save_dir(
    saves_dir: Path | str, student_id: str, organism_id: str
) -> Path:
    """Contained per-organism slot ``<saves>/<student>/organisms/<org_id>``."""
    root = organism_root(saves_dir, student_id)
    require(
        organism_id in ORGANISM_ROSTER,
        "unknown organism_id %r (known: %s)" % (organism_id, list(ORGANISM_ROSTER)),
    )
    require(
        STUDENT_ID_PATTERN.match(organism_id) is not None,
        "organism_id %r is not a safe path component" % (organism_id,),
    )
    slot = (root / organism_id).resolve()
    require(
        slot.is_relative_to(root) and slot != root,
        "organism slot %s escapes organisms root %s" % (slot, root),
    )
    return slot


@dataclass
class KulaLedger:
    """Conserved Kula shell ledger with anti-hoarding demurrage."""

    balances: dict[str, float] = field(
        default_factory=lambda: {
            "player": 3.0,
            "harbor_keeper": 3.0,
            "tide_weaver": 3.0,
            "seat6_trickster": 3.0,
            "world_commons": 0.0,
        }
    )
    last_demurrage_events: list[dict[str, Any]] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        require(
            set(self.balances) == set(KULA_ACTORS),
            "Kula ledger must hold exactly %s" % (list(KULA_ACTORS),),
        )
        for actor in KULA_ACTORS:
            self.balances[actor] = round(
                max(0.0, _as_float(self.balances[actor], 0.0)), 4
            )
        self._assert_conservation()

    def _assert_conservation(self) -> None:
        require(
            round(sum(self.balances.values()), 4) == TOTAL_KULA,
            "Kula conservation violated: %r" % (self.balances,),
        )

    def total(self) -> float:
        return round(sum(self.balances.values()), 4)

    def transfer(self, sender: str, receiver: str, amount: float) -> float:
        require(
            sender in self.balances and receiver in self.balances,
            "unknown Kula actor: sender=%r receiver=%r" % (sender, receiver),
        )
        if sender == receiver:
            self._assert_conservation()
            return 0.0
        safe = _as_float(amount, 0.0)
        actual = round(max(0.0, min(safe, self.balances[sender])), 4)
        if actual <= 0.0:
            self._assert_conservation()
            return 0.0
        self.balances[sender] = round(self.balances[sender] - actual, 4)
        self.balances[receiver] = round(self.balances[receiver] + actual, 4)
        self.history.append(
            {"amount": actual, "from": sender, "to": receiver}
        )
        if len(self.history) > 64:
            del self.history[:-64]
        self._assert_conservation()
        return actual

    def _demurrage_receiver(self, sender: str) -> str:
        candidates = [actor for actor in KULA_ACTORS if actor != sender]

        def key(actor: str) -> tuple[float, int, int]:
            return (
                self.balances[actor],
                0 if actor == "world_commons" else 1,
                KULA_ACTORS.index(actor),
            )

        return min(candidates, key=key)

    def apply_demurrage(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for actor in KULA_CIRCULATING_ACTORS:
            balance = self.balances[actor]
            if balance <= SOFT_CAP:
                continue
            excess = round(balance - SOFT_CAP, 4)
            amount = round(excess * DEMURRAGE_RATE, 4)
            if amount <= 0.0:
                continue
            receiver = self._demurrage_receiver(actor)
            actual = self.transfer(actor, receiver, amount)
            if actual > 0.0:
                events.append(
                    {
                        "amount": actual,
                        "from": actor,
                        "kind": "demurrage",
                        "to": receiver,
                    }
                )
        self.last_demurrage_events = list(events)
        self._assert_conservation()
        return events

    def hoard_share(self) -> tuple[str, float]:
        circulating = round(
            sum(self.balances[actor] for actor in KULA_CIRCULATING_ACTORS), 4
        )
        top_actor = "player"
        top_balance = -1.0
        for actor in KULA_CIRCULATING_ACTORS:
            if self.balances[actor] > top_balance:
                top_actor = actor
                top_balance = self.balances[actor]
        share = (
            round(self.balances[top_actor] / circulating, 4)
            if circulating > 0.0
            else 0.0
        )
        return top_actor, share

    def snapshot(self) -> dict[str, Any]:
        top_actor, top_share = self.hoard_share()
        balances = {actor: round(self.balances[actor], 4) for actor in KULA_ACTORS}
        demurrage = [dict(event) for event in self.last_demurrage_events]
        return {
            "balances": balances,
            "demurrage": demurrage,
            "demurrage_events": demurrage,
            "history": [dict(event) for event in self.history[-8:]],
            "hoard_share": {"actor": top_actor, "share": top_share},
            "top_actor": top_actor,
            "top_share": top_share,
            "total": self.total(),
        }


def _context_values(
    context: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], float, float, float]:
    raw = dict(context) if isinstance(context, Mapping) else {}
    speed = _clamp(_as_float(raw.get("speed", 0.0), 0.0), 0.0, 30.0)
    cadence = _clamp(_as_float(raw.get("cadence", 0.0), 0.0), 0.0, 3.0)
    wobble = _clamp01(raw.get("wobble", 0.0))
    return raw, speed, cadence, wobble


def _base_metabolic_event(
    player_action: str, speed: float, cadence: float, wobble: float
) -> tuple[str, float]:
    text = str(player_action or "").lower()
    if any(token in text for token in ("rest", "fallow", "breeze", "hush")):
        return "idle", 1.0
    if any(token in text for token in ("fish", "tide", "kula")):
        return "recall", 0.8
    high = (
        any(token in text for token in ("sprint", "overpedal", "max", "wobble"))
        or speed >= 8.0
        or wobble >= 0.60
    )
    if high:
        magnitude = _clamp01(0.55 + 0.35 * wobble + 0.15 * _clamp01(speed / 11.5))
        return "tinker_step", max(0.55, magnitude)
    magnitude = _clamp01(
        0.20 + 0.25 * _clamp01(speed / 11.5) + 0.20 * _clamp01(cadence / 3.0)
    )
    return "tinker_step", max(0.15, magnitude)


def _order_parameter(phases: Sequence[float]) -> tuple[float, float]:
    if not phases:
        return 0.0, 0.0
    cos_sum = sum(math.cos(theta) for theta in phases)
    sin_sum = sum(math.sin(theta) for theta in phases)
    count = len(phases)
    order = math.sqrt(cos_sum * cos_sum + sin_sum * sin_sum) / count
    mean_phase = math.atan2(sin_sum, cos_sum)
    if mean_phase < 0.0:
        mean_phase += TWO_PI
    return order, mean_phase


def _find_counterfactual(
    counterfactuals: Sequence[Mapping[str, Any]] | None, action: str
) -> dict[str, Any] | None:
    wanted = str(action or "").strip().upper()
    for item in counterfactuals or ():
        if (
            isinstance(item, Mapping)
            and str(item.get("action", "")).strip().upper() == wanted
        ):
            return dict(item)
    return None


@dataclass
class OrganismMind:
    """An isolated organism: own KIPU, own world model, own history."""

    organism_id: str
    role: str
    omega: float
    phase: float
    allowed_actions: tuple[str, ...]
    persona_hint: str
    kipu_state: EduKipuReducer = field(
        default_factory=lambda: EduKipuReducer(HearthConfig())
    )
    world_model: SelfReferentialWorldModel = field(
        default_factory=SelfReferentialWorldModel
    )
    last_action: str = ""
    last_mood: str = ""
    active_belief: str = ""
    expected_delta: dict[str, str] = field(default_factory=dict)
    last_surprise_l2: float = 0.0
    last_drifted_dims: list[str] = field(default_factory=list)
    last_regime: str = ""
    last_hypothesis_verdict: str = "NONE"
    hypothesis_reason: str = ""
    last_actual_deltas: dict[str, float] = field(default_factory=dict)
    ticks_since_action: int = 0
    turns_brokered: int = 0
    last_was_broker: bool = False
    last_self_node: dict[str, Any] = field(default_factory=dict)
    last_peer_decree: dict[str, Any] | None = None
    last_gate: str = ""
    last_cbf_ok: bool = True
    last_model_id: str = ""
    last_source: str = ""
    x: float = 0.0
    y: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    max_speed: float = 1.10
    intent: str = "SWARMALATOR_ORBIT"
    in_hearth: bool = False
    heard_last_decree: bool = False
    peer_reputation: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_profile(
        cls, profile: OrganismProfile, *, phase: float | None = None
    ) -> "OrganismMind":
        spawn = DEFAULT_SPAWN_POSITIONS.get(
            profile.organism_id, (0.0, 0.0)
        )
        reputation = {
            peer: PEER_REPUTATION_INITIAL
            for peer in ("player",) + ORGANISM_ROSTER
            if peer != profile.organism_id
        }
        return cls(
            organism_id=profile.organism_id,
            role=profile.role,
            omega=float(profile.omega),
            phase=float(profile.init_phase if phase is None else phase),
            allowed_actions=tuple(profile.allowed_actions),
            persona_hint=profile.persona_hint,
            x=float(spawn[0]),
            y=float(spawn[1]),
            max_speed=float(
                DEFAULT_MAX_SPEEDS.get(profile.organism_id, 1.0)
            ),
            peer_reputation=reputation,
        )

    @property
    def fallow_locked(self) -> bool:
        return self.kipu_state.posture == POSTURE_FALLOW

    def update_reputation(self, peer_id: str, delta: float) -> float:
        peer = str(peer_id)
        if peer not in self.peer_reputation:
            return PEER_REPUTATION_INITIAL
        value = _clamp01(
            self.peer_reputation[peer] + _as_float(delta, 0.0)
        )
        self.peer_reputation[peer] = round(value, 4)
        return self.peer_reputation[peer]

    def peer_reputation_snapshot(self) -> dict[str, float]:
        return {
            str(peer): round(_clamp01(value, PEER_REPUTATION_INITIAL), 4)
            for peer, value in sorted(self.peer_reputation.items())
        }

    def kipu_snapshot(self) -> dict[str, Any]:
        return {
            "fallow_locked": self.fallow_locked,
            "heat": round(self.kipu_state.heat, 6),
            "nodes": {
                name: round(value, 6)
                for name, value in sorted(self.kipu_state.nodes.items())
            },
            "posture": self.kipu_state.posture,
            "reserves": round(self.kipu_state.reserves, 6),
            "tick": self.kipu_state.tick,
        }

    def jepa_snapshot(self) -> dict[str, Any]:
        return {
            "drifted_dims": list(self.last_drifted_dims),
            "last_hypothesis_verdict": self.last_hypothesis_verdict,
            "regime": self.last_regime,
            "surprise_l2": round(self.last_surprise_l2, 4),
        }

    def to_snapshot(
        self,
        *,
        learned_priors: Sequence[str] | None = None,
        self_node: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        kipu = self.kipu_snapshot()
        node = dict(self_node) if self_node is not None else dict(self.last_self_node)
        return {
            "active_belief": self.active_belief,
            "allowed_actions": list(self.allowed_actions),
            "drifted_dims": list(self.last_drifted_dims),
            "expected_delta": dict(self.expected_delta),
            "fallow_locked": self.fallow_locked,
            "heard_last_decree": bool(self.heard_last_decree),
            "heat": kipu["heat"],
            "hypothesis_reason": self.hypothesis_reason,
            "in_hearth": bool(self.in_hearth),
            "intent": self.intent,
            "jepa": self.jepa_snapshot(),
            "kipu": kipu,
            "kipu_state": kipu,
            "last_action": self.last_action,
            "last_hypothesis_verdict": self.last_hypothesis_verdict,
            "last_mood": self.last_mood,
            "learned_priors": list(learned_priors or []),
            "max_speed": round(self.max_speed, 4),
            "omega": self.omega,
            "organism_id": self.organism_id,
            "peer_decree": (
                dict(self.last_peer_decree)
                if isinstance(self.last_peer_decree, Mapping)
                else None
            ),
            "peer_reputation": self.peer_reputation_snapshot(),
            "persona_hint": self.persona_hint,
            "phase": round(self.phase, 4),
            "posture": kipu["posture"],
            "regime": self.last_regime,
            "reserves": kipu["reserves"],
            "role": self.role,
            "self_node": node,
            "surprise_l2": round(self.last_surprise_l2, 4),
            "ticks_since_action": self.ticks_since_action,
            "turns_brokered": self.turns_brokered,
            "vx": round(self.vx, 4),
            "vy": round(self.vy, 4),
            "was_broker": self.last_was_broker,
            "x": round(self.x, 4),
            "y": round(self.y, 4),
        }


def _sidecar_client_from_env() -> Any:
    """Lazily resolve a healthy sidecar client without cyclic package imports."""
    try:
        from .jepa_sidecar import sidecar_client_from_env
    except Exception:
        return None
    try:
        return sidecar_client_from_env()
    except Exception:
        return None


class TribalCircle:
    """Shared world coordinator for three isolated cybernetic organisms."""

    def __init__(
        self,
        student_id: str = "demo",
        saves_dir: Path | str | None = None,
        *,
        manifest: EduCartridgeManifest | None = None,
        initial_phases: Mapping[str, float] | None = None,
        player_phase: float = 0.0,
        sidecar_client: Any = None,
        spatial_mode: bool = False,
    ) -> None:
        validate_student_id(student_id)
        self.student_id = student_id
        self.saves_dir = (
            Path(saves_dir)
            if saves_dir is not None
            else Path.home() / "edu-commons-saves"
        )
        self.manifest = manifest or load_manifest()
        self._initial_player_phase = float(player_phase) % TWO_PI
        self._initial_phases = (
            {str(key): float(value) for key, value in initial_phases.items()}
            if isinstance(initial_phases, Mapping)
            else {}
        )
        if sidecar_client is None:
            sidecar_client = _sidecar_client_from_env()
        self.sidecar_client = sidecar_client
        self.spatial_mode = bool(spatial_mode)
        self.reset()

    def reset(self) -> dict[str, Any]:
        """Reset shared physics, Kula, bus and every isolated mind."""
        self.glyph_bus = GlyphBus()
        self.kula_ledger = KulaLedger()
        self.kula = self.kula_ledger
        self.ledger = self.kula_ledger
        self.player_phase = float(self._initial_player_phase) % TWO_PI
        self.organisms: dict[str, OrganismMind] = {}
        for profile in DEFAULT_ORGANISMS:
            custom_phase = self._initial_phases.get(profile.organism_id)
            self.organisms[profile.organism_id] = OrganismMind.from_profile(
                profile, phase=custom_phase
            )
        self.player_pos: list[float] = [
            float(PLAYER_DEFAULT_POS[0]),
            float(PLAYER_DEFAULT_POS[1]),
        ]
        self.resource_nodes: dict[str, ResourceNode] = {
            node_id: ResourceNode(node_id=node_id, x=x, y=y)
            for node_id, x, y in DEFAULT_RESOURCE_NODE_LAYOUT
        }
        self.last_player_gift_status = "none"
        self._broker_cursor = 0
        self.active_broker: str | None = None
        self.preempted_by_seat6 = False
        self.seat6_audit_active = False
        order, psi = _order_parameter(self._phases())
        self.order_param_R = round(order, 4)
        self.mean_phase_psi = round(psi, 4)
        self.jepa_source = "analytic_fallback"
        self.last_mpc_scores: dict[str, float] = {}
        self.last_world_state_vec: list[float] = [0.0] * 8
        self.last_self_vecs: dict[str, list[float]] = {
            organism_id: [0.0] * 6 for organism_id in BROKER_ROTATION
        }
        self.last_step = {}
        return self.state_snapshot()

    def _phases(self) -> list[float]:
        return [self.player_phase] + [
            self.organisms[organism_id].phase for organism_id in BROKER_ROTATION
        ]

    def spatial_snapshot(self) -> dict[str, Any]:
        return {
            "active": bool(self.spatial_mode),
            "arena_radius": ARENA_RADIUS,
            "handoff_radius": HANDOFF_RADIUS,
            "harvest_radius": HARVEST_RADIUS,
            "hearing_radius": HEARING_RADIUS,
            "hearth": {
                "radius": HEARTH_RADIUS,
                "x": HEARTH_POS[0],
                "y": HEARTH_POS[1],
            },
            "nodes": {
                node_id: self.resource_nodes[node_id].to_dict()
                for node_id in sorted(self.resource_nodes)
            },
            "organisms": {
                organism_id: {
                    "heard_last_decree": bool(
                        self.organisms[organism_id].heard_last_decree
                    ),
                    "in_hearth": bool(
                        self.organisms[organism_id].in_hearth
                    ),
                    "intent": self.organisms[organism_id].intent,
                    "peer_reputation": self.organisms[
                        organism_id
                    ].peer_reputation_snapshot(),
                    "pos": [
                        round(self.organisms[organism_id].x, 4),
                        round(self.organisms[organism_id].y, 4),
                    ],
                }
                for organism_id in BROKER_ROTATION
            },
            "player_gift_status": self.last_player_gift_status,
            "player_pos": [
                round(self.player_pos[0], 4),
                round(self.player_pos[1], 4),
            ],
            "spatial_mode": bool(self.spatial_mode),
        }

    def _actor_position(self, actor_id: str) -> tuple[float, float] | None:
        if actor_id == "player":
            return (float(self.player_pos[0]), float(self.player_pos[1]))
        organism = self.organisms.get(str(actor_id))
        if organism is not None:
            return (float(organism.x), float(organism.y))
        return None

    def _update_player_position(
        self,
        context_map: Mapping[str, Any],
        *,
        player_pos: Any = None,
        player_move: Any = None,
    ) -> None:
        if player_pos is not None:
            x, y = _coerce_point(player_pos, "player_pos")
            x, y = _clamp_to_arena(x, y)
            self.player_pos = [x, y]
            return
        if player_move is not None:
            dx, dy = _coerce_point(player_move, "player_move")
            x, y = _clamp_to_arena(
                self.player_pos[0] + dx, self.player_pos[1] + dy
            )
            self.player_pos = [x, y]
            return
        _raw, speed, _cadence, _wobble = _context_values(context_map)
        radius = math.hypot(self.player_pos[0], self.player_pos[1])
        if radius < 1e-6:
            radius = 1.5
            angle = 0.0
        else:
            angle = math.atan2(self.player_pos[1], self.player_pos[0])
        radius = _clamp(radius, 1.2, ARENA_RADIUS * 0.85)
        angle = (angle + 0.01 * _clamp(speed, 0.0, 11.5)) % TWO_PI
        x, y = _clamp_to_arena(
            radius * math.cos(angle), radius * math.sin(angle)
        )
        self.player_pos = [x, y]

    def _regenerate_nodes(self) -> None:
        for node in self.resource_nodes.values():
            node.energy = round(
                min(node.max_energy, node.energy + node.regen_rate), 4
            )

    def _adjust_kipu(
        self,
        organism: OrganismMind,
        *,
        reserve_delta: float = 0.0,
        heat_delta: float = 0.0,
    ) -> None:
        state = organism.kipu_state
        if reserve_delta:
            for name in ("solar_plant", "memory_jar"):
                state.nodes[name] = quantize(
                    _clamp01(state.nodes[name] + reserve_delta)
                )
        if heat_delta:
            for name in ("thermal_core", "lora_radio"):
                state.nodes[name] = quantize(
                    _clamp01(state.nodes[name] + heat_delta)
                )
        if reserve_delta or heat_delta:
            state.posture = state._evaluate_posture()

    def _apply_survival_aid(
        self, organism: OrganismMind, kula_amount: float
    ) -> float:
        lift = round(
            min(0.12, 0.10 * max(0.0, _as_float(kula_amount))), 4
        )
        if lift > 0.0:
            self._adjust_kipu(organism, reserve_delta=lift)
        return lift

    def _heard_by_issuer(self, issuer: OrganismMind) -> list[str]:
        issuer_pos = (issuer.x, issuer.y)
        return [
            organism_id
            for organism_id in BROKER_ROTATION
            if organism_id != issuer.organism_id
            and _distance(
                issuer_pos,
                (
                    self.organisms[organism_id].x,
                    self.organisms[organism_id].y,
                ),
            )
            <= HEARING_RADIUS
        ]

    def _peer_decree_for(self, organism_id: str) -> GlyphDecree | None:
        peer = self.glyph_bus.last_peer_decree(exclude_issuer=organism_id)
        if peer is None:
            return None
        if self.spatial_mode:
            heard = getattr(peer, "heard_by", ()) or ()
            if organism_id not in heard:
                return None
        return peer

    def _approach_peer_target(
        self, organism: OrganismMind
    ) -> OrganismMind | None:
        balance = _as_float(
            self.kula_ledger.balances.get(organism.organism_id), 0.0
        )
        if balance < 1.5:
            return None
        candidates: list[tuple[str, OrganismMind, float]] = []
        for peer_id in BROKER_ROTATION:
            if peer_id == organism.organism_id:
                continue
            peer = self.organisms[peer_id]
            if peer.fallow_locked or peer.kipu_state.reserves < 0.45:
                reputation = _as_float(
                    organism.peer_reputation.get(peer_id),
                    PEER_REPUTATION_INITIAL,
                )
                if reputation >= 0.45:
                    candidates.append((peer_id, peer, reputation))
        if not candidates:
            return None
        candidates.sort(
            key=lambda item: (
                -item[2],
                0 if item[1].fallow_locked else 1,
                item[0],
            )
        )
        return candidates[0][1]

    def _swarmalator_displacement(
        self, organism: OrganismMind
    ) -> tuple[float, float]:
        x, y = organism.x, organism.y
        radius = math.hypot(x, y)
        if radius > 1e-6:
            ux, uy = x / radius, y / radius
        else:
            ux, uy = 1.0, 0.0
        audit_disperse = bool(
            self.seat6_audit_active
            and organism.organism_id == "seat6_trickster"
        )
        fx = 0.0
        fy = 0.0
        if audit_disperse:
            fx = ux * 1.0
            fy = uy * 1.0
            for peer_id in ("player",) + BROKER_ROTATION:
                if peer_id == organism.organism_id:
                    continue
                if peer_id == "player":
                    peer_pos = (
                        float(self.player_pos[0]),
                        float(self.player_pos[1]),
                    )
                    peer_phase = self.player_phase
                else:
                    peer = self.organisms[peer_id]
                    peer_pos = (peer.x, peer.y)
                    peer_phase = peer.phase
                dx = peer_pos[0] - x
                dy = peer_pos[1] - y
                dist = math.hypot(dx, dy)
                if dist <= 1e-6:
                    continue
                similarity = math.cos(peer_phase - organism.phase)
                repulsion = (
                    (1.0 + max(0.0, similarity)) / (1.0 + dist)
                )
                fx -= (dx / dist) * repulsion * 0.8
                fy -= (dy / dist) * repulsion * 0.8
            norm = math.hypot(fx, fy)
            if norm > 1e-9:
                fx, fy = fx / norm, fy / norm
            return (
                fx * organism.max_speed,
                fy * organism.max_speed,
            )
        radial_error = _clamp(
            (SPATIAL_ORBIT_RADIUS - radius) / SPATIAL_ORBIT_RADIUS,
            -1.0,
            1.0,
        )
        fx = ux * radial_error * 0.35
        fy = uy * radial_error * 0.35
        for peer_id in ("player",) + BROKER_ROTATION:
            if peer_id == organism.organism_id:
                continue
            if peer_id == "player":
                peer_pos = (
                    float(self.player_pos[0]),
                    float(self.player_pos[1]),
                )
                peer_phase = self.player_phase
            else:
                peer = self.organisms[peer_id]
                peer_pos = (peer.x, peer.y)
                peer_phase = peer.phase
            dx = peer_pos[0] - x
            dy = peer_pos[1] - y
            dist = math.hypot(dx, dy)
            if dist <= 1e-6:
                continue
            similarity = math.cos(peer_phase - organism.phase)
            weight = similarity / (1.0 + dist)
            fx += (dx / dist) * weight * 0.45
            fy += (dy / dist) * weight * 0.45
        magnitude = math.hypot(fx, fy)
        if magnitude > 1.0:
            fx /= magnitude
            fy /= magnitude
        return fx * organism.max_speed, fy * organism.max_speed

    def _step_spatial_survival(self) -> None:
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            step_dist = 0.0
            if organism.fallow_locked:
                organism.intent = "DORMANT_FALLOW"
                organism.vx = 0.0
                organism.vy = 0.0
            else:
                available_nodes = [
                    self.resource_nodes[node_id]
                    for node_id in sorted(self.resource_nodes)
                    if self.resource_nodes[node_id].energy >= 0.15
                ]
                reserves = organism.kipu_state.reserves
                heat = organism.kipu_state.heat
                target: tuple[float, float] | None = None
                intent = "SWARMALATOR_ORBIT"
                if reserves < 0.48 and available_nodes:
                    intent = "SEEK_RESOURCE"
                    nearest = min(
                        available_nodes,
                        key=lambda node: (
                            _distance(
                                (organism.x, organism.y),
                                (node.x, node.y),
                            ),
                            node.node_id,
                        ),
                    )
                    target = (nearest.x, nearest.y)
                elif heat >= 0.62 or (
                    reserves < 0.42 and not available_nodes
                ):
                    intent = "SEEK_HEARTH"
                    target = HEARTH_POS
                else:
                    peer = self._approach_peer_target(organism)
                    if peer is not None:
                        intent = "APPROACH_PEER"
                        target = (peer.x, peer.y)
                organism.intent = intent
                if target is not None:
                    dx = target[0] - organism.x
                    dy = target[1] - organism.y
                    dist = math.hypot(dx, dy)
                    if dist <= 1e-6:
                        step_x = step_y = 0.0
                    else:
                        step_len = min(organism.max_speed, dist)
                        step_x = dx / dist * step_len
                        step_y = dy / dist * step_len
                else:
                    step_x, step_y = self._swarmalator_displacement(
                        organism
                    )
                step_norm = math.hypot(step_x, step_y)
                if step_norm > organism.max_speed and step_norm > 1e-9:
                    scale = organism.max_speed / step_norm
                    step_x *= scale
                    step_y *= scale
                new_x, new_y = _clamp_to_arena(
                    organism.x + step_x, organism.y + step_y
                )
                actual_dx = new_x - organism.x
                actual_dy = new_y - organism.y
                step_dist = math.hypot(actual_dx, actual_dy)
                organism.vx = round(actual_dx, 4)
                organism.vy = round(actual_dy, 4)
                organism.x = new_x
                organism.y = new_y

            if (
                not organism.fallow_locked
                and organism.kipu_state.reserves < 0.90
            ):
                in_range = []
                for node_id in sorted(self.resource_nodes):
                    node = self.resource_nodes[node_id]
                    if node.energy <= 0.0:
                        continue
                    distance = _distance(
                        (organism.x, organism.y), (node.x, node.y)
                    )
                    if distance <= HARVEST_RADIUS:
                        in_range.append((distance, node_id, node))
                if in_range:
                    in_range.sort(key=lambda item: (item[0], item[1]))
                    node = in_range[0][2]
                    taken = round(
                        min(node.energy, node.harvest_yield), 4
                    )
                    if taken > 0.0:
                        node.energy = round(
                            max(0.0, node.energy - taken), 4
                        )
                        self._adjust_kipu(
                            organism,
                            reserve_delta=taken,
                            heat_delta=SPATIAL_HARVEST_HEAT_GAIN,
                        )
            organism.in_hearth = (
                _distance((organism.x, organism.y), HEARTH_POS)
                <= HEARTH_RADIUS
            )
            if organism.in_hearth:
                self._adjust_kipu(
                    organism,
                    reserve_delta=SPATIAL_HEARTH_RESERVE_RECOVERY,
                    heat_delta=-SPATIAL_HEARTH_HEAT_COOLING,
                )
            basal = (
                SPATIAL_HEARTH_BASAL_BURN
                if (organism.fallow_locked or organism.in_hearth)
                else SPATIAL_BASAL_BURN
            )
            locomotion_ratio = (
                step_dist / organism.max_speed
                if organism.max_speed > 0.0
                else 0.0
            )
            self._adjust_kipu(
                organism,
                reserve_delta=(
                    -(basal + SPATIAL_LOCOMOTION_RESERVE_BURN * locomotion_ratio)
                ),
                heat_delta=SPATIAL_LOCOMOTION_HEAT_GAIN * locomotion_ratio,
            )

    def _apply_spatial_broadcast_burn(
        self, active: str, context_fallow: bool
    ) -> None:
        if not self.spatial_mode:
            return
        broker = self.organisms.get(active)
        if broker is None or context_fallow or broker.fallow_locked:
            return
        self._adjust_kipu(broker, reserve_delta=-SPATIAL_BROADCAST_BURN)

    def _apply_hoard_reputation(self) -> None:
        top_actor, share = self.kula_ledger.hoard_share()
        if share < HOARD_SHARE_THRESHOLD:
            return
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            if (
                top_actor != organism_id
                and top_actor in organism.peer_reputation
            ):
                organism.update_reputation(top_actor, -0.06)

    def _decay_reputations(self) -> None:
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            for peer_id in sorted(organism.peer_reputation):
                value = _as_float(
                    organism.peer_reputation[peer_id],
                    PEER_REPUTATION_INITIAL,
                )
                if value > PEER_REPUTATION_INITIAL:
                    organism.update_reputation(
                        peer_id,
                        -min(
                            PEER_REPUTATION_DECAY,
                            value - PEER_REPUTATION_INITIAL,
                        ),
                    )
                elif value < PEER_REPUTATION_INITIAL:
                    organism.update_reputation(
                        peer_id,
                        min(
                            PEER_REPUTATION_DECAY,
                            PEER_REPUTATION_INITIAL - value,
                        ),
                    )

    def step_kuramoto(
        self,
        player_cadence: float = 0.0,
        dt: float = 0.25,
        *,
        spatial: bool | None = None,
    ) -> dict[str, Any]:
        """Advance the player anchor + 3 organisms one Kuramoto tick."""
        use_spatial = (
            bool(self.spatial_mode) if spatial is None else bool(spatial)
        )
        dt = _clamp(_as_float(dt, 0.25), 0.0, 2.0)
        cadence = _clamp(_as_float(player_cadence, 0.0), 0.0, 3.0)
        self.player_phase = (
            self.player_phase + dt * (0.6 + 0.5 * cadence)
        ) % TWO_PI
        pre_order, psi = _order_parameter(self._phases())
        _top_actor, top_share = self.kula_ledger.hoard_share()
        self.seat6_audit_active = bool(
            pre_order >= SEAT6_AUDIT_R_THRESHOLD
            or top_share >= HOARD_SHARE_THRESHOLD
        )
        actor_positions: dict[str, tuple[float, float]] = {
            "player": (float(self.player_pos[0]), float(self.player_pos[1])),
        }
        actor_phases: dict[str, float] = {"player": self.player_phase}
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            actor_positions[organism_id] = (
                float(organism.x),
                float(organism.y),
            )
            actor_phases[organism_id] = float(organism.phase)
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            theta = organism.phase
            if organism_id == "seat6_trickster":
                coupling = (
                    K_SEAT6_NEGATIVE if self.seat6_audit_active else K_SEAT6_MILD
                )
            else:
                coupling = K_POSITIVE
            if use_spatial:
                peers = [
                    peer_id
                    for peer_id in ("player",) + BROKER_ROTATION
                    if peer_id != organism_id
                ]
                weighted_sine = 0.0
                for peer_id in peers:
                    distance = _distance(
                        (
                            self.organisms[organism_id].x,
                            self.organisms[organism_id].y,
                        ),
                        actor_positions[peer_id],
                    )
                    weight = 1.0 / (1.0 + distance / 5.0)
                    weighted_sine += weight * math.sin(
                        actor_phases[peer_id] - theta
                    )
                sine = weighted_sine / max(1, len(peers))
            else:
                sine = math.sin(psi - theta)
            dtheta = organism.omega + coupling * pre_order * sine
            if (
                organism_id == "seat6_trickster"
                and self.seat6_audit_active
                and abs(sine) < 0.05
            ):
                # Break an exact theta6 == psi lock so negative coupling bites.
                dtheta += SEAT6_SYMMETRY_BREAK
            organism.phase = (theta + dt * dtheta) % TWO_PI
        post_order, post_psi = _order_parameter(self._phases())
        self.order_param_R = round(post_order, 4)
        self.mean_phase_psi = round(post_psi, 4)
        return {
            "mean_phase_psi": self.mean_phase_psi,
            "order_param_R": self.order_param_R,
            "phases": {
                organism_id: round(self.organisms[organism_id].phase, 4)
                for organism_id in BROKER_ROTATION
            },
            "player_phase": round(self.player_phase, 4),
            "seat6_audit_active": bool(self.seat6_audit_active),
        }

    def select_active_broker(self, *, context_fallow: bool = False) -> str:
        """Pick the single cortical broker (Seat-6 audit may preempt)."""
        order = BROKER_ROTATION
        if self.seat6_audit_active and not context_fallow:
            seat6 = self.organisms["seat6_trickster"]
            if not seat6.fallow_locked:
                self.active_broker = "seat6_trickster"
                self.preempted_by_seat6 = True
                return self.active_broker
        self.preempted_by_seat6 = False
        chosen: str | None = None
        for offset in range(len(order)):
            index = (self._broker_cursor + offset) % len(order)
            candidate = order[index]
            if context_fallow or not self.organisms[candidate].fallow_locked:
                chosen = candidate
                self._broker_cursor = (index + 1) % len(order)
                break
        if chosen is None:
            chosen = order[self._broker_cursor % len(order)]
            self._broker_cursor = (self._broker_cursor + 1) % len(order)
        self.active_broker = chosen
        return chosen

    # -- isolated organism metabolism + prediction ------------------------
    def _step_organism_kipu(
        self,
        organism: OrganismMind,
        context: Mapping[str, Any],
        player_action: str,
        received_kula: bool,
        context_fallow: bool,
    ) -> None:
        _raw, speed, cadence, wobble = _context_values(context)
        kind, base_magnitude = _base_metabolic_event(
            player_action, speed, cadence, wobble
        )
        if context_fallow:
            kind, base_magnitude = "idle", 1.0
        weights = ROLE_KIPU_WEIGHTS.get(organism.role, ROLE_KIPU_WEIGHTS["STEWARD"])
        events: list[tuple[str, float]] = [
            (kind, base_magnitude * weights.get(kind, 1.0))
        ]
        baseline_kind, baseline_magnitude = ROLE_BASELINE_EVENTS.get(
            organism.role, ("recall", 0.0)
        )
        if baseline_magnitude > 0.0 and not context_fallow:
            events.append((baseline_kind, baseline_magnitude))
        if received_kula and not context_fallow:
            events.append(("recall", 0.5 * weights.get("recall", 1.0)))
        if (
            self.seat6_audit_active
            and organism.organism_id == "seat6_trickster"
            and not context_fallow
        ):
            events.append(("peer_sync", 0.6 * weights.get("peer_sync", 1.0)))
        applied = False
        for event_kind, magnitude in events:
            magnitude = round(_clamp01(magnitude), 4)
            if magnitude <= 0.0:
                continue
            try:
                organism.kipu_state.apply(
                    {"kind": event_kind, "magnitude": magnitude}
                )
                applied = True
            except EventSchemaError:
                continue
        if not applied:
            organism.kipu_state.apply({"kind": "idle", "magnitude": 0.2})

    def _jepa_context(
        self,
        organism: OrganismMind,
        context: Mapping[str, Any],
        context_fallow: bool,
    ) -> dict[str, Any]:
        raw, speed, cadence, wobble = _context_values(context)
        return {
            "cadence": cadence,
            "distance_m": _clamp(
                _as_float(raw.get("distance_m", 0.0), 0.0), 0.0, 100000.0
            ),
            "fallow_locked": bool(context_fallow or organism.fallow_locked),
            "fish_collected": int(
                _clamp(_as_float(raw.get("fish_collected", 0.0), 0.0), 0.0, 500.0)
            ),
            "heat": round(organism.kipu_state.heat, 6),
            "mode": str(raw.get("mode", "ACTIVE")),
            "overpedal_streak": _clamp(
                _as_float(raw.get("overpedal_streak", 0.0), 0.0), 0.0, 20.0
            ),
            "reserves": round(organism.kipu_state.reserves, 6),
            "speed": speed,
            "wobble": wobble,
        }

    def _build_self_node(
        self, organism: OrganismMind, peer_decree: Any
    ) -> dict[str, Any]:
        if isinstance(peer_decree, GlyphDecree):
            peer = peer_decree.to_dict()
        elif isinstance(peer_decree, Mapping):
            peer = dict(peer_decree)
        else:
            peer = None
        return {
            "active_belief": organism.active_belief[:120],
            "expected_delta": {
                str(key): str(value)
                for key, value in sorted(organism.expected_delta.items())[:3]
            },
            "fallow_locked": bool(organism.fallow_locked),
            "heard_last_decree": bool(organism.heard_last_decree),
            "heat": round(organism.kipu_state.heat, 4),
            "in_hearth": bool(organism.in_hearth),
            "intent": organism.intent,
            "last_action": organism.last_action,
            "last_mood": organism.last_mood,
            "last_peer_decree": peer,
            "peer_decree": peer,
            "peer_reputation": organism.peer_reputation_snapshot(),
            "reserves": round(organism.kipu_state.reserves, 4),
            "ticks_since_action": int(organism.ticks_since_action),
        }

    def _passive_action(
        self,
        organism: OrganismMind,
        observation: Sequence[float],
        context_fallow: bool,
    ) -> str:
        if context_fallow or organism.fallow_locked:
            return "FALLOW_BREEZE"
        allowed = list(organism.allowed_actions)
        if not allowed:
            return "CHEER"
        heat = organism.kipu_state.heat
        reserves = organism.kipu_state.reserves
        wobble = _as_float(observation[2], 0.0) if len(observation) >= 3 else 0.0
        if heat >= 0.65:
            preferences = ["FALLOW_BREEZE", "GUST", "CHEER"]
        elif reserves <= 0.38:
            preferences = ["FISH_DROP", "CHEER", "FALLOW_BREEZE"]
        elif wobble >= 0.55:
            preferences = ["GUST", "CHEER", "TRICKSTER_BUMP", "FALLOW_BREEZE"]
        else:
            preferences = ["CHEER", "TAILWIND", "FISH_DROP", "GUST", "TRICKSTER_BUMP"]
        for candidate in preferences:
            if candidate in allowed:
                return candidate
        return allowed[0]

    def _tribal_context(
        self, organism: OrganismMind, peer_decree: Any
    ) -> dict[str, Any]:
        if isinstance(peer_decree, GlyphDecree):
            peer = peer_decree.to_dict()
        elif isinstance(peer_decree, Mapping):
            peer = dict(peer_decree)
        else:
            peer = None
        return {
            "kula_balances": {
                actor: round(self.kula_ledger.balances[actor], 4)
                for actor in KULA_ACTORS
            },
            "last_peer_decree": peer,
            "order_param_R": round(self.order_param_R, 4),
            "peer_reputation": organism.peer_reputation_snapshot(),
            "persona_hint": organism.persona_hint,
            "seat6_audit_active": bool(self.seat6_audit_active),
            "shamanic_role": organism.role,
        }

    def _build_decree(self, organism: OrganismMind, decision: Any) -> GlyphDecree:
        action = str(getattr(decision, "action", "") or "").upper()
        glyph = glyph_for_legacy_action(
            action,
            organism_id=organism.organism_id,
            role=organism.role,
            seat6_audit_active=bool(self.seat6_audit_active),
        )
        couplings = {
            "FLOW_TAILWIND": 0.35,
            "CROSSWIND_GUST": -0.15,
            "TIDE_DROP": 0.10,
            "SEAT6_DAMP": K_SEAT6_NEGATIVE if self.seat6_audit_active else -0.35,
            "FALLOW_HUSH": 0.0,
            "KULA_OFFER": 0.25,
            "KULA_CIRCULATE": 0.30,
            "KINTSUGI_MEND": 0.20,
            "PACE_CHEER": 0.15,
        }
        audit_override = (
            self.seat6_audit_active
            and organism.organism_id == "seat6_trickster"
            and action != "FALLOW_BREEZE"
        )
        if audit_override:
            glyph = "SEAT6_DAMP"
            coupling = K_SEAT6_NEGATIVE
            intensity = 0.85
            kula_delta = 0.0
        else:
            coupling = couplings.get(glyph, 0.0)
            intensity = 0.85 if glyph == "SEAT6_DAMP" else 0.6
            kula_delta = (
                0.75
                if glyph == "KULA_CIRCULATE"
                else (0.5 if glyph == "KULA_OFFER" else 0.0)
            )
        target = str(getattr(decision, "target", "player") or "player")
        if target not in KULA_ACTORS:
            target = "player"
        return GlyphDecree(
            seq=0,
            glyph=glyph,
            issuer=organism.organism_id,
            target=target,
            scope=GLYPH_SCOPES[glyph],
            params={
                "coupling": coupling,
                "intensity": intensity,
                "kula_delta": kula_delta,
            },
            shamanic_role=organism.role,
            cbf_proof="PASS",
            cbf_reason="",
            legacy_action=GLYPH_TO_LEGACY_ACTION[glyph],
        )

    def _verify_and_publish(
        self,
        organism: OrganismMind,
        decision: Any,
        *,
        context_fallow: bool = False,
    ) -> tuple[GlyphDecree, dict[str, Any] | None]:
        raw = self._build_decree(organism, decision)
        if self.spatial_mode:
            raw = replace(
                raw,
                issuer_pos=(round(organism.x, 4), round(organism.y, 4)),
                heard_by=self._heard_by_issuer(organism),
            )
        kipu_state: Any = organism.kipu_state
        if context_fallow:
            kipu_state = {
                "fallow_locked": True,
                "heat": organism.kipu_state.heat,
                "posture": POSTURE_FALLOW,
                "reserves": organism.kipu_state.reserves,
            }
        handoff_distance: float | None = None
        if self.spatial_mode and raw.target != "world_commons":
            issuer_pos = self._actor_position(organism.organism_id)
            target_pos = self._actor_position(raw.target)
            if issuer_pos is not None and target_pos is not None:
                handoff_distance = _distance(issuer_pos, target_pos)
        verified = verify_glyph_decree(
            raw,
            kipu_state,
            self.kula_ledger.balances.get(organism.organism_id, 0.0),
            handoff_distance=handoff_distance,
            max_handoff_radius=HANDOFF_RADIUS,
        )
        stored = self.glyph_bus.publish(verified)
        transfer = None
        raw_params = raw.params if isinstance(raw.params, Mapping) else {}
        raw_kula_delta = _as_float(raw_params.get("kula_delta", 0.0), 0.0)
        params = stored.params if isinstance(stored.params, Mapping) else {}
        kula_delta = _as_float(params.get("kula_delta", 0.0), 0.0)
        if (
            self.spatial_mode
            and raw_kula_delta > 0.0
            and stored.cbf_reason == "kula_out_of_handoff_range"
            and stored.target in self.kula_ledger.balances
            and stored.target != stored.issuer
        ):
            transfer = {
                "amount": 0.0,
                "from": stored.issuer,
                "status": "out_of_handoff_range",
                "to": stored.target,
            }
        if (
            kula_delta > 0.0
            and stored.target in self.kula_ledger.balances
            and stored.target != stored.issuer
        ):
            amount = self.kula_ledger.transfer(
                stored.issuer, stored.target, kula_delta
            )
            transfer = {
                "amount": amount,
                "from": stored.issuer,
                "to": stored.target,
            }
            if amount > 0.0:
                # Circulation is soothing: the issuer sheds a little heat.
                try:
                    organism.kipu_state.apply(
                        {"kind": "idle", "magnitude": 0.25}
                    )
                except EventSchemaError:
                    pass
                if self.spatial_mode:
                    target_organism = self.organisms.get(stored.target)
                    if target_organism is not None:
                        needy = bool(
                            target_organism.fallow_locked
                            or target_organism.kipu_state.reserves < 0.45
                        )
                        self._apply_survival_aid(
                            target_organism, amount
                        )
                        target_organism.update_reputation(
                            stored.issuer, 0.18 if needy else 0.12
                        )
        return stored, transfer

    def _organisms_snapshot(self, org_root: Path | None) -> dict[str, dict[str, Any]]:
        snapshot: dict[str, dict[str, Any]] = {}
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            learned = (
                load_learned_priors(organism_id, org_root)
                if org_root is not None
                else []
            )
            peer = self._peer_decree_for(organism_id)
            peer_dict = peer.to_dict() if peer is not None else None
            organism.heard_last_decree = peer is not None
            organism.last_peer_decree = peer_dict
            node = self._build_self_node(organism, peer_dict)
            entry = organism.to_snapshot(
                learned_priors=learned, self_node=node
            )
            entry["jepa_source"] = self.jepa_source
            entry["peer_reputation"] = organism.peer_reputation_snapshot()
            snapshot[organism_id] = entry
        return snapshot

    def state_snapshot(self) -> dict[str, Any]:
        """Current tribal state (order parameter, kula, decrees, all minds)."""
        org_root = organism_root(self.saves_dir, self.student_id)
        return {
            "active_broker": self.active_broker,
            "jepa_source": self.jepa_source,
            "kula": self.kula_ledger.snapshot(),
            "mpc_scores": dict(self.last_mpc_scores),
            "order_param_R": round(self.order_param_R, 4),
            "order_param_psi": round(self.mean_phase_psi, 4),
            "organisms": self._organisms_snapshot(org_root),
            "phases": {
                organism_id: round(self.organisms[organism_id].phase, 4)
                for organism_id in BROKER_ROTATION
            },
            "player_phase": round(self.player_phase, 4),
            "preempted_by_seat6": bool(self.preempted_by_seat6),
            "recent_decrees": self.glyph_bus.recent_dicts(8),
            "seat6_audit_active": bool(self.seat6_audit_active),
            "spatial": self.spatial_snapshot(),
            "spatial_mode": bool(self.spatial_mode),
            "student_id": self.student_id,
        }

    def snapshot(self) -> dict[str, Any]:
        """Alias for :meth:`state_snapshot`."""
        return self.state_snapshot()

    def consolidate(self) -> dict[str, Any]:
        """Run this student's divergent three-organism dream consolidation."""
        return consolidate_tribe(
            self.student_id,
            self.saves_dir,
            sidecar_client=self.sidecar_client,
            peer_reputation={
                organism_id: self.organisms[
                    organism_id
                ].peer_reputation_snapshot()
                for organism_id in BROKER_ROTATION
            },
        )

    def _advance_kipu(
        self,
        context_map: Mapping[str, Any],
        player_action: str,
        context_fallow: bool,
        received_kula: Mapping[str, bool],
    ) -> None:
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            organism.ticks_since_action = min(9999, organism.ticks_since_action + 1)
            self._step_organism_kipu(
                organism,
                context_map,
                player_action,
                bool(received_kula.get(organism_id, False)),
                context_fallow,
            )

    def _world_state_vec(self) -> list[float]:
        heats = [
            self.organisms[organism_id].kipu_state.heat
            for organism_id in BROKER_ROTATION
        ]
        reserves = [
            self.organisms[organism_id].kipu_state.reserves
            for organism_id in BROKER_ROTATION
        ]
        _top_actor, share = self.kula_ledger.hoard_share()
        count = max(1, len(heats))
        return [
            round(_as_float(self.order_param_R), 4),
            1.0 if self.seat6_audit_active else 0.0,
            round(share, 4),
            round(
                _clamp01(self.kula_ledger.balances.get("player", 0.0) / TOTAL_KULA),
                4,
            ),
            round(sum(heats) / count, 4),
            round(sum(reserves) / count, 4),
            round(min(heats) if heats else 0.0, 4),
            round(max(heats) if heats else 0.0, 4),
        ]

    def _self_vec(
        self, organism: OrganismMind, context_map: Mapping[str, Any]
    ) -> list[float]:
        _raw, speed, cadence, wobble = _context_values(context_map)
        balance = self.kula_ledger.balances.get(organism.organism_id, 0.0)
        return [
            round(_clamp01(speed / 11.5), 4),
            round(_clamp01(cadence / 3.0), 4),
            round(_clamp01(wobble), 4),
            round(_as_float(organism.kipu_state.heat, 0.5), 4),
            round(_as_float(organism.kipu_state.reserves, 0.5), 4),
            round(_clamp01(balance / TOTAL_KULA), 4),
        ]

    def _candidate_glyphs(self, active_organism: str) -> list[str]:
        organism = self.organisms[active_organism]
        glyphs: list[str] = []
        for action in organism.allowed_actions:
            glyph = glyph_for_legacy_action(
                action,
                organism_id=organism.organism_id,
                role=organism.role,
                seat6_audit_active=bool(self.seat6_audit_active),
            )
            if glyph not in glyphs:
                glyphs.append(glyph)
        if (
            self.seat6_audit_active
            and active_organism == "seat6_trickster"
            and "SEAT6_DAMP" not in glyphs
        ):
            glyphs.insert(0, "SEAT6_DAMP")
        return glyphs

    def _prepare_turn(
        self,
        context_map: Mapping[str, Any],
        player_action: str,
        context_fallow: bool,
        received_kula: Mapping[str, bool],
        *,
        active: str | None = None,
        student_id: str = "demo",
    ) -> dict[str, dict[str, Any]]:
        step_data: dict[str, dict[str, Any]] = {}
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            jepa_context = self._jepa_context(organism, context_map, context_fallow)
            observation_result = organism.world_model.observe(
                organism_id, jepa_context, organism.kipu_state
            )
            observation = observation_result["observation"]
            actual_deltas = observation_result["actual_deltas"]
            verdict, reason = grade_expected_delta(
                dict(organism.expected_delta), actual_deltas
            )
            peer = self._peer_decree_for(organism_id)
            peer_dict = peer.to_dict() if peer is not None else None
            organism.heard_last_decree = peer is not None
            node = self._build_self_node(organism, peer_dict)
            organism.last_self_node = dict(node)
            organism.last_peer_decree = peer_dict
            organism.last_surprise_l2 = round(
                _as_float(observation_result["surprise_l2"]), 4
            )
            organism.last_drifted_dims = list(observation_result["drifted_dims"])
            organism.last_regime = str(observation_result["regime"])
            organism.last_hypothesis_verdict = verdict
            organism.hypothesis_reason = reason
            organism.last_actual_deltas = dict(actual_deltas)
            counterfactuals = organism.world_model.score_counterfactuals(
                observation, list(organism.allowed_actions), organism.kipu_state
            )
            step_data[organism_id] = {
                "actual_deltas": actual_deltas,
                "cbf_ok": False,
                "counterfactuals": counterfactuals,
                "decree": None,
                "gate": "",
                "line": "",
                "model_id": "",
                "observation": observation,
                "peer_decree": peer_dict,
                "prev_belief": str(organism.active_belief),
                "reason": reason,
                "regime_similarity": observation_result.get(
                    "regime_similarity", 0.0
                ),
                "self_node": node,
                "source": "",
                "verdict": verdict,
                "was_broker": False,
            }

        world_state_vec = self._world_state_vec()
        self_vecs = {
            organism_id: self._self_vec(
                self.organisms[organism_id], context_map
            )
            for organism_id in BROKER_ROTATION
        }
        self.last_world_state_vec = list(world_state_vec)
        self.last_self_vecs = {
            organism_id: list(values)
            for organism_id, values in self_vecs.items()
        }
        sidecar_used = False
        mpc_scores: dict[str, float] = {}
        if self.sidecar_client is not None and active is not None:
            try:
                response = self.sidecar_client.step_tribe(
                    world_state_vec=list(world_state_vec),
                    self_vecs={
                        organism_id: list(values)
                        for organism_id, values in self_vecs.items()
                    },
                    active_broker=str(active),
                    seat6_audit_active=bool(self.seat6_audit_active),
                    candidate_glyphs=self._candidate_glyphs(active),
                    horizon=5,
                    student_id=student_id,
                )
            except TypeError:
                try:
                    response = self.sidecar_client.step_tribe(
                        world_state_vec=list(world_state_vec),
                        self_vecs={
                            organism_id: list(values)
                            for organism_id, values in self_vecs.items()
                        },
                        active_broker=str(active),
                        seat6_audit_active=bool(self.seat6_audit_active),
                        candidate_glyphs=self._candidate_glyphs(active),
                        horizon=5,
                    )
                except Exception:
                    response = None
            except Exception:
                response = None
            if (
                isinstance(response, Mapping)
                and response.get("ok", True) is not False
            ):
                sidecar_organisms = response.get("organisms")
                if not isinstance(sidecar_organisms, Mapping):
                    sidecar_organisms = {
                        organism_id: response.get(organism_id)
                        for organism_id in BROKER_ROTATION
                        if isinstance(response.get(organism_id), Mapping)
                    }
                if (
                    isinstance(sidecar_organisms, Mapping)
                    and sidecar_organisms
                ):
                    for organism_id in BROKER_ROTATION:
                        item = sidecar_organisms.get(organism_id)
                        if not isinstance(item, Mapping):
                            continue
                        organism = self.organisms[organism_id]
                        if "surprise_l2" in item:
                            organism.last_surprise_l2 = round(
                                _as_float(
                                    item.get("surprise_l2"),
                                    organism.last_surprise_l2,
                                ),
                                4,
                            )
                        if item.get("regime"):
                            organism.last_regime = str(
                                item.get("regime")
                            )[:48]
                        if isinstance(
                            item.get("drifted_dims"), (list, tuple)
                        ):
                            organism.last_drifted_dims = [
                                str(value)[:32]
                                for value in list(item["drifted_dims"])[:2]
                            ]
                    sidecar_used = True
                    raw_scores = response.get("mpc_scores")
                    if isinstance(raw_scores, Mapping):
                        mpc_scores = {
                            str(key).upper(): round(
                                _as_float(value, 0.0), 4
                            )
                            for key, value in sorted(
                                raw_scores.items(),
                                key=lambda entry: str(entry[0]),
                            )
                        }
        self.jepa_source = (
            "sidecar" if sidecar_used else "analytic_fallback"
        )
        self.last_mpc_scores = dict(mpc_scores)
        for organism_id in BROKER_ROTATION:
            data = step_data[organism_id]
            data["self_vec"] = list(self_vecs[organism_id])
            data["world_state_vec"] = list(world_state_vec)
            data["jepa_source"] = self.jepa_source
            data["mpc_scores"] = (
                dict(mpc_scores) if organism_id == active else {}
            )
            if self.spatial_mode:
                organism = self.organisms[organism_id]
                peer_dict = data.get("peer_decree")
                if isinstance(peer_dict, Mapping):
                    issuer = str(peer_dict.get("issuer") or "")
                    if (
                        issuer
                        and issuer != organism_id
                        and issuer in organism.peer_reputation
                    ):
                        verdict = str(data.get("verdict") or "")
                        surprise = _as_float(
                            organism.last_surprise_l2, 0.0
                        )
                        if verdict == "FALSIFIED" or surprise >= 0.30:
                            organism.update_reputation(issuer, -0.08)
                        elif verdict == "CONFIRMED" or surprise < 0.15:
                            organism.update_reputation(issuer, 0.04)
                organism.last_self_node = self._build_self_node(
                    organism, peer_dict
                )
                data["self_node"] = dict(organism.last_self_node)
        return step_data

    def _run_broker(
        self,
        active: str,
        step_data: dict[str, dict[str, Any]],
        context_map: Mapping[str, Any],
        player_action: str,
        llm_worker: Any,
        transport: Any,
        org_root: Path,
        context_fallow: bool,
    ) -> tuple[GlyphDecree, dict[str, Any] | None]:
        broker = self.organisms[active]
        data = step_data[active]
        raw, speed, cadence, wobble = _context_values(context_map)
        learned_priors = load_learned_priors(active, org_root)
        broker_context = {
            "cadence": cadence,
            "distance_m": _clamp(
                _as_float(raw.get("distance_m", 0.0), 0.0), 0.0, 100000.0
            ),
            "fallow_locked": bool(context_fallow or broker.fallow_locked),
            "fish_collected": int(
                _clamp(_as_float(raw.get("fish_collected", 0.0), 0.0), 0.0, 500.0)
            ),
            "heat": round(broker.kipu_state.heat, 6),
            "mode": str(raw.get("mode", "ACTIVE")),
            "overpedal_streak": _clamp(
                _as_float(raw.get("overpedal_streak", 0.0), 0.0), 0.0, 20.0
            ),
            "reserves": round(broker.kipu_state.reserves, 6),
            "speed": speed,
            "wobble": wobble,
        }
        jepa_observation = {
            "counterfactuals": data["counterfactuals"],
            "drifted_dims": list(broker.last_drifted_dims),
            "observation": list(data["observation"]),
            "regime": broker.last_regime,
            "regime_similarity": data.get("regime_similarity", 0.0),
            "surprise_l2": broker.last_surprise_l2,
        }
        tribal_context = self._tribal_context(broker, data["peer_decree"])
        if self.last_mpc_scores:
            tribal_context["mpc_scores"] = dict(self.last_mpc_scores)
        payload = {
            "allowed_actions": list(broker.allowed_actions),
            "context": broker_context,
            "jepa_observation": jepa_observation,
            "learned_priors": learned_priors,
            "player_action": str(player_action or ""),
            "prev_hypothesis": {
                "prev_belief": data["prev_belief"],
                "reason": data["reason"],
                "verdict": data["verdict"],
            },
            "self_node": data["self_node"],
            "speaker": active,
            "tribal_context": tribal_context,
        }
        decision = handle_npc_turn(
            payload,
            manifest=self.manifest,
            worker=llm_worker,
            transport=transport,
            kipu_state=broker.kipu_state,
        )
        stored, transfer = self._verify_and_publish(
            broker, decision, context_fallow=context_fallow
        )
        effective_action = stored.legacy_action or decision.action
        cf_effective = _find_counterfactual(
            data["counterfactuals"], effective_action
        )
        cf_decision = _find_counterfactual(data["counterfactuals"], decision.action)
        chosen_cf = cf_effective or cf_decision
        cbf_ok = bool((chosen_cf or {}).get("cbf_ok", False))
        commit_action = (
            effective_action if cf_effective is not None else decision.action
        )
        broker.world_model.commit_prediction(
            active, commit_action, data["counterfactuals"]
        )
        broker.last_action = effective_action
        broker.last_mood = str(decision.mood or broker.last_mood or "steady")
        broker.active_belief = str(
            decision.belief_update
            or ("%s in %s" % (effective_action, broker.last_regime or "UNKNOWN"))
        )
        broker.expected_delta = dict(decision.expected_delta)
        broker.ticks_since_action = 0
        broker.turns_brokered += 1
        broker.last_was_broker = True
        broker.last_gate = str(decision.gate_action)
        broker.last_cbf_ok = cbf_ok
        broker.last_model_id = str(decision.model_id)
        broker.last_source = str(decision.source)
        data.update(
            {
                "cbf_ok": cbf_ok,
                "decree": stored.to_dict(),
                "gate": str(decision.gate_action),
                "line": str(decision.line),
                "model_id": str(decision.model_id),
                "source": str(decision.source),
                "was_broker": True,
            }
        )
        return stored, transfer

    def _run_non_brokers(
        self,
        active: str,
        step_data: dict[str, dict[str, Any]],
        context_fallow: bool,
    ) -> None:
        for organism_id in BROKER_ROTATION:
            if organism_id == active:
                continue
            organism = self.organisms[organism_id]
            data = step_data[organism_id]
            passive_action = self._passive_action(
                organism, data["observation"], context_fallow
            )
            counterfactual = _find_counterfactual(
                data["counterfactuals"], passive_action
            )
            if counterfactual is None and data["counterfactuals"]:
                counterfactual = dict(data["counterfactuals"][0])
                passive_action = str(counterfactual.get("action") or passive_action)
            organism.world_model.commit_prediction(
                organism_id, passive_action, data["counterfactuals"]
            )
            organism.last_action = passive_action
            organism.last_mood = "autonomic"
            organism.active_belief = "autonomic %s in %s" % (
                passive_action,
                organism.last_regime or "UNKNOWN",
            )
            organism.expected_delta = default_expected_delta(
                passive_action,
                counterfactual=counterfactual,
                observation=data["observation"],
            )
            organism.ticks_since_action = 0
            organism.last_was_broker = False
            organism.last_gate = (
                "AUTONOMIC_FALLOW"
                if (context_fallow or organism.fallow_locked)
                else "AUTONOMIC"
            )
            organism.last_cbf_ok = bool((counterfactual or {}).get("cbf_ok", False))
            organism.last_model_id = "autonomic"
            organism.last_source = "autonomic"
            data.update(
                {
                    "cbf_ok": organism.last_cbf_ok,
                    "decree": None,
                    "gate": organism.last_gate,
                    "line": "",
                    "model_id": "autonomic",
                    "source": "autonomic",
                    "was_broker": False,
                }
            )

    def _archive_organisms(
        self,
        saves: Path,
        student_id: str,
        step_data: dict[str, dict[str, Any]],
    ) -> dict[str, int]:
        archived: dict[str, int] = {}
        for organism_id in BROKER_ROTATION:
            organism = self.organisms[organism_id]
            data = step_data[organism_id]
            org_dir = organism_save_dir(saves, student_id, organism_id)
            record = {
                "action": organism.last_action,
                "actual_deltas": dict(organism.last_actual_deltas),
                "belief_update": organism.active_belief,
                "cbf_ok": bool(data["cbf_ok"]),
                "decree": data["decree"],
                "drifted_dims": list(organism.last_drifted_dims),
                "expected_delta": dict(organism.expected_delta),
                "gate": data["gate"],
                "heard_last_decree": bool(
                    organism.heard_last_decree
                ),
                "hypothesis_reason": organism.hypothesis_reason,
                "in_hearth": bool(organism.in_hearth),
                "intent": organism.intent,
                "jepa_source": data.get("jepa_source", self.jepa_source),
                "kind": "game.self_turn",
                "kula_balance": round(
                    self.kula_ledger.balances[organism_id], 4
                ),
                "line": data["line"],
                "model_id": data["model_id"],
                "mood": organism.last_mood,
                "mpc_scores": dict(data.get("mpc_scores") or {}),
                "order_param_R": round(self.order_param_R, 4),
                "organism_id": organism_id,
                "peer_decree": data["peer_decree"],
                "peer_reputation": organism.peer_reputation_snapshot(),
                "prev_hypothesis_verdict": organism.last_hypothesis_verdict,
                "regime": organism.last_regime,
                "seat6_audit_active": bool(self.seat6_audit_active),
                "self_node": data["self_node"],
                "self_vec": list(data.get("self_vec") or []),
                "source": data["source"],
                "spatial_mode": bool(self.spatial_mode),
                "student_id": student_id,
                "surprise_l2": round(organism.last_surprise_l2, 4),
                "was_broker": bool(data["was_broker"]),
                "world_state_vec": list(data.get("world_state_vec") or []),
                "x": round(organism.x, 4),
                "y": round(organism.y, 4),
            }
            stored = SimArchive(org_dir / ARCHIVE_FILENAME).append(record)
            archived[organism_id] = int(stored["seq"])
        return archived

    def step(
        self,
        context: Mapping[str, Any] | None = None,
        player_action: str = "",
        llm_worker: Any = None,
        saves_dir: Path | str | None = None,
        student_id: str | None = None,
        kula_gift_to: str | None = None,
        kula_gift_amount: float = 0.0,
        *,
        transport: Any = None,
        spatial_mode: bool | None = None,
        player_pos: Any = None,
        player_move: Any = None,
    ) -> dict[str, Any]:
        """Advance the shared world one tick with exactly one LLM broker call."""
        context_map = dict(context) if isinstance(context, Mapping) else {}
        student_id = validate_student_id(student_id or self.student_id)
        saves = Path(saves_dir) if saves_dir is not None else self.saves_dir
        self.saves_dir = saves
        org_root = organism_root(saves, student_id)
        context_fallow = bool(context_map.get("fallow_locked", False))
        _raw, _speed, cadence, _wobble = _context_values(context_map)

        spatial_active = bool(
            self.spatial_mode
            or spatial_mode
            or player_pos is not None
            or player_move is not None
        )
        if spatial_active:
            self.spatial_mode = True
            self._update_player_position(
                context_map,
                player_pos=player_pos,
                player_move=player_move,
            )
            self._regenerate_nodes()

        gift_actual = 0.0
        player_gift_status = "none"
        gift_to = str(kula_gift_to) if kula_gift_to else None
        if gift_to in self.kula_ledger.balances and gift_to != "player":
            blocked = False
            if spatial_active and gift_to in self.organisms:
                recipient = self.organisms[gift_to]
                distance = _distance(
                    (self.player_pos[0], self.player_pos[1]),
                    (recipient.x, recipient.y),
                )
                if distance > HANDOFF_RADIUS:
                    blocked = True
                    player_gift_status = "out_of_handoff_range"
            if not blocked:
                needy = False
                if spatial_active and gift_to in self.organisms:
                    recipient = self.organisms[gift_to]
                    needy = bool(
                        recipient.fallow_locked
                        or recipient.kipu_state.reserves < 0.45
                    )
                gift_actual = self.kula_ledger.transfer(
                    "player", gift_to, kula_gift_amount
                )
                if gift_actual > 0.0:
                    player_gift_status = "delivered"
                    if spatial_active and gift_to in self.organisms:
                        recipient = self.organisms[gift_to]
                        self._apply_survival_aid(
                            recipient, gift_actual
                        )
                        recipient.update_reputation(
                            "player", 0.18 if needy else 0.12
                        )
        self.last_player_gift_status = player_gift_status
        demurrage_events = self.kula_ledger.apply_demurrage()
        received_kula = {
            organism_id: bool(gift_to == organism_id and gift_actual > 0.0)
            for organism_id in BROKER_ROTATION
        }

        self.step_kuramoto(
            cadence, dt=0.25, spatial=spatial_active
        )
        self._advance_kipu(
            context_map, player_action, context_fallow, received_kula
        )
        active = self.select_active_broker(context_fallow=context_fallow)
        if spatial_active:
            self._apply_spatial_broadcast_burn(
                active, context_fallow
            )
        step_data = self._prepare_turn(
            context_map,
            player_action,
            context_fallow,
            received_kula,
            active=active,
            student_id=student_id,
        )
        stored_decree, kula_transfer = self._run_broker(
            active,
            step_data,
            context_map,
            player_action,
            llm_worker,
            transport,
            org_root,
            context_fallow,
        )
        if self.jepa_source == "sidecar" and self.sidecar_client is not None:
            try:
                self.sidecar_client.commit_tribe(
                    decree=stored_decree.to_dict(),
                    world_state_vec=list(self.last_world_state_vec),
                    self_vecs={
                        organism_id: list(values)
                        for organism_id, values in self.last_self_vecs.items()
                    },
                    active_broker=active,
                    student_id=student_id,
                )
            except TypeError:
                try:
                    self.sidecar_client.commit_tribe(stored_decree.to_dict())
                except Exception:
                    pass
            except Exception:
                pass
        self._run_non_brokers(active, step_data, context_fallow)
        if spatial_active:
            self._step_spatial_survival()
            self._apply_hoard_reputation()
            self._decay_reputations()
        archived = self._archive_organisms(saves, student_id, step_data)

        snapshot = self.state_snapshot()
        broker_organism = self.organisms[active]
        broker_data = step_data.get(active) or {}
        snapshot.update(
            {
                "archived_seq": archived,
                "belief_update": broker_organism.active_belief,
                "decree": stored_decree.to_dict(),
                "gate": broker_organism.last_gate,
                "jepa_source": self.jepa_source,
                "kula_gift": {
                    "amount": gift_actual,
                    "from": "player",
                    "status": self.last_player_gift_status,
                    "to": gift_to,
                },
                "kula_transfer": kula_transfer,
                "line": str(broker_data.get("line") or ""),
                "model_id": broker_organism.last_model_id,
                "mpc_scores": dict(self.last_mpc_scores),
                "player_gift_status": self.last_player_gift_status,
                "settled_demurrage_events": demurrage_events,
                "source": broker_organism.last_source,
                "spatial": self.spatial_snapshot(),
            }
        )
        self.last_step = snapshot
        return snapshot


def _latest_peer_reputation(
    organism_dir: Path,
) -> dict[str, float] | None:
    archive_path = organism_dir / ARCHIVE_FILENAME
    if not archive_path.is_file():
        return None
    try:
        records = SimArchive(archive_path).read_all()
    except CharterViolation:
        return None
    for record in reversed(records):
        raw = record.get("peer_reputation")
        if not isinstance(raw, Mapping):
            continue
        return {
            str(peer_id): round(_clamp01(value, PEER_REPUTATION_INITIAL), 4)
            for peer_id, value in sorted(
                raw.items(), key=lambda item: str(item[0])
            )
        }
    return None


def _render_chronicle(
    student_id: str,
    reports: Mapping[str, Mapping[str, Any]],
    peer_reputation: Mapping[str, Mapping[str, Any]] | None = None,
) -> str:
    lines = [
        "# TRIBAL_CHRONICLE — %s" % student_id,
        "",
        "## Surprise & Hypothesis Profile",
        "",
        "| organism | turns | mean_surprise_l2 | max_surprise_l2 | confirmed | falsified | error_traces |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for organism_id in ORGANISM_ROSTER:
        report = reports.get(organism_id) or {}
        lines.append(
            "| %s | %d | %.4f | %.4f | %d | %d | %d |"
            % (
                organism_id,
                int(report.get("turns_analyzed", 0) or 0),
                _as_float(report.get("mean_surprise_l2", 0.0), 0.0),
                _as_float(report.get("max_surprise_l2", 0.0), 0.0),
                int(report.get("confirmed_count", 0) or 0),
                int(report.get("falsified_count", 0) or 0),
                int(report.get("error_trace_count", 0) or 0),
            )
        )
    lines.extend(["", "## Regime Splits", ""])
    for organism_id in ORGANISM_ROSTER:
        report = reports.get(organism_id) or {}
        counts = report.get("regime_counts") or {}
        if counts:
            summary = ", ".join(
                "%s=%d" % (name, int(counts[name]))
                for name in sorted(counts)
            )
        else:
            summary = "(none)"
        lines.append("- %s: %s" % (organism_id, summary))
    lines.extend(["", "## Divergent Distilled Priors", ""])
    for organism_id in ORGANISM_ROSTER:
        report = reports.get(organism_id) or {}
        priors = [str(prior) for prior in report.get("learned_priors") or []]
        lines.append("### %s" % organism_id)
        if priors:
            lines.extend("- %s" % prior for prior in priors)
        else:
            lines.append("- (none yet)")
        lines.append("")
    reputation_rows: dict[str, dict[str, float]] = {}
    for organism_id in ORGANISM_ROSTER:
        raw = None
        if isinstance(peer_reputation, Mapping):
            raw = peer_reputation.get(organism_id)
        if not isinstance(raw, Mapping):
            raw = (reports.get(organism_id) or {}).get(
                "peer_reputation"
            )
        if isinstance(raw, Mapping):
            reputation_rows[organism_id] = {
                str(peer_id): round(
                    _clamp01(value, PEER_REPUTATION_INITIAL), 4
                )
                for peer_id, value in sorted(
                    raw.items(), key=lambda item: str(item[0])
                )
            }
    if reputation_rows:
        lines.extend(
            [
                "## Peer Reputation Matrix",
                "",
                "| organism | player | harbor_keeper | tide_weaver | seat6_trickster |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for organism_id in ORGANISM_ROSTER:
            row = reputation_rows.get(organism_id, {})
            cells = []
            for target in ("player",) + ORGANISM_ROSTER:
                if target == organism_id:
                    cells.append("—")
                else:
                    cells.append(
                        "%.4f"
                        % _clamp01(
                            row.get(target, PEER_REPUTATION_INITIAL),
                            PEER_REPUTATION_INITIAL,
                        )
                    )
            lines.append(
                "| %s | %s |" % (organism_id, " | ".join(cells))
            )
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def consolidate_tribe(
    student_id: str,
    saves_dir: Path | str,
    sidecar_client: Any = None,
    peer_reputation: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run each organism's dream cycle independently, then write chronicle.

    When a healthy sidecar client is available and enough transitions exist,
    two-phase VICReg/EMA + isolated-head training runs in the sidecar and its
    metrics are attached as ``jepa_training`` (never written into the
    deterministic journal/priors/chronicle files).
    """
    student_id = validate_student_id(student_id)
    org_root = organism_root(saves_dir, student_id)
    reports: dict[str, dict[str, Any]] = {}
    reputation_by_organism: dict[str, dict[str, float] | None] = {}
    for organism_id in ORGANISM_ROSTER:
        org_dir = organism_save_dir(saves_dir, student_id, organism_id)
        org_dir.mkdir(parents=True, exist_ok=True)
        raw_reputation = None
        if isinstance(peer_reputation, Mapping):
            candidate = peer_reputation.get(organism_id)
            if isinstance(candidate, Mapping):
                raw_reputation = {
                    str(peer_id): round(
                        _clamp01(value, PEER_REPUTATION_INITIAL), 4
                    )
                    for peer_id, value in sorted(
                        candidate.items(), key=lambda item: str(item[0])
                    )
                }
        if raw_reputation is None:
            raw_reputation = _latest_peer_reputation(org_dir)
        reputation_by_organism[organism_id] = raw_reputation
        reports[organism_id] = run_dream_cycle(
            organism_id,
            org_root,
            peer_reputation=raw_reputation,
        )
    chronicle_path = org_root / TRIBAL_CHRONICLE_FILENAME
    atomic_write_text(
        chronicle_path,
        _render_chronicle(
            student_id,
            reports,
            peer_reputation=reputation_by_organism,
        ),
    )

    if sidecar_client is None:
        sidecar_client = _sidecar_client_from_env()

    transitions_by_organism: dict[str, list[dict[str, Any]]] = {}
    total_transitions = 0
    for organism_id in ORGANISM_ROSTER:
        transitions = extract_jepa_transitions(organism_id, org_root)
        transitions_by_organism[organism_id] = transitions
        total_transitions += len(transitions)

    jepa_training: dict[str, Any]
    if sidecar_client is None or total_transitions < 4:
        jepa_training = {"status": "skipped_sidecar_offline"}
    else:
        try:
            response = sidecar_client.train_offline(
                transitions_by_organism, student_id=student_id
            )
        except TypeError:
            try:
                response = sidecar_client.train_offline(
                    transitions_by_organism
                )
            except Exception:
                response = None
        except Exception:
            response = None
        if (
            isinstance(response, Mapping)
            and response.get("ok", True) is not False
        ):
            jepa_training = dict(response)
        else:
            jepa_training = {"status": "skipped_sidecar_offline"}

    return {
        "auto_merge": False,
        "chronicle_path": str(chronicle_path),
        "jepa_training": jepa_training,
        "organisms": reports,
        "reports": reports,
        "student_id": student_id,
    }


__all__ = [
    "ARENA_RADIUS",
    "BROKER_ROTATION",
    "DEFAULT_MAX_SPEEDS",
    "DEFAULT_ORGANISMS",
    "DEFAULT_RESOURCE_NODE_LAYOUT",
    "DEFAULT_SPAWN_POSITIONS",
    "DEMURRAGE_RATE",
    "GLYPH_TO_LEGACY_ACTION",
    "GlyphBus",
    "GlyphDecree",
    "HANDOFF_RADIUS",
    "HARVEST_RADIUS",
    "HEARING_RADIUS",
    "HEARTH_POS",
    "HEARTH_RADIUS",
    "HOARD_SHARE_THRESHOLD",
    "KULA_ACTORS",
    "KULA_CIRCULATING_ACTORS",
    "K_POSITIVE",
    "K_SEAT6_NEGATIVE",
    "KulaLedger",
    "ORGANISMS_SUBDIR",
    "ORGANISM_PROFILES",
    "ORGANISM_ROSTER",
    "OrganismMind",
    "OrganismProfile",
    "PLAYER_DEFAULT_POS",
    "PEER_REPUTATION_INITIAL",
    "ResourceNode",
    "SEAT6_AUDIT_R_THRESHOLD",
    "SOFT_CAP",
    "TOTAL_KULA",
    "TRIBAL_CHRONICLE_FILENAME",
    "TribalCircle",
    "consolidate_tribe",
    "organism_root",
    "organism_save_dir",
    "validate_student_id",
    "verify_glyph_decree",
]
