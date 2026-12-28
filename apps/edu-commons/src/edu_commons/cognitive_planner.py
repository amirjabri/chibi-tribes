"""ZPD adaptation, anti-labelling demurrage and the four-line prescription.

Pure Python stdlib. Three jobs, in order:

1. **Anti-labelling demurrage** (:func:`apply_session_demurrage`) — at session
   start every tactic weight decays toward neutral ``0.50``
   (``w' = 0.50 + decay * (w - 0.50)``) and stale primitives widen their
   uncertainty. A tactic that worked last week is a hint, not a verdict on the
   student.
2. **Delayed-transfer mastery** (:func:`record_learning_outcome`) — an assisted
   pass at hint rung 3 is worth ``+0.01`` and does *not* stop the staleness
   clock; an unassisted PREDICT+VERIFY win, a Z3 counterexample repair, a
   trickster diagnosis or a completed transfer seed is worth ``+0.08`` to
   ``+0.14``, shrinks uncertainty, resets the clock and nudges the tactic that
   earned it.
3. **Planning** (:func:`plan_next_turn`) — pick the primitive nearest the
   65-80% productive-struggle band (a due transfer seed wins), draw one bridge
   and one scaffold with a seeded ``random.Random(seed)`` and the manifest's
   ``exploration_epsilon``, and emit a frozen :class:`TurnPrescription` whose
   :meth:`~TurnPrescription.to_four_line_directive` is always exactly four
   non-empty lines.

The JEPA grace valve: when ``advisory_warning`` is set (or the KIPU posture is
already ``FALLOW_LOCK``) the line budget shrinks by four lines, never below
six, and ``grace_valve_prompt`` asks the coach for a lighter step or a creative
cooldown option instead of the next hard milestone.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

from core.harness.canonical import canonical_sha256, quantize
from core.harness.charter import CharterViolation, require
from core.harness.numeric import clamp01

from .edu_kipu_reducer import POSTURE_FALLOW
from .manifest_schema import EduCartridgeManifest
from .profile_store import (
    BRIDGES,
    MASTERY_RANGE,
    NEUTRAL_TACTIC_WEIGHT,
    PRIMITIVES,
    SCAFFOLDS,
    TACTIC_WEIGHT_RANGE,
    TACTICS,
    UNCERTAINTY_RANGE,
    StudentCognitiveProfile,
    TransferSeed,
)

#: Productive-struggle band; :data:`ZPD_TARGET` is its midpoint.
ZPD_BAND = (0.65, 0.80)
ZPD_TARGET = 0.725

#: A primitive untouched for this many sessions counts as stale.
STALE_AFTER_SESSIONS = 2

#: Mastery deltas by outcome kind.
ASSISTED_HEAVY_DELTA = 0.01
ASSISTED_LIGHT_DELTA = 0.03
UNASSISTED_DELTA = 0.08
REPAIR_DELTA = 0.10
TRICKSTER_DELTA = 0.10
TRANSFER_DELTA = 0.14
FAILED_DELTA = -0.02

#: Hint rung at which an assisted pass is worth almost nothing.
ASSISTED_MIN_RUNG = 3

UNCERTAINTY_SHRINK = 0.05
UNCERTAINTY_WIDEN_STEP = 0.03
TACTIC_WIN_NUDGE = 0.05
TACTIC_FAILED_NUDGE = 0.02

#: Grace valve: cut this many lines, never below the six-line floor.
GRACE_VALVE_LINE_CUT = 4
MIN_GRACE_CHUNK_LINES = 6

OUTCOME_KINDS = frozenset(
    {
        "assisted_pass",
        "unassisted_pass",
        "counterexample_repair",
        "trickster_diagnosis",
        "transfer_completed",
        "failed_attempt",
    }
)

#: Mastery delta for the strong (unassisted) outcome kinds.
STRONG_DELTAS = {
    "unassisted_pass": UNASSISTED_DELTA,
    "counterexample_repair": REPAIR_DELTA,
    "trickster_diagnosis": TRICKSTER_DELTA,
    "transfer_completed": TRANSFER_DELTA,
}

#: One concrete prediction/diagnosis question per primitive.
CHECK_QUESTIONS = {
    "causal_prediction": "PREDICT: if the sprite's dx doubles, where does it land after one frame?",
    "symbolic_abstraction": "PREDICT: what slope and intercept will this line have?",
    "constraint_logic": "PREDICT: which sensor combination should make the alarm fire?",
    "spatial_pattern": "PREDICT: where will the sprite be after three frames at this speed?",
    "error_recovery": "DIAGNOSE: which single line produced the wrong output, and why?",
}


class PlannerError(CharterViolation):
    """The planner was handed something it refuses to plan against."""


def _clamp_round(value: float, bounds: tuple[float, float]) -> float:
    return quantize(min(bounds[1], max(bounds[0], float(value))))


# ---------------------------------------------------------------------------
# 1. Session-start anti-labelling demurrage
# ---------------------------------------------------------------------------


def apply_session_demurrage(
    profile: StudentCognitiveProfile, manifest: EduCartridgeManifest
) -> StudentCognitiveProfile:
    """Decay tactic memory toward neutral and widen stale uncertainty.

    Called once at session start. ``decay`` is the manifest's
    ``demurrage_decay_factor`` (0.85); every tactic weight moves toward the
    neutral 0.50 by ``w' = 0.50 + decay * (w - 0.50)``, so yesterday's
    favourite stops being today's label. Primitive staleness increments, and a
    primitive untouched for two sessions widens its uncertainty so the planner
    re-tests it instead of trusting an old assumption. Pending transfer seeds
    count down one session.
    """
    decay = float(manifest.tunable_charter.demurrage_decay_factor)
    for name in TACTICS:
        weight = profile.tactic_weights[name]
        decayed = NEUTRAL_TACTIC_WEIGHT + decay * (weight - NEUTRAL_TACTIC_WEIGHT)
        profile.tactic_weights[name] = _clamp_round(decayed, TACTIC_WEIGHT_RANGE)
    for name in PRIMITIVES:
        state = profile.primitives[name]
        state.last_transfer_sessions_ago += 1
        if state.last_transfer_sessions_ago >= STALE_AFTER_SESSIONS:
            state.uncertainty = _clamp_round(
                state.uncertainty + UNCERTAINTY_WIDEN_STEP, UNCERTAINTY_RANGE
            )
    profile.pending_transfer_seeds = [
        replace(seed, due_after_sessions=max(0, seed.due_after_sessions - 1))
        for seed in profile.pending_transfer_seeds
    ]
    return profile


# ---------------------------------------------------------------------------
# 2. Delayed-transfer mastery updates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LearningOutcome:
    """One thing that happened to a student, in the planner's vocabulary."""

    primitive: str
    kind: str
    assisted_rung: int = 0
    tactic: str | None = None
    seed_id: str | None = None

    def __post_init__(self) -> None:
        require(
            self.primitive in PRIMITIVES,
            "LearningOutcome.primitive %r is not one of %s" % (self.primitive, list(PRIMITIVES)),
        )
        require(
            self.kind in OUTCOME_KINDS,
            "LearningOutcome.kind %r is not one of %s" % (self.kind, sorted(OUTCOME_KINDS)),
        )
        require(
            isinstance(self.assisted_rung, int)
            and not isinstance(self.assisted_rung, bool)
            and 0 <= self.assisted_rung <= 9,
            "LearningOutcome.assisted_rung must be an int in [0, 9], got %r"
            % (self.assisted_rung,),
        )
        require(
            self.kind != "assisted_pass" or self.assisted_rung >= 1,
            "an assisted pass must carry the hint rung that got the student there",
        )
        require(
            self.tactic is None or self.tactic in TACTICS,
            "LearningOutcome.tactic %r is not one of %s" % (self.tactic, list(TACTICS)),
        )


