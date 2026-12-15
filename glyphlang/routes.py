"""FastAPI routes for the glyph compiler.

Mounted by ``backend.server`` at ``/api/glyph``.  Every response that carries a
verdict also carries the provenance of that verdict: which tier produced the plan
(``llm`` or ``deterministic``), the barrier series, and any warnings.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .cot import TARGET_H, plan_steps, run_trace
from .governor import CyberneticGovernor
from .telemetry import ChannelConfig, TelemetryBridge
from . import store
from .dag import (
    BUILTIN_DAGS,
    GlyphDAG,
    dag_summary,
    expand_node,
    get_dag,
    run_dag_trace,
    validate_dag,
)
from .llm_plan import propose_dag_plan, propose_plan
from .operators import describe as describe_operators
from .serialize import describe_state, serialize_state
from .physics_verifier import THETA, WEIGHTS, drag, evaluate_triad_physics
from .presets import PRESETS, SCENARIO_TITLES, get_preset
from .radical_grammar import (
    ATLAS_KEYS,
    GLYPHS,
    MAX_DEPTH,
    RADICALS,
    SLOTS,
    STOCK_MAX,
    STOCK_MIN,
    TRIAD_KEYS,
    WAZN,
    count_holons,
    triad_digest,
    validate_triad,
)

router = APIRouter(prefix="/api/glyph", tags=["glyph"])


class TraceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: str = Field("neighborhood", min_length=2, max_length=32)
    target: float = Field(TARGET_H, ge=0.0, le=5.0)
    use_llm: bool = False
    prompt: str = Field("", max_length=2000)


class DragRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: str = Field("neighborhood", min_length=2, max_length=32)
    stocks: Dict[str, float] = Field(default_factory=dict)
    vessel: str = Field(..., pattern="^[AMB]$")
    delta: float = Field(..., ge=-1.0, le=1.0)


class NodeRequest(BaseModel):
    """A path down the holon lattice: ``[]`` is the root triad, ``["A","M"]`` a leaf."""

    model_config = ConfigDict(extra="forbid")

    path: List[str] = Field(default_factory=list, max_length=MAX_DEPTH)


class PresetWrite(BaseModel):
    """A user-authored scenario: title plus a triad body."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=32)
    title: str = Field(min_length=1, max_length=200)
    triad: Dict[str, Any]


class ForkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=32)
    title: str = Field("", max_length=200)


class DAGTraceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=32)
    use_llm: bool = False
    steps: int = Field(4, ge=1, le=8)
    target: float = Field(TARGET_H, ge=0.0, le=5.0)


def _preset(key: str):
    """Built-in first, then the user store.  Both paths return a validated Triad."""
    if key in PRESETS:
        return get_preset(key)
    triad = store.load(key)
    if triad is None:
        known = sorted(set(PRESETS) | set(store.load_all()))
        raise HTTPException(
            status_code=404,
            detail="unknown preset %r; expected one of %s" % (key, ", ".join(known)),
        )
    return triad


@router.get("/grammar")
def grammar() -> dict:
    """The alphabet, operators and constants the renderer needs."""
    return {
        "ok": True,
        "slots": list(SLOTS),
        "max_depth": MAX_DEPTH,
        "stock_bounds": [STOCK_MIN, STOCK_MAX],
        "radicals": {
            slot: [glyph.__dict__ for glyph in group]
            for slot, group in RADICALS.items()
        },
        "atlas_keys": list(ATLAS_KEYS),
        "glyph_count": len(GLYPHS),
        "wazn": {
            key: {
                "form": op.form,
                "arabic": op.arabic,
                "pictogram": op.pictogram,
                "label": op.label,
                "bonus": op.bonus,
                "pipe_op": op.pipe_op,
                "conserves": op.conserves,
            }
            for key, op in WAZN.items()
        },
        "weights": dict(WEIGHTS),
        "theta": THETA,
        "target_h": TARGET_H,
    }


@router.get("/operators")
def operators() -> dict:
    return {"ok": True, "operators": describe_operators()}


