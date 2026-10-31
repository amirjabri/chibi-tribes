"""Tests for P3 (analytic operator matrices) and P4 (the gated CoT trace)."""

from __future__ import annotations

import unittest

import numpy as np

from backend.glyphlang.cot import CotError, TARGET_H, compile_trace, plan_steps, run_trace
from backend.glyphlang.operators import (
    DIM,
    VORTEX_ALPHA,
    apply_chain,
    basis,
    catalyst_rotation,
    describe,
    embed,
    project_slots,
    reciprocity_coupling,
    sieve_projector_for,
    spectral_radius,
    vortex_contraction,
)
from backend.glyphlang.physics_verifier import evaluate_triad_physics
from backend.glyphlang.presets import PRESETS, get_preset


class BasisTests(unittest.TestCase):
    def test_dimension_is_five_slots_by_eight_basins(self):
        self.assertEqual(DIM, 40)
        self.assertEqual(basis().shape, (40, 40))

    def test_basis_is_orthonormal(self):
        frame = basis()
        self.assertLess(float(np.linalg.norm(frame @ frame.T - np.eye(DIM))), 1e-12)

    def test_embed_uses_disjoint_slot_blocks(self):
        triad = get_preset("neighborhood")
        vector = embed(triad.holons["A"], triad.wazn)
        self.assertEqual(vector.shape, (DIM,))
        blocks = project_slots(vector)
        self.assertEqual(set(blocks), {"crown", "wall", "stock", "affect", "base"})
        # ``project_slots`` rounds each block norm to 6dp, so the reconstructed
        # squared norm can differ in the 7th decimal.
        self.assertAlmostEqual(
            float(np.linalg.norm(vector) ** 2),
            sum(value**2 for value in blocks.values()),
            places=5,
        )


class OperatorTests(unittest.TestCase):
    def test_sieve_is_an_orthogonal_projector(self):
        triad = get_preset("neighborhood")
        matrix = sieve_projector_for(triad.holons["A"])
        self.assertLess(float(np.linalg.norm(matrix @ matrix - matrix)), 1e-12)
        self.assertTrue(np.allclose(matrix, matrix.T))
        values = np.linalg.eigvalsh(matrix)
        self.assertTrue(np.all(np.isin(np.round(values, 9), [0.0, 1.0])))

    def test_sieve_never_increases_norm(self):
        triad = get_preset("neighborhood")
        matrix = sieve_projector_for(triad.holons["A"])
        vector = embed(triad.holons["A"], triad.wazn)
        self.assertLessEqual(
            float(np.linalg.norm(matrix @ vector)),
            float(np.linalg.norm(vector)) + 1e-12,
        )

    def test_catalyst_is_a_proper_rotation(self):
        matrix = catalyst_rotation()
        self.assertLess(float(np.linalg.norm(matrix.T @ matrix - np.eye(DIM))), 1e-12)
        self.assertLess(
            float(np.linalg.norm(np.linalg.matrix_power(matrix, 4) - np.eye(DIM))),
            1e-12,
        )
        self.assertAlmostEqual(float(np.linalg.det(matrix)), 1.0, places=9)

    def test_catalyst_preserves_norm(self):
        triad = get_preset("lab")
        vector = embed(triad.holons["B"], triad.wazn)
        moved = catalyst_rotation() @ vector
        self.assertAlmostEqual(
            float(np.linalg.norm(moved)), float(np.linalg.norm(vector)), places=12
        )

    def test_vortex_is_a_strict_contraction(self):
        matrix = vortex_contraction()
        self.assertAlmostEqual(spectral_radius(matrix), VORTEX_ALPHA, places=12)
        self.assertLess(spectral_radius(matrix), 1.0)
        self.assertTrue(np.allclose(matrix, matrix.T))

    def test_vortex_shrinks_a_signal(self):
        triad = get_preset("lab")
        vector = embed(triad.holons["B"], triad.wazn)
        shrunk = vortex_contraction() @ vector
        self.assertLess(float(np.linalg.norm(shrunk)), float(np.linalg.norm(vector)))

    def test_reciprocity_is_symmetric(self):
        matrix = reciprocity_coupling()
        self.assertTrue(np.allclose(matrix, matrix.T))
        self.assertTrue(
            np.allclose(
                reciprocity_coupling(1.0) @ reciprocity_coupling(1.0), np.eye(DIM)
            )
        )

    def test_bad_parameters_are_rejected(self):
        with self.assertRaises(ValueError):
            vortex_contraction(alpha=1.0)
        with self.assertRaises(ValueError):
            vortex_contraction(lam=1.5)
        with self.assertRaises(ValueError):
            reciprocity_coupling(kappa=2.0)

    def test_unknown_operator_is_rejected(self):
        with self.assertRaises(KeyError):
            apply_chain(np.zeros(DIM), ["not_an_operator"])

    def test_describe_reports_every_named_property(self):
        report = describe()
        self.assertEqual(report["dim"], 40)
        self.assertEqual(report["basis_orthonormal_error"], 0.0)
        self.assertLess(report["sieve"]["projector_error"], 1e-12)
        self.assertLess(report["catalyst"]["orthonormal_error"], 1e-12)
        self.assertLess(report["catalyst"]["fourth_power_error"], 1e-12)
        self.assertLess(report["vortex"]["spectral_radius"], 1.0)
        self.assertTrue(report["reciprocity"]["symmetric"])


