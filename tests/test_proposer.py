"""The untrusted-proposer gate: legal proposals survive, everything else is vetoed.

The claims under test are the ones the architecture diagram makes:

* a proposer can be dumb, deterministic and network-free, and still recover a
  shocked coalition;
* the selector picks the survivor with the highest measured barrier, not the
  first one offered;
* a candidate that cannot be funded, names a ghost edge, or uses an operator
  that does not exist is refused with a reason -- never executed, never a crash.

Run with::

    python -m unittest tests.test_proposer -v
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from backend.glyphlang.compiler import compile_topology, load_topology
from backend.glyphlang.dag import DAGNode, GlyphDAG
from backend.glyphlang.proposer import (
    COUPLING_BUDGET,
    DeterministicReflexProposer,
    PlanProposer,
    node_health,
    verify_and_select,
)
from backend.glyphlang.cot import TARGET_H
from backend.glyphlang.radical_grammar import STOCK_MIN, WAZN

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "examples" / "bioregion_mesh.json"


def shocked_coalition() -> GlyphDAG:
    return compile_topology(load_topology(SPEC_PATH)).dag


def unfundable(dag: GlyphDAG) -> GlyphDAG:
    """Every node pinned to its floors: nothing left for the top-up to draw on."""
    return GlyphDAG(
        key=dag.key,
        title=dag.title,
        nodes=[
            DAGNode(
                id=node.id,
                preset=node.preset,
                override={
                    "A": {"stock": STOCK_MIN},
                    "M": {"stock": STOCK_MIN},
                    "B": {"stock": STOCK_MIN},
                },
                pos=node.pos,
            )
            for node in dag.nodes
        ],
        edges=list(dag.edges),
    )


class ReflexProposerTests(unittest.TestCase):
    def setUp(self):
        self.dag = shocked_coalition()
        self.proposer = DeterministicReflexProposer()

    def test_the_proposer_is_a_plan_proposer(self):
        self.assertIsInstance(self.proposer, PlanProposer)

    def test_candidates_only_name_real_edges_and_legal_operators(self):
        known = {edge.id for edge in self.dag.edges}
        candidates = self.proposer.propose(self.dag)
        self.assertTrue(candidates)
        for candidate in candidates:
            for edge_id, form in (candidate.get("edge_forms") or {}).items():
                with self.subTest(candidate=candidate.get("label"), edge=edge_id):
                    self.assertIn(edge_id, known)
                    self.assertIn(form, WAZN)

    def test_it_recovers_the_shocked_coalition(self):
        selection = verify_and_select(self.dag, self.proposer.propose(self.dag))
        self.assertTrue(selection["ok"], [r["reason"] for r in selection["results"]])
        trace = selection["selected"]["trace"]
        self.assertTrue(trace.safe)
        self.assertTrue(trace.monotone)
        self.assertGreaterEqual(trace.h_series[-1], TARGET_H)

    def test_the_selector_prefers_the_higher_barrier(self):
        selection = verify_and_select(self.dag, self.proposer.propose(self.dag))
        by_label = {row["label"]: row for row in selection["results"]}
        self.assertIn("canonical", by_label)
        canonical = by_label["canonical"]["trace"]
        chosen = selection["selected"]["trace"]
        self.assertGreaterEqual(chosen.h_series[-1], canonical.h_series[-1])
        # Measured, not assumed: pinching the ailing nodes' drains ends higher
        # than leaving the graph as authored.
        self.assertGreater(chosen.h_series[-1], canonical.h_series[-1])

    def test_health_is_the_local_barrier_per_node(self):
        health = node_health(self.dag)
        self.assertEqual(sorted(health), ["estuary", "highland", "valley"])
        for row in health.values():
            self.assertIn(row["binding"], ("A", "B"))
            self.assertIsInstance(row["h"], float)

    def test_no_network_is_ever_touched(self):
        with mock.patch(
            "httpx.AsyncClient", side_effect=AssertionError("network attempted")
        ):
            selection = verify_and_select(self.dag, self.proposer.propose(self.dag))
        self.assertTrue(selection["ok"])


class SelectorVetoTests(unittest.TestCase):
    def setUp(self):
        self.dag = shocked_coalition()

    def test_an_unfundable_graph_is_vetoed(self):
        selection = verify_and_select(
            self.dag, [{"label": "unfundable", "dag": unfundable(self.dag)}]
        )
        self.assertFalse(selection["ok"])
        self.assertIsNone(selection["selected"])
        self.assertFalse(selection["results"][0]["ok"])
        self.assertTrue(selection["results"][0]["reason"])

    def test_malformed_candidates_are_vetoed_with_reasons(self):
        edge_id = self.dag.edges[0].id
        selection = verify_and_select(
            self.dag,
            [
                {"label": "ghost-edge", "edge_forms": {"not_an_edge": "form_8"}},
                {"label": "bad-operator", "edge_forms": {edge_id: "form_99"}},
                {"label": "not-a-dag", "dag": {"nodes": []}},
            ],
        )
        self.assertFalse(selection["ok"])
        reasons = [row["reason"] for row in selection["results"]]
        self.assertIn("not_an_edge", reasons[0])
        self.assertIn("form_99", reasons[1])
        self.assertIn("GlyphDAG", reasons[2])

    def test_non_numeric_overrides_are_vetoed_not_raised(self):
        selection = verify_and_select(
            self.dag,
            [
                {"label": "bad-steps", "steps": "many"},
                {"label": "bad-target", "target": "low"},
            ],
        )
        self.assertFalse(selection["ok"])
        reasons = [row["reason"] for row in selection["results"]]
        self.assertIn("numeric", reasons[0])
        self.assertIn("numeric", reasons[1])

    def test_the_budget_is_measured_for_every_survivor(self):
        selection = verify_and_select(
            self.dag, DeterministicReflexProposer().propose(self.dag)
        )
        self.assertTrue(selection["ok"])
        for row in selection["results"]:
            if not row["ok"]:
                continue
            for source, value in row["max_source_flux"].items():
                with self.subTest(source=source):
                    self.assertLessEqual(value, COUPLING_BUDGET + 1e-6)

    def test_an_empty_candidate_list_is_a_veto(self):
        selection = verify_and_select(self.dag, [])
        self.assertFalse(selection["ok"])
        self.assertEqual(selection["results"], [])


if __name__ == "__main__":
    unittest.main()

