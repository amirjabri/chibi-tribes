"""Pydantic v2 contracts for the URP v2 API surface.

The transport layer (``backend.server``) validates every mutating request with
these models before any maths runs.  ``HypergraphModel`` additionally guards the
OpenRouter latent extractor: an LLM response that does not satisfy the schema is
rejected and the deterministic synthetic extractor takes over.

All numeric controls use the v2 0-100 percentage scale.  The legacy 0-1 routes
are translated at the boundary by ``backend.server`` so v1 clients keep working.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Provenance vocabulary.  ``canon`` = authored scenario data, ``synthetic`` =
#: deterministic local generator, ``probed`` = LLM bridge node, ``sae`` = local
#: sparse-autoencoder feature.  Nothing else is allowed on the wire.
Provenance = Literal["canon", "synthetic", "probed", "sae"]
Owner = Literal["A", "B", "SHARED"]
NodeRole = Literal[
    "ecological", "engineering", "extraction", "shared", "threshold", "latent"
]
TransferKind = Literal["linear", "logarithmic", "tipping"]
LensIndex = Literal[0, 1, 2]
ExtractorSource = Literal["auto", "openrouter", "synthetic", "cache"]


class StrictModel(BaseModel):
    """Base model that rejects unknown keys and strips whitespace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Request contracts
# ---------------------------------------------------------------------------


class Controls(StrictModel):
    """The three sliders plus the observer/aperture parameters."""

    u1: float = Field(62.0, ge=0.0, le=100.0, description="Person A priority (%)")
    u2: float = Field(55.0, ge=0.0, le=100.0, description="Person B priority (%)")
    u3: float = Field(48.0, ge=0.0, le=100.0, description="coupling / trust (%)")
    tau: float = Field(0.09, gt=0.0, le=2.0, description="softmax aperture")
    beta_kl: float = Field(0.35, ge=0.0, le=5.0, description="KL budget weight")
    lens: LensIndex = Field(1, description="0 toddler, 1 archetype, 2 expert")

    def to_engine(self) -> Dict[str, float]:
        return {
            "u1": self.u1,
            "u2": self.u2,
            "u3": self.u3,
            "tau": self.tau,
            "beta_kl": self.beta_kl,
            "lens": float(self.lens),
        }


class ExtractRequest(StrictModel):
    """Latent extraction request."""

    scenario: str = Field("watershed", min_length=2, max_length=40)
    text_a: str = Field("", max_length=20000)
    text_b: str = Field("", max_length=20000)
    source: ExtractorSource = "auto"
    use_cache: bool = True
    max_bridges: int = Field(6, ge=0, le=12)


class EncodeRequest(StrictModel):
    """Build and seal a v2 Holographic State Object."""

    scenario: str = Field("watershed", min_length=2, max_length=40)
    controls: Controls = Field(default_factory=Controls)
    text_a: str = Field("", max_length=20000)
    text_b: str = Field("", max_length=20000)
    source: ExtractorSource = "auto"
    previous_hash: str = Field("", max_length=64)
    chain_index: int = Field(0, ge=0)
    session: str = Field("urp-v2", min_length=1, max_length=64)
    include_hypergraph: bool = True


class VerifyRequest(StrictModel):
    """Verify a sealed packet (v2 token) or a legacy v1 HSO token."""

    token: str = Field(min_length=8, max_length=4_000_000)
    verify_checksum: bool = True


class ChainVerifyRequest(StrictModel):
    """Verify an ordered chain of sealed v2 packets."""

    tokens: List[str] = Field(min_length=1, max_length=64)


class SimulateRequest(StrictModel):
    """Coupled-ODE simulation request."""

    scenario: str = Field("watershed", min_length=2, max_length=40)
    controls: Controls = Field(default_factory=Controls)
    years: float = Field(25.0, gt=0.0, le=120.0)
    dt: float = Field(0.1, gt=0.0, le=2.0)
    ghosts: bool = True
    ghost_years: float = Field(20.0, gt=0.0, le=120.0)


class JacobianRequest(StrictModel):
    """State-space Jacobian request."""

    scenario: str = Field("watershed", min_length=2, max_length=40)
    controls: Controls = Field(default_factory=Controls)
    epsilon: float = Field(1e-4, gt=0.0, le=0.1)


class InterceptRequest(StrictModel):
    """Residual-stream interception demo / projection request.

    ``synthetic`` builds the control-conditioned virtual residual (projection
    equals the closed-form octave field); ``vector`` projects a supplied pooled
    vector; ``hook`` runs the identity-stack forward-hook round-trip.
    """

    mode: Literal["synthetic", "vector", "hook"] = "synthetic"
    controls: Controls = Field(default_factory=Controls)
    vector: Optional[List[float]] = Field(None, max_length=8192)
    hidden_dim: int = Field(128, ge=8, le=4096)


