"""Multi-branch DAG listing, authoring, drill-down and network trace."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, HTTPException

from .. import store
from ..dag import (
    BUILTIN_DAGS,
    GlyphDAG,
    dag_summary,
    expand_node,
    get_dag,
    run_dag_trace,
    validate_dag,
)
from ..llm_plan import propose_dag_plan
from ..physics_verifier import evaluate_triad_physics
from ..radical_grammar import TRIAD_KEYS
from .presets import DAGTraceRequest, _preset

router = APIRouter()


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
