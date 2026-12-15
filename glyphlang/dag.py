"""Multi-branch DAG algebra: split and merge pipes over a graph of Triads.

A :class:`GlyphDAG` wires several triads together.  Each node keeps the whole
single-triad engine (four steps, Mizan barrier, stock transfer); the edges add
what a single triad cannot express: a vessel on one node donating stock to a
vessel on another, split across branches and merged at a sink.

Three rules make the graph verdict-bearing rather than decorative:

1. **Kirchhoff coupling.**  Each source vessel has a fixed per-tick budget
   (``COUPLING_BUDGET``); outgoing edges split it by normalized weight, and every
   flow is clamped so no vessel underflows ``STOCK_MIN`` or saturates
   ``STOCK_MAX``.  Nothing is created at a junction.
2. **Measured gate timing.**  The network barrier is ``h_dag = min_k h_k``.  It is
   required to be non-decreasing across the ticks that carry the plan (1..N), not
   against the untouched pre-trace state: tick 1 applies the canonical diagnosis
   step, which sets every node to ``form_8`` and legitimately lowers ``h``.  This
   mirrors :func:`cot.run_trace`, whose monotonicity is asserted across its four
   steps.  ``h_dag`` is also re-evaluated only at *stage boundaries*, because a
   transfer can transiently dip a donor mid-tick.
3. **Weakest-link safety.**  A plan is accepted only if every branch and the
   merge sink clear ``h >= TARGET_H`` simultaneously; one unsafe branch rejects
   the whole graph.

Measured before implementation: a 0.05-per-source-per-tick donation keeps
``h_dag`` monotone at the default target; 0.10 trips the barrier.  That is why
the budget is 0.05.

The 40x40 operator vector is advanced per node for telemetry.  Its operators are
non-expanding (``||M||_2 <= 1``; only the vortex contracts, at 0.94), so no
per-tick renorm is needed — and none of this is a claim of convergence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .cot import (
    TARGET_H,
    StepPlan,
    _apply_slots,
    _draw_from_mediator,
    _top_up,
    plan_steps,
)
from .operators import apply_chain, embed, project_slots
from .physics_verifier import evaluate_triad_physics, synergy_fraction, transfer
from .presets import get_preset
from .radical_grammar import STOCK_MAX, STOCK_MIN, TRIAD_KEYS, WAZN, Triad

#: Stock units a single source vessel may donate per tick, split by weight.
COUPLING_BUDGET = 0.05
#: Slack allowed on the monotone and conservation assertions.
EPSILON = 1e-6

#: ``pipe_op`` -> analytic operator chain, all with ``||M||_2 <= 1``.
WAZN_OPERATOR_CHAIN: Dict[str, Tuple[str, ...]] = {
    "pinch": ("vortex",),
    "raw": ("sieve",),
    "sieve": ("sieve",),
    "reciprocity": ("catalyst", "reciprocity"),
}

#: How a preset name is resolved to a triad (built-ins, then the user store).
Resolver = Callable[[str], Triad]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DAGEdge(Strict):
    """A coupling pipe: stock leaves one vessel and arrives at another."""

    id: str = Field(min_length=1, max_length=32)
    src_node: str = Field(min_length=1, max_length=32)
    src_vessel: str = Field("B", pattern="^[AMB]$")
    dst_node: str = Field(min_length=1, max_length=32)
    dst_vessel: str = Field("A", pattern="^[AMB]$")
    form: str = Field(min_length=3, max_length=16)
    #: Fraction of the source's tick budget; a source's weights sum to <= 1.
    weight: float = Field(1.0, ge=0.05, le=1.0)

    @field_validator("form")
    @classmethod
    def _legal_form(cls, value: str) -> str:
        if value not in WAZN:
            raise ValueError(
                "edge form %r is not a wazn operator; expected one of %s"
                % (value, ", ".join(sorted(WAZN)))
            )
        return value


class DAGNode(Strict):
    """One triad in the graph: a preset reference plus optional slot overrides."""

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    preset: str = Field(min_length=2, max_length=32)
    #: ``{vessel: {"stock": 0.4, "crown": "ban_lock", ...}}``, re-validated on expand.
    override: Optional[Dict[str, Dict[str, object]]] = None
    pos: Optional[Tuple[float, float]] = None


class GlyphDAG(Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    title: str = Field(min_length=1, max_length=200)
    nodes: List[DAGNode] = Field(min_length=2, max_length=12)
    edges: List[DAGEdge] = Field(default_factory=list)

def expand_node(node: DAGNode, resolver: Optional[Resolver] = None) -> Triad:
    """Rebuild a node's triad, re-validating any override through ``Triad``.

    ``model_copy(update=...)`` does not validate, so the overridden triad is
    round-tripped through ``Triad.model_validate`` before use: a bad glyph key or
    out-of-bounds stock fails here rather than silently poisoning the trace.
    """
    triad = (resolver or get_preset)(node.preset)
    if not node.override:
        return triad
    holons = {}
    for key in TRIAD_KEYS:
        updates = node.override.get(key) or {}
        holons[key] = triad.holons[key].model_copy(update=updates)
    return Triad.model_validate(
        triad.model_copy(update={"holons": holons}).model_dump()
    )


def topological_order(dag: GlyphDAG) -> List[str]:
    """Kahn's algorithm over node ids; raises ``ValueError`` on a cycle."""
    indegree = {node.id: 0 for node in dag.nodes}
    outgoing = {node.id: [] for node in dag.nodes}
    for edge in dag.edges:
        indegree[edge.dst_node] += 1
        outgoing[edge.src_node].append(edge.dst_node)
    queue = sorted(nid for nid, degree in indegree.items() if degree == 0)
    order: List[str] = []
    while queue:
        current = queue.pop(0)
        order.append(current)
        for nxt in sorted(outgoing[current]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)
                queue.sort()
    if len(order) != len(dag.nodes):
        raise ValueError("the graph contains a cycle")
    return order


