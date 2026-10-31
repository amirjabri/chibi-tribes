"""The strict JSON contract the mediating model must satisfy.

Two rules make this contract different from a typical "ask the LLM for JSON"
prompt, and both are enforced in code rather than trusted:

**No scores.**  The schema below has no ``tension``, ``weightA``, ``gainA`` or
``trust`` field, and every model sets ``extra="forbid"``.  If the model invents a
score it fails validation instead of silently steering the dashboard.

**Verbatim evidence.**  Each claim must quote the participants exactly; the
quote is located in the referenced turn and a claim whose quote is absent is
dropped and reported.  A model cannot manufacture support for a position.

Repair path: one retry with the validator's error appended, then the caller
degrades to the local tier.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .analyze import snap_to_sentence
from .models import (
    Bridge,
    Claim,
    ClaimKind,
    Need,
    Party,
    Position,
    Reframe,
    Turn,
)

SYSTEM_PROMPT = """You are a neutral, non-directive conflict mediator and information extractor.

You will read a dialogue between Person A and Person B. Your job is to make the
disagreement legible and to identify genuine third-way options. You must NOT
decide who is right, and you must NOT invent facts.

HARD RULES
1. Every claim MUST carry a "quote" copied CHARACTER-FOR-CHARACTER from one
   participant turn. Quote WHOLE SENTENCES, not fragments: start at the first
   word of the sentence and end at its full stop. Never paraphrase inside a
   quote, never merge two sentences, never trim a sentence in half.
2. Each claim MUST include "turn" (the 0-based turn number it came from).
3. Do NOT output any numeric rating of tension, importance, confidence, weight,
   gain, score or probability anywhere. Those are measured by the harness.
   Any numeric score field will cause your entire answer to be rejected.
4. Positions are surface demands/constraints (what each party says they want).
   Give at least one position per party, and at most three per party.
5. Needs are underlying interests that could be satisfied for BOTH parties
   (safety, fairness, autonomy, predictability, cost, time, dignity,
   belonging...). Return 3 to 6 needs. Every need must cite at least one quoted
   claim from Person A AND at least one from Person B. Do not restate a demand
   as a need: "no guest parking" is a position; "predictable, quiet street" is
   a need.
6. Bridges are concrete, actionable third-way options that neither party has
   proposed yet. Return 3 to 5 bridges. Each must relax at least one position
   AND serve at least one need, using the ids you defined. Prefer options that
   are cheap, reversible, and testable.
7. Reframes: 2 to 4 short sentences, each one a line a specific party could
   honestly say next. Attribute each with "for": "A" or "B".
8. Stay strictly inside the dialogue. Do not import outside facts, statutes or
   statistics. If the evidence is thin, return fewer claims rather than guessing.

Return ONE json object, no prose and no markdown fences:
{
  "topic": "<= 8 words naming the actual dispute",
  "claims": [{"id":"c1","turn":0,"quote":"exact words","kind":"demand|constraint|concession|need|evidence"}],
  "positions": [{"id":"p1","party":"A","label":"<= 8 words","claim_ids":["c1"]}],
  "needs": [{"id":"n1","label":"<= 6 words","rationale":"<= 25 words","claim_ids_a":["c1"],"claim_ids_b":["c2"]}],
  "bridges": [{"id":"b1","title":"<= 10 words","desc":"<= 30 words","relaxes":["p1"],"serves":["n1"]}],
  "reframes": [{"for":"A","text":"a sentence this party could actually say next"}]
}
"""

_REPAIR_SUFFIX = """
Your previous reply was rejected with this error:

{error}

