"""Analysis orchestration: pick a tier, verify, compute, degrade honestly.

``analyze`` is the only entry point the API needs.  It decides between

* **Tier 2 (``llm``)** — OpenRouter extraction, quote-verified;
* **Tier 1 (``local``)** — a deterministic offline extractor used when there is
  no key, when the provider fails, or when the reply cannot be repaired.

Whatever happens, the returned :class:`Analysis` says which tier produced it and,
if degraded, why.  The computed layer (tension, weights, coverage, Pareto,
stability) is identical in both tiers — only the *interpretation* differs, which
is why the UI can keep its geometry and just relabel the provenance.
"""

from __future__ import annotations

import re
import time
from typing import List, Optional, Sequence, Tuple

from ..settings import LLMSettings, settings as default_settings
from .analyze import (
    build_space,
    pareto_analysis,
    score_needs,
    score_positions,
    stability_analysis,
    tension_for,
)
from .llm import LLMError, complete_json
from .llm_schema import VerifiedExtraction, verify
from .models import (
    Analysis,
    Bridge,
    Claim,
    Need,
    ParetoReport,
    Position,
    Reframe,
    StabilityReport,
    Turn,
)

#: Below this many turns the extractor has nothing to mediate over.
MIN_TURNS = 2
#: Default joint-acceptability bar used by the Pareto report and h_joint.
DEFAULT_THRESHOLD = 0.7

_TERM_RE = re.compile(r"[A-Za-z][A-Za-z'\-]{3,}")


def local_extract(turns: Sequence[Turn]) -> VerifiedExtraction:
    """Deterministic offline extraction: real spans, no model required.

    This is deliberately simple and is *labelled* ``local`` everywhere.  It takes
    each party's most positional sentences as their positions, and looks for
    content words both parties use as candidate shared needs.  It cannot invent
    a need neither party mentioned, which is the property that makes it a safe
    fallback — it just cannot find subtle ones either.
    """
    claims: List[Claim] = []
    for turn in turns:
        for sentence in re.split(r"(?<=[.!?])\s+", turn.text.strip()):
            quote = sentence.strip()
            if len(quote) < 12:
                continue
            start = turn.text.find(quote)
            if start < 0:
                continue
            cid = f"c{len(claims) + 1}"
            claims.append(
                Claim(
                    id=cid,
                    turn_index=turn.index,
                    speaker=turn.speaker,
                    quote=quote,
                    span=(start, start + len(quote)),
                    kind="evidence",
                    provenance="local",
                )
            )

    positions: List[Position] = []
    for party in ("A", "B"):
        scored = [
            (tension_for(c.quote)[0], c) for c in claims if c.speaker == party
        ]
        scored.sort(key=lambda item: item[0], reverse=True)
        for value, claim in scored[:2]:
            positions.append(
                Position(
                    id=f"p{len(positions) + 1}",
                    party=party,
                    label=claim.quote[:60],
                    claim_ids=[claim.id],
                    provenance="local",
                )
            )

    # Candidate shared needs = content terms appearing on both sides.
    def terms_of(party: str) -> set:
        text = " ".join(c.quote.lower() for c in claims if c.speaker == party)
        return set(_TERM_RE.findall(text))

    shared = sorted(terms_of("A") & terms_of("B"))
    needs: List[Need] = []
    for term in shared[:4]:
        side_a = [c.id for c in claims if c.speaker == "A" and term in c.quote.lower()]
        side_b = [c.id for c in claims if c.speaker == "B" and term in c.quote.lower()]
        if not side_a or not side_b:
            continue
        needs.append(
            Need(
                id=f"n{len(needs) + 1}",
                label=term,
                rationale=f"Content term '{term}' appears on both sides of the dispute.",
                claim_ids_a=side_a[:3],
                claim_ids_b=side_b[:3],
                provenance="local",
            )
        )

    bridges: List[Bridge] = []
    for need in needs[:3]:
        bridges.append(
            Bridge(
                id=f"b{len(bridges) + 1}",
                title=f"Phased pilot addressing '{need.label}'",
                desc=(
                    "Reversible 30-day trial with agreed check-ins, so both parties "
                    f"can test whether '{need.label}' actually improves."
                ),
                relaxes=[p.id for p in positions][:2],
                serves=[need.id],
                provenance="local",
            )
        )

    reframes = [
        Reframe(
            for_party="A",
            text="What would need to be true for a small, reversible trial to feel safe to you?",
        ),
        Reframe(
            for_party="B",
            text="Which of your concerns would a 30-day trial with a written review actually settle?",
        ),
    ]

    return VerifiedExtraction(
        topic="",
        claims=claims,
        positions=positions,
        needs=needs,
        bridges=bridges,
        reframes=reframes,
        dropped_claims=[],
        warnings=["local extractor: sentence-level heuristics, no language model"],
    )


