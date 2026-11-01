"""Untrusted proposers, and the deterministic veto that gates them.

The firewall shape in one sentence: a proposer may suggest anything;
``verify_and_select`` decides what is allowed to exist.

A *candidate* is a plain dict, so any planner -- an LLM, a local model, a
heuristic, a saved human plan -- can emit one without importing a class::

    {
        "label": "throttle the ailing drains",    # optional, for logs
        "edge_forms": {"split_agri": "form_8"},   # operator re-tuning per edge
        "plans_by_node": {...},                   # optional intra-node steps
        "dag": <GlyphDAG>,                        # optional whole-graph proposal
        "steps": 4, "target": 0.05,               # optional overrides
    }

Nothing in a candidate is trusted.  ``run_dag_trace`` re-validates and re-scores
it with the deterministic engine, and the selector additionally recomputes the
per-tick coupling budget from the *realized* flux, so a bug in the coupling code
cannot slip a plan through the gate.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from .cot import TARGET_H, StepPlan
from .dag import COUPLING_BUDGET, GlyphDAG, expand_node, run_dag_trace
from .physics_verifier import margin_report
from .radical_grammar import WAZN

#: Slack for budget and barrier comparisons.
EPS = 1e-6
#: The reciprocity operator (aid) and the pinch operator (sanction).
AID_FORM = "form_6"
PINCH_FORM = "form_8"
#: A node only donates from genuine surplus; below this it is a client, not a donor.
DONOR_FLOOR = 0.12
#: At or below this a node is failing and its outgoing drains should be pinched.
ISLAND_FLOOR = 0.055

#: Every candidate is a plain dict; see the module docstring for its shape.
Candidate = Dict[str, Any]


@runtime_checkable
class PlanProposer(Protocol):
    """Anything that can suggest candidate plans for a graph.

    Implementations are untrusted by construction.  The only contract is that
    they return candidate dicts and do not mutate the graph they are given.
    """

    def propose(
        self,
        dag: GlyphDAG,
        target_h: float = TARGET_H,
        resolver: Optional[Any] = None,
    ) -> List[Candidate]:  # pragma: no cover - protocol
        ...


def node_health(dag: GlyphDAG, resolver: Optional[Any] = None) -> Dict[str, dict]:
    """Each node's local barrier and binding axis, on the cheapest path."""
    health: Dict[str, dict] = {}
    for node in dag.nodes:
        report = margin_report(expand_node(node, resolver))
        health[node.id] = {
            "h": float(report["cbf_hx"]),
            "binding": report["binding"],
        }
    return health


def realized_source_flux(trace: Any, dag: GlyphDAG) -> Dict[str, float]:
    """Maximum per-source realized flux across the trace's ticks."""
    edge_source = {edge.id: edge.src_node for edge in dag.edges}
    totals: Dict[str, float] = {}
    for frame in trace.frames:
        per_tick: Dict[str, float] = {}
        for flow in frame.flows:
            source = edge_source.get(flow["edge"])
            if source is None:
                continue
            per_tick[source] = per_tick.get(source, 0.0) + float(flow.get("flux", 0.0))
        for source, value in per_tick.items():
            totals[source] = max(totals.get(source, 0.0), value)
    return totals


@dataclass
class DeterministicReflexProposer:
    """No model and no search: pinch failing nodes' drains, aid from surplus.

    Deliberately dumb.  Its job is to be a *legal* proposer that never needs a
    network, so the gate can be exercised in CI and so there is always a floor
    under the LLM path.
    """

    donor_floor: float = DONOR_FLOOR
    island_floor: float = ISLAND_FLOOR

    def propose(
        self,
        dag: GlyphDAG,
        target_h: float = TARGET_H,
        resolver: Optional[Any] = None,
    ) -> List[Candidate]:
        health = node_health(dag, resolver)
        breach = {node_id for node_id, row in health.items() if row["h"] < target_h}

        throttle = {
            edge.id: PINCH_FORM for edge in dag.edges if edge.src_node in breach
        }
        aid = {
            edge.id: AID_FORM
            for edge in dag.edges
            if edge.dst_node in breach
            and edge.src_node not in breach
            and health[edge.src_node]["h"] >= self.donor_floor
        }

        candidates: List[Candidate] = []
        if aid:
            candidates.append({"label": "aid-from-surplus", "edge_forms": dict(aid)})
        if throttle:
            candidates.append(
                {"label": "throttle-ailing-drains", "edge_forms": dict(throttle)}
            )
        if aid and throttle:
            candidates.append(
                {"label": "aid-and-throttle", "edge_forms": {**throttle, **aid}}
            )
        # Always offer the as-authored graph, so the selector has a fallback that
        # does not depend on any of this proposer's opinions.
        candidates.append({"label": "canonical", "edge_forms": {}})
        return candidates