Return the corrected json object only. Remember: no numeric score fields, and
every quote must appear character-for-character in the referenced turn.
"""


class LLMClaim(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=40)
    turn: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=600)
    kind: ClaimKind = "evidence"


class LLMPosition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=40)
    party: Party
    label: str = Field(min_length=1, max_length=120)
    claim_ids: List[str] = Field(default_factory=list, max_length=12)


class LLMNeed(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=40)
    label: str = Field(min_length=1, max_length=120)
    rationale: str = Field("", max_length=400)
    claim_ids_a: List[str] = Field(default_factory=list, max_length=12)
    claim_ids_b: List[str] = Field(default_factory=list, max_length=12)


class LLMBridge(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=160)
    desc: str = Field("", max_length=600)
    relaxes: List[str] = Field(default_factory=list, max_length=12)
    serves: List[str] = Field(default_factory=list, max_length=12)


class LLMReframe(BaseModel):
    """The wire uses the key ``for``; Python cannot, so it is aliased."""

    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, populate_by_name=True
    )

    for_party: Party = Field("A", alias="for")
    text: str = Field(min_length=1, max_length=400)


class LLMPayload(BaseModel):
    """Raw contract validated straight off the wire."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: str = Field("", max_length=120)
    claims: List[LLMClaim] = Field(default_factory=list, max_length=60)
    positions: List[LLMPosition] = Field(default_factory=list, max_length=20)
    needs: List[LLMNeed] = Field(default_factory=list, max_length=20)
    bridges: List[LLMBridge] = Field(default_factory=list, max_length=12)
    reframes: List[LLMReframe] = Field(default_factory=list, max_length=12)

    @classmethod
    def reject_score_fields(cls, raw: dict) -> List[str]:
        """Report any numeric-rating key the model tried to smuggle in.

        ``extra="forbid"`` already fails validation, but naming the offending
        keys makes the retry prompt actionable.
        """
        banned = {
            "tension", "tension_score", "weight", "weighta", "weightb", "weight_a",
            "weight_b", "gain", "gaina", "gainb", "gain_a", "gain_b", "score",
            "importance", "confidence", "probability", "urgency", "priority",
        }
        found: List[str] = []

        def walk(node, path: str) -> None:
            if isinstance(node, dict):
                for key, value in node.items():
                    if str(key).lower() in banned:
                        found.append(f"{path}{key}")
                    walk(value, f"{path}{key}.")
            elif isinstance(node, list):
                for i, item in enumerate(node):
                    walk(item, f"{path}[{i}].")

        walk(raw, "")
        return found


def strip_fences(text: str) -> str:
    """Remove markdown code fences and isolate the outermost JSON object."""
    body = (text or "").strip()
    body = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", body)
    body = re.sub(r"\s*```$", "", body)
    if not body.startswith("{"):
        start, end = body.find("{"), body.rfind("}")
        if start >= 0 and end > start:
            body = body[start : end + 1]
    return body


def parse_payload(text: str) -> LLMPayload:
    """Parse and validate a model reply, raising ``ValueError`` with a reason."""
    body = strip_fences(text)
    if not body:
        raise ValueError("empty reply")
    try:
        raw = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("reply was not a JSON object")
    smuggled = LLMPayload.reject_score_fields(raw)
    if smuggled:
        raise ValueError(
            "reply contained numeric score fields which are not allowed: "
            + ", ".join(smuggled[:6])
        )
    try:
        return LLMPayload.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(p) for p in first.get("loc", ()))
        raise ValueError(f"schema violation at {location}: {first.get('msg')}") from exc


def repair_suffix(error: str) -> str:
    return _REPAIR_SUFFIX.format(error=str(error)[:600])