def _compute(
    conversation_id: str,
    extraction: VerifiedExtraction,
    threshold: float,
    with_stability: bool = True,
) -> Tuple[List[Position], List[Need], ParetoReport, Optional[StabilityReport]]:
    """Run the measured layer over a verified extraction."""
    positions = score_positions(extraction.positions, extraction.claims)
    space = build_space(extraction.claims, extraction.needs)
    needs = score_needs(extraction.needs, extraction.claims, space)
    pareto = pareto_analysis(extraction.bridges, needs, threshold)
    stability = (
        stability_analysis(extraction.claims, needs, extraction.bridges, threshold)
        if with_stability and extraction.claims
        else None
    )
    return positions, needs, pareto, stability


async def analyze(
    conversation_id: str,
    turns: Sequence[Turn],
    topic: str = "",
    threshold: float = DEFAULT_THRESHOLD,
    prefer_llm: bool = True,
    cfg: Optional[LLMSettings] = None,
    with_stability: bool = True,
) -> Analysis:
    """Produce a complete, provenance-stamped analysis of a conversation."""
    if len(turns) < MIN_TURNS:
        return Analysis(
            conversation_id=conversation_id,
            tier="local",
            topic=topic,
            degraded=True,
            degraded_reason=f"need at least {MIN_TURNS} turns to mediate",
            computed_at=time.time(),
        )

    cfg = cfg or default_settings
    timings: dict = {}
    warnings: List[str] = []
    extraction: Optional[VerifiedExtraction] = None
    degraded = False
    degraded_reason = ""
    tier = "local"
    model = ""

    if prefer_llm and cfg.configured:
        started = time.perf_counter()
        try:
            result = await complete_json(topic, turns, cfg)
            timings["llm_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
            extraction = verify(result.payload, turns)
            tier = "llm"
            model = result.model
            timings["llm_attempts"] = float(result.attempts)
            if result.completion_tokens is not None:
                timings["completion_tokens"] = float(result.completion_tokens)
            cost = (result.usage or {}).get("cost")
            if isinstance(cost, (int, float)):
                timings["cost_usd"] = round(float(cost), 8)
        except LLMError as exc:
            timings["llm_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
            degraded = True
            degraded_reason = str(exc)
            warnings.append(f"language model unavailable: {exc}")

    if extraction is None:
        started = time.perf_counter()
        extraction = local_extract(turns)
        timings["local_ms"] = round((time.perf_counter() - started) * 1000.0, 1)
        if not prefer_llm:
            degraded_reason = degraded_reason or "language model disabled by request"
        elif not cfg.configured:
            degraded = True
            degraded_reason = "no OPENROUTER_API_KEY configured"
        tier = "local"

    started = time.perf_counter()
    positions, needs, pareto, stability = _compute(
        conversation_id, extraction, threshold, with_stability
    )
    timings["compute_ms"] = round((time.perf_counter() - started) * 1000.0, 1)

    warnings.extend(extraction.warnings)
    if not needs:
        warnings.append("no shared need could be evidenced from both parties")
    if not extraction.bridges:
        warnings.append("no bridge option survived verification")
    if stability is not None and not stability.stable:
        warnings.append(
            f"recommendation is unstable: it changes when {stability.flips} of "
            f"{stability.runs} single claims are removed"
        )

    return Analysis(
        conversation_id=conversation_id,
        tier=tier,  # type: ignore[arg-type]
        model=model,
        degraded=degraded,
        degraded_reason=degraded_reason,
        topic=extraction.topic or topic,
        claims=list(extraction.claims),
        positions=positions,
        needs=needs,
        bridges=list(extraction.bridges),
        reframes=list(extraction.reframes),
        pareto=pareto,
        stability=stability if stability is not None else StabilityReport(),
        warnings=warnings,
        dropped_claims=list(extraction.dropped_claims),
        timings_ms=timings,
        computed_at=time.time(),
    )


def selection_report(
    analysis: Analysis, bridge_ids: Sequence[str], threshold: float = DEFAULT_THRESHOLD
) -> dict:
    """Evaluate one *chosen* subset against everything already computed."""
    chosen = [b for b in analysis.bridges if b.id in set(bridge_ids)]
    match = next(
        (
            e
            for e in analysis.pareto.evaluations
            if sorted(e.bridge_ids) == sorted(b.id for b in chosen)
        ),
        None,
    )
    if match is None:
        return {
            "bridge_ids": list(bridge_ids),
            "found": False,
            "reason": "subset not evaluated (add bridges or re-analyse)",
        }
    return {
        "bridge_ids": list(match.bridge_ids),
        "found": True,
        "cover_a": match.cover_a,
        "cover_b": match.cover_b,
        "h_joint": match.h_joint,
        "served_needs": match.served_needs,
        "relaxed_positions": match.relaxed_positions,
        "on_frontier": match.on_frontier,
        "dominated_by": match.dominated_by,
        "threshold": threshold,
        "meets_threshold": bool(
            match.cover_a >= threshold and match.cover_b >= threshold
        ),
    }


__all__ = [
    "DEFAULT_THRESHOLD",
    "MIN_TURNS",
    "analyze",
    "local_extract",
    "selection_report",
]