def validate_dag(dag: GlyphDAG, resolver: Optional[Resolver] = None) -> List[str]:
    """Structural checks that a pydantic schema cannot express."""
    issues: List[str] = []
    ids = [node.id for node in dag.nodes]
    if len(set(ids)) != len(ids):
        issues.append("node ids must be unique")
    edge_ids = [edge.id for edge in dag.edges]
    if len(set(edge_ids)) != len(edge_ids):
        issues.append("edge ids must be unique")
    known = set(ids)
    endpoints_ok = True
    for edge in dag.edges:
        if edge.src_node not in known:
            issues.append("edge %s: unknown src_node %r" % (edge.id, edge.src_node))
            endpoints_ok = False
        if edge.dst_node not in known:
            issues.append("edge %s: unknown dst_node %r" % (edge.id, edge.dst_node))
            endpoints_ok = False
        if edge.src_node == edge.dst_node:
            issues.append("edge %s loops back to its own node" % edge.id)
            endpoints_ok = False
    if not endpoints_ok:
        # Kahn's algorithm cannot run against endpoints that do not exist.
        return issues
    shares: Dict[Tuple[str, str], float] = {}
    for edge in dag.edges:
        key = (edge.src_node, edge.src_vessel)
        shares[key] = shares.get(key, 0.0) + edge.weight
    for (node_id, vessel), total in sorted(shares.items()):
        if total > 1.0 + 1e-9:
            issues.append(
                "node %s vessel %s: outgoing weights sum to %.3f (> 1.0)"
                % (node_id, vessel, total)
            )
    try:
        topological_order(dag)
    except ValueError as exc:
        issues.append(str(exc))
        return issues
    if dag.nodes:
        adjacency = {node.id: set() for node in dag.nodes}
        for edge in dag.edges:
            if edge.src_node in adjacency and edge.dst_node in adjacency:
                adjacency[edge.src_node].add(edge.dst_node)
                adjacency[edge.dst_node].add(edge.src_node)
        seen: set = set()
        stack = [dag.nodes[0].id]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(adjacency.get(current, set()) - seen)
        missing = sorted(known - seen)
        if missing:
            issues.append("disconnected nodes: %s" % ", ".join(missing))
        has_in = {edge.dst_node for edge in dag.edges}
        has_out = {edge.src_node for edge in dag.edges}
        if not any(nid not in has_in for nid in ids):
            issues.append("no source node: every node has an incoming edge")
        if not any(nid not in has_out for nid in ids):
            issues.append("no sink node: every node has an outgoing edge")
    for node in dag.nodes:
        try:
            expand_node(node, resolver)
        except Exception as exc:  # noqa: BLE001 - surfaced as a validation issue
            issues.append("node %s: %s" % (node.id, exc))
    return issues