class TraceTests(unittest.TestCase):
    def test_plan_has_four_documented_steps(self):
        steps = plan_steps()
        self.assertEqual(
            [step.form for step in steps],
            ["form_8", "form_5", "form_10", "form_6"],
        )
        self.assertEqual(
            [step.action for step in steps],
            ["pinch", "sieve", "sieve", "reciprocity"],
        )

    def test_every_preset_starts_unsafe(self):
        for key in PRESETS:
            report = evaluate_triad_physics(get_preset(key))
            self.assertFalse(report["safe"], key)
            self.assertLess(report["cbf_hx"], 0.0, key)

    def test_trace_is_monotone_and_safe_on_every_preset(self):
        for key in PRESETS:
            trace = run_trace(get_preset(key))
            self.assertEqual(len(trace.steps), 4, key)
            self.assertEqual(trace.issues, [], key)
            self.assertTrue(trace.monotone, key)
            self.assertTrue(trace.safe, key)
            series = [step.h for step in trace.steps]
            self.assertTrue(all(b > a for a, b in zip(series, series[1:])), key)
            self.assertGreaterEqual(series[-1], TARGET_H - 1e-9, key)
            self.assertTrue(trace.steps[-1].safe, key)

    def test_neighborhood_headline_case(self):
        # The shipped conflict must be rescued, not merely relabelled.
        trace = run_trace(get_preset("neighborhood"))
        self.assertAlmostEqual(trace.steps[0].h, -1.385215, places=5)
        self.assertGreaterEqual(trace.steps[-1].h, 0.0)

    def test_trace_conserves_stock_except_declared_creation(self):
        for key in PRESETS:
            trace = run_trace(get_preset(key))
            created = sum(step.flow["created"] for step in trace.steps)
            delta = trace.total_stock_end - trace.total_stock_start
            # ``flow`` values are rounded to 6dp for display.
            self.assertAlmostEqual(delta, created, places=5, msg=key)

    def test_trace_is_deterministic(self):
        first = run_trace(get_preset("lab"))
        second = run_trace(get_preset("lab"))
        self.assertEqual(
            [step.h for step in first.steps], [step.h for step in second.steps]
        )
        self.assertEqual(
            [step.stocks for step in first.steps],
            [step.stocks for step in second.steps],
        )

    def test_unreachable_target_is_rejected(self):
        trace = run_trace(get_preset("neighborhood"), target=0.99)
        self.assertFalse(trace.safe)
        self.assertTrue(
            any("not reached" in issue for issue in trace.issues), trace.issues
        )

    def test_compile_trace_raises_on_failure(self):
        with self.assertRaises(CotError):
            compile_trace(get_preset("neighborhood"), target=0.99)

    def test_compile_trace_accepts_the_shipped_presets(self):
        for key in PRESETS:
            trace = compile_trace(get_preset(key))
            self.assertTrue(trace.safe, key)

    def test_trace_does_not_mutate_the_preset(self):
        triad = get_preset("lab")
        before = [holon.stock for holon in triad.holons.values()]
        run_trace(triad)
        after = [holon.stock for holon in triad.holons.values()]
        self.assertEqual(before, after)

    def test_trace_serialises(self):
        payload = run_trace(get_preset("watershed")).to_dict()
        self.assertEqual(len(payload["steps"]), 4)
        self.assertEqual(len(payload["h_series"]), 4)
        self.assertIn("safe", payload)
        self.assertIn("operator", payload["steps"][0])


if __name__ == "__main__":
    unittest.main()