@dataclass(frozen=True)
class Adjustment:
    """What one outcome did to the profile — the audit trail of a delta."""

    primitive: str
    kind: str
    delta: float
    mastery: float
    uncertainty: float
    assisted: bool
    transfer_clock_reset: bool
    tactic: str | None
    seed_consumed: str | None

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "assisted": self.assisted,
            "delta": quantize(self.delta),
            "kind": self.kind,
            "mastery": quantize(self.mastery),
            "primitive": self.primitive,
            "seed_consumed": self.seed_consumed,
            "tactic": self.tactic,
            "transfer_clock_reset": self.transfer_clock_reset,
            "uncertainty": quantize(self.uncertainty),
        }


def _nudge_tactic(profile: StudentCognitiveProfile, tactic: str | None, amount: float) -> None:
    if tactic is None:
        return
    profile.tactic_weights[tactic] = _clamp_round(
        profile.tactic_weights[tactic] + amount, TACTIC_WEIGHT_RANGE
    )


def record_learning_outcome(
    profile: StudentCognitiveProfile, outcome: LearningOutcome
) -> Adjustment:
    """Apply one outcome to ``profile`` and return the adjustment it made.

    Assisted passes are deliberately weak: rung 1-2 earns ``+0.03``, rung 3+
    earns ``+0.01``, and neither resets ``last_transfer_sessions_ago`` — a
    scaffold that got the student through is not evidence they own it. The
    strong kinds earn ``+0.08`` to ``+0.14``, shrink uncertainty, reset the
    clock and nudge the tactic that earned it. A failed attempt costs ``-0.02``
    and widens uncertainty a little; nothing harsh.
    """
    state = profile.primitives[outcome.primitive]
    assisted = outcome.kind == "assisted_pass"
    seed_consumed: str | None = None
    transfer_clock_reset = False

    if outcome.kind == "assisted_pass":
        delta = (
            ASSISTED_HEAVY_DELTA
            if outcome.assisted_rung >= ASSISTED_MIN_RUNG
            else ASSISTED_LIGHT_DELTA
        )
    elif outcome.kind == "failed_attempt":
        delta = FAILED_DELTA
        state.uncertainty = _clamp_round(
            state.uncertainty + UNCERTAINTY_WIDEN_STEP, UNCERTAINTY_RANGE
        )
        _nudge_tactic(profile, outcome.tactic, -TACTIC_FAILED_NUDGE)
    else:
        delta = STRONG_DELTAS[outcome.kind]
        state.uncertainty = _clamp_round(
            state.uncertainty - UNCERTAINTY_SHRINK, UNCERTAINTY_RANGE
        )
        state.last_transfer_sessions_ago = 0
        transfer_clock_reset = True
        _nudge_tactic(profile, outcome.tactic, TACTIC_WIN_NUDGE)
        if outcome.kind == "transfer_completed" and outcome.seed_id:
            remaining = [
                seed for seed in profile.pending_transfer_seeds if seed.seed_id != outcome.seed_id
            ]
            if len(remaining) != len(profile.pending_transfer_seeds):
                profile.pending_transfer_seeds = remaining
                seed_consumed = outcome.seed_id

    state.mastery = _clamp_round(state.mastery + delta, MASTERY_RANGE)
    return Adjustment(
        primitive=outcome.primitive,
        kind=outcome.kind,
        delta=delta,
        mastery=state.mastery,
        uncertainty=state.uncertainty,
        assisted=assisted,
        transfer_clock_reset=transfer_clock_reset,
        tactic=outcome.tactic,
        seed_consumed=seed_consumed,
    )