def _check_operator_keys(dag: GlyphDAG, edge_forms: Dict[str, str]) -> Optional[str]:
    """A candidate may only re-tune edges that exist, with operators we have."""
    known = {edge.id for edge in dag.edges}
    for edge_id, form in edge_forms.items():
        if edge_id not in known:
            return "candidate names unknown edge %r" % (edge_id,)
        if form not in WAZN:
            return "candidate uses unknown operator %r on %s" % (form, edge_id)
    return None


def verify_and_select(
    dag: GlyphDAG,
    candidates: List[Candidate],
    steps: int = 4,
    target: float = TARGET_H,
    resolver: Optional[Any] = None,
) -> Dict[str, Any]:
    """Gate every candidate; return the strongest survivor, or an explicit veto.

    A candidate survives only if the trace is safe *and* monotone *and* every
    source's realized flux stays inside ``COUPLING_BUDGET``.  Among survivors the
    highest final barrier wins; ties keep proposal order.
    """
    results: List[Dict[str, Any]] = []
    for index, candidate in enumerate(candidates):
        candidate = candidate or {}
        label = str(candidate.get("label") or "candidate_%d" % (index + 1))
        graph = candidate.get("dag") or dag
        edge_forms = dict(candidate.get("edge_forms") or {})
        plans_by_node = candidate.get("plans_by_node") or None
        candidate_steps = int(candidate.get("steps", steps) or steps)
        candidate_target = float(candidate.get("target", target))

        problem = _check_operator_keys(dag, edge_forms)
        if problem is None and not isinstance(graph, GlyphDAG):
            problem = "candidate dag must be a GlyphDAG"
        if problem is not None:
            results.append(
                {"label": label, "ok": False, "reason": problem, "trace": None}
            )
            continue

        try:
            trace = run_dag_trace(
                graph,
                steps=candidate_steps,
                target=candidate_target,
                resolver=resolver,
                plans_by_node=plans_by_node,
                edge_forms=edge_forms or None,
            )
        except Exception as exc:  # noqa: BLE001 - any failure is a veto, not a crash
            results.append(
                {
                    "label": label,
                    "ok": False,
                    "reason": "trace failed: %s" % exc,
                    "trace": None,
                }
            )
            continue

        flux = realized_source_flux(trace, graph)
        over_budget = {
            source: round(value, 9)
            for source, value in flux.items()
            if value > COUPLING_BUDGET + EPS
        }
        ok = bool(trace.safe and trace.monotone) and not over_budget
        if ok:
            reason = ""
        elif over_budget:
            reason = "candidate exceeds the coupling budget: %r" % (over_budget,)
        else:
            reason = "; ".join(trace.issues) or "trace is not safe and monotone"
        results.append(
            {
                "label": label,
                "ok": ok,
                "reason": reason,
                "trace": trace,
                "max_source_flux": {k: round(v, 9) for k, v in flux.items()},
            }
        )

    survivors = [row for row in results if row["ok"]]
    if not survivors:
        return {"ok": False, "selected": None, "results": results}
    best = max(
        survivors,
        key=lambda row: (row["trace"].h_series[-1], -len(row["trace"].issues)),
    )
    return {"ok": True, "selected": best, "results": results}


__all__ = [
    "AID_FORM",
    "Candidate",
    "DONOR_FLOOR",
    "DeterministicReflexProposer",
    "ISLAND_FLOOR",
    "PINCH_FORM",
    "PlanProposer",
    "node_health",
    "realized_source_flux",
    "verify_and_select",
]

