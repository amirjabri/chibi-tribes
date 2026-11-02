#!/usr/bin/env python3
"""Tutorial 3 -- safely gating an LLM proposer.

Companion script for ``docs/tutorials/03_llm_firewall.md``.

An untrusted proposer -- here a scripted stand-in for a language model, so the
script needs no API key -- submits eight plans for a three-valley coalition in
crisis.  ``verify_and_select`` then does the only thing that matters: it traces
each plan deterministically and vetoes the ones that cannot be certified.  The
model's opinions never reach the plant.

Run from anywhere::

    python examples/tutorials/run_tutorial_3.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, List, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.compiler import TopologyCompiler
from backend.glyphlang.dag import COUPLING_BUDGET, GlyphDAG, run_dag_trace
from backend.glyphlang.proposer import (
    Candidate,
    DeterministicReflexProposer,
    verify_and_select,
)
from backend.glyphlang.radical_grammar import WAZN

SPEC = ROOT / "examples" / "bioregion_mesh.json"


def rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


class ScriptedLLMProposer:
    """Stands in for a model: returns the plans it was primed with.

    It satisfies :class:`backend.glyphlang.proposer.PlanProposer` and nothing
    else.  A real implementation calls out to a provider here; the gate cannot
    tell the difference, which is the entire point.
    """

    def __init__(self, plans: List[Candidate]) -> None:
        self.plans = plans

    def propose(
        self,
        dag: GlyphDAG,
        target_h: float = 0.05,
        resolver: Optional[Any] = None,
    ) -> List[Candidate]:
        return list(self.plans)


def main() -> int:
    # ---------------------------------------------------------------- step 1
    rule("1. the plant: three valleys under a compound shock")
    dag = TopologyCompiler.from_file(SPEC).compile().dag
    baseline = run_dag_trace(dag, steps=4)
    print("nodes:   ", [node.id for node in dag.nodes])
    print("edges:   ", [edge.id for edge in dag.edges])
    print("baseline:", "safe" if baseline.safe else "unsafe", "| h_series:",
          [round(value, 4) for value in baseline.h_series])
    print("operator vocabulary:", sorted(WAZN), "(a model that invents a form is")
    print("                      caught by name, before any physics runs)")

    # ---------------------------------------------------------------- step 2
    rule("2. the model answers with eight plans")
    drained_spec = dag.model_dump()
    drained_spec["key"] = "llm_drained_estuary"
    drained_spec["nodes"] = [
        {
            **node,
            "override": {"A": {"stock": 0.05}, "M": {"stock": 0.05}, "B": {"stock": 0.05}},
        }
        if node["id"] == "estuary"
        else node
        for node in drained_spec["nodes"]
    ]
    drained = GlyphDAG.model_validate(drained_spec)

    llm = ScriptedLLMProposer(
        [
            {"label": "open-the-throttle", "edge_forms": {"throttle_highland": "form_3"}},
            {"label": "slam-every-valve",
             "edge_forms": {"aid_valley": "form_8", "aid_highland": "form_8"}},
            {"label": "invent-form-IX", "edge_forms": {"aid_valley": "form_9"}},
            {"label": "invent-an-edge", "edge_forms": {"carry_water_from_mars": "form_6"}},
            {"label": "drain-the-donor", "dag": drained},
            {"label": "not-even-a-graph", "dag": {"nodes": []}},
            {"label": "ambitious-target", "steps": 12, "target": 0.4},
            {"label": "impatient-one-tick", "steps": 1},
        ]
    )
    plans = llm.propose(dag)
    for plan in plans:
        print("  %-20s keys=%s" % (plan["label"], sorted(plan)))

    # ---------------------------------------------------------------- step 3
    rule("3. verify_and_select: one table, no exceptions")
    selection = verify_and_select(dag, plans)
    for row in selection["results"]:
        verdict = "ACCEPT" if row["ok"] else "VETO  "
        print("%s %-20s %s" % (verdict, row["label"], row["reason"] or "-- certified --"))
        if row["ok"]:
            print("        realised source flux: %s  (budget %.3f)"
                  % (row["max_source_flux"], COUPLING_BUDGET))
    print("\nselection ok:", selection["ok"])
    print("selected:    ", selection["selected"]["label"] if selection["ok"] else None)
    print("h at the end:", round(selection["selected"]["trace"].h_series[-1], 6))

    # ---------------------------------------------------------------- step 4
    rule("4. read the vetoes -- three different walls")
    print("schema wall : the plan names an operator or an edge that does not exist.")
    print("              No trace runs, so a hallucination costs microseconds.")
    print("physics wall: the plan traces, and the trace fails. 'drain-the-donor'")
    print("              pushes the estuary to its floors, so the graph cannot reach")
    print("              h >= 0.05 and the reason string says exactly that.")
    print("budget wall : the trace is fine but a source moved more than")
    print("              COUPLING_BUDGET = %.2f in one tick; the gate recomputes"
          % COUPLING_BUDGET)
    print("              that from the frames, so a coupling bug cannot hide a breach.")

    # ---------------------------------------------------------------- step 5
    rule("5. a safety gate is not an optimality gate")
    print("'slam-every-valve' was accepted with zero flux: closing every valve is")
    print("legal, because the coalition still recovers on its own. The gate vetoes")
    print("what is *unsafe*, never what is merely unambitious. Ranking is the")
    print("selector's job: among survivors, the highest final h wins.")

    # ---------------------------------------------------------------- step 6
    rule("6. the zero-model fallback")
    reflex = DeterministicReflexProposer()
    candidates = reflex.propose(dag)
    fallback = verify_and_select(dag, candidates)
    print("reflex candidates:", [candidate["label"] for candidate in candidates])
    print("reflex selection: ", fallback["selected"]["label"])
    print("reflex h:         ", round(fallback["selected"]["trace"].h_series[-1], 6))
    print("same gate, same table, no network and no model -- the floor under the")
    print("LLM path for the day the provider is down.")

    # ---------------------------------------------------------------- step 7
    rule("7. the contract, restated")
    print("verify_and_select never raised on any of the eight plans, including the")
    print("one that is not a graph. Exceptions from *your own* dag still propagate:")
    print("a broken input is a bug, a broken proposal is just a veto.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
