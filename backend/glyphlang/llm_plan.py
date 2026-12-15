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

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import LLMSettings, settings as default_settings
from .cot import StepPlan, plan_steps, run_trace
from .radical_grammar import RADICALS, WAZN, Triad

MAX_REPAIR_ATTEMPTS = 1
#: Output budget.  JSON mode can truncate mid-object without one.
MAX_TOKENS = 900
#: A graph plan needs one 4-step plan per node, so it needs more room than a
#: single triad; too small a budget truncates the JSON mid-object.
DAG_MAX_TOKENS = 2600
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


def request_body(
    messages: Sequence[dict], cfg: LLMSettings, max_tokens: Optional[int] = None
) -> dict:
    """The exact JSON sent to the provider.  Pure, so tests can assert it.

    Thinking mode is opt-in.  ``temperature`` is omitted there on purpose: the
    provider documents it as ignored in thinking mode, and sending a knob that is
    silently discarded makes the payload lie about what was requested.
    """
    body: Dict[str, object] = {
        "model": cfg.model,
        "messages": list(messages),
        "max_tokens": int(max_tokens or MAX_TOKENS),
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
    messages: List[dict],
    cfg: LLMSettings,
    client: Optional[httpx.AsyncClient] = None,
    max_tokens: Optional[int] = None,
) -> Tuple[str, str]:
    """One provider round-trip returning ``(content, reasoning_content)``.

    The reasoning channel is prose evidence of how the model chose its glyphs; it
    is returned so the caller can record provenance, and is never parsed for
    numbers — the engine owns every score.
    """
    own = client is None
    if own:
        try:
            import httpx
        except ImportError:  # pragma: no cover - httpx is a [studio] extra
            raise RuntimeError(
                "httpx is required for the LLM planner; pip install '.[studio]'"
            ) from None
        http = httpx.AsyncClient(timeout=cfg.timeout)
    else:
        http = client
    try:
        response = await http.post(
            f"{cfg.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
                "X-Title": "URP Glyph Compiler",
            },
            json=request_body(messages, cfg, max_tokens),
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


# ---------------------------------------------------------------------------
# Multi-node (DAG) planning
# ---------------------------------------------------------------------------

DAG_SYSTEM_PROMPT = """You are the semantic half of a neuro-symbolic conflict compiler,
planning across a small directed acyclic graph of triads (nodes) joined by
coupling pipes (edges). You choose glyphs, one wazn operator per step for every
node, and one wazn operator per pipe. You NEVER compute or output numbers: no
h(x), no score, no stock delta, no weight, no probability.

Vessels: A (one party), M (the mediator reservoir), B (the other party). Each
vessel exposes exactly four replaceable radical slots: crown, wall, affect, base.
Stock is NOT a slot: you may only move a bounded fraction of the reservoir into
the parties via "draw" (0.0 to 0.25).

Operators, exact keys only - never append the pipe word:
  form_8 pinch, form_3 raw, form_5 sieve, form_10 sieve, form_6 reciprocity.

Rules for slot choices:
- Name glyph keys ONLY from the VOCABULARY supplied in the user message.
- Every negative crown, wall, affect and base must be replaced by a positive one
  by the fourth step.  The barrier cannot reach 0.05 while a vessel still
  carries a negative crown, no matter how much stock it is given.
- Later steps must not lower a vessel's prospects.

Produce exactly four steps per node in this order of intent:
  1. form_8   diagnose the conflict
  2. form_5   stop the leaks: buffering wall and absorbing base
  3. form_10  selective membrane
  4. form_6   reciprocity, converting conflict into resource

Return ONE json object, no prose, no markdown fences:
{"node_steps":{"headwaters":[{"form":"form_8","name":"diagnose","slots":{},"draw":0.0},{"form":"form_5","name":"buffer","slots":{"A":{"wall":"vortex","base":"sponge"}},"draw":0.06},{"form":"form_10","name":"membrane","slots":{"A":{"crown":"hybrid_shield","affect":"calm"}},"draw":0.06},{"form":"form_6","name":"reciprocity","slots":{"A":{"crown":"sun_rain","affect":"thriving"}},"draw":0.0}],"agri_branch":[{"form":"form_8","name":"diagnose","slots":{},"draw":0.0},{"form":"form_5","name":"buffer","slots":{"B":{"wall":"vortex","base":"sponge"}},"draw":0.06},{"form":"form_10","name":"membrane","slots":{"B":{"crown":"hybrid_shield","affect":"calm"}},"draw":0.06},{"form":"form_6","name":"reciprocity","slots":{"B":{"crown":"iso_lock","affect":"thriving"}},"draw":0.0}]},"edge_forms":{"split_agri":"form_5"}}

Every node in the graph gets exactly four steps; every edge gets one legal form.
"""

