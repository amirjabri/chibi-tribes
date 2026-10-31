"""Let the model propose a CoT plan; the engine decides whether it stands.

Division of labour, matching the neuro-symbolic split:

* the **model** chooses *which glyphs and which operator* at each of the four
  steps — the fuzzy semantic projection;
* the **engine** (:func:`cot.run_trace`) computes every score, certifies the
  barrier, checks conservation, and accepts or rejects the chain.

The model never emits a number: the schema is ``extra="forbid"`` and any
``h``/``score``/``tension`` key is rejected before validation, exactly as in the
mediation extractor.  A rejected chain is retried once with the failing
inequality appended, then the deterministic plan is used and the result is
marked ``degraded`` rather than passed off as model-authored.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..settings import LLMSettings, settings as default_settings
from .cot import StepPlan, plan_steps, run_trace
from .radical_grammar import RADICALS, WAZN, Triad

MAX_REPAIR_ATTEMPTS = 1
#: Output budget.  JSON mode can truncate mid-object without one.
MAX_TOKENS = 900
#: Characters of the reasoning trace kept in the response; the rest is hashed.
REASONING_PREVIEW_CHARS = 600

SYSTEM_PROMPT = """You are the semantic half of a neuro-symbolic conflict compiler.

You choose pictogram glyphs and one Arabic wazn operator per reasoning step. You
NEVER compute or output numbers: no h(x), no score, no tension, no stock delta, no
weight, no probability. Any numeric field causes your whole answer to be rejected
before it is read.

Vessels: A (one party), M (the mediator reservoir), B (the other party). Each
vessel exposes exactly four replaceable radical slots: crown, wall, affect, base.
Stock is NOT a slot: you may only move a bounded fraction of the mediator
reservoir into the parties via "draw" (0.0 to 0.25). The vessel "subject" is
fixed and cannot be chosen.

Operators, exact keys only - never append the pipe word:
  form_8   pinch        diagnose a bottleneck
  form_3   raw          unfiltered spillover (avoid: it lowers the score)
  form_5   sieve        self-buffering, stop the leaks
  form_10  sieve        selective membrane, only regenerative channels pass
  form_6   reciprocity  symmetric exchange plus catalyst (the only creating step)

Produce exactly four steps in this order of intent:
  1. form_8   diagnose the conflict
  2. form_5   stop the leaks: buffering wall and absorbing base
  3. form_10  selective membrane: only regenerative channels pass
  4. form_6   reciprocity, converting conflict into resource

Rules for slot choices:
- Name glyph keys ONLY from the VOCABULARY supplied in the user message.
- Later steps must not lower a vessel's prospects: move each negative slot toward a
  positive one, never the reverse.

Return ONE json object, no prose, no markdown fences:
{"steps":[{"form":"form_8","name":"diagnose","slots":{},"draw":0.0},{"form":"form_5","name":"buffer","slots":{"A":{"wall":"vortex","base":"sponge"},"M":{"wall":"pulse"}},"draw":0.06},{"form":"form_10","name":"membrane","slots":{"A":{"crown":"hybrid_shield","affect":"calm"}},"draw":0.06},{"form":"form_6","name":"reciprocity","slots":{"A":{"crown":"sun_rain","affect":"thriving"},"B":{"crown":"iso_lock","base":"fulcrum"}},"draw":0.0}]}
"""

REPAIR_SUFFIX = """
Your plan was rejected by the deterministic verifier:

{error}

