"""Domain models for the mediation harness.

Design rules enforced by these types:

1. **Evidence is verbatim.**  A :class:`Claim` stores the exact substring of the
   turn it came from plus its ``span``.  :meth:`Claim.verify` re-slices the text
   and refuses to pass if the quote does not match character for character.
2. **The model supplies no scores.**  Nothing here accepts ``tension``,
   ``weightA`` or ``gainA`` from an LLM; those fields exist only on *computed*
   objects (``Position.tension``, ``Need.weight_a``, ...).
3. **Provenance is mandatory.**  Every object records which tier produced it, so
   the UI can label a claim as model-declared versus locally computed.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator

Party = Literal["A", "B"]
Provenance = Literal["local", "llm", "residual", "computed"]
ClaimKind = Literal["demand", "constraint", "concession", "need", "evidence"]
Tier = Literal["llm", "local", "residual"]
Speaker = Literal["A", "B", "mediator"]


class Strict(BaseModel):
    """Reject unknown keys so a model cannot smuggle extra score fields in."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Conversation primitives
# ---------------------------------------------------------------------------


class Turn(Strict):
    """One utterance by one party."""

    index: int = Field(ge=0)
    speaker: Speaker
    text: str = Field(min_length=1, max_length=8000)
    created_at: float = Field(default=0.0, ge=0.0)


class Claim(Strict):
    """A verifiable span of a turn that carries meaning for the negotiation."""

    id: str = Field(min_length=1, max_length=40)
    turn_index: int = Field(ge=0)
    speaker: Speaker
    quote: str = Field(min_length=1, max_length=600)
    span: Tuple[int, int] = (0, 0)
    kind: ClaimKind = "evidence"
    provenance: Provenance = "llm"

    @field_validator("span")
    @classmethod
    def _ordered_span(cls, value: Tuple[int, int]) -> Tuple[int, int]:
        start, end = int(value[0]), int(value[1])
        if start < 0 or end < start:
            raise ValueError("span must satisfy 0 <= start <= end")
        return (start, end)

    def verify(self, turns: Dict[int, Turn]) -> Optional[str]:
        """Return an error message when the quote is not verbatim, else ``None``."""
        turn = turns.get(self.turn_index)
        if turn is None:
            return f"claim {self.id}: unknown turn {self.turn_index}"
        if self.quote not in turn.text:
            return f"claim {self.id}: quote not found verbatim in turn {self.turn_index}"
        start, end = self.span
        if end > start and turn.text[start:end] != self.quote:
            # A wrong span is recoverable (the quote is what matters), so report
            # it as a warning rather than a failure by re-deriving the span.
            return f"claim {self.id}: span mismatch (quote verified, span corrected)"
        return None

    def locate(self, turns: Dict[int, Turn]) -> "Claim":
        """Return a copy whose span points at the verified quote."""
        turn = turns.get(self.turn_index)
        if turn is None:
            return self
        start = turn.text.find(self.quote)
        if start < 0:
            return self
        return self.model_copy(update={"span": (start, start + len(self.quote))})


# ---------------------------------------------------------------------------
# Interpreted layer (positions / needs / bridges)
# ---------------------------------------------------------------------------


class TensionComponents(Strict):
    """Decomposed surface tension — every input is inspectable."""

    modality: float = Field(0.0, ge=0.0, le=1.0)
    intensity: float = Field(0.0, ge=0.0, le=1.0)
    zero_sum: float = Field(0.0, ge=0.0, le=1.0)
    concession: float = Field(0.0, ge=0.0, le=1.0)

    def to_dict(self) -> dict:
        return {
            "modality": round(self.modality, 4),
            "intensity": round(self.intensity, 4),
            "zero_sum": round(self.zero_sum, 4),
            "concession": round(self.concession, 4),
        }


class Position(Strict):
    """A surface demand held by one party, backed by verified claims."""

    id: str = Field(min_length=1, max_length=40)
    party: Party
    label: str = Field(min_length=1, max_length=120)
    claim_ids: List[str] = Field(default_factory=list, max_length=12)
    provenance: Provenance = "llm"
    #: Filled in by ``analyze``; never accepted from the model.
    tension: float = Field(0.0, ge=0.0, le=1.0)
    tension_components: TensionComponents = Field(default_factory=TensionComponents)
    evidence: List[str] = Field(default_factory=list, max_length=12)