# ---------------------------------------------------------------------------
# 3. Planning
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TurnPrescription:
    """What the coach must say this turn, in four lines and nothing more."""

    primitive: str
    mastery: float
    uncertainty: float
    seed_id: str | None
    bridge: str
    scaffold: str
    max_code_lines: int
    grace_valve_prompt: bool
    check_question: str
    posture: str
    reserves: float
    heat: float
    exploration: bool
    advisory_warning: bool

    def to_four_line_directive(self) -> str:
        """Always exactly four non-empty lines, in a fixed order."""
        lines = [
            "TARGET: %s | mastery=%.2f | seed=%s"
            % (self.primitive, self.mastery, self.seed_id or "none"),
            "STRATEGY: bridge=%s | scaffold=%s" % (self.bridge, self.scaffold),
            "BUDGET: max_code_lines=%d | grace_valve=%s"
            % (self.max_code_lines, "true" if self.grace_valve_prompt else "false"),
            "CHECK: %s" % self.check_question,
        ]
        return "\n".join(lines)

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "advisory_warning": self.advisory_warning,
            "bridge": self.bridge,
            "check_question": self.check_question,
            "exploration": self.exploration,
            "grace_valve_prompt": self.grace_valve_prompt,
            "heat": quantize(self.heat),
            "mastery": quantize(self.mastery),
            "max_code_lines": self.max_code_lines,
            "posture": self.posture,
            "primitive": self.primitive,
            "reserves": quantize(self.reserves),
            "scaffold": self.scaffold,
            "seed_id": self.seed_id,
            "uncertainty": quantize(self.uncertainty),
        }

    def digest(self) -> str:
        return canonical_sha256(self.to_canonical_dict())


def _vitals(kipu_state: Any) -> tuple[float, float, str]:
    """Accept a reducer, a snapshot or a mapping -> ``(reserves, heat, posture)``."""
    if hasattr(kipu_state, "to_cybernetic_graph_snapshot"):
        kipu_state = kipu_state.to_cybernetic_graph_snapshot()
    if isinstance(kipu_state, Mapping):
        reserves = kipu_state.get("reserves", 0.5)
        heat = kipu_state.get("heat", 0.5)
        posture = str(kipu_state.get("posture", "NOMINAL"))
    elif hasattr(kipu_state, "scalar") and hasattr(kipu_state, "posture"):
        reserves = kipu_state.scalar("reserves")
        heat = kipu_state.scalar("heat")
        posture = str(kipu_state.posture)
    else:
        raise PlannerError(
            "kipu_state must be a reducer, a snapshot or a mapping, got %s"
            % type(kipu_state).__name__
        )
    return clamp01(reserves, "reserves"), clamp01(heat, "heat"), posture