@router.get("/presets")
def presets() -> dict:
    rows: List[dict] = []
    for key, triad in PRESETS.items():
        rows.append(_preset_row(key, triad, "builtin"))
    for key, triad in store.load_all().items():
        rows.append(_preset_row(key, triad, "user"))
    return {"ok": True, "count": len(rows), "presets": rows}


def _preset_row(key: str, triad, source: str) -> dict:
    report = evaluate_triad_physics(triad)
    title = SCENARIO_TITLES.get(key)
    if title is None:
        title = (store.spec_of(key) or {}).get("title", key)
    return {
        "key": key,
        "title": title,
        "wazn": triad.wazn,
        "holons": count_holons(triad),
        "digest": triad_digest(triad)[:16],
        "h": report["cbf_hx"],
        "safe": report["safe"],
        "scores": report["scores"],
        "source": source,
    }


@router.get("/presets/{key}")
def preset_detail(key: str) -> dict:
    triad = _preset(key)
    title = SCENARIO_TITLES.get(key)
    if title is None:
        title = (store.spec_of(key) or {}).get("title", key)
    return {
        "ok": True,
        "key": key,
        "title": title,
        "source": "builtin" if key in PRESETS else "user",
        "triad": triad.model_dump(mode="json"),
        "physics": evaluate_triad_physics(triad),
        "validation": validate_triad(triad),
        "digest": triad_digest(triad),
    }


@router.post("/presets", status_code=201)
def create_preset(request: "PresetWrite") -> dict:
    """Store a user preset as ``presets/<key>.json``.

    Built-in keys are refused rather than overwritten: those four back the test
    suite and the ablation, so editing one has to start from a fork.
    """
    try:
        store.save(request.key, {"title": request.title, "triad": request.triad})
    except store.StoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return preset_detail(request.key)


@router.post("/presets/{key}/fork", status_code=201)
def fork_preset(key: str, request: "ForkRequest") -> dict:
    """Copy any preset — built-in or user — to a new key."""
    triad = _preset(key)
    title = request.title.strip() or "%s (fork)" % (
        SCENARIO_TITLES.get(key) or (store.spec_of(key) or {}).get("title", key)
    )
    try:
        store.save(request.key, store.spec_from_triad(title, triad))
    except store.StoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return preset_detail(request.key)


@router.delete("/presets/{key}")
def delete_preset(key: str) -> dict:
    try:
        removed = store.delete(key)
    except store.StoreError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail="unknown user preset %r" % key)
    return {"ok": True, "deleted": key}


@router.post("/trace")
async def trace(request: TraceRequest) -> dict:
    """Run the four-step trace, optionally with model-proposed steps."""
    triad = _preset(request.preset)
    plan_result = None
    plans = plan_steps()
    if request.use_llm:
        plan_result = await propose_plan(request.prompt or request.preset, triad)
        plans = plan_result.plans
    result = run_trace(triad, target=request.target, plans=plans)
    payload: Dict[str, Any] = {
        "ok": not result.issues,
        "preset": request.preset,
        "target": request.target,
        "trace": result.to_dict(),
        "plan": (
            plan_result.to_dict()
            if plan_result
            else {
                "source": "deterministic",
                "attempts": 0,
                "warnings": [],
                "provenance": {},
                "steps": [
                    {
                        "form": plan.form,
                        "name": plan.name,
                        "action": plan.action,
                        "slots": plan.slots,
                        "draw": plan.draw,
                    }
                    for plan in plans
                ],
            }
        ),
    }
    if result.issues:
        raise HTTPException(status_code=422, detail=payload)
    return payload