Fix it and return the corrected json object only. Remember: four steps, no
numeric fields other than the bounded "draw" fraction, and never move a slot
from a better glyph to a worse one.
"""

#: Guard against the model smuggling a verdict into its answer.
BANNED_KEYS = frozenset(
    {
        "h",
        "hx",
        "score",
        "scores",
        "tension",
        "weight",
        "weights",
        "cbf",
        "torque",
        "probability",
        "confidence",
    }
)


class LLMStep(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    form: str = Field(min_length=3, max_length=16)
    name: str = Field("step", max_length=60)
    slots: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    draw: float = Field(0.0, ge=0.0, le=0.25)


class LLMPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    steps: List[LLMStep] = Field(min_length=4, max_length=4)


@dataclass
class PlanResult:
    """The plan that was actually used, and where it came from."""

    plans: List[StepPlan]
    source: str
    attempts: int = 0
    latency_ms: float = 0.0
    warnings: List[str] = field(default_factory=list)
    #: Where the plan came from; carries a reasoning *preview*, never the full text.
    provenance: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "attempts": self.attempts,
            "latency_ms": round(self.latency_ms, 1),
            "warnings": list(self.warnings),
            "provenance": dict(self.provenance),
            "steps": [
                {
                    "form": plan.form,
                    "name": plan.name,
                    "action": plan.action,
                    "slots": plan.slots,
                    "draw": plan.draw,
                }
                for plan in self.plans
            ],
        }


def vocabulary() -> dict:
    """The exact slots the model may name."""
    return {
        slot: [glyph.key for glyph in group] for slot, group in RADICALS.items()
    }


def _triad_brief(triad: Triad) -> str:
    lines = [f"WAZN NOW: {triad.wazn}"]
    for key in ("A", "M", "B"):
        holon = triad.holons[key]
        lines.append(
            f"{key}: title={holon.title!r} crown={holon.crown} wall={holon.wall} "
            f"affect={holon.affect} base={holon.base} stock={holon.stock:.3f}"
        )
    lines.append("VOCABULARY:")
    for slot, keys in vocabulary().items():
        lines.append(f"  {slot}: {', '.join(keys)}")
    lines.append("OPERATORS: " + ", ".join(f"{k} ({v.arabic})" for k, v in WAZN.items()))
    return "\n".join(lines)


def _user_prompt(prompt_text: str, triad: Triad) -> str:
    return (
        f"DISPUTE: {prompt_text.strip() or '(describe from the triad)'}\n\n"
        f"{_triad_brief(triad)}\n\n"
        "Return the four-step json object."
    )


def _reject_scores(raw: object, path: str = "") -> None:
    """Refuse any answer that states a verdict instead of a glyph choice."""
    if isinstance(raw, dict):
        for key, value in raw.items():
            if str(key).lower() in BANNED_KEYS:
                raise ValueError(f"reply contains a forbidden numeric field: {path}{key}")
            _reject_scores(value, f"{path}{key}.")
    elif isinstance(raw, list):
        for index, item in enumerate(raw):
            _reject_scores(item, f"{path}[{index}].")


def parse_plan(content: str) -> LLMPlan:
    """Parse and validate a reply; raises ``ValueError`` with a usable reason."""
    import json

    body = (content or "").strip()
    if body.startswith("```"):
        body = body.strip("`")
        body = body.split("\n", 1)[1] if "\n" in body else body
    start, end = body.find("{"), body.rfind("}")
    if start >= 0 and end > start:
        body = body[start : end + 1]
    if not body:
        raise ValueError("empty reply")
    try:
        raw = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc
    _reject_scores(raw)
    try:
        return LLMPlan.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ()))
        raise ValueError(f"schema violation at {where}: {first.get('msg')}") from exc


def to_step_plans(plan: LLMPlan) -> List[StepPlan]:
    """Convert a validated model plan into engine steps.

    Glyph keys are validated against the alphabet here; an unknown key raises
    ``ValueError`` so the repair loop can tell the model exactly what it got
    wrong.
    """
    known = {slot: {glyph.key for glyph in group} for slot, group in RADICALS.items()}
    plans: List[StepPlan] = []
    for index, step in enumerate(plan.steps):
        if step.form not in WAZN:
            raise ValueError(
                f"step {index + 1}: unknown form {step.form!r}; "
                f"expected one of {sorted(WAZN)}"
            )
        clean: Dict[str, Dict[str, str]] = {}
        for vessel, slots in step.slots.items():
            if vessel not in ("A", "M", "B"):
                raise ValueError(f"step {index + 1}: unknown vessel {vessel!r}")
            for slot, glyph in slots.items():
                if slot not in known:
                    raise ValueError(
                        f"step {index + 1}: unknown slot {slot!r}; "
                        f"expected one of {sorted(known)}"
                    )
                if glyph not in known[slot]:
                    raise ValueError(
                        f"step {index + 1}: unknown {slot} glyph {glyph!r}"
                    )
                clean.setdefault(vessel, {})[slot] = glyph
        operator = WAZN[step.form]
        plans.append(
            StepPlan(
                form=step.form,
                name=step.name or operator.label,
                arabic=operator.arabic,
                action=operator.pipe_op,
                slots=clean,
                draw=float(step.draw),
            )
        )
    return plans


class EmptyCompletion(RuntimeError):
    """The provider answered, but the body was blank (JSON mode's space filler)."""


def request_body(messages: Sequence[dict], cfg: LLMSettings) -> dict:
    """The exact JSON sent to the provider.  Pure, so tests can assert it.

    Thinking mode is opt-in.  ``temperature`` is omitted there on purpose: the
    provider documents it as ignored in thinking mode, and sending a knob that is
    silently discarded makes the payload lie about what was requested.
    """
    body: Dict[str, object] = {
        "model": cfg.model,
        "messages": list(messages),
        "max_tokens": MAX_TOKENS,
    }
    if getattr(cfg, "thinking", False) is True:
        body["thinking"] = {"type": "enabled"}
        body["reasoning_effort"] = getattr(cfg, "reasoning_effort", "high")
    else:
        body["temperature"] = 0.2
    if cfg.supports_json_mode:
        body["response_format"] = {"type": "json_object"}
    return body


def _provenance(cfg: LLMSettings, reasoning: str) -> Dict[str, object]:
    """Where the plan came from: a reasoning *preview*, length and hash only.

    The full trace can be tens of kilobytes.  Returning it would make every
    response a log sink and bloat the payload, so it is summarised instead.
    """
    text = (reasoning or "").strip()
    base_url = getattr(cfg, "base_url", "")
    model = getattr(cfg, "model", "")
    return {
        "provider": base_url if isinstance(base_url, str) else "",
        "model": model if isinstance(model, str) else "",
        "thinking": getattr(cfg, "thinking", False) is True,
        "reasoning_chars": len(text),
        "reasoning_preview": text[:REASONING_PREVIEW_CHARS],
        "reasoning_sha256": (
            hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""
        ),
    }


async def _chat(
    messages: List[dict], cfg: LLMSettings, client: Optional[httpx.AsyncClient] = None
) -> Tuple[str, str]:
    """One provider round-trip returning ``(content, reasoning_content)``.

    The reasoning channel is prose evidence of how the model chose its glyphs; it
    is returned so the caller can record provenance, and is never parsed for
    numbers — the engine owns every score.
    """
    own = client is None
    http = client or httpx.AsyncClient(timeout=cfg.timeout)
    try:
        response = await http.post(
            f"{cfg.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
                "X-Title": "URP Glyph Compiler",
            },
            json=request_body(messages, cfg),
        )
        if response.status_code >= 400:
            raise RuntimeError(f"provider HTTP {response.status_code}")
        envelope = response.json()
        choices = envelope.get("choices") or []
        if not choices:
            raise RuntimeError("provider returned no choices")
        message = choices[0].get("message") or {}
        content = str(message.get("content") or "")
        reasoning = str(message.get("reasoning_content") or "")
        if not content.strip():
            # Blank is retryable: JSON mode replaces unparseable output with spaces.
            raise EmptyCompletion("provider returned an empty completion")
        return content, reasoning
    finally:
        if own:
            await http.aclose()