# ---------------------------------------------------------------------------
# Latent hypergraph contracts (also used to validate LLM output)
# ---------------------------------------------------------------------------


class LatentNodeModel(StrictModel):
    """One excavated bridge node."""

    id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_\-]*$")
    label: str = Field(min_length=1, max_length=120)
    owner: Owner = "SHARED"
    role: NodeRole = "latent"
    basin_index: int = Field(1, ge=1, le=8)
    octave_vector: List[float] = Field(
        default_factory=lambda: [0.125] * 8, min_length=8, max_length=8
    )
    uncertainty: float = Field(0.35, ge=0.0, le=1.0)
    capacity: float = Field(50.0, ge=0.0, le=100.0)
    equation: str = Field("", max_length=240)
    cue: str = Field("", max_length=240)
    provenance: Provenance = "synthetic"

    @field_validator("octave_vector")
    @classmethod
    def _eight_non_negative(cls, value: List[float]) -> List[float]:
        if len(value) != 8:
            raise ValueError("octave_vector must contain exactly eight components")
        if any(float(v) < 0.0 for v in value):
            raise ValueError("octave_vector components must be non-negative")
        total = sum(float(v) for v in value) or 1.0
        return [float(v) / total for v in value]

    @model_validator(mode="after")
    def _provenance_rule(self) -> "LatentNodeModel":
        if self.role == "latent" and self.provenance == "canon":
            raise ValueError("latent nodes cannot carry canon provenance")
        return self


class CausalLinkModel(StrictModel):
    """One directed causal edge between two hypergraph nodes."""

    source: str = Field(min_length=2, max_length=64)
    target: str = Field(min_length=2, max_length=64)
    kind: Literal["synergy", "conflict", "flow"] = "synergy"
    polarity: float = Field(1.0, ge=-1.0, le=1.0)
    lag_years: float = Field(1.0, ge=0.0, le=25.0)
    transfer: TransferKind = "linear"
    threshold: Optional[float] = Field(None, ge=0.0, le=100.0)
    gain: float = Field(1.0, ge=0.0, le=5.0)
    width: float = Field(4.0, ge=0.25, le=20.0)
    provenance: Provenance = "synthetic"

    @model_validator(mode="after")
    def _threshold_rule(self) -> "CausalLinkModel":
        if self.transfer == "tipping" and self.threshold is None:
            raise ValueError("tipping edges require a threshold")
        if self.source == self.target:
            raise ValueError("self-loops are not part of the ontology")
        return self


class HypergraphModel(StrictModel):
    """Validated latent hypergraph returned by the extractor."""

    scenario: str = Field(min_length=2, max_length=40)
    title: str = Field("", max_length=160)
    nodes: List[LatentNodeModel]
    links: List[CausalLinkModel]
    provenance_summary: Dict[str, int]
    warnings: List[str] = Field(default_factory=list)
    source: ExtractorSource = "synthetic"
    cache_key: str = Field("", max_length=64)
    latency_ms: float = Field(0.0, ge=0.0)
    participants: Dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _integrity(self) -> "HypergraphModel":
        ids = [node.id for node in self.nodes]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids in hypergraph")
        if len(self.nodes) < 4:
            raise ValueError("hypergraph needs at least four nodes")
        known = set(ids)
        for link in self.links:
            if link.source not in known or link.target not in known:
                raise ValueError(
                    f"edge endpoint missing: {link.source}->{link.target}"
                )
        if not any(node.role == "latent" for node in self.nodes):
            raise ValueError("hypergraph must contain at least one latent node")
        total = sum(self.provenance_summary.values())
        if total != len(self.nodes) + len(self.links):
            raise ValueError(
                "provenance_summary must account for every node and edge"
            )
        return self


# ---------------------------------------------------------------------------
# Response helpers (loose where payloads are large or numeric)
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    """Capability report consumed by the dashboard's sync badge."""

    ok: bool = True
    version: str = "2.0.0"
    protocol: str = "URP-v2.0-Lexigram"
    backend: str = "numpy"
    capabilities: Dict[str, Any] = Field(default_factory=dict)
    scenarios: List[str] = Field(default_factory=list)
    routes: List[str] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    ok: bool = False
    error: str
    detail: Optional[str] = None


__all__ = [
    "CausalLinkModel",
    "ChainVerifyRequest",
    "Controls",
    "EncodeRequest",
    "ErrorResponse",
    "ExtractRequest",
    "ExtractorSource",
    "HealthResponse",
    "HypergraphModel",
    "JacobianRequest",
    "LatentNodeModel",
    "LensIndex",
    "NodeRole",
    "Owner",
    "Provenance",
    "SimulateRequest",
    "StrictModel",
    "TransferKind",
    "VerifyRequest",
]