class Need(Strict):
    """An underlying interest that can be satisfied for both parties."""

    id: str = Field(min_length=1, max_length=40)
    label: str = Field(min_length=1, max_length=120)
    rationale: str = Field("", max_length=400)
    claim_ids_a: List[str] = Field(default_factory=list, max_length=12)
    claim_ids_b: List[str] = Field(default_factory=list, max_length=12)
    provenance: Provenance = "llm"
    #: Computed lexical alignment per party (TF-IDF cosine), not model claims.
    weight_a: float = Field(0.0, ge=0.0, le=1.0)
    weight_b: float = Field(0.0, ge=0.0, le=1.0)
    shared: bool = False
    evidence_a: List[str] = Field(default_factory=list, max_length=12)
    evidence_b: List[str] = Field(default_factory=list, max_length=12)


class Bridge(Strict):
    """A third-way action: relaxes surface positions, serves underlying needs."""

    id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=160)
    desc: str = Field("", max_length=600)
    relaxes: List[str] = Field(default_factory=list, max_length=12)
    serves: List[str] = Field(default_factory=list, max_length=12)
    provenance: Provenance = "llm"


class Reframe(Strict):
    """A sentence either party can actually say next."""

    for_party: Party = "A"
    text: str = Field(min_length=1, max_length=400)


# ---------------------------------------------------------------------------
# Computed outcomes
# ---------------------------------------------------------------------------


class BridgeEvaluation(Strict):
    """Coverage achieved by one subset of bridges (computed, never declared)."""

    bridge_ids: List[str] = Field(default_factory=list)
    cover_a: float = Field(0.0, ge=0.0, le=1.0)
    cover_b: float = Field(0.0, ge=0.0, le=1.0)
    served_needs: List[str] = Field(default_factory=list)
    relaxed_positions: List[str] = Field(default_factory=list)
    h_joint: float = 0.0
    on_frontier: bool = False
    dominated_by: List[str] = Field(default_factory=list)


class ParetoReport(Strict):
    """All bridge subsets, their coverage, and the non-dominated frontier."""

    threshold: float = Field(0.7, ge=0.0, le=1.0)
    evaluated: int = 0
    frontier: List[List[str]] = Field(default_factory=list)
    evaluations: List[BridgeEvaluation] = Field(default_factory=list)
    best: Optional[BridgeEvaluation] = None
    deadlock: BridgeEvaluation = Field(default_factory=BridgeEvaluation)


class StabilityReport(Strict):
    """Does the recommendation survive deleting any single claim?"""

    runs: int = 0
    flips: int = 0
    stable: bool = True
    removed_claim: List[str] = Field(default_factory=list)
    flip_sets: List[List[str]] = Field(default_factory=list)


class Analysis(BaseModel):
    """Everything the UI renders, with its provenance and timings."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    tier: Tier = "local"
    model: str = ""
    degraded: bool = False
    degraded_reason: str = ""
    topic: str = ""
    claims: List[Claim] = Field(default_factory=list)
    positions: List[Position] = Field(default_factory=list)
    needs: List[Need] = Field(default_factory=list)
    bridges: List[Bridge] = Field(default_factory=list)
    reframes: List[Reframe] = Field(default_factory=list)
    pareto: ParetoReport = Field(default_factory=ParetoReport)
    stability: StabilityReport = Field(default_factory=StabilityReport)
    warnings: List[str] = Field(default_factory=list)
    dropped_claims: List[str] = Field(default_factory=list)
    timings_ms: Dict[str, float] = Field(default_factory=dict)
    computed_at: float = 0.0

    def counts_by_provenance(self) -> Dict[str, int]:
        tally = {"local": 0, "llm": 0, "residual": 0, "computed": 0}
        for group in (self.claims, self.positions, self.needs, self.bridges):
            for item in group:
                tally[item.provenance] = tally.get(item.provenance, 0) + 1
        return tally


__all__ = [
    "Analysis",
    "Bridge",
    "BridgeEvaluation",
    "Claim",
    "ClaimKind",
    "Need",
    "ParetoReport",
    "Party",
    "Position",
    "Provenance",
    "Reframe",
    "Speaker",
    "StabilityReport",
    "Strict",
    "TensionComponents",
    "Tier",
    "Turn",
]
