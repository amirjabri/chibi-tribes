"""Ostrom's eight institutional principles, measured against a real topology.

This is the library's claim in executable form.  It does not assert that the
governance is good; it asserts the eight structural invariants the engine can
actually prove, using values produced by ``run_dag_trace``.  Point ``SPEC_PATH``
at any compiled topology (or run ``python -m backend.glyphlang.compiler``) to
produce the same card for a different system.

Run with::

    python -m unittest tests.test_ostrom_invariants -v
"""

from __future__ import annotations

import unittest
from pathlib import Path

from backend.glyphlang.compiler import (
    CompileError,
    audit_topology,
    compile_topology,
    load_topology,
)

ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT / "examples" / "bioregion_mesh.json"


def two_node(edges=None, override=None):
    """A minimal legal topology: one source, one sink, one coupling."""
    return {
        "key": "compiler_probe",
        "title": "compiler probe",
        "nodes": [
            {"id": "a_one", "preset": "lab", "override": override or {}},
            {"id": "b_two", "preset": "lab"},
        ],
        "edges": edges
        if edges is not None
        else [{"id": "e1", "src_node": "a_one", "dst_node": "b_two", "form": "form_5"}],
    }


class BioregionMeshTests(unittest.TestCase):
    """The shipped coalition: three valleys, one compound shock."""

    @classmethod
    def setUpClass(cls):
        cls.compiled = compile_topology(load_topology(SPEC_PATH))
        cls.report = audit_topology(cls.compiled)

    def test_topology_compiles_into_the_engine_types(self):
        dag = self.compiled.dag
        self.assertEqual(dag.key, "bioregion_mesh")
        self.assertEqual(
            [node.id for node in dag.nodes], ["estuary", "valley", "highland"]
        )
        self.assertEqual(
            sorted(edge.id for edge in dag.edges),
            ["aid_highland", "aid_valley", "throttle_highland"],
        )
        self.assertEqual(len(self.compiled.sensors), 2)
        # One bridge, bound to the first node: per-node bridges are Layer 3.
        self.assertEqual(self.compiled.bridge.preset_key, "neighborhood")

    def test_the_eight_ostrom_invariants_hold(self):
        expected = {
            "boundary",
            "congruence",
            "vector_choice",
            "telemetry",
            "sanctions",
            "pareto_gate",
            "regional_barrier",
            "anti_contagion",
        }
        self.assertEqual(set(self.report["checks"]), expected)
        for name, check in self.report["checks"].items():
            with self.subTest(principle=name):
                self.assertTrue(check["ok"], "%s failed: %r" % (name, check))
        self.assertTrue(self.report["ok"])

    def test_measured_recovery_series(self):
        series = self.report["trace"]["h_series"]
        self.assertEqual(len(series), 5)  # frame 0 plus four ticks
        self.assertTrue(all(b >= a for a, b in zip(series, series[1:])), series)
        self.assertGreaterEqual(series[-1], 0.05)
        # Pinned so a regression in the physics cannot pass unnoticed.
        self.assertAlmostEqual(series[-1], 0.052519, places=6)

    def test_pinched_coupling_carries_nothing(self):
        flux = self.report["trace"]["edge_flux"]
        self.assertEqual(flux["throttle_highland"], [0.0, 0.0, 0.0, 0.0, 0.0])
        self.assertEqual(flux["aid_highland"][0], 0.0)
        self.assertAlmostEqual(flux["aid_highland"][-1], 0.025, places=6)

    def test_no_source_exceeds_the_coupling_budget(self):
        totals = self.report["checks"]["anti_contagion"]["max_source_flux"]
        self.assertTrue(totals)
        for source, total in totals.items():
            with self.subTest(source=source):
                self.assertLessEqual(total, 0.05 + 1e-9)

    def test_anti_contagion_leaves_the_neighbours_standing(self):
        final_h = self.report["checks"]["anti_contagion"]["final_h"]
        self.assertEqual(sorted(final_h), ["estuary", "highland", "valley"])
        self.assertTrue(all(value >= 0.05 for value in final_h.values()), final_h)

    def test_telemetry_channels_are_affine(self):
        rows = {
            row["signal"]: row
            for row in self.report["checks"]["telemetry"]["channels"]
        }
        self.assertAlmostEqual(rows["aquifer_head"]["at_min"], 0.05, places=6)
        self.assertAlmostEqual(rows["aquifer_head"]["at_max"], 0.98, places=6)
        self.assertAlmostEqual(rows["reservoir_pct"]["at_min"], 0.05, places=6)

    def test_mass_is_conserved_up_to_the_catalyst(self):
        self.assertTrue(self.report["trace"]["safe"])
        self.assertGreaterEqual(self.report["trace"]["created"], 0.0)


class CompilerRefusalTests(unittest.TestCase):
    """A topology that would poison a trace must be refused, with reasons."""

    def test_rejects_an_illegal_operator(self):
        spec = two_node(
            [{"id": "e1", "src_node": "a_one", "dst_node": "b_two", "form": "form_99"}]
        )
        with self.assertRaises(CompileError) as caught:
            compile_topology(spec)
        self.assertIn("form_99", str(caught.exception))

    def test_rejects_a_cycle(self):
        spec = two_node()
        spec["edges"].append(
            {"id": "e2", "src_node": "b_two", "dst_node": "a_one", "form": "form_5"}
        )
        with self.assertRaises(CompileError) as caught:
            compile_topology(spec)
        self.assertIn("cycle", str(caught.exception))

    def test_rejects_over_subscribed_source_weights(self):
        spec = {
            "key": "weight_probe",
            "title": "weight probe",
            "nodes": [
                {"id": "a_one", "preset": "lab"},
                {"id": "b_two", "preset": "lab"},
                {"id": "c_three", "preset": "lab"},
            ],
            "edges": [
                {
                    "id": "e1",
                    "src_node": "a_one",
                    "dst_node": "b_two",
                    "form": "form_5",
                    "weight": 0.8,
                },
                {
                    "id": "e2",
                    "src_node": "a_one",
                    "dst_node": "c_three",
                    "form": "form_5",
                    "weight": 0.8,
                },
            ],
        }
        with self.assertRaises(CompileError) as caught:
            compile_topology(spec)
        self.assertIn("weights sum", str(caught.exception))

    def test_rejects_an_unknown_preset(self):
        spec = two_node()
        spec["nodes"][0]["preset"] = "no_such_preset"
        with self.assertRaises(CompileError) as caught:
            compile_topology(spec)
        self.assertIn("a_one", str(caught.exception))

    def test_clamps_an_out_of_range_override_instead_of_rejecting_it(self):
        compiled = compile_topology(two_node(override={"A": {"stock": 5.0}}))
        self.assertAlmostEqual(
            compiled.dag.nodes[0].override["A"]["stock"], 0.98, places=6
        )

    def test_rejects_a_spec_without_nodes(self):
        with self.assertRaises(CompileError):
            compile_topology({"key": "empty_probe", "title": "empty", "nodes": []})


if __name__ == "__main__":
    unittest.main()