def edge_factor(edge: DAGEdge, dst_triad: Triad) -> float:
    """How much of the requested flow the coupling operator admits.

    ``pinch`` closes the pipe, ``sieve`` filters by the receiving vessel's
    synergy, and ``raw`` / ``reciprocity`` pass the full request.  Only the
    request changes here; conservation is enforced afterwards by clamping.
    """
    pipe_op = WAZN[edge.form].pipe_op
    if pipe_op == "pinch":
        return 0.0
    if pipe_op == "sieve":
        return max(0.0, min(1.0, synergy_fraction(dst_triad.holons[edge.dst_vessel])))
    return 1.0


def node_block_norms(triad: Triad) -> Dict[str, float]:
    """The node's 40-vector, projected back to five slot-block norms."""
    chain = WAZN_OPERATOR_CHAIN.get(triad.operator.pipe_op, ())
    vector = embed(triad.holons["M"], triad.wazn)
    if chain:
        vector = apply_chain(vector, chain)
    return project_slots(vector)


def _apply_couplings(
    dag: GlyphDAG,
    triads: Dict[str, Triad],
    order: Sequence[str],
    edge_forms: Optional[Dict[str, str]] = None,
) -> List[dict]:
    """Move stock along every edge in topological order, Kirchhoff-exactly.

    ``edge_forms`` lets a caller (the planner) re-tune a coupling's operator
    without rewriting the graph; the edge's own ``form`` is the default.
    """
    forms = dict(edge_forms or {})
    grouped: Dict[Tuple[str, str], List[DAGEdge]] = {}
    for edge in dag.edges:
        grouped.setdefault((edge.src_node, edge.src_vessel), []).append(edge)
    for edges in grouped.values():
        edges.sort(key=lambda item: item.id)

    flows: List[dict] = []
    for edge in sorted(
        dag.edges, key=lambda item: (order.index(item.src_node), item.id)
    ):
        group = grouped[(edge.src_node, edge.src_vessel)]
        share = sum(item.weight for item in group) or 1.0
        form = forms.get(edge.id, edge.form)
        form = form if form in WAZN else edge.form
        wanted = (
            COUPLING_BUDGET
            * edge.weight
            / share
            * edge_factor(
                DAGEdge(
                    id=edge.id,
                    src_node=edge.src_node,
                    src_vessel=edge.src_vessel,
                    dst_node=edge.dst_node,
                    dst_vessel=edge.dst_vessel,
                    form=form,
                    weight=edge.weight,
                ),
                triads[edge.dst_node],
            )
        )
        src_stocks = triads[edge.src_node].stocks()
        dst_stocks = triads[edge.dst_node].stocks()
        moved = max(
            0.0,
            min(
                wanted,
                src_stocks[edge.src_vessel] - STOCK_MIN,
                STOCK_MAX - dst_stocks[edge.dst_vessel],
            ),
        )
        if moved > 0.0:
            src_stocks[edge.src_vessel] -= moved
            dst_stocks[edge.dst_vessel] += moved
            triads[edge.src_node] = triads[edge.src_node].with_stocks(src_stocks)
            triads[edge.dst_node] = triads[edge.dst_node].with_stocks(dst_stocks)
        flows.append(
            {
                "edge": edge.id,
                "form": form,
                # ``moved`` and ``flux`` are the same realized volume: what left the
                # source after the floor and ceiling clamps, not the nominal
                # request.  ``requested`` keeps the pre-clamp number so a pinched
                # coupling can be told apart from one that was never asked.
                "moved": round(moved, 9),
                "flux": round(moved, 9),
                "requested": round(wanted, 9),
                "pinched": wanted > EPSILON and moved <= EPSILON,
                "blocked": moved <= EPSILON,
            }
        )
    return flows

@dataclass
class DAGFrame:
    """One tick of network telemetry: every node plus every edge flow."""

    index: int
    h_dag: float
    nodes: Dict[str, dict]
    flows: List[dict] = field(default_factory=list)

    def flux_map(self) -> dict:
        """Realized transfer per edge this tick, keyed by edge id."""
        return {
            flow["edge"]: flow.get("flux", flow.get("moved", 0.0)) for flow in self.flows
        }

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "h_dag": round(self.h_dag, 6),
            "nodes": self.nodes,
            "flows": list(self.flows),
            "edge_flux": self.flux_map(),
        }


