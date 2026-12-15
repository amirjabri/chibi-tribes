"""Unit and integration tests for the URP cyber-harness.

Run with::

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import base64
import json
import unittest

import numpy as np

from backend.legacy.basins import BASIN_COUNT, BASINS, build_anchors
from backend.legacy.consensus import build_barrier, solve as solve_consensus
from backend.legacy.filter import PersonalHolographicFilter, ZOOM_LEVELS
from backend.legacy.harness import URPHarness, harness_backend
from backend.legacy.hso import (
    AffineBarrier,
    EllipsoidBarrier,
    EthologicalParams,
    FractalDependencyGraph,
    HolographicStateObject,
    TopologicalRoot,
    canonical_json,
)
from backend.legacy.pipeline import (
    URPPipeline,
    basin_distribution,
    phase_state,
    priority_weights,
)
from backend.legacy.render import render_bindings


class BasinTests(unittest.TestCase):
    def test_octave_has_eight_named_basins(self):
        self.assertEqual(len(BASINS), BASIN_COUNT)
        self.assertEqual(len({b.name for b in BASINS}), BASIN_COUNT)
        self.assertTrue(all(b.solfeggio_hz > 0 for b in BASINS))

    def test_anchors_are_orthonormal_and_deterministic(self):
        anchors = build_anchors(64, seed=123)
        first = anchors @ anchors.T
        second = build_anchors(64, seed=123)
        np.testing.assert_allclose(first, np.eye(BASIN_COUNT), atol=1e-5)
        np.testing.assert_allclose(anchors, second)


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.harness = URPHarness(
            d_model=64, temperature=0.09, adapter_strength=0.0, seed=7
        )
        self.u = (0.62, 0.55, 0.48)
        weights = priority_weights(*self.u)
        self.residual = weights @ self.harness.anchor_matrix

    def test_projection_is_normalised(self):
        projection = self.harness.forward(self.residual).to_numpy()
        probabilities = projection.probabilities.reshape(BASIN_COUNT)
        self.assertAlmostEqual(float(probabilities.sum()), 1.0, places=5)
        self.assertTrue(np.all(probabilities >= 0.0))
        self.assertEqual(projection.harnessed.shape, (64,))
        self.assertEqual(int(projection.dominant), int(probabilities.argmax()))

    def test_batched_inputs(self):
        batch = np.stack([self.residual, self.residual * 2.0, -self.residual])
        projection = self.harness.forward(batch).to_numpy()
        self.assertEqual(projection.probabilities.shape, (3, BASIN_COUNT))
        np.testing.assert_allclose(
            projection.probabilities.sum(axis=-1), np.ones(3), atol=1e-5
        )

    def test_identity_adapter_matches_closed_form(self):
        projection = self.harness.forward(self.residual).to_numpy()
        expected = basin_distribution(*self.u)
        np.testing.assert_allclose(
            projection.probabilities.reshape(BASIN_COUNT), expected, atol=1e-5
        )
        self.assertIn(harness_backend(), ("numpy", "torch"))

    def test_bad_dimension_rejected(self):
        with self.assertRaises(ValueError):
            self.harness.forward(np.zeros(3, dtype=np.float32))


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.filter = PersonalHolographicFilter(d_model=64, seed=11)
        rng = np.random.default_rng(3)
        self.signal = rng.standard_normal(64).astype(np.float32)

    def test_all_zoom_levels(self):
        results = self.filter.apply_all(self.signal)
        self.assertEqual(set(results), set(ZOOM_LEVELS))
        self.assertEqual(np.asarray(results["toddler"].tensor).shape, (4,))
        self.assertEqual(np.asarray(results["archetype"].tensor).shape, (8,))
        self.assertEqual(np.asarray(results["expert"].tensor).shape, (64,))
        for result in results.values():
            self.assertGreaterEqual(result.fidelity, 0.0)
            self.assertLessEqual(result.fidelity, 1.0)
            self.assertAlmostEqual(float(np.sum(result.basin_distribution)), 1.0, places=5)

    def test_expert_preserves_more_detail_than_toddler(self):
        results = self.filter.apply_all(self.signal)
        self.assertGreater(results["expert"].fidelity, results["toddler"].fidelity)
        self.assertGreater(
            results["expert"].detail_retention, results["toddler"].detail_retention
        )

    def test_rounding_reduces_total_variation(self):
        smoothed = self.filter.round_tensor(self.signal, kappa=0.9)
        before = np.abs(np.diff(self.signal)).mean()
        after = np.abs(np.diff(smoothed)).mean()
        self.assertLess(after, before)
        self.assertGreater(
            self.filter.kindchenschema(smoothed),
            self.filter.kindchenschema(self.signal),
        )

    def test_zoom_profiles_and_errors(self):
        self.assertEqual(self.filter.set_zoom("expert").level, "expert")
        self.assertEqual(self.filter.current_level, "expert")
        with self.assertRaises(ValueError):
            self.filter.apply(self.signal, "nonexistent")
        described = self.filter.describe()
        self.assertEqual(set(described["levels"]), set(ZOOM_LEVELS))


class GraphTests(unittest.TestCase):
    def build(self):
        graph = FractalDependencyGraph()
        graph.add_node("root", label="DÀO", basin=7)
        for i in range(3):
            graph.add_node(f"a{i}", basin=i, weight=0.3, parent="root")
            graph.add_node(f"b{i}", basin=i, weight=0.1, parent=f"a{i}")
        return graph

    def test_generations_and_zoom(self):
        graph = self.build()
        self.assertEqual(set(graph.generations()), {0, 1, 2})
        self.assertEqual(len(graph.generations()[0]), 1)
        self.assertEqual(len(graph.generations()[2]), 3)
        self.assertGreater(graph.fractal_dimension(), 0.0)
        self.assertLessEqual(graph.fractal_dimension(), 3.0)
        self.assertEqual(len(graph.zoom(1).nodes), 4)
        self.assertFalse(graph.has_cycle())
        self.assertEqual(graph.topological_order()[0], "root")

    def test_cycle_is_rejected(self):
        graph = self.build()
        with self.assertRaises(ValueError):
            graph.add_edge("b0", "root")
        with self.assertRaises(ValueError):
            graph.add_edge("a0", "a0")

    def test_roundtrip(self):
        graph = self.build()
        restored = FractalDependencyGraph.from_dict(graph.to_dict())
        self.assertEqual(restored.nodes, graph.nodes)
        self.assertEqual(restored.edges, graph.edges)


class BarrierTests(unittest.TestCase):
    def test_affine_point_and_box(self):
        barrier = AffineBarrier("corridor", weights=(-1.0, -1.0), bias=1.0)
        point = barrier.verify((0.1, 0.1))
        self.assertTrue(point.safe)
        self.assertEqual(point.smt_status, "unsat")
        box = barrier.verify((0.1, 0.1), box=[(0.0, 1.0), (0.0, 1.0)])
        self.assertFalse(box.safe)
        self.assertEqual(box.smt_status, "sat")
        self.assertEqual(box.witness, [1.0, 1.0])
        self.assertAlmostEqual(box.margin, -1.0)

    def test_ellipsoid_barrier(self):
        barrier = EllipsoidBarrier("mizan", center=(0.5, 0.5), radii=(0.3, 0.3))
        self.assertAlmostEqual(barrier.h((0.5, 0.5)), 1.0)
        self.assertLess(barrier.h((1.0, 1.0)), 0.0)
        self.assertTrue(barrier.verify((0.5, 0.5)).safe)
        box = barrier.verify((0.5, 0.5), box=[(0.0, 1.0), (0.0, 1.0)])
        self.assertFalse(box.safe)
        self.assertEqual(box.smt_status, "sat")
        self.assertIn(box.witness, ([0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [1.0, 1.0]))

    def test_invalid_dimensions(self):
        barrier = EllipsoidBarrier("mizan", center=(0.5, 0.5), radii=(0.2, 0.2))
        with self.assertRaises(ValueError):
            barrier.h((0.5,))
        with self.assertRaises(ValueError):
            EllipsoidBarrier("bad", center=(0.5,), radii=(0.0,))


class EthologyTests(unittest.TestCase):
    def test_signature(self):
        params = EthologicalParams()
        self.assertEqual(params.validate(), [])
        signature = params.signature()
        self.assertIn(signature["neoteny_class"], {"high", "moderate", "low"})
        self.assertGreaterEqual(signature["caretaking_index"], 0.0)
        self.assertLessEqual(signature["caretaking_index"], 1.0)

    def test_validation_flags_out_of_range(self):
        params = EthologicalParams(kappa=2.0, valence=3.0, solfeggio_hz=1.0)
        issues = params.validate()
        self.assertTrue(any("kappa" in issue for issue in issues))
        self.assertTrue(any("valence" in issue for issue in issues))
        self.assertTrue(any("solfeggio_hz" in issue for issue in issues))


class HsoTests(unittest.TestCase):
    def make_hso(self):
        graph = FractalDependencyGraph()
        graph.add_node("dao", label="DÀO", basin=7)
        graph.add_node("justice", label="ADL", basin=0, parent="dao", weight=0.9)
        barrier = EllipsoidBarrier("mizan", (0.5, 0.5), (0.3, 0.3))
        probabilities = [0.05] * 7 + [0.65]
        hso = HolographicStateObject(
            session="test",
            basin_distribution=probabilities,
            roots=[
                TopologicalRoot("root:7", "MIZAN", 7, persistence=0.65, phase=1.0)
            ],
            graph=graph,
            ethology=EthologicalParams(kappa=0.7),
            barrier=barrier.verify((0.5, 0.5)),
        ).seal()
        return hso

    def test_validation_and_roundtrip(self):
        hso = self.make_hso()
        self.assertEqual(hso.validate(), [])
        token = hso.encode()
        decoded = HolographicStateObject.decode(token)
        self.assertEqual(decoded.hso_id, hso.hso_id)
        self.assertEqual(decoded.checksum, hso.checksum)
        self.assertEqual(decoded.validate(), [])
        self.assertEqual(decoded.summary()["dominant_basin"], "MIZAN")

    def test_tamper_detection(self):
        hso = self.make_hso()
        token = hso.encode()
        padding = "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(token + padding).decode("utf-8"))
        payload["basin_distribution"][0] = 0.5
        forged = base64.urlsafe_b64encode(
            canonical_json(payload).encode("utf-8")
        ).decode("ascii").rstrip("=")
        with self.assertRaises(ValueError):
            HolographicStateObject.decode(forged)
        self.assertIn(
            "checksum does not match payload",
            HolographicStateObject.decode(forged, verify=False).validate(),
        )


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pipeline = URPPipeline(d_model=32, session="unit-test")

    def test_evaluate_full_stack(self):
        data = self.pipeline.evaluate(0.62, 0.55, 0.48, include_token=True)
        self.assertEqual(data["d_model"], 32)
        self.assertEqual(set(data["filter"]), set(ZOOM_LEVELS))
        self.assertTrue(data["hso"]["valid"])
        self.assertEqual(data["graph"]["is_acyclic"], True)
        self.assertAlmostEqual(
            sum(data["projection"]["basin_probabilities"]), 1.0, places=5
        )
        np.testing.assert_allclose(
            data["projection"]["basin_probabilities"],
            basin_distribution(0.62, 0.55, 0.48),
            atol=1e-5,
        )
        self.assertAlmostEqual(
            data["barrier"]["point"]["h_value"], data["phase"]["h_value"], places=6
        )
        decoded = HolographicStateObject.decode(data["hso_token"])
        self.assertEqual(decoded.validate(), [])
        self.assertEqual(decoded.hso_id, data["hso"]["hso_id"])

    def test_phase_state_safety(self):
        safe = phase_state(0.55, 0.50, 0.8)
        unsafe = phase_state(0.99, 0.01, 0.0)
        self.assertTrue(safe["safe"])
        self.assertEqual(safe["smt_status"], "unsat")
        self.assertFalse(unsafe["safe"])
        self.assertEqual(unsafe["smt_status"], "sat")

    def test_unsafe_state_still_produces_valid_hso(self):
        data = self.pipeline.evaluate(0.99, 0.01, 0.0)
        self.assertFalse(data["barrier"]["point"]["safe"])
        self.assertEqual(data["barrier"]["point"]["smt_status"], "sat")


class UnionBarrierTests(unittest.TestCase):
    def test_default_scenario_linear_fails_nonlinear_succeeds(self):
        frame = solve_consensus(0.62, 0.55, 0.48).to_dict()
        self.assertGreater(frame["proposals"]["h_A"], 0.0)
        self.assertGreater(frame["proposals"]["h_B"], 0.0)
        self.assertLess(frame["linear"]["min_h"], -0.1)
        self.assertGreaterEqual(frame["nonlinear"]["min_h"], 0.0)
        self.assertTrue(frame["converged"])
        self.assertGreater(frame["consensus_h"], 0.1)
        self.assertTrue(frame["target_safe"])

    def test_projection_restores_margin(self):
        barrier = build_barrier(0.48)
        decision = barrier.project((0.5, 0.688), margin=0.01)
        self.assertEqual(decision.status, "projected")
        self.assertLess(decision.h_before, 0.0)
        self.assertGreaterEqual(decision.h_after, 0.01 - 1e-6)
        self.assertGreater(decision.distance, 0.0)

    def test_box_verification(self):
        barrier = build_barrier(0.48)
        wide = barrier.verify((0.5, 0.5), box=[(0.0, 1.0), (0.0, 1.0)])
        self.assertEqual(wide.smt_status, "sat")
        self.assertIsNotNone(wide.witness)

        outside = barrier.verify(
            (0.05, 0.05), box=[(0.0, 0.05), (0.95, 1.0)]
        )
        self.assertEqual(outside.smt_status, "sat")
        self.assertIsNotNone(outside.witness)

        inside = barrier.verify(
            (0.30, 0.55), box=[(0.22, 0.38), (0.47, 0.63)]
        )
        self.assertEqual(inside.smt_status, "unsat")
        self.assertTrue(inside.safe)
        self.assertIsNone(inside.witness)

    def test_low_trust_cannot_reach_consensus(self):
        frame = solve_consensus(0.62, 0.55, 0.0).to_dict()
        self.assertFalse(frame["target_safe"])
        self.assertFalse(frame["converged"])


class RenderBindingTests(unittest.TestCase):
    def test_safe_and_violation_bindings(self):
        ethology = EthologicalParams(kappa=0.7, solfeggio_hz=801.5)
        safe = render_bindings(ethology, 0.2, "archetype")
        danger = render_bindings(ethology, -0.3, "archetype")
        self.assertEqual(safe["audio"]["interval"], "perfect_fifth")
        self.assertEqual(danger["audio"]["interval"], "tritone")
        self.assertGreater(danger["geometry"]["spikiness"], safe["geometry"]["spikiness"])
        self.assertLess(danger["geometry"]["roundness"], safe["geometry"]["roundness"])
        self.assertGreater(danger["palette"]["kelvin"], safe["palette"]["kelvin"])


class FractalTreePayloadTests(unittest.TestCase):
    def test_nested_tree_depth_and_metrics(self):
        pipeline = URPPipeline(d_model=32, session="tree-test")
        payload = pipeline.evaluate(0.62, 0.55, 0.48)
        tree = payload["tree"]

        def walk(node, depth=0):
            self.assertIn("breadcrumb", node)
            self.assertIn("path", node)
            self.assertEqual(node["depth"], depth)
            if node["leaf"]:
                self.assertIsNotNone(node["metrics"])
                self.assertIn("residual_norm", node["metrics"])
            for child in node["children"]:
                walk(child, depth + 1)

        walk(tree)
        self.assertEqual(tree["id"], "dao")
        self.assertEqual(len(tree["children"]), BASIN_COUNT)
        self.assertEqual(payload["graph"]["depth"], 4)
        self.assertEqual(payload["graph"]["nodes"], 89)

    def test_tree_zoom_navigation(self):
        pipeline = URPPipeline(d_model=32, session="tree-test")
        graph = pipeline._build_graph(
            basin_distribution(0.62, 0.55, 0.48)
        )
        self.assertEqual(len(graph.path("basin:7:formal:signal:tensor")), 5)
        self.assertEqual(len(graph.siblings("basin:7:formal")), 1)
        self.assertEqual(len(graph.zoom_node("basin:7", depth=2).nodes), 7)


if __name__ == "__main__":
    unittest.main()