DAG_REPAIR_SUFFIX = """
Your graph plan was rejected by the deterministic verifier:

{error}

Fix it and return the corrected json object only. Remember: every node gets
exactly four steps, every edge gets one legal form, and no numeric fields other
than the bounded "draw" fraction.
"""


class LLMDAGPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    node_steps: Dict[str, List[LLMStep]] = Field(default_factory=dict)
    edge_forms: Dict[str, str] = Field(default_factory=dict)


@dataclass
class DAGPlanResult:
    """Per-node plans, per-edge forms, and where they came from."""

    plans: Dict[str, List[StepPlan]]
    edge_forms: Dict[str, str]
    source: str
    attempts: int = 0
    latency_ms: float = 0.0
    warnings: List[str] = field(default_factory=list)
    provenance: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "attempts": self.attempts,
            "latency_ms": round(self.latency_ms, 1),
            "warnings": list(self.warnings),
            "provenance": dict(self.provenance),
            "edge_forms": dict(self.edge_forms),
            "nodes": {
                node_id: [
                    {
                        "form": plan.form,
                        "name": plan.name,
                        "action": plan.action,
                        "slots": plan.slots,
                        "draw": plan.draw,
                    }
                    for plan in plans
                ]
                for node_id, plans in self.plans.items()
            },
        }


def deterministic_dag_plan(dag) -> DAGPlanResult:
    """Every node gets the shipped four-step plan; every edge keeps its form."""
    return DAGPlanResult(
        plans={node.id: plan_steps() for node in dag.nodes},
        edge_forms={edge.id: edge.form for edge in dag.edges},
        source="deterministic",
        warnings=["deterministic fallback: no model plan was used"],
    )


def dag_prompt_brief(dag, resolver=None) -> str:
    """Topological node list, current glyphs, and the bottleneck node."""
    from . import dag as dag_module
    from .physics_verifier import margin_report

    triads = {node.id: dag_module.expand_node(node, resolver) for node in dag.nodes}
    reports = {node_id: margin_report(triad) for node_id, triad in triads.items()}
    bottleneck = min(reports, key=lambda node_id: reports[node_id]["cbf_hx"])

    lines = ["GRAPH: %s (%s)" % (dag.key, dag.title), "EDGES:"]
    for edge in dag.edges:
        lines.append(
            "  %s: %s.%s -> %s.%s via %s weight %.2f"
            % (
                edge.id,
                edge.src_node,
                edge.src_vessel,
                edge.dst_node,
                edge.dst_vessel,
                edge.form,
                edge.weight,
            )
        )
    lines.append("NODES IN TOPOLOGICAL ORDER:")
    for node_id in dag_module.topological_order(dag):
        holon = triads[node_id].holons["A"]
        lines.append(
            "  %s: A crown=%s wall=%s affect=%s base=%s stock=%.3f h=%+.3f"
            % (
                node_id,
                holon.crown,
                holon.wall,
                holon.affect,
                holon.base,
                triads[node_id].holons["A"].stock,
                reports[node_id]["cbf_hx"],
            )
        )
    lines.append(
        "BOTTLENECK NODE (holds min h): %s at %+.3f"
        % (bottleneck, reports[bottleneck]["cbf_hx"])
    )
    lines.append("VOCABULARY:")
    for slot, keys in vocabulary().items():
        lines.append("  %s: %s" % (slot, ", ".join(keys)))
    lines.append("OPERATORS: " + ", ".join(sorted(WAZN)))
    return "\n".join(lines)