def grace_valve_advisory(
    manifest: EduCartridgeManifest, kipu_state: Any
) -> bool:
    """True when the graph is drifting toward ``FALLOW_LOCK`` but has not locked.

    The JEPA grace valve is a *pre*-fallow signal: heat within 0.20 of the enter
    threshold or reserves within 0.10 of it, or already locked. Passing this to
    ``plan_next_turn(..., advisory_warning=True)`` shrinks the line budget and
    asks the coach for a cooldown option.
    """
    reserves, heat, posture = _vitals(kipu_state)
    if posture == POSTURE_FALLOW:
        return True
    thresholds = manifest.fallow_thresholds()
    return heat >= thresholds.enter_heat - 0.20 or reserves <= thresholds.enter_reserves + 0.10


def _choose_primitive(
    profile: StudentCognitiveProfile,
) -> tuple[str, TransferSeed | None]:
    """A due transfer seed wins; otherwise the primitive nearest the ZPD band."""
    for seed in profile.pending_transfer_seeds:
        if seed.is_due:
            return seed.primitive, seed
    best_name = PRIMITIVES[0]
    best_key: tuple[int, float] | None = None
    for name in PRIMITIVES:
        mastery = profile.primitives[name].mastery
        in_band = ZPD_BAND[0] <= mastery <= ZPD_BAND[1]
        key = (0 if in_band else 1, abs(mastery - ZPD_TARGET))
        if best_key is None or key < best_key:
            best_key, best_name = key, name
    return best_name, None


def _pick_tactic(
    group: Sequence[str],
    weights: Mapping[str, float],
    rng: random.Random,
    epsilon: float,
) -> tuple[str, bool]:
    """Seeded epsilon-greedy choice inside one tactic family."""
    if rng.random() < epsilon:
        return group[rng.randrange(len(group))], True
    best = group[0]
    best_weight = weights[best]
    for name in group[1:]:
        if weights[name] > best_weight:
            best, best_weight = name, weights[name]
    return best, False


def _line_budget(
    profile: StudentCognitiveProfile,
    manifest: EduCartridgeManifest,
    grace: bool,
) -> int:
    """The per-turn code budget: profile priors, manifest floor, grace valve."""
    floor = int(manifest.viability_floors.max_code_lines_per_turn)
    budget = min(int(profile.pacing_priors.optimal_chunk_lines), floor)
    if grace:
        budget = max(MIN_GRACE_CHUNK_LINES, budget - GRACE_VALVE_LINE_CUT)
    return budget


def _check_question(primitive: str, seed: TransferSeed | None) -> str:
    if seed is not None:
        return "PREDICT: carrying %s from %s, what will happen in %s before you run it?" % (
            primitive.replace("_", " "),
            seed.source_domain,
            seed.target_domain,
        )
    return CHECK_QUESTIONS[primitive]


def plan_next_turn(
    profile: StudentCognitiveProfile,
    manifest: EduCartridgeManifest,
    kipu_state: Any,
    advisory_warning: bool = False,
    seed: int = 0,
) -> TurnPrescription:
    """Decide the next turn: target, strategy, budget and the check question.

    Deterministic for a given ``(profile, manifest, kipu_state, advisory_warning,
    seed)`` — the bandit uses ``random.Random(seed)`` and the manifest's
    ``exploration_epsilon``, so the same inputs always print the same four-line
    directive.
    """
    require(
        isinstance(seed, int) and not isinstance(seed, bool),
        "seed must be an int, got %r" % (seed,),
    )
    reserves, heat, posture = _vitals(kipu_state)
    grace = bool(advisory_warning) or posture == POSTURE_FALLOW

    primitive, chosen_seed = _choose_primitive(profile)
    rng = random.Random(seed)
    epsilon = float(manifest.tunable_charter.exploration_epsilon)
    bridge, bridge_explored = _pick_tactic(BRIDGES, profile.tactic_weights, rng, epsilon)
    scaffold, scaffold_explored = _pick_tactic(
        SCAFFOLDS, profile.tactic_weights, rng, epsilon
    )

    state = profile.primitives[primitive]
    return TurnPrescription(
        primitive=primitive,
        mastery=quantize(state.mastery),
        uncertainty=quantize(state.uncertainty),
        seed_id=chosen_seed.seed_id if chosen_seed is not None else None,
        bridge=bridge,
        scaffold=scaffold,
        max_code_lines=_line_budget(profile, manifest, grace),
        grace_valve_prompt=grace,
        check_question=_check_question(primitive, chosen_seed),
        posture=posture,
        reserves=reserves,
        heat=heat,
        exploration=bridge_explored or scaffold_explored,
        advisory_warning=bool(advisory_warning),
    )