@dataclass
class DAGTrace:
    key: str
    frames: List[DAGFrame]
    safe: bool
    monotone: bool
    issues: List[str] = field(default_factory=list)
    total_stock_start: float = 0.0
    total_stock_end: float = 0.0
    created_total: float = 0.0
    target: float = TARGET_H

    @property
    def h_series(self) -> List[float]:
        return [frame.h_dag for frame in self.frames]

    def edge_flux_series(self) -> Dict[str, List[float]]:
        """Realized flux per edge across every tick (frame 0 has no flow)."""
        edge_ids = sorted({flow["edge"] for frame in self.frames for flow in frame.flows})
        series: Dict[str, List[float]] = {}
        for edge_id in edge_ids:
            series[edge_id] = [
                round(frame.flux_map().get(edge_id, 0.0), 9) for frame in self.frames
            ]
        return series

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "safe": self.safe,
            "monotone": self.monotone,
            "issues": list(self.issues),
            "h_series": [round(value, 6) for value in self.h_series],
            "h_dag": round(self.h_series[-1], 6) if self.frames else None,
            "target": self.target,
            "total_stock_start": round(self.total_stock_start, 9),
            "total_stock_end": round(self.total_stock_end, 9),
            "created_total": round(self.created_total, 9),
            #: The clamp ceiling, so a client can normalize flux without guessing.
            "coupling_budget": COUPLING_BUDGET,
            "edge_flux_series": self.edge_flux_series(),
            "frames": [frame.to_dict() for frame in self.frames],
        }


def _snapshot(triads: Dict[str, Triad]) -> Dict[str, dict]:
    snapshot: Dict[str, dict] = {}
    for node_id, triad in triads.items():
        report = evaluate_triad_physics(triad)
        snapshot[node_id] = {
            "h": report["cbf_hx"],
            "cbf_hx": report["cbf_hx"],
            "safe": report["safe"],
            "scores": report["scores"],
            "binding": report["binding"],
            "operator": report["operator"],
            "stocks": {key: round(value, 9) for key, value in triad.stocks().items()},
            "block_norms": {
                key: round(value, 6) for key, value in node_block_norms(triad).items()
            },
        }
    return snapshot


def run_dag_trace(
    dag: GlyphDAG,
    steps: int = 4,
    target: float = TARGET_H,
    resolver: Optional[Resolver] = None,
    plans_by_node: Optional[Dict[str, Sequence[StepPlan]]] = None,
    edge_forms: Optional[Dict[str, str]] = None,
) -> DAGTrace:
    """Run a plan across every node, coupling between ticks.

    Order inside a tick: intra-node steps (all nodes, topological order) →
    couplings (topological order) → final-tick top-up → one evaluation of every
    node.  The verdict is ``min_k h_k`` at those boundaries.

    ``plans_by_node`` and ``edge_forms`` let a planner drive the graph without
    touching the canonical defaults; a node without a plan uses ``plan_steps()``.
    """
    steps = max(1, min(int(steps), 8))
    triads = {node.id: expand_node(node, resolver) for node in dag.nodes}
    order = topological_order(dag)
    default_plans = plan_steps()

    total_start = sum(sum(triad.stocks().values()) for triad in triads.values())
    created_total = 0.0

    first = _snapshot(triads)
    frames = [DAGFrame(0, min(node["h"] for node in first.values()), first, [])]

    for tick in range(1, steps + 1):
        for node_id in order:
            node_plans = (plans_by_node or {}).get(node_id) or default_plans
            plan = node_plans[min(tick - 1, len(node_plans) - 1)]
            triad = _apply_slots(triads[node_id], plan.slots)
            triad = triad.model_copy(update={"wazn": plan.form})
            if plan.draw:
                triad, _ = _draw_from_mediator(triad, plan.draw)
            flow = transfer(triad, rate=0.05)
            created_total += flow.created
            triads[node_id] = triad.with_stocks(flow.stocks)

        flows = _apply_couplings(dag, triads, order, edge_forms)

        if tick == steps:
            for node_id in order:
                triads[node_id], _ = _top_up(triads[node_id], target)

        nodes = _snapshot(triads)
        frames.append(
            DAGFrame(tick, min(node["h"] for node in nodes.values()), nodes, flows)
        )

    total_end = sum(sum(triad.stocks().values()) for triad in triads.values())
    series = [frame.h_dag for frame in frames]

    issues: List[str] = []
    # Monotonicity is asserted across the plan's ticks (1..N), not against the
    # untouched pre-trace frame: tick 1 applies the diagnosis step, which sets
    # every node to form_8 and legitimately lowers h.  Same rule as run_trace.
    for previous, current in zip(frames[1:], frames[2:]):
        if current.h_dag < previous.h_dag - EPSILON:
            issues.append(
                "tick %d: h_dag %+.6f is below tick %d (%+.6f)"
                % (current.index, current.h_dag, previous.index, previous.h_dag)
            )
    if series[-1] < target - EPSILON:
        issues.append(
            "final h_dag %+.6f does not reach target %.3f" % (series[-1], target)
        )
    drift = (total_end - total_start) - created_total
    if abs(drift) > EPSILON:
        issues.append(
            "stock is not conserved: delta=%.9f but catalyst created %.9f"
            % (total_end - total_start, created_total)
        )
    unsafe = sorted(
        node_id for node_id, node in frames[-1].nodes.items() if not node["safe"]
    )
    if unsafe:
        issues.append("unsafe at the final tick: %s" % ", ".join(unsafe))

    return DAGTrace(
        key=dag.key,
        frames=frames,
        safe=not issues,
        monotone=not any("is below tick" in issue for issue in issues),
        issues=issues,
        total_stock_start=total_start,
        total_stock_end=total_end,
        created_total=created_total,
        target=target,
    )