def parse_dag_plan(content: str, dag):
    """Parse a graph reply and validate it against the actual graph."""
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
        raise ValueError("invalid JSON: %s" % exc) from exc
    _reject_scores(raw)
    try:
        plan = LLMDAGPlan.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(part) for part in first.get("loc", ()))
        raise ValueError("schema violation at %s: %s" % (where, first.get("msg"))) from exc

    node_ids = {node.id for node in dag.nodes}
    missing = sorted(node_ids - set(plan.node_steps))
    extra = sorted(set(plan.node_steps) - node_ids)
    if missing:
        raise ValueError("missing node plan(s): %s" % ", ".join(missing))
    if extra:
        raise ValueError("unknown node(s): %s" % ", ".join(extra))

    plans: Dict[str, List[StepPlan]] = {}
    for node_id, steps in plan.node_steps.items():
        if len(steps) != 4:
            raise ValueError(
                "node %s: exactly four steps required, found %d" % (node_id, len(steps))
            )
        plans[node_id] = to_step_plans(LLMPlan(steps=steps))

    edge_ids = {edge.id for edge in dag.edges}
    unknown = sorted(set(plan.edge_forms) - edge_ids)
    if unknown:
        raise ValueError("unknown edge(s): %s" % ", ".join(unknown))
    for edge_id, form in plan.edge_forms.items():
        if form not in WAZN:
            raise ValueError("edge %s: %r is not a wazn operator" % (edge_id, form))
    return plans, dict(plan.edge_forms)


async def propose_dag_plan(
    dag,
    cfg: Optional[LLMSettings] = None,
    use_llm: bool = True,
    client: Optional[httpx.AsyncClient] = None,
    resolver=None,
) -> DAGPlanResult:
    """Ask the model for per-node plans and per-edge forms; the engine gates it.

    The graph verdict is ``run_dag_trace``: a schema-valid reply that leaves a
    branch below ``TARGET_H`` is rejected and sent back once, with the failing
    node id in the message.  After that the deterministic graph plan is used and
    the result says so.
    """
    from . import dag as dag_module

    cfg = cfg or default_settings
    if not use_llm or not cfg.configured:
        result = deterministic_dag_plan(dag)
        result.warnings = [
            "llm disabled by request"
            if not use_llm
            else "no URP_LLM_API_KEY or OPENROUTER_API_KEY configured"
        ]
        result.provenance = _provenance(cfg, "")
        return result

    started = time.perf_counter()
    messages: List[dict] = [
        {"role": "system", "content": DAG_SYSTEM_PROMPT},
        {"role": "user", "content": dag_prompt_brief(dag, resolver)},
    ]
    warnings: List[str] = []
    last_error = ""
    attempts = 0
    reasoning = ""

    for attempt in range(MAX_REPAIR_ATTEMPTS + 1):
        try:
            content, reasoning = await _chat(
                messages, cfg, client, max_tokens=DAG_MAX_TOKENS
            )
        except EmptyCompletion as exc:
            attempts = attempt + 1
            warnings.append("attempt %d: %s" % (attempts, exc))
            continue
        except Exception as exc:  # noqa: BLE001 - transport boundary
            warnings.append("provider unavailable: %s" % exc)
            break
        attempts = attempt + 1
        try:
            plans, edge_forms = parse_dag_plan(content, dag)
        except ValueError as exc:
            last_error = str(exc)
            messages = messages + [
                {"role": "assistant", "content": content[:3000]},
                {"role": "user", "content": DAG_REPAIR_SUFFIX.format(error=last_error)},
            ]
            continue

        trace = dag_module.run_dag_trace(
            dag, resolver=resolver, plans_by_node=plans, edge_forms=edge_forms
        )
        if not trace.issues:
            return DAGPlanResult(
                plans=plans,
                edge_forms=edge_forms,
                source="llm",
                attempts=attempts,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                warnings=warnings,
                provenance=_provenance(cfg, reasoning),
            )
        last_error = "; ".join(trace.issues)
        warnings.append("attempt %d rejected: %s" % (attempts, last_error))
        messages = messages + [
            {"role": "assistant", "content": content[:3000]},
            {"role": "user", "content": DAG_REPAIR_SUFFIX.format(error=last_error)},
        ]

    warnings.append(
        "fell back to the deterministic graph plan"
        + (": %s" % last_error if last_error else "")
    )
    result = deterministic_dag_plan(dag)
    result.warnings = warnings
    result.attempts = attempts
    result.latency_ms = (time.perf_counter() - started) * 1000.0
    result.provenance = _provenance(cfg, reasoning)
    return result


__all__ = [
    "DAGPlanResult",
    "DAG_REPAIR_SUFFIX",
    "DAG_SYSTEM_PROMPT",
    "EmptyCompletion",
    "LLMDAGPlan",
    "dag_prompt_brief",
    "deterministic_dag_plan",
    "parse_dag_plan",
    "propose_dag_plan",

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