async def propose_plan(
    prompt_text: str,
    triad: Triad,
    cfg: Optional[LLMSettings] = None,
    use_llm: bool = True,
    client: Optional[httpx.AsyncClient] = None,
) -> PlanResult:
    """Ask the model for a plan and let the engine gate it.

    The repair loop is the point: a chain the model believes in but the verifier
    rejects goes back with the failing inequality, once.  If it still fails, the
    deterministic plan is used and ``source`` says so.
    """
    cfg = cfg or default_settings
    if not use_llm:
        return PlanResult(
            plan_steps(), "deterministic", 0, 0.0, ["llm disabled by request"],
            _provenance(cfg, ""),
        )
    if not cfg.configured:
        return PlanResult(
            plan_steps(), "deterministic", 0, 0.0,
            ["no URP_LLM_API_KEY or OPENROUTER_API_KEY configured"],
            _provenance(cfg, ""),
        )

    started = time.perf_counter()
    messages: List[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _user_prompt(prompt_text, triad)},
    ]
    warnings: List[str] = []
    last_error = ""
    attempts = 0

    reasoning = ""
    for attempt in range(MAX_REPAIR_ATTEMPTS + 1):
        try:
            content, reasoning = await _chat(messages, cfg, client)
        except EmptyCompletion as exc:
            # Blank answers are the documented JSON-mode failure; retry once.
            attempts = attempt + 1
            warnings.append(f"attempt {attempts}: {exc}")
            continue
        except Exception as exc:  # noqa: BLE001 - transport boundary
            warnings.append(f"provider unavailable: {exc}")
            break
        attempts = attempt + 1
        try:
            plans = to_step_plans(parse_plan(content))
        except ValueError as exc:
            last_error = str(exc)
            messages = messages + [
                {"role": "assistant", "content": content[:3000]},
                {"role": "user", "content": REPAIR_SUFFIX.format(error=last_error)},
            ]
            continue

        trace = run_trace(triad, plans=plans)
        if not trace.issues:
            return PlanResult(
                plans,
                "llm",
                attempts,
                (time.perf_counter() - started) * 1000.0,
                warnings,
                _provenance(cfg, reasoning),
            )
        last_error = "; ".join(trace.issues)
        warnings.append(f"attempt {attempts} rejected: {last_error}")
        messages = messages + [
            {"role": "assistant", "content": content[:3000]},
            {"role": "user", "content": REPAIR_SUFFIX.format(error=last_error)},
        ]

    warnings.append(
        "fell back to the deterministic plan"
        + (f": {last_error}" if last_error else "")
    )
    return PlanResult(
        plan_steps(),
        "deterministic",
        attempts,
        (time.perf_counter() - started) * 1000.0,
        warnings,
        _provenance(cfg, reasoning),
    )


__all__ = [
    "EmptyCompletion",
    "LLMPlan",
    "LLMStep",
    "MAX_REPAIR_ATTEMPTS",
    "MAX_TOKENS",
    "PlanResult",
    "REASONING_PREVIEW_CHARS",
    "SYSTEM_PROMPT",
    "parse_plan",
    "propose_plan",
    "request_body",
    "to_step_plans",
    "vocabulary",
]