#: The shipped multi-branch scenario: one source, a split, and a merge sink.
BUILTIN_DAGS: Dict[str, GlyphDAG] = {
    "watershed_split_merge": GlyphDAG(
        key="watershed_split_merge",
        title="Headwaters split to farm and city, merging at the estuary",
        nodes=[
            DAGNode(id="headwaters", preset="watershed", pos=(0.0, 0.0)),
            DAGNode(id="agri_branch", preset="lab", pos=(1.0, -0.6)),
            DAGNode(id="urban_branch", preset="neighborhood", pos=(1.0, 0.6)),
            DAGNode(id="estuary_sink", preset="watershed", pos=(2.0, 0.0)),
        ],
        edges=[
            DAGEdge(
                id="split_agri",
                src_node="headwaters",
                dst_node="agri_branch",
                form="form_5",
                weight=0.5,
            ),
            DAGEdge(
                id="split_urban",
                src_node="headwaters",
                dst_node="urban_branch",
                form="form_10",
                weight=0.5,
            ),
            DAGEdge(
                id="merge_agri",
                src_node="agri_branch",
                dst_node="estuary_sink",
                form="form_6",
                weight=0.5,
            ),
            DAGEdge(
                id="merge_urban",
                src_node="urban_branch",
                dst_node="estuary_sink",
                form="form_6",
                weight=0.5,
            ),
        ],
    )
}


def get_dag(key: str) -> GlyphDAG:
    """A copy of a built-in DAG, so callers cannot mutate the module cache."""
    if key not in BUILTIN_DAGS:
        raise KeyError(
            "unknown dag %r; expected one of %s"
            % (key, ", ".join(sorted(BUILTIN_DAGS)))
        )
    return BUILTIN_DAGS[key].model_copy(deep=True)


def dag_summary(dag: GlyphDAG, resolver: Optional[Resolver] = None) -> dict:
    """Listing row: counts, weakest-link ``h`` before any trace, validation."""
    triads = {node.id: expand_node(node, resolver) for node in dag.nodes}
    worst = min(evaluate_triad_physics(triad)["cbf_hx"] for triad in triads.values())
    return {
        "key": dag.key,
        "title": dag.title,
        "nodes": len(dag.nodes),
        "edges": len(dag.edges),
        "h_dag": round(worst, 6),
        "positions": {node.id: list(node.pos) for node in dag.nodes if node.pos},
        "validation": validate_dag(dag, resolver),
    }


__all__ = [
    "BUILTIN_DAGS",
    "COUPLING_BUDGET",
    "DAGEdge",
    "DAGFrame",
    "DAGNode",
    "DAGTrace",
    "EPSILON",
    "GlyphDAG",
    "WAZN_OPERATOR_CHAIN",
    "dag_summary",
    "edge_factor",
    "expand_node",
    "get_dag",
    "node_block_norms",
    "run_dag_trace",
    "topological_order",
    "validate_dag",
]




