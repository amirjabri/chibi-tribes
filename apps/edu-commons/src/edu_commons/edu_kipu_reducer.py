"""The Kipu graph reducer: bounded events in, ``CyberneticGraphSnapshot`` out.

Pure standard library, built on the Tier 0-2 helpers in ``core.harness``. It
turns normalized :class:`EduEvent` dicts into bounded deltas across the five
Hearth nodes (``desk``, ``thermal_core``, ``solar_plant``, ``lora_radio``,
``memory_jar``), and every tick emits the exact dict schema that
``apps/dialectic-lab/jepa_sidecar.py`` (Tier 3B) accepts via
``snapshot_from_dict``.

Three invariants, all inherited from the charter:

* **Slew clamp** — no node moves by more than ``max_slew_per_event`` (0.15)
  in one event, whatever the raw event asks for.
* **Fallow hysteresis** — two thresholds, not one: enter when
  ``reserves <= enter_reserves`` or ``heat >= enter_heat``, release only when
  ``reserves >= release_reserves`` *and* ``heat <= release_heat``.
* **Solo demurrage bypass** — when ``peer_count == 1`` there is nobody to
  hoard against, so the hoarding decay is switched off and a local ``remix``
  emits a Kula pulse from ``memory_jar`` instead of requiring a peer ring of
  ``kula_ring_min_hops`` hops.

Derived vitals::

    reserves = (solar_plant + memory_jar) / 2
    heat     = (thermal_core + lora_radio) / 2
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from core.harness.canonical import quantize
from core.harness.charter import CharterViolation, require
from core.harness.edu_grammar_ext import FallowThresholds
from core.harness.graph_snapshot import CyberneticGraphSnapshot, SnapshotEdge
from core.harness.numeric import clamp01, slew_limit

#: The five Hearth nodes, in canonical order.
HEARTH_NODES = ("desk", "thermal_core", "solar_plant", "lora_radio", "memory_jar")

#: Starting value for every node before any event.
INITIAL_NODE_VALUE = 0.5

POSTURE_NOMINAL = "NOMINAL"
POSTURE_FALLOW = "FALLOW_LOCK"

#: Fixed coupling topology; the order fixes the snapshot edge order.
HEARTH_EDGES = (
    ("solar_plant", "desk"),
    ("solar_plant", "thermal_core"),
    ("memory_jar", "desk"),
    ("memory_jar", "lora_radio"),
    ("thermal_core", "desk"),
)

#: Raw (pre-slew-clamp) node deltas per unit magnitude for each event kind.
EVENT_DELTAS: dict[str, dict[str, float]] = {
    "concept_verified": {"desk": 0.20, "memory_jar": 0.14, "solar_plant": 0.06},
    "tinker_step": {"desk": 0.12, "lora_radio": 0.05, "thermal_core": 0.08},
    "remix": {"memory_jar": 0.16, "desk": 0.06, "thermal_core": 0.04},
    "recall": {"memory_jar": 0.10, "solar_plant": 0.02},
    "kula_pulse": {"memory_jar": -0.12, "lora_radio": 0.14, "desk": 0.04},
    "peer_sync": {"lora_radio": 0.10, "memory_jar": 0.05, "thermal_core": 0.05},
    "idle": {"thermal_core": -0.16, "lora_radio": -0.10, "desk": -0.05},
}

#: Local Kula pulse a solo ``remix`` emits out of ``memory_jar``.
SOLO_KULA_DELTA = {"memory_jar": -0.08, "lora_radio": 0.10, "desk": 0.04}

#: Share of a positive ``memory_jar`` gain that is banked (and later decays).
BANKED_SHARE = 0.5
BANKED_CAP = 1.0

#: Accepted keys of a normalized ``EduEvent`` dict.
EVENT_KEYS = frozenset({"kind", "magnitude", "peer_count", "concept_tag"})


class EventSchemaError(CharterViolation):
    """The normalized ``EduEvent`` dict is malformed."""


def _require_event(condition: object, message: str) -> None:
    """Raise :class:`EventSchemaError` unless ``condition`` is truthy."""
    if not condition:
        raise EventSchemaError(message)


@dataclass(frozen=True)
class EduEvent:
    """A normalized student event, as produced by the app layer."""

    kind: str
    magnitude: float = 1.0
    peer_count: int = 1
    concept_tag: str = ""

    def __post_init__(self) -> None:
        _require_event(
            self.kind in EVENT_DELTAS,
            "unknown EduEvent kind %r (known: %s)" % (self.kind, sorted(EVENT_DELTAS)),
        )
        _require_event(
            0.0 <= float(self.magnitude) <= 1.0,
            "EduEvent magnitude must be within [0, 1], got %r" % (self.magnitude,),
        )
        _require_event(
            isinstance(self.peer_count, int)
            and not isinstance(self.peer_count, bool)
            and self.peer_count >= 1,
            "EduEvent peer_count must be an int >= 1, got %r" % (self.peer_count,),
        )
        _require_event(
            isinstance(self.concept_tag, str),
            "EduEvent concept_tag must be a string, got %r" % (self.concept_tag,),
        )

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "concept_tag": self.concept_tag,
            "kind": self.kind,
            "magnitude": quantize(self.magnitude),
            "peer_count": self.peer_count,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "EduEvent":
        """Strictly normalize an event dict (unknown keys are refused)."""
        _require_event(isinstance(data, Mapping), "EduEvent must be a mapping, got %r" % (data,))
        unknown = sorted(set(data) - EVENT_KEYS)
        _require_event(not unknown, "EduEvent has unknown keys: %s" % unknown)
        _require_event("kind" in data, "EduEvent requires a 'kind'")
        magnitude = data.get("magnitude", 1.0)
        _require_event(
            isinstance(magnitude, (int, float)) and not isinstance(magnitude, bool),
            "EduEvent magnitude must be a number, got %r" % (magnitude,),
        )
        peer_count = data.get("peer_count", 1)
        _require_event(
            isinstance(peer_count, int) and not isinstance(peer_count, bool),
            "EduEvent peer_count must be an int, got %r" % (peer_count,),
        )
        concept_tag = data.get("concept_tag", "")
        _require_event(
            isinstance(concept_tag, str),
            "EduEvent concept_tag must be a string, got %r" % (concept_tag,),
        )
        return cls(
            kind=str(data["kind"]),
            magnitude=float(magnitude),
            peer_count=peer_count,
            concept_tag=concept_tag,
        )


@dataclass(frozen=True)
class HearthConfig:
    """Bounds the reducer runs inside; build it from a manifest."""

    thresholds: FallowThresholds = field(default_factory=FallowThresholds)
    max_slew_per_event: float = 0.15
    demurrage_decay_factor: float = 0.85
    kula_ring_min_hops: int = 3
    solo_demurrage_bypass: bool = True
    initial_node_value: float = INITIAL_NODE_VALUE

    def __post_init__(self) -> None:
        self.thresholds.validate()
        require(
            isinstance(self.max_slew_per_event, (int, float))
            and not isinstance(self.max_slew_per_event, bool)
            and 0.0 < float(self.max_slew_per_event) <= 0.15,
            "max_slew_per_event must be in (0, 0.15], got %r" % (self.max_slew_per_event,),
        )
        require(
            0.0 < float(self.demurrage_decay_factor) < 1.0,
            "demurrage_decay_factor must be in (0, 1), got %r"
            % (self.demurrage_decay_factor,),
        )
        require(
            isinstance(self.kula_ring_min_hops, int)
            and not isinstance(self.kula_ring_min_hops, bool)
            and self.kula_ring_min_hops >= 2,
            "kula_ring_min_hops must be an int >= 2, got %r" % (self.kula_ring_min_hops,),
        )
        require(
            self.solo_demurrage_bypass is True,
            "solo_demurrage_bypass is a viability floor and may not be disabled",
        )

    @classmethod
    def from_manifest(cls, manifest: Any) -> "HearthConfig":
        """Read the bounds from an ``EduCartridgeManifest`` (duck-typed)."""
        floors = manifest.viability_floors
        tunables = manifest.tunable_charter
        return cls(
            thresholds=manifest.fallow_thresholds(),
            max_slew_per_event=float(floors.max_slew_per_event),
            demurrage_decay_factor=float(tunables.demurrage_decay_factor),
            kula_ring_min_hops=int(tunables.kula_ring_min_hops),
            solo_demurrage_bypass=floors.solo_demurrage_bypass is True,
        )


@dataclass(frozen=True)
class ReductionOutcome:
    """What one event did: applied deltas, posture, credit and digest."""

    tick: int
    kind: str
    posture: str
    outcome: str
    applied_deltas: tuple[tuple[str, float], ...]
    reserves: float
    heat: float
    banked_credit: float
    kula_pulse: bool
    digest: str

    @property
    def fell_into_fallow(self) -> bool:
        return self.posture == POSTURE_FALLOW

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "applied_deltas": {name: delta for name, delta in self.applied_deltas},
            "banked_credit": quantize(self.banked_credit),
            "digest": self.digest,
            "heat": quantize(self.heat),
            "kind": self.kind,
            "kula_pulse": self.kula_pulse,
            "outcome": self.outcome,
            "posture": self.posture,
            "reserves": quantize(self.reserves),
            "tick": self.tick,
        }


class EduKipuReducer:
    """Deterministic reducer: same events in, same digests out, every time."""

    def __init__(
        self,
        config: HearthConfig | None = None,
        initial_nodes: Mapping[str, float] | None = None,
    ) -> None:
        self.config = config or HearthConfig()
        base = clamp01(self.config.initial_node_value, "initial_node_value")
        nodes = {name: base for name in HEARTH_NODES}
        for name, value in (initial_nodes or {}).items():
            require(name in nodes, "unknown Hearth node %r" % (name,))
            nodes[name] = quantize(clamp01(value, "initial_nodes[%r]" % name))
        self.nodes: dict[str, float] = nodes
        self.tick = 0
        self.posture = POSTURE_NOMINAL
        self.banked_credit = 0.0
        self.peer_count = 1
        self.kula_pulses = 0
        self.digests: list[str] = []

    # -- derived vitals --------------------------------------------------
    @property
    def reserves(self) -> float:
        return quantize((self.nodes["solar_plant"] + self.nodes["memory_jar"]) / 2.0)

    @property
    def heat(self) -> float:
        return quantize((self.nodes["thermal_core"] + self.nodes["lora_radio"]) / 2.0)

    # -- posture ---------------------------------------------------------
    def _evaluate_posture(self) -> str:
        thresholds = self.config.thresholds
        if self.posture == POSTURE_FALLOW:
            if (
                self.reserves >= thresholds.release_reserves
                and self.heat <= thresholds.release_heat
            ):
                return POSTURE_NOMINAL
            return POSTURE_FALLOW
        if self.reserves <= thresholds.enter_reserves or self.heat >= thresholds.enter_heat:
            return POSTURE_FALLOW
        return POSTURE_NOMINAL

    def _apply_deltas(self, raw: Mapping[str, float]) -> tuple[tuple[str, float], ...]:
        applied: list[tuple[str, float]] = []
        limit = float(self.config.max_slew_per_event)
        for name in HEARTH_NODES:
            delta = quantize(slew_limit(raw.get(name, 0.0), limit))
            if delta:
                self.nodes[name] = quantize(clamp01(self.nodes[name] + delta, name))
                applied.append((name, delta))
        return tuple(applied)

    # -- the reducer -----------------------------------------------------
    def apply(self, event: "EduEvent | Mapping[str, Any]") -> ReductionOutcome:
        """Fold one event into the graph and emit this tick's digest."""
        normalized = event if isinstance(event, EduEvent) else EduEvent.from_dict(event)
        magnitude = clamp01(normalized.magnitude, "magnitude")
        self.peer_count = normalized.peer_count
        solo = self.peer_count == 1

        rejected = (
            normalized.kind == "kula_pulse"
            and not solo
            and self.peer_count < self.config.kula_ring_min_hops
        )
        kula_pulse = False
        outcome = "applied"
        raw: dict[str, float] = {name: 0.0 for name in HEARTH_NODES}
        if rejected:
            outcome = "kula_rejected_insufficient_peers"
        else:
            for name, delta in EVENT_DELTAS[normalized.kind].items():
                raw[name] += delta * magnitude
            if normalized.kind == "kula_pulse":
                kula_pulse = True
            if normalized.kind == "remix" and solo and self.config.solo_demurrage_bypass:
                # Solo demurrage bypass: no peer ring required, the remix
                # itself pulses locally out of memory_jar.
                for name, delta in SOLO_KULA_DELTA.items():
                    raw[name] += delta * magnitude
                kula_pulse = True
                outcome = "applied_solo_kula_pulse"
            gain = raw["memory_jar"]
            if gain > 0.0:
                self.banked_credit = quantize(
                    min(BANKED_CAP, self.banked_credit + BANKED_SHARE * gain)
                )

        applied = self._apply_deltas(raw)
        if not solo:
            self.banked_credit = quantize(
                self.banked_credit * float(self.config.demurrage_decay_factor)
            )
        if kula_pulse:
            self.kula_pulses += 1

        self.tick += 1
        self.posture = self._evaluate_posture()
        snapshot = self.to_cybernetic_graph_snapshot()
        self.digests.append(snapshot.digest)
        return ReductionOutcome(
            tick=self.tick,
            kind=normalized.kind,
            posture=self.posture,
            outcome=outcome,
            applied_deltas=applied,
            reserves=self.reserves,
            heat=self.heat,
            banked_credit=self.banked_credit,
            kula_pulse=kula_pulse,
            digest=snapshot.digest,
        )

    def apply_all(
        self, events: "Sequence[EduEvent | Mapping[str, Any]]"
    ) -> list[ReductionOutcome]:
        """Fold a sequence of events; one outcome per event."""
        return [self.apply(event) for event in events]

    # -- snapshot --------------------------------------------------------
    def to_cybernetic_graph_snapshot(self) -> CyberneticGraphSnapshot:
        """The current tick in the exact schema ``snapshot_from_dict`` takes."""
        nodes = {name: self.nodes[name] for name in HEARTH_NODES}
        limit = float(self.config.max_slew_per_event)
        edges = [
            SnapshotEdge(
                src=src,
                dst=dst,
                weight=quantize(min(limit, min(nodes[src], nodes[dst]))),
            )
            for src, dst in HEARTH_EDGES
        ]
        return CyberneticGraphSnapshot.build(
            tick=self.tick,
            nodes=nodes,
            edges=edges,
            posture=self.posture,
            scalars={
                "banked_credit": self.banked_credit,
                "heat": self.heat,
                "reserves": self.reserves,
            },
            counters={"kula_pulses": self.kula_pulses, "peer_count": self.peer_count},
        )

    @property
    def digest(self) -> str:
        return self.to_cybernetic_graph_snapshot().digest

    def digest_chain(self) -> tuple[str, ...]:
        """Per-tick digests in order — the replay evidence."""
        return tuple(self.digests)


def reducer_from_manifest(
    manifest: Any, initial_nodes: Mapping[str, float] | None = None
) -> EduKipuReducer:
    """Build a reducer whose bounds come straight from the manifest."""
    return EduKipuReducer(HearthConfig.from_manifest(manifest), initial_nodes=initial_nodes)