@router.post("/presets/{key}/node")
def preset_node(key: str, request: "NodeRequest") -> dict:
    """The triad at ``path``, its physics, and which children can be entered.

    The studio's drill-down walks the 3 -> 9 -> 27 lattice with this endpoint, so
    every node the canvas can display has been scored here rather than in
    JavaScript.
    """
    triad = _preset(key)
    for depth, step in enumerate(request.path, start=1):
        if step not in TRIAD_KEYS:
            raise HTTPException(
                status_code=422, detail="step %d: unknown vessel %r" % (depth, step)
            )
        children = triad.holons[step].children
        if children is None:
            raise HTTPException(
                status_code=404,
                detail="no children at %s (depth %d is a leaf)"
                % ("/".join(request.path), depth),
            )
        triad = children
    return {
        "ok": True,
        "key": key,
        "path": list(request.path),
        "triad": triad.model_dump(),
        "physics": evaluate_triad_physics(triad),
        "can_descend": {
            step: triad.holons[step].children is not None for step in TRIAD_KEYS
        },
    }


@router.post("/drag")
def drag_vessel(request: DragRequest) -> dict:
    """Conservation-aware interactive edit; returns authoritative physics."""
    triad = _preset(request.preset)
    stocks = dict(request.stocks) if request.stocks else triad.stocks()
    for key in ("A", "M", "B"):
        stocks.setdefault(key, triad.holons[key].stock)
    try:
        updated, applied, unapplied = drag(stocks, request.vessel, request.delta)
    except KeyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    new_triad = triad.with_stocks(updated)
    report = evaluate_triad_physics(new_triad)
    return {
        "ok": True,
        "stocks": {k: round(v, 6) for k, v in updated.items()},
        "applied": round(applied, 9),
        "unapplied": round(unapplied, 9),
        "conserved_total": round(sum(updated.values()), 9),
        "physics": report,
        "expression": _expression(new_triad),
    }


def _expression(triad) -> str:
    """A compact text mirror of the pictographic equation (UI convenience).

    Delegates to :func:`serialize.serialize_state` so the API, the harvester and
    the tests can never drift into two different encodings.
    """
    return serialize_state(triad)


# ---------------------------------------------------------------------------
# Browser self-test beacon
# ---------------------------------------------------------------------------

#: Routes to uvicorn's logger so a real browser run is visible in the server log
#: even if the client never renders the response.
logger = logging.getLogger("uvicorn.error")

#: Frame budget the studio asserts.  Held server-side so the verdict is not
#: decided solely by the client that is being tested.
FRAME_BUDGET_MS = 6.0
#: A multi-node graph draws several triads per frame, so macro passes are a
#: different budget class.  Declared separately rather than folded into the
#: single-triad gate; the browser self-test still exercises the 1/4/16 ladder.
FRAME_BUDGET_MACRO_MS = 12.0

_SELFTEST_REPORTS: List[dict] = []
_SELFTEST_KEEP = 20


class SelftestZoom(BaseModel):
    """One muted render pass at a given semantic-zoom level."""

    model_config = ConfigDict(extra="forbid")

    zoom: int = Field(..., ge=1, le=16)
    frames: int = Field(..., ge=1, le=600)
    p50_ms: float = Field(..., ge=0.0)
    p95_ms: float = Field(..., ge=0.0)
    max_ms: float = Field(..., ge=0.0)
    filltext_leaks: int = Field(..., ge=0)
    suppressed: int = Field(..., ge=0)


class SelftestMacro(BaseModel):
    """The graph half of the self-test: three camera scales over the live DAG."""

    model_config = ConfigDict(extra="forbid")

    frames: int = Field(..., ge=1, le=600)
    p50_ms: float = Field(..., ge=0.0)
    p95_ms: float = Field(..., ge=0.0)
    max_ms: float = Field(..., ge=0.0)
    scales: List[float] = Field(default_factory=list, max_length=8)
    budget_ms: float = Field(FRAME_BUDGET_MACRO_MS, ge=0.0)


class SelftestReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_agent: str = Field("", max_length=300)
    muted: bool = True
    zoom_passes: List[SelftestZoom] = Field(min_length=1, max_length=6)
    #: Optional graph pass; a report without an open graph omits it.
    macro: Optional[SelftestMacro] = None
    note: str = Field("", max_length=500)


