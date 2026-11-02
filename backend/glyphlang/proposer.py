"""Untrusted proposers and the deterministic veto that gates them.

The firewall shape in one sentence: a proposer may suggest anything;
:func:`verify_and_select` decides what is allowed to exist.  A proposer never
touches a vessel, a coupling or a verdict directly -- it returns *candidates*,
and every candidate is re-scored by the deterministic engine before anything is
executed.

A candidate is a plain mapping, so any planner -- an LLM, a local model, a
heuristic, a saved human plan -- can emit one without importing a class.  See
:class:`Candidate` for the keys; all of them are optional::

    {"label": "throttle the ailing drains",
     "edge_forms": {"split_agri": "form_8"},
     "plans_by_node": {},
     "steps": 4,
     "target": 0.05}

Guarantees:
    * Nothing in a candidate is trusted: ``run_dag_trace`` re-validates the
      graph, re-applies the operators and re-scores the barrier.
    * The coupling budget is recomputed from the *realized* flux in the frames,
      not from the requested weight, so a bug in the coupling code cannot slip
      a plan through the gate.
    * Verification never raises on a bad candidate.  A failure is a veto with a
      reason, so an untrusted proposer cannot crash the caller.

Layering:
    Layer 2 (orchestration).  Imports the kernel (:mod:`.dag`, :mod:`.cot`,
    :mod:`.physics_verifier`) and nothing from the adapters or surfaces.

Example:
    >>> from backend.glyphlang.compiler import compile_topology, load_topology
    >>> from backend.glyphlang.proposer import (
    ...     DeterministicReflexProposer, verify_and_select)
    >>> dag = compile_topology(load_topology("examples/bioregion_mesh.json")).dag
    >>> selection = verify_and_select(dag, DeterministicReflexProposer().propose(dag))
    >>> selection["ok"]
    True
    >>> selection["selected"]["label"]
    'throttle-ailing-drains'
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol, TypedDict, runtime_checkable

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

class Candidate(TypedDict, total=False):
    """A proposed plan.  Every key is optional and unknown keys are ignored.

    Attributes:
        label: Human-readable name for logs; echoed back in the ``results`` of
            :func:`verify_and_select` (auto-generated as ``candidate_N`` when
            omitted).
        edge_forms: Mapping of ``edge_id`` to a legal wazn operator key
            (``form_3``, ``form_5``, ``form_6``, ``form_8``, ``form_10``).  This
            re-tunes couplings without rebuilding the graph.  An unknown edge id
            or operator vetoes the whole candidate.
        plans_by_node: Optional ``{node_id: Sequence[StepPlan]}`` for intra-node
            steps, passed straight through to :func:`run_dag_trace`.
        dag: Optional alternative :class:`GlyphDAG`.  Supplying one lets a
            proposer offer a *different graph*, which is still fully re-traced.
        steps: Optional tick count for this candidate's trace.
        target: Optional barrier target for this candidate's trace.

    Example:
        >>> Candidate(label="pinch the starved drain",
        ...           edge_forms={"split_agri": "form_8"})
        {'label': 'pinch the starved drain', 'edge_forms': {'split_agri': 'form_8'}}
    """

    label: str
    edge_forms: Dict[str, str]
    plans_by_node: Dict[str, Any]
    dag: GlyphDAG
    steps: int
    target: float


@runtime_checkable
class PlanProposer(Protocol):
    """Structural interface for anything that can suggest candidate plans.

    The protocol is intentionally thin: a proposer receives a graph and a target,
    and returns candidates.  It is *untrusted by construction* -- nothing it
    returns is executed without passing :func:`verify_and_select` -- so an
    implementation may be an LLM, a local model, a heuristic, or a
    human-authored plan file.

    Because the protocol is ``runtime_checkable``, conformance is structural::

        >>> isinstance(DeterministicReflexProposer(), PlanProposer)
        True

    Implementations must not mutate the ``dag`` they receive; the engine keeps no
    defensive copy on their behalf.
    """

    def propose(
        self,
        dag: GlyphDAG,
        target_h: float = TARGET_H,
        resolver: Optional[Any] = None,
    ) -> List[Candidate]:  # pragma: no cover - protocol
        """Return candidate plans for ``dag``.

        Args:
            dag: The graph to inspect.  Treat it as read-only.
            target_h: The barrier the caller wants to reach; used to decide which
                nodes count as "in breach".  Defaults to ``TARGET_H`` (``0.05``).
            resolver: Optional preset resolver mapping a preset key to a
                :class:`~backend.glyphlang.radical_grammar.Triad`, for graphs
                that reference user presets.  ``None`` means the built-ins.

        Returns:
            A list of :class:`Candidate` mappings, best-effort ordered.  An empty
            list is legal: :func:`verify_and_select` reports it as a veto rather
            than raising.

        Raises:
            Nothing is specified by this protocol.  A proposer that raises has
            broken its own contract; callers that need hard isolation should run
            untrusted proposers out of process.

        Example:
            >>> proposer: PlanProposer = DeterministicReflexProposer()
            >>> candidates = proposer.propose(dag, target_h=0.05)
            >>> all("edge_forms" in candidate for candidate in candidates)
            True
        """
        ...


def node_health(dag: GlyphDAG, resolver: Optional[Any] = None) -> Dict[str, dict]:
    """Report each node's local barrier and binding axis.

    Use this to decide *why* a graph is failing: ``h`` is the node's own margin,
    and ``binding`` names the vessel dragging it down.  It runs the cheap path
    (:func:`~backend.glyphlang.physics_verifier.margin_report`) rather than a full
    physics report, so it is safe to call per node on every tick.

    Args:
        dag: The graph to inspect.  Only ``node.id``, ``node.preset`` and
            ``node.override`` are read.
        resolver: Optional preset resolver mapping a preset key to a
            :class:`~backend.glyphlang.radical_grammar.Triad`.  ``None`` means the
            built-in presets.

    Returns:
        ``{node_id: {"h": float, "binding": "A" | "B"}}``, one entry per node in
        graph order.  ``h`` is a margin, not a verdict: a negative value means
        the node is below the joint threshold.

    Raises:
        KeyError: If a node references a preset the resolver does not know.
        pydantic.ValidationError: If a node's override fails re-validation --
            a graph that cannot expand cannot be scored.

    Example:
        >>> health = node_health(dag)
        >>> sorted(health)
        ['estuary', 'highland', 'valley']
        >>> health["highland"]["h"] < 0.05
        True
    """
    health: Dict[str, dict] = {}
    for node in dag.nodes:
        report = margin_report(expand_node(node, resolver))
        health[node.id] = {
            "h": float(report["cbf_hx"]),
            "binding": report["binding"],
        }
    return health


def realized_source_flux(trace: Any, dag: GlyphDAG) -> Dict[str, float]:
    """Maximum per-source *realized* flux across a trace's ticks.

    The gate must police what actually moved, not what was requested: an edge's
    ``weight`` is a request, while a source pinned to its floor legitimately
    delivers less.  This rebuilds the per-source total from each frame's ``flux``
    values and keeps the worst tick, which is what the budget check compares.

    Args:
        trace: A ``DAGTrace`` (or anything exposing ``.frames[*].flows``, where
            each flow is a mapping with ``edge`` and ``flux``).  Frame 0 carries
            no flows.
        dag: The graph the trace came from; used to map an edge id to its source
            node.

    Returns:
        ``{source_node_id: max_flux}``.  A source with no outgoing edges is
        absent rather than zero, so callers can tell "did not donate" from "does
        not exist".

    Raises:
        Nothing.  A flow naming an unknown edge is skipped: the frames are engine
        output, so a mismatch means the graph and trace were paired wrongly, not
        that the gate should fail.

    Example:
        >>> flux = realized_source_flux(trace, dag)
        >>> all(value <= COUPLING_BUDGET + 1e-6 for value in flux.values())
        True
    """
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
    """A network-free proposer: pinch failing drains, aid from genuine surplus.

    Deliberately dumb and deliberately boring.  Its job is to be a *legal*
    proposer that never needs a model or a socket, so the gate can be exercised
    in CI and so there is always a floor under the LLM path when a provider is
    unreachable.  It looks only at local barriers: no search, no lookahead, no
    learned weights.

    Attributes:
        donor_floor: A node must be at or above this ``h`` to be treated as a
            donor.  Defaults to :data:`DONOR_FLOOR` (``0.12``).
        island_floor: Carried for symmetry with
            :func:`~backend.glyphlang.federation.policy.decide`; the candidates
            emitted here do not currently depend on it.  Defaults to
            :data:`ISLAND_FLOOR` (``0.055``).

    Example:
        >>> proposer = DeterministicReflexProposer(donor_floor=0.10)
        >>> [candidate["label"] for candidate in proposer.propose(dag)]
        ['throttle-ailing-drains', 'canonical']
    """

    donor_floor: float = DONOR_FLOOR
    island_floor: float = ISLAND_FLOOR

    def propose(
        self,
        dag: GlyphDAG,
        target_h: float = TARGET_H,
        resolver: Optional[Any] = None,
    ) -> List[Candidate]:
        """Propose one to four candidates for ``dag``.

        The rules, in order:

        1. every node below ``target_h`` is "in breach";
        2. an edge whose *source* is in breach is pinched with ``form_8``, so a
           failing node stops bleeding out;
        3. an edge feeding a breaching node from a source at or above
           ``donor_floor`` is set to ``form_6`` (reciprocity / mutual aid);
        4. the as-authored graph is always appended last, so the selector has a
           fallback that does not depend on this proposer's opinions.

        Args:
            dag: The graph to inspect.  Not mutated.
            target_h: Nodes below this barrier count as in breach.  Defaults to
                ``TARGET_H`` (``0.05``).
            resolver: Optional preset resolver (``key -> Triad``); ``None`` uses
                the built-in presets.

        Returns:
            A list of :class:`Candidate` mappings, length 1 to 4.  The
            ``canonical`` candidate is always present and always last; the other
            labels are ``aid-from-surplus``, ``throttle-ailing-drains`` and
            ``aid-and-throttle``, included only when they would change something.

        Raises:
            KeyError: If the graph references an unknown preset.
            pydantic.ValidationError: If a node override fails re-validation.
                Both come from :func:`node_health`, because a graph that cannot
                be scored cannot be reasoned about.

        Example:
            >>> labels = [c["label"] for c in proposer.propose(dag)]
            >>> labels[-1]
            'canonical'
            >>> "throttle-ailing-drains" in labels
            True
        """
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
    """Validate a candidate's operator re-tuning without running a trace.

    Args:
        dag: The graph the candidate applies to.
        edge_forms: Mapping of edge id to a wazn operator key.

    Returns:
        ``None`` when every named edge exists and every operator is legal in
        :data:`~backend.glyphlang.radical_grammar.WAZN`; otherwise a one-line
        reason naming the first offender.
    """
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
    """Gate every candidate and return the strongest survivor, or a veto.

    This is the whole firewall in one call.  Each candidate is traced by the
    deterministic engine (:func:`~backend.glyphlang.dag.run_dag_trace`), then
    checked three ways:

    * ``trace.safe`` -- the barrier recovered and conservation balanced;
    * ``trace.monotone`` -- ``h_dag`` never went backwards;
    * every source's *realized* flux stays within
      :data:`~backend.glyphlang.dag.COUPLING_BUDGET`, recomputed from the frames
      by :func:`realized_source_flux` rather than trusted from the weights.

    Among survivors the highest final ``h`` wins; ties keep proposal order, which
    is what makes the reflex proposer's preference for pinching a stable choice.

    Args:
        dag: The graph candidates apply to.  Not mutated.
        candidates: Candidate mappings (see :class:`Candidate`).  An empty list
            returns ``{"ok": False, ...}`` rather than raising.
        steps: Default tick count for a candidate's trace; overridable per
            candidate with ``"steps"``.
        target: Default barrier target; overridable per candidate with
            ``"target"``.
        resolver: Optional preset resolver (``key -> Triad``); ``None`` uses the
            built-in presets.

    Returns:
        A mapping with three keys::

            {
              "ok": bool,                  # did anything survive?
              "selected": dict | None,     # the winning result row
              "results": [                 # one row per candidate, in order
                  {"label": str,
                   "ok": bool,
                   "reason": str,          # "" when accepted, else why not
                   "trace": DAGTrace | None,          # None if vetoed early
                   "max_source_flux": {node_id: float}},  # accepted rows only
                  ...
              ],
            }

    Raises:
        Nothing on a malformed candidate: an unknown edge, an unknown operator, a
        non-``GlyphDAG`` proposal, non-numeric ``steps``/``target``, or a trace
        that throws are all recorded as vetoes.  Exceptions raised by the
        caller's own ``dag`` (an unexpandable preset, for example) propagate,
        because that is a bug in the input rather than a bad proposal.

    Example:
        >>> selection = verify_and_select(dag, [{"label": "canonical"}])
        >>> selection["ok"]
        True
        >>> selection["selected"]["trace"].h_series[-1] >= 0.05
        True
    """
    results: List[Dict[str, Any]] = []
    for index, candidate in enumerate(candidates):
        candidate = candidate or {}
        label = str(candidate.get("label") or "candidate_%d" % (index + 1))
        graph = candidate.get("dag") or dag
        edge_forms = dict(candidate.get("edge_forms") or {})
        plans_by_node = candidate.get("plans_by_node") or None

        problem = _check_operator_keys(dag, edge_forms)
        if problem is None and not isinstance(graph, GlyphDAG):
            problem = "candidate dag must be a GlyphDAG"
        try:
            candidate_steps = int(candidate.get("steps", steps) or steps)
            candidate_target = float(candidate.get("target", target))
        except (TypeError, ValueError):
            problem = problem or "candidate steps/target must be numeric"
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

