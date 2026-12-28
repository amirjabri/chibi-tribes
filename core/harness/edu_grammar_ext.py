"""Tier 2 — the PRIMM coaching state machine (pure stdlib).

The machine is a gate, not a suggestion. The only way to reach a state is an
edge listed in :data:`ALLOWED_TRANSITIONS`, and each gate is checked by the
method that owns it:

``INTERVIEW -> PLAN -> STEP_OFFER -> PREDICT -> VERIFY ->
(HINT_ESCALATE | TRICKSTER_FLIP | STEP_OFFER | FALLOW_LOCK |
 DREAM_CONSOLIDATE)``

Charter invariants enforced here (not in the UI, not in a prompt):

* ``PLAN`` unlocks only after at least :data:`MIN_INTERVIEW_CHOICES` recorded
  student design choices.
* ``VERIFY`` is blocked until a non-empty student prediction is on record.
* ``FALLOW_LOCK`` preempts ``STEP_OFFER`` when ``reserves <= enter_reserves``
  or ``heat >= enter_heat``, and releases only when *both*
  ``reserves >= release_reserves`` and ``heat <= release_heat`` hold — the
  deadband between the two bands keeps the machine from chattering.
* Vital moves are slew-clamped to ``max_slew_per_event`` so one green event
  cannot flip the posture.
* Error traces are kept (``preserve_error_traces`` is a viability floor).

Everything here is stdlib. ``tools/ast_lint.py`` fails the build if that
stops being true.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from .canonical import canonical_sha256, quantize
from .charter import CharterViolation, require
from .numeric import clamp01, slew_step

SCHEMA = "edu-grammar/v1"

#: Recorded student design choices required before ``PLAN`` unlocks.
MIN_INTERVIEW_CHOICES = 2


class PrimState(str, Enum):
    """The nine PRIMM states. Values are the wire names."""

    INTERVIEW = "INTERVIEW"
    PLAN = "PLAN"
    STEP_OFFER = "STEP_OFFER"
    PREDICT = "PREDICT"
    VERIFY = "VERIFY"
    HINT_ESCALATE = "HINT_ESCALATE"
    TRICKSTER_FLIP = "TRICKSTER_FLIP"
    FALLOW_LOCK = "FALLOW_LOCK"
    DREAM_CONSOLIDATE = "DREAM_CONSOLIDATE"


class TransitionBlocked(CharterViolation):
    """A PRIMM transition was requested that the charter does not allow."""


ALLOWED_TRANSITIONS: dict[PrimState, frozenset[PrimState]] = {
    PrimState.INTERVIEW: frozenset({PrimState.PLAN}),
    PrimState.PLAN: frozenset({PrimState.STEP_OFFER, PrimState.FALLOW_LOCK}),
    # `STEP_OFFER -> STEP_OFFER` is a *soft re-offer* of the milestone that is
    # already open (`current_step`): it neither advances the milestone counter
    # nor clears the prediction. Opening a *different* milestone while
    # `PREDICT -> VERIFY` is outstanding raises TransitionBlocked, so no caller
    # can skip the gate (see `offer_step`).
    PrimState.STEP_OFFER: frozenset(
        {
            PrimState.STEP_OFFER,
            PrimState.PREDICT,
            PrimState.TRICKSTER_FLIP,
            PrimState.FALLOW_LOCK,
            PrimState.DREAM_CONSOLIDATE,
        }
    ),
    PrimState.PREDICT: frozenset(
        {PrimState.VERIFY, PrimState.TRICKSTER_FLIP, PrimState.FALLOW_LOCK}
    ),
    PrimState.VERIFY: frozenset(
        {
            PrimState.HINT_ESCALATE,
            PrimState.TRICKSTER_FLIP,
            PrimState.STEP_OFFER,
            PrimState.FALLOW_LOCK,
            PrimState.DREAM_CONSOLIDATE,
        }
    ),
    PrimState.HINT_ESCALATE: frozenset(
        {
            PrimState.HINT_ESCALATE,
            PrimState.PREDICT,
            PrimState.STEP_OFFER,
            PrimState.TRICKSTER_FLIP,
            PrimState.FALLOW_LOCK,
        }
    ),
    PrimState.TRICKSTER_FLIP: frozenset(
        {
            PrimState.TRICKSTER_FLIP,
            PrimState.PREDICT,
            PrimState.STEP_OFFER,
            PrimState.FALLOW_LOCK,
        }
    ),
    PrimState.FALLOW_LOCK: frozenset(
        {
            PrimState.PLAN,
            PrimState.STEP_OFFER,
            PrimState.PREDICT,
            PrimState.HINT_ESCALATE,
            PrimState.TRICKSTER_FLIP,
            PrimState.DREAM_CONSOLIDATE,
        }
    ),
    PrimState.DREAM_CONSOLIDATE: frozenset(
        {PrimState.STEP_OFFER, PrimState.INTERVIEW, PrimState.FALLOW_LOCK}
    ),
}

#: States that may be re-entered when ``FALLOW_LOCK`` releases.
FALLOW_RESUME_STATES = frozenset(
    {
        PrimState.PLAN,
        PrimState.STEP_OFFER,
        PrimState.PREDICT,
        PrimState.HINT_ESCALATE,
        PrimState.TRICKSTER_FLIP,
        PrimState.DREAM_CONSOLIDATE,
    }
)

#: States from which a fallow condition latches. ``INTERVIEW`` is exempt: a
#: hot or drained battery must not abort onboarding.
FALLOW_ELIGIBLE_STATES = FALLOW_RESUME_STATES



@dataclass(frozen=True)
class FallowThresholds:
    """The two hysteresis bands that drive ``FALLOW_LOCK``."""

    enter_reserves: float = 0.30
    enter_heat: float = 0.75
    release_reserves: float = 0.72
    release_heat: float = 0.35

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        for name in ("enter_reserves", "enter_heat", "release_reserves", "release_heat"):
            value = getattr(self, name)
            require(
                isinstance(value, (int, float)) and not isinstance(value, bool),
                "fallow threshold %s must be a number, got %r" % (name, value),
            )
            require(
                0.0 <= float(value) <= 1.0,
                "fallow threshold %s must be in [0, 1], got %r" % (name, value),
            )
        require(
            self.enter_reserves < self.release_reserves,
            "inverted reserves hysteresis: enter (%r) must be below release (%r)"
            % (self.enter_reserves, self.release_reserves),
        )
        require(
            self.enter_heat > self.release_heat,
            "inverted heat hysteresis: enter (%r) must be above release (%r)"
            % (self.enter_heat, self.release_heat),
        )

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "FallowThresholds":
        """Build thresholds from a charter dict (manifest or config file)."""
        aliases = {
            "fallow_enter_reserves": "enter_reserves",
            "fallow_enter_heat": "enter_heat",
            "fallow_release_reserves": "release_reserves",
            "fallow_release_heat": "release_heat",
            "enter_reserves": "enter_reserves",
            "enter_heat": "enter_heat",
            "release_reserves": "release_reserves",
            "release_heat": "release_heat",
        }
        kwargs: dict[str, float] = {}
        for key, value in data.items():
            if key not in aliases:
                raise CharterViolation("unknown fallow threshold %r" % (key,))
            kwargs[aliases[key]] = float(value)
        return cls(**kwargs)

    def to_canonical_dict(self) -> dict[str, float]:
        return {
            "fallow_enter_heat": quantize(self.enter_heat),
            "fallow_enter_reserves": quantize(self.enter_reserves),
            "fallow_release_heat": quantize(self.release_heat),
            "fallow_release_reserves": quantize(self.release_reserves),
        }



@dataclass
class PrimSession:
    """One student's PRIMM session: state, gates, vitals and evidence.

    Every public transition method returns the state the session is in *after*
    the call, so a driver loop can log ``session.state`` verbatim. An illegal
    call raises :class:`TransitionBlocked` and leaves the session untouched.
    """

    thresholds: FallowThresholds = field(default_factory=FallowThresholds)
    max_hint_rung: int = 3
    trickster_interval_steps: int = 2
    max_slew_per_event: float = 0.15
    preserve_error_traces: bool = True
    reserves: float = 0.5
    heat: float = 0.5
    state: PrimState = PrimState.INTERVIEW
    choices: list[DesignChoice] = field(default_factory=list)
    prediction: str = ""
    current_step: str | None = None
    hint_rung: int = 0
    steps_offered: int = 0
    steps_completed: int = 0
    steps_since_trickster: int = 0
    dream_cycles: int = 0
    errors: list[dict[str, str]] = field(default_factory=list)
    fallow_locked: bool = False
    turns: int = 0
    transition_log: list[tuple[str, str]] = field(default_factory=list)
    resume_state: PrimState | None = None

    def __post_init__(self) -> None:
        self.thresholds.validate()
        require(
            isinstance(self.max_hint_rung, int)
            and not isinstance(self.max_hint_rung, bool)
            and self.max_hint_rung >= 1,
            "max_hint_rung must be an int >= 1, got %r" % (self.max_hint_rung,),
        )
        require(
            isinstance(self.trickster_interval_steps, int)
            and not isinstance(self.trickster_interval_steps, bool)
            and self.trickster_interval_steps >= 1,
            "trickster_interval_steps must be an int >= 1, got %r"
            % (self.trickster_interval_steps,),
        )
        require(
            0.0 < float(self.max_slew_per_event) <= 1.0,
            "max_slew_per_event must be in (0, 1], got %r" % (self.max_slew_per_event,),
        )
        require(
            self.preserve_error_traces is True,
            "preserve_error_traces is a viability floor and may not be disabled",
        )
        self.reserves = clamp01(self.reserves, "reserves")
        self.heat = clamp01(self.heat, "heat")
        if self.state is PrimState.FALLOW_LOCK:
            self.fallow_locked = True

    # -- milestone bookkeeping -------------------------------------------
    @property
    def milestone_index(self) -> int:
        """Distinct milestones offered so far (``steps_offered``).

        A same-state re-offer of the open milestone does not move this number;
        only a fresh ``offer_step`` after the previous ``PREDICT -> VERIFY``
        completed does.
        """
        return self.steps_offered

    @property
    def open_milestone(self) -> str | None:
        """The step id still awaiting ``PREDICT -> VERIFY``, if any."""
        return self.current_step

    # -- fallow queries --------------------------------------------------
    @property
    def fallow_should_enter(self) -> bool:
        """True when the session is at or past either enter threshold."""
        return (
            self.reserves <= self.thresholds.enter_reserves
            or self.heat >= self.thresholds.enter_heat
        )

    @property
    def fallow_may_release(self) -> bool:
        """True only when *both* release thresholds are satisfied."""
        return (
            self.reserves >= self.thresholds.release_reserves
            and self.heat <= self.thresholds.release_heat
        )

    # -- internals -------------------------------------------------------
    def _transition(self, target: PrimState) -> None:
        allowed = ALLOWED_TRANSITIONS[self.state]
        if target not in allowed:
            raise TransitionBlocked(
                "%s -> %s is not a PRIMM edge (allowed from %s: %s)"
                % (
                    self.state.value,
                    target.value,
                    self.state.value,
                    sorted(state.value for state in allowed),
                )
            )
        self.transition_log.append((self.state.value, target.value))
        self.state = target

    def _latch_fallow(self) -> None:
        if self.state in FALLOW_ELIGIBLE_STATES:
            self.resume_state = self.state
        self.fallow_locked = True
        self._transition(PrimState.FALLOW_LOCK)

    def _release_fallow(self) -> None:
        target = self.resume_state or PrimState.STEP_OFFER
        if target not in FALLOW_RESUME_STATES:
            target = PrimState.STEP_OFFER
        self.fallow_locked = False
        self.resume_state = None
        self._transition(target)

    def _evaluate_fallow(self) -> PrimState:
        if self.state is PrimState.FALLOW_LOCK:
            if self.fallow_may_release:
                self._release_fallow()
            return self.state
        if self.state in FALLOW_ELIGIBLE_STATES and self.fallow_should_enter:
            self._latch_fallow()
        return self.state

    # -- vitals ----------------------------------------------------------
    def update_vitals(self, reserves: float, heat: float) -> PrimState:
        """Slew-clamped vital update; may latch or release ``FALLOW_LOCK``."""
        self.reserves = slew_step(
            self.reserves, clamp01(reserves, "reserves"), self.max_slew_per_event
        )
        self.heat = slew_step(self.heat, clamp01(heat, "heat"), self.max_slew_per_event)
        return self._evaluate_fallow()

    def release_fallow(self) -> PrimState:
        """Leave ``FALLOW_LOCK`` — refused while the deadband still holds."""
        if self.state is not PrimState.FALLOW_LOCK:
            raise TransitionBlocked(
                "release_fallow requires FALLOW_LOCK, session is in %s" % self.state.value
            )
        if not self.fallow_may_release:
            raise TransitionBlocked(
                "FALLOW_LOCK holds until reserves >= %.2f and heat <= %.2f "
                "(reserves=%.3f, heat=%.3f)"
                % (
                    self.thresholds.release_reserves,
                    self.thresholds.release_heat,
                    self.reserves,
                    self.heat,
                )
            )
        self._release_fallow()
        return self.state

    # -- INTERVIEW -------------------------------------------------------
    def record_choice(self, label: str, detail: str = "") -> PrimState:
        """Record one student design choice from the interview."""
        if self.state not in (PrimState.INTERVIEW, PrimState.PLAN):
            raise TransitionBlocked(
                "design choices are recorded during INTERVIEW or PLAN, not %s"
                % self.state.value
            )
        label = (label or "").strip()
        if not label:
            raise TransitionBlocked("a design choice needs a non-empty label")
        self.choices.append(DesignChoice(label=label, detail=(detail or "").strip()))
        self.turns += 1
        return self.state

    def request_plan(self) -> PrimState:
        """``INTERVIEW -> PLAN``; needs :data:`MIN_INTERVIEW_CHOICES` choices."""
        if self.state is not PrimState.INTERVIEW:
            raise TransitionBlocked(
                "request_plan is an INTERVIEW edge, session is in %s" % self.state.value
            )
        if len(self.choices) < MIN_INTERVIEW_CHOICES:
            raise TransitionBlocked(
                "PLAN requires at least %d recorded design choices, have %d"
                % (MIN_INTERVIEW_CHOICES, len(self.choices))
            )
        self._transition(PrimState.PLAN)
        self.turns += 1
        return self.state

    # -- STEP_OFFER ------------------------------------------------------
    def offer_step(self, step_id: str) -> PrimState:
        """Offer the next milestone, or soften the one already open.

        ``STEP_OFFER -> STEP_OFFER`` is a *soft re-offer*: legal only for the
        milestone that is already open (``current_step``), and it never
        advances :attr:`milestone_index` (``steps_offered``) or clears the
        prediction. Offering a different step while ``PREDICT -> VERIFY`` is
        still outstanding raises :class:`TransitionBlocked`, so a caller cannot
        skip the gate by offering steps in a loop.
        """
        if self.state not in (
            PrimState.PLAN,
            PrimState.STEP_OFFER,
            PrimState.HINT_ESCALATE,
            PrimState.TRICKSTER_FLIP,
            PrimState.DREAM_CONSOLIDATE,
        ):
            raise TransitionBlocked("STEP_OFFER cannot be reached from %s" % self.state.value)
        step_id = (step_id or "").strip()
        if not step_id:
            raise TransitionBlocked("a step offer needs a non-empty step id")
        if self.fallow_should_enter:
            self._latch_fallow()
            return self.state
        if self.current_step is not None:
            if step_id != self.current_step:
                raise TransitionBlocked(
                    "milestone %r is still open: PREDICT -> VERIFY must complete before "
                    "%r can be offered" % (self.current_step, step_id)
                )
            self._transition(PrimState.STEP_OFFER)
            self.turns += 1
            return self.state
        self._transition(PrimState.STEP_OFFER)
        self.current_step = step_id
        self.prediction = ""
        self.hint_rung = 0
        self.steps_offered += 1
        self.turns += 1
        return self.state

    # -- PREDICT ---------------------------------------------------------
    def record_prediction(self, prediction: str) -> PrimState:
        """Record the student's prediction; unlocks ``VERIFY``."""
        if self.state not in (
            PrimState.STEP_OFFER,
            PrimState.PREDICT,
            PrimState.HINT_ESCALATE,
            PrimState.TRICKSTER_FLIP,
        ):
            raise TransitionBlocked(
                "predictions are recorded after STEP_OFFER, not in %s" % self.state.value
            )
        if not self.current_step:
            raise TransitionBlocked("no step has been offered yet")
        prediction = (prediction or "").strip()
        if not prediction:
            raise TransitionBlocked(
                "prediction must be non-empty: VERIFY stays locked until it is"
            )
        self._transition(PrimState.PREDICT)
        self.prediction = prediction
        self.turns += 1
        return self.state

    # -- VERIFY ----------------------------------------------------------
    def enter_verify(self) -> PrimState:
        """``PREDICT -> VERIFY``; blocked without a non-empty prediction."""
        if self.state is not PrimState.PREDICT:
            raise TransitionBlocked(
                "VERIFY is blocked until a non-empty prediction is recorded in "
                "PREDICT (session is in %s)" % self.state.value
            )
        if not self.prediction.strip():
            raise TransitionBlocked(
                "VERIFY is blocked until a non-empty prediction is recorded in PREDICT"
            )
        self._transition(PrimState.VERIFY)
        self.turns += 1
        return self.state

    def submit_verification(self, passed: bool, error: str | None = None) -> PrimState:
        """Resolve ``VERIFY``: pass advances, fail escalates or flips."""
        if self.state is not PrimState.VERIFY:
            raise TransitionBlocked(
                "submit_verification requires VERIFY, session is in %s" % self.state.value
            )
        self.turns += 1
        if passed:
            self.steps_completed += 1
            self.steps_since_trickster += 1
            self.hint_rung = 0
            self.prediction = ""
            self.current_step = None
            self._transition(PrimState.STEP_OFFER)
            return self.state
        if self.preserve_error_traces:
            self.errors.append(
                {
                    "error": (error or "").strip(),
                    "prediction": self.prediction,
                    "step": self.current_step or "",
                }
            )
        self.hint_rung = min(self.hint_rung + 1, self.max_hint_rung)
        if self.steps_since_trickster >= self.trickster_interval_steps:
            self.steps_since_trickster = 0
            self.hint_rung = 0
            self.prediction = ""
            self._transition(PrimState.TRICKSTER_FLIP)
        else:
            self._transition(PrimState.HINT_ESCALATE)
        return self.state


    # -- HINT_ESCALATE / TRICKSTER_FLIP ----------------------------------
    def request_hint(self) -> PrimState:
        """Climb one rung of the hint ladder (refused once exhausted)."""
        if self.state is not PrimState.HINT_ESCALATE:
            raise TransitionBlocked(
                "hints escalate only from HINT_ESCALATE, session is in %s" % self.state.value
            )
        if self.hint_rung >= self.max_hint_rung:
            raise TransitionBlocked(
                "hint ladder exhausted at rung %d; request a trickster flip or re-predict"
                % self.max_hint_rung
            )
        self.hint_rung += 1
        self.turns += 1
        self._transition(PrimState.HINT_ESCALATE)
        return self.state

    def request_trickster(self) -> PrimState:
        """Flip the step adversarially: the student must re-predict."""
        if self.state not in (
            PrimState.HINT_ESCALATE,
            PrimState.STEP_OFFER,
            PrimState.PREDICT,
            PrimState.TRICKSTER_FLIP,
        ):
            raise TransitionBlocked("a trickster flip is not available from %s" % self.state.value)
        self.steps_since_trickster = 0
        self.hint_rung = 0
        self.prediction = ""
        self.turns += 1
        self._transition(PrimState.TRICKSTER_FLIP)
        return self.state

    # -- DREAM_CONSOLIDATE ----------------------------------------------
    def consolidate_dream(self) -> PrimState:
        """Close the loop and consolidate what was verified."""
        if self.state not in (PrimState.VERIFY, PrimState.STEP_OFFER):
            raise TransitionBlocked(
                "DREAM_CONSOLIDATE follows a verified or offered step, not %s" % self.state.value
            )
        self.current_step = None
        self.prediction = ""
        self.hint_rung = 0
        self.dream_cycles += 1
        self.turns += 1
        self._transition(PrimState.DREAM_CONSOLIDATE)
        return self.state

    def begin_new_cycle(self) -> PrimState:
        """``DREAM_CONSOLIDATE -> INTERVIEW`` for the next concept."""
        if self.state is not PrimState.DREAM_CONSOLIDATE:
            raise TransitionBlocked(
                "begin_new_cycle requires DREAM_CONSOLIDATE, session is in %s" % self.state.value
            )
        self.choices = []
        self.prediction = ""
        self.current_step = None
        self.hint_rung = 0
        self.steps_since_trickster = 0
        self.turns += 1
        self._transition(PrimState.INTERVIEW)
        return self.state


    # -- evidence --------------------------------------------------------
    def to_canonical_dict(self) -> dict[str, Any]:
        """Deterministic, JSON-safe rendering; feeds :func:`canonical_sha256`."""
        return {
            "schema": SCHEMA,
            "state": self.state.value,
            "choices": [choice.to_canonical_dict() for choice in self.choices],
            "current_step": self.current_step or "",
            "prediction": self.prediction,
            "hint_rung": self.hint_rung,
            "max_hint_rung": self.max_hint_rung,
            "trickster_interval_steps": self.trickster_interval_steps,
            "max_slew_per_event": quantize(self.max_slew_per_event),
            "steps_offered": self.steps_offered,
            "steps_completed": self.steps_completed,
            "steps_since_trickster": self.steps_since_trickster,
            "dream_cycles": self.dream_cycles,
            "errors": [dict(trace) for trace in self.errors],
            "reserves": quantize(self.reserves),
            "heat": quantize(self.heat),
            "fallow_locked": self.fallow_locked,
            "thresholds": self.thresholds.to_canonical_dict(),
            "turns": self.turns,
            "transition_log": [[src, dst] for src, dst in self.transition_log],
        }

    def digest(self) -> str:
        """``canonical_sha256`` of :meth:`to_canonical_dict`."""
        return canonical_sha256(self.to_canonical_dict())


@dataclass(frozen=True)
class DesignChoice:
    """One recorded student design decision from the interview."""

    label: str
    detail: str = ""

    def to_canonical_dict(self) -> dict[str, str]:
        return {"detail": self.detail, "label": self.label}