@router.post("/selftest-report")
def selftest_report(report: SelftestReport) -> dict:
    """Accept a browser render report and judge it against the invariants."""
    leaks = sum(item.filltext_leaks for item in report.zoom_passes)
    suppressed = sum(item.suppressed for item in report.zoom_passes)
    worst_p95 = max(item.p95_ms for item in report.zoom_passes)
    zooms = sorted(item.zoom for item in report.zoom_passes)

    macro_p95 = report.macro.p95_ms if report.macro else None
    checks = {
        "zooms_are_1_4_16": zooms == [1, 4, 16],
        "no_filltext_leaks": leaks == 0,
        "gate_was_exercised": suppressed > 0,
        "p95_within_budget": worst_p95 <= FRAME_BUDGET_MS,
        # The graph budget is checked only when a graph was on screen; a triad
        # report that simply has no DAG open is not a failure.
        "macro_p95_within_budget": macro_p95 is None or macro_p95 <= FRAME_BUDGET_MACRO_MS,
        "muted": report.muted,
    }
    ok = all(checks.values())
    entry = {
        "ok": ok,
        "checks": checks,
        "worst_p95_ms": round(worst_p95, 3),
        "frame_budget_ms": FRAME_BUDGET_MS,
        "frame_budget_macro_ms": FRAME_BUDGET_MACRO_MS,
        "macro_p95_ms": round(macro_p95, 3) if macro_p95 is not None else None,
        "macro_frames": report.macro.frames if report.macro else 0,
        "leaks": leaks,
        "suppressed": suppressed,
        "zooms": zooms,
        "user_agent": report.user_agent,
        "note": report.note,
        "received_at": time.time(),
    }
    _SELFTEST_REPORTS.append(entry)
    del _SELFTEST_REPORTS[:-_SELFTEST_KEEP]

    logger.info(
        "glyph selftest ok=%s leaks=%d suppressed=%d worst_p95=%.2fms zooms=%s ua=%s",
        ok,
        leaks,
        suppressed,
        worst_p95,
        zooms,
        report.user_agent[:80],
    )
    entry["report_id"] = len(_SELFTEST_REPORTS)
    return entry


@router.get("/selftest-report")
def selftest_reports(limit: int = 5) -> dict:
    """Recent reports, so a browser run can be verified from the shell."""
    keep = max(1, min(int(limit), _SELFTEST_KEEP))
    recent = list(reversed(_SELFTEST_REPORTS))[:keep]
    return {
        "ok": True,
        "count": len(_SELFTEST_REPORTS),
        "budget_ms": FRAME_BUDGET_MS,
        "macro_budget_ms": FRAME_BUDGET_MACRO_MS,
        "reports": recent,
    }


# ---------------------------------------------------------------------------
# Multi-branch DAGs
# ---------------------------------------------------------------------------


def _dag(key: str) -> GlyphDAG:
    """Built-in first, then the user store; both validated by ``GlyphDAG``."""
    if key in BUILTIN_DAGS:
        return get_dag(key)
    spec = store.load_dag_spec(key)
    if spec is None:
        known = sorted(set(BUILTIN_DAGS) | set(store.load_all_dag_specs()))
        raise HTTPException(
            status_code=404,
            detail="unknown dag %r; expected one of %s" % (key, ", ".join(known)),
        )
    try:
        return GlyphDAG.model_validate(spec)
    except Exception as exc:  # noqa: BLE001 - reported as a 422
        raise HTTPException(
            status_code=422, detail="stored dag %r is invalid: %s" % (key, exc)
        ) from exc


@router.get("/dags")
def dags() -> dict:
    """Listing rows: node/edge counts and the pre-trace weakest-link ``h``."""
    rows: List[dict] = []
    for key, dag in BUILTIN_DAGS.items():
        rows.append({**dag_summary(dag, _preset), "source": "builtin"})
    for key in store.load_all_dag_specs():
        try:
            dag = GlyphDAG.model_validate(store.load_dag_spec(key))
        except Exception:  # noqa: BLE001 - a broken file must not break listing
            continue
        rows.append({**dag_summary(dag, _preset), "source": "user"})
    return {"ok": True, "count": len(rows), "dags": rows}


