"""Grammar, preset authoring, the four-step trace and the drag endpoint."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import store
from ..cot import TARGET_H, plan_steps, run_trace
from ..llm_plan import propose_plan
from ..operators import describe as describe_operators
from ..physics_verifier import THETA, WEIGHTS, drag, evaluate_triad_physics
from ..presets import PRESETS, SCENARIO_TITLES, get_preset
from ..radical_grammar import (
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
from ..serialize import serialize_state

router = APIRouter()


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