def build_user_prompt(topic: str, turns: Sequence[Turn]) -> str:
    lines = [f"STATED TOPIC: {topic.strip() or '(none given)'}", "", "DIALOGUE:"]
    for turn in turns:
        lines.append(f"--- turn {turn.index} | Person {turn.speaker} ---")
        lines.append(turn.text.strip())
    lines.append("")
    lines.append(
        "Extract claims, positions, needs, bridges and reframes as the json "
        "object described in your instructions. Quote exactly."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Verified conversion: payload -> domain objects
# ---------------------------------------------------------------------------


class VerifiedExtraction(BaseModel):
    """Domain objects that survived verification, plus what was rejected."""

    model_config = ConfigDict(extra="forbid")

    topic: str = ""
    claims: List[Claim] = Field(default_factory=list)
    positions: List[Position] = Field(default_factory=list)
    needs: List[Need] = Field(default_factory=list)
    bridges: List[Bridge] = Field(default_factory=list)
    reframes: List[Reframe] = Field(default_factory=list)
    dropped_claims: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


def verify(
    payload: LLMPayload, turns: Sequence[Turn], verify_quotes: bool = True
) -> VerifiedExtraction:
    """Convert a validated payload into domain objects, enforcing provenance.

    Steps, in order:
    1. Locate each quote in its turn; drop claims that are not verbatim.
    2. Re-derive spans from the located quote (never trust the model's offsets).
    3. Filter every reference so dangling ids cannot reach the UI.
    4. Keep a need only if it cites evidence from **both** parties.
    5. Keep a bridge only if it relaxes a known position and serves a known need.
    """
    turn_map: Dict[int, Turn] = {t.index: t for t in turns}
    claims: List[Claim] = []
    dropped: List[str] = []
    warnings: List[str] = []
    seen_ids: set = set()

    for raw in payload.claims:
        if raw.id in seen_ids:
            dropped.append(f"{raw.id}: duplicate claim id")
            continue
        turn = turn_map.get(raw.turn)
        if turn is None:
            dropped.append(f"{raw.id}: unknown turn {raw.turn}")
            continue
        start = turn.text.find(raw.quote)
        if start < 0:
            # Without a verbatim hit there is no span to highlight, so the claim
            # cannot be shown as evidence either way.  Strict mode records it as
            # a rejection; lenient mode records it as a warning only.
            if verify_quotes:
                dropped.append(f"{raw.id}: quote not verbatim in turn {raw.turn}")
            else:
                warnings.append(
                    f"{raw.id}: quote not verbatim (verification disabled, skipped)"
                )
            continue
        # Widen fragments to whole sentences: the widened slice is still a
        # verbatim substring, and evidence becomes readable instead of ending
        # mid-clause ("...pays my").
        left, right = snap_to_sentence(turn.text, start, start + len(raw.quote))
        widened = turn.text[left:right].strip()
        if widened and widened in turn.text:
            start = turn.text.find(widened)
            quote = widened
        else:
            quote = raw.quote
        if len(quote) > 600:  # keep the field bounded
            quote = raw.quote
            start = turn.text.find(raw.quote)
        seen_ids.add(raw.id)
        claims.append(
            Claim(
                id=raw.id,
                turn_index=raw.turn,
                speaker=turn.speaker,
                quote=quote,
                span=(start, start + len(quote)),
                kind=raw.kind,
                provenance="llm",
            )
        )

    claim_ids = {c.id for c in claims}

    positions: List[Position] = []
    for raw in payload.positions:
        valid = [cid for cid in raw.claim_ids if cid in claim_ids]
        if not valid:
            warnings.append(f"position {raw.id}: dropped (no verified claims)")
            continue
        positions.append(
            Position(
                id=raw.id,
                party=raw.party,
                label=raw.label,
                claim_ids=valid,
                provenance="llm",
            )
        )
    position_ids = {p.id for p in positions}

    needs: List[Need] = []
    for raw in payload.needs:
        side_a = [cid for cid in raw.claim_ids_a if cid in claim_ids]
        side_b = [cid for cid in raw.claim_ids_b if cid in claim_ids]
        if not side_a or not side_b:
            warnings.append(
                f"need {raw.id}: dropped (needs evidence from both parties)"
            )
            continue
        if not any(c.speaker == "A" for c in claims if c.id in side_a):
            warnings.append(f"need {raw.id}: no Person A evidence")
            continue
        if not any(c.speaker == "B" for c in claims if c.id in side_b):
            warnings.append(f"need {raw.id}: no Person B evidence")
            continue
        needs.append(
            Need(
                id=raw.id,
                label=raw.label,
                rationale=raw.rationale,
                claim_ids_a=side_a,
                claim_ids_b=side_b,
                provenance="llm",
            )
        )
    need_ids = {n.id for n in needs}

    bridges: List[Bridge] = []
    for raw in payload.bridges:
        relaxes = [pid for pid in raw.relaxes if pid in position_ids]
        serves = [nid for nid in raw.serves if nid in need_ids]
        if not relaxes or not serves:
            warnings.append(
                f"bridge {raw.id}: dropped (must relax a position and serve a need)"
            )
            continue
        bridges.append(
            Bridge(
                id=raw.id,
                title=raw.title,
                desc=raw.desc,
                relaxes=relaxes,
                serves=serves,
                provenance="llm",
            )
        )

    reframes = [
        Reframe(for_party=r.for_party, text=r.text) for r in payload.reframes
    ]

    return VerifiedExtraction(
        topic=payload.topic,
        claims=claims,
        positions=positions,
        needs=needs,
        bridges=bridges,
        reframes=reframes,
        dropped_claims=dropped,
        warnings=warnings,
    )


__all__ = [
    "LLMBridge",
    "LLMClaim",
    "LLMNeed",
    "LLMPayload",
    "LLMPosition",
    "LLMReframe",
    "SYSTEM_PROMPT",
    "VerifiedExtraction",
    "build_user_prompt",
    "parse_payload",
    "repair_suffix",
    "strip_fences",
    "verify",
]