@router.get("/dags/{key}")
def dag_detail(key: str) -> dict:
    dag = _dag(key)
    return {
        "ok": True,
        "key": key,
        "source": "builtin" if key in BUILTIN_DAGS else "user",
        "dag": dag.model_dump(mode="json"),
        "summary": dag_summary(dag, _preset),
    }


@router.get("/dags/{key}/nodes/{node_id}")
def dag_node_detail(key: str, node_id: str) -> dict:
    """One node expanded to a full triad, with its overrides applied.

    This is what the canvas asks for when the user drills into a node: the
    expansion (and therefore the override validation) happens here, so the client
    never assembles a triad of its own.
    """
    dag = _dag(key)
    node = next((item for item in dag.nodes if item.id == node_id), None)
    if node is None:
        raise HTTPException(
            status_code=404, detail="node %r is not in graph %r" % (node_id, key)
        )
    triad = expand_node(node, _preset)
    overridden = {
        vessel: sorted((node.override or {}).get(vessel, {}) or {})
        for vessel in TRIAD_KEYS
    }
    return {
        "ok": True,
        "key": key,
        "node": node.model_dump(mode="json"),
        "triad": triad.model_dump(mode="json"),
        "physics": evaluate_triad_physics(triad),
        "overridden": overridden,
    }


@router.post("/dags", status_code=201)
def create_dag(request: GlyphDAG) -> dict:
    """Store a user DAG.  Built-in names are refused; the graph must validate."""
    issues = validate_dag(request, _preset)
    if issues:
        raise HTTPException(status_code=422, detail=issues)
    try:
        store.save_dag(
            request.key, request.model_dump(mode="json"), reserved=set(BUILTIN_DAGS)
        )
    except store.StoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return dag_detail(request.key)


@router.delete("/dags/{key}")
def delete_dag(key: str) -> dict:
    if key in BUILTIN_DAGS:
        raise HTTPException(
            status_code=403, detail="%r is a built-in dag; fork it instead" % key
        )
    try:
        removed = store.delete(key)
    except store.StoreError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not removed:
        raise HTTPException(status_code=404, detail="unknown user dag %r" % key)
    return {"ok": True, "deleted": key}


@router.post("/dags/trace")
async def dag_trace(request: DAGTraceRequest) -> dict:
    """Plan across every node, couple the branches, and gate the network."""
    dag = _dag(request.key)
    # A stored graph can carry an override that was written by hand: validate it
    # here too, so the answer is a descriptive 422 rather than a 500 from
    # expand_node during the trace.
    issues = validate_dag(dag, _preset)
    if issues:
        raise HTTPException(
            status_code=422,
            detail={"ok": False, "key": request.key, "issues": issues},
        )
    planning = await propose_dag_plan(dag, use_llm=request.use_llm, resolver=_preset)
    trace = run_dag_trace(
        dag,
        steps=request.steps,
        target=request.target,
        resolver=_preset,
        plans_by_node=planning.plans,
        edge_forms=planning.edge_forms,
    )
    payload = {
        "ok": True,
        "key": request.key,
        "plan": planning.to_dict(),
        "trace": trace.to_dict(),
    }
    if trace.issues:
        raise HTTPException(status_code=422, detail=payload)
    return payload


__all__ = ["router"]


# ---------------------------------------------------------------------------
# Live telemetry: ingest, stream, and the opt-in governor
# ---------------------------------------------------------------------------

#: SSE keepalive cadence; also the longest a client waits for a frame.
TELEMETRY_KEEPALIVE_S = 15.0

#: Default channel bindings for the shipped watershed scenario.  They are
#: examples an operator replaces through ``POST /telemetry/bind``: the signal
#: names and ranges belong to the installation, not to the engine.
DEFAULT_CHANNELS = (
    ("aquifer_head", "A", 0.0, 100.0),
    ("demand_flow", "M", 10.0, 500.0),
    ("effluent_ppm", "B", 0.0, 50.0),
)


class TelemetryChannel(BaseModel):
    """One sensor stream to bind: a signal name, a vessel, and its range."""

    model_config = ConfigDict(extra="forbid")

    signal: str = Field(min_length=1, max_length=64)
    vessel: str = Field(..., pattern="^[AMB]$")
    min_val: float = 0.0
    max_val: float = 1.0


class TelemetryBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Omitted means: keep the triad the bridge already holds.
    preset: Optional[str] = Field(None, min_length=2, max_length=32)
    channels: List[TelemetryChannel] = Field(default_factory=list, max_length=32)


class GovernorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _default_bridge() -> TelemetryBridge:
    """The shipped configuration: the watershed triad and three example feeds."""
    bridge = TelemetryBridge(get_preset("watershed"), preset_key="watershed")
    for signal, vessel, low, high in DEFAULT_CHANNELS:
        bridge.bind_channel(signal, vessel, low, high)
    return bridge


#: Process-wide ingest state.  One bridge, one governor, one SSE fan-out.
_BRIDGE = _default_bridge()
_GOVERNOR = CyberneticGovernor(_BRIDGE)



@router.post("/telemetry/push")
async def push_telemetry(payload: Dict[str, float]) -> dict:
    """Ingest one sensor frame and return the packet it produced.

    Unbound signal names are ignored by the bridge rather than invented into a
    vessel; the response always carries the packet that was broadcast.
    """
    packet = await _BRIDGE.ingest_frame(payload)
    return {"status": "ingested", "telemetry": packet}


@router.post("/telemetry/bind")
def bind_telemetry(request: TelemetryBindRequest) -> dict:
    """Rebind channels (and optionally the base preset) in one atomic step."""
    try:
        triad = _preset(request.preset) if request.preset else _BRIDGE.triad
        channels = [
            ChannelConfig(item.vessel, item.signal, item.min_val, item.max_val)
            for item in request.channels
        ]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _BRIDGE.rebind(triad, request.preset or _BRIDGE.preset_key, channels)
    return {"ok": True, "preset": _BRIDGE.preset_key, "channels": _BRIDGE.channel_table()}


@router.get("/telemetry/state")
def telemetry_state() -> dict:
    """The debuggable surface: what is bound, who is listening, what arrived."""
    return {
        "ok": True,
        "preset": _BRIDGE.preset_key,
        "channels": _BRIDGE.channel_table(),
        "subscribers": _BRIDGE.subscriber_count(),
        "seq": _BRIDGE.seq,
        "history_count": len(_BRIDGE.history),
        "history": list(_BRIDGE.history),
        "snapshot": _BRIDGE.snapshot(),
        "last": _BRIDGE.last_packet,
        "governor": _GOVERNOR.status(),
        "frame_budget_ms": FRAME_BUDGET_MS,
        "frame_budget_macro_ms": FRAME_BUDGET_MACRO_MS,
    }


async def _telemetry_events(bridge: TelemetryBridge, request: Request):
    """Yield SSE lines: one JSON frame per event, keepalives in between."""
    queue = bridge.subscribe()
    try:
        yield "retry: 3000\n\n"
        while True:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=TELEMETRY_KEEPALIVE_S)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
                continue
            yield "data: %s\n\n" % json.dumps(event, separators=(",", ":"))
    finally:
        bridge.unsubscribe(queue)


@router.get("/telemetry/stream")
async def stream_telemetry(request: Request) -> StreamingResponse:
    """Server-Sent Events: live telemetry packets and advisory repairs."""
    # Opt-in: this is a no-op unless URP_GOVERNOR=1.
    _GOVERNOR.start()
    return StreamingResponse(
        _telemetry_events(_BRIDGE, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/telemetry/governor")
async def governor_control(request: GovernorRequest) -> dict:
    """Start or stop the autonomous governor (refused unless URP_GOVERNOR=1)."""
    if request.enabled:
        started = _GOVERNOR.start()
        return {"ok": started, "governor": _GOVERNOR.status()}
    _GOVERNOR.stop()
    return {"ok": True, "governor": _GOVERNOR.status()}

