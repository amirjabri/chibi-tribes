"""Tests for the P1 grammar and the P2 physics engine.

Run with::

    python -m unittest discover -s tests -v

Every assertion corresponds to a promise made in the design: 24 normalised
glyphs, 39-holon lattices, weights summing to 1, ``dh/dstock > 0``, exact stock
conservation with a declared catalyst yield, and dragging that obeys the same
invariant.
"""

from __future__ import annotations

import re
import unittest

import numpy as np

from backend.glyphlang import llm_plan
from backend.glyphlang.cot import TARGET_H, run_trace
from backend.glyphlang.physics_verifier import (
    ETA,
    MIZAN,
    THETA,
    WEIGHTS,
    corridor_barrier,
    corridor_certificate,
    dh_dstock,
    drag,
    evaluate_triad_physics,
    expressive_dissonance,
    score_holon,
    slot_vector,
    transfer,
)
from backend.glyphlang.presets import PRESETS, SCENARIO_TITLES, get_preset
from backend.glyphlang.radical_grammar import (
    ATLAS_KEYS,
    GLYPHS,
    MAX_DEPTH,
    RADICALS,
    STOCK_MAX,
    STOCK_MIN,
    WAZN,
    count_holons,
    iter_holons,
    triad_digest,
    validate_triad,
)


class AlphabetTests(unittest.TestCase):
    def test_twenty_four_glyphs(self):
        self.assertEqual(len(GLYPHS), 24)
        self.assertEqual(
            {slot: len(group) for slot, group in RADICALS.items()},
            {"crown": 9, "wall": 5, "affect": 6, "base": 4},
        )

    def test_valences_are_normalised_and_traceable(self):
        for glyph in GLYPHS.values():
            self.assertGreaterEqual(glyph.valence, -1.0, glyph.key)
            self.assertLessEqual(glyph.valence, 1.0, glyph.key)
            self.assertAlmostEqual(glyph.valence, glyph.authored / 40.0, places=6)
            self.assertGreaterEqual(glyph.normalised, 0.0)
            self.assertLessEqual(glyph.normalised, 1.0)

    def test_atlas_covers_every_glyph(self):
        # P6 asserts the sprite atlas is complete; the contract starts here.
        self.assertEqual(set(ATLAS_KEYS), set(GLYPHS))

    def test_five_wazn_operators(self):
        self.assertEqual(len(WAZN), 5)
        conserving = {key for key, op in WAZN.items() if op.conserves}
        self.assertEqual(conserving, {"form_8", "form_3", "form_5", "form_10"})
        self.assertFalse(WAZN["form_6"].conserves)


class SystemPromptTests(unittest.TestCase):
    """The prompt is code: it may only name vocabulary the engine accepts.

    A model is only as good as the enum it is told about, so the build fails if the
    prose drifts away from ``WAZN``/``RADICALS``, drops the json-mode example, or
    starts teaching slots that do not exist.
    """

    def test_only_legal_operator_forms_are_named(self):
        named = set(re.findall(r"form_\d+", llm_plan.SYSTEM_PROMPT))
        self.assertTrue(named, "the prompt must name the operators it may use")
        self.assertEqual(named - set(WAZN), set())

    def test_prompt_satisfies_the_json_mode_contract(self):
        # JSON output requires the word "json" plus a concrete example; without
        # one the provider replaces the body with spaces and returns empty content.
        self.assertIn("json", llm_plan.SYSTEM_PROMPT)
        start = llm_plan.SYSTEM_PROMPT.index('{"steps"')
        example = llm_plan.SYSTEM_PROMPT[start:].splitlines()[0].strip()
        plan = llm_plan.parse_plan(example)
        self.assertEqual(len(plan.steps), 4)
        plans = llm_plan.to_step_plans(plan)
        self.assertEqual(
            [step.form for step in plans],
            ["form_8", "form_5", "form_10", "form_6"],
        )
        trace = run_trace(get_preset("neighborhood"), plans=plans)
        self.assertEqual(trace.issues, [])
        values = [step.h for step in trace.steps]
        self.assertEqual(values, sorted(values))
        self.assertGreaterEqual(values[-1], TARGET_H)

    def test_prompt_never_teaches_illegal_vocabulary(self):
        # Subject/stock are not replaceable slots; stock_delta is a banned field.
        for token in ("Subject", "StockBucket", "stock_delta", "_pinch", "_vortex"):
            self.assertNotIn(token, llm_plan.SYSTEM_PROMPT)


class PresetTests(unittest.TestCase):
    def test_shipped_presets_validate(self):
        self.assertEqual(
            set(PRESETS),
            {
                "neighborhood",
                "lab",
                "watershed",
                "cognitive_watershed_collapse",
            },
        )
        for key in PRESETS:
            triad = get_preset(key)
            self.assertEqual(validate_triad(triad), [], key)
            self.assertTrue(SCENARIO_TITLES[key])

    def test_lattice_shape(self):
        for key in PRESETS:
            triad = get_preset(key)
            self.assertEqual(count_holons(triad), 39)
            depths = {
                d: sum(1 for dd, _, _ in iter_holons(triad) if dd == d)
                for d in (0, 1, 2)
            }
            self.assertEqual(depths, {0: 3, 1: 9, 2: 27})
            for depth, _, _holon in iter_holons(triad):
                self.assertLessEqual(depth, MAX_DEPTH)

    def test_depth_two_leaves_carry_derived_micro_rules(self):
        triad = get_preset("lab")
        leaves = [holon for depth, _, holon in iter_holons(triad) if depth == 2]
        self.assertEqual(len(leaves), 27)
        for leaf in leaves:
            self.assertEqual(leaf.provenance, "derived")
            self.assertEqual(leaf.organs, [])
            self.assertEqual(len(leaf.micro), 3)
            for rule in leaf.micro:
                self.assertTrue(any(ch.isdigit() for ch in rule), rule)

    def test_digest_is_deterministic(self):
        first = triad_digest(get_preset("watershed"))
        second = triad_digest(get_preset("watershed"))
        self.assertEqual(first, second)
        self.assertNotEqual(first, triad_digest(get_preset("lab")))

    def test_get_preset_returns_an_independent_copy(self):
        triad = get_preset("neighborhood")
        before = triad_digest(PRESETS["neighborhood"])
        triad.holons["A"].stock = STOCK_MAX
        self.assertEqual(triad_digest(PRESETS["neighborhood"]), before)


class WeightTests(unittest.TestCase):
    def test_weights_sum_to_one(self):
        self.assertAlmostEqual(sum(WEIGHTS.values()), 1.0, places=12)
        for key, weight in WEIGHTS.items():
            self.assertGreater(weight, 0.0, key)
            self.assertLess(weight, 1.0, key)

    def test_slot_vector_is_normalised(self):
        triad = get_preset("neighborhood")
        for key in ("A", "M", "B"):
            vector = slot_vector(triad.holons[key], triad.wazn)
            self.assertEqual(
                set(vector), {"stock", "crown", "wall", "affect", "base", "wazn"}
            )
            for name, value in vector.items():
                self.assertGreaterEqual(value, 0.0, name)
                self.assertLessEqual(value, 1.0, name)

    def test_score_is_a_percentage(self):
        triad = get_preset("neighborhood")
        score = score_holon(triad.holons["A"], triad.wazn)
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 100.0)


class MonotonicityTests(unittest.TestCase):
    def test_score_increases_with_stock(self):
        triad = get_preset("neighborhood")
        holon = triad.holons["A"]
        # Ascending only: the claim is monotone, not "any value beats any other".
        previous = -1.0
        for stock in (STOCK_MIN, 0.20, 0.40, 0.60, 0.80, STOCK_MAX):
            raised = holon.model_copy(update={"stock": stock})
            score = score_holon(raised, triad.wazn)
            self.assertGreaterEqual(score, previous, stock)
            previous = score

    def test_dh_dstock_matches_central_difference(self):
        triad = get_preset("lab")
        holon = triad.holons["B"]
        # ``score_holon`` rounds to 6 decimals, so a tiny epsilon would measure
        # quantisation noise rather than the slope.
        eps = 1e-3
        low = holon.model_copy(update={"stock": holon.stock - eps})
        high = holon.model_copy(update={"stock": holon.stock + eps})
        numeric = (
            (score_holon(high, triad.wazn) - score_holon(low, triad.wazn))
            / (2 * eps)
            / 100.0
            / (1.0 - THETA)
        )
        analytic = dh_dstock(holon, triad.wazn)
        self.assertAlmostEqual(numeric, analytic, places=3)
        self.assertGreater(analytic, 0.0)

    def test_h_is_monotone_in_both_arguments(self):
        eps = 1e-6
        for a, b in ((0.5, 0.7), (0.9, 0.2), (0.65, 0.65)):
            da = (MIZAN.h(a + eps, b) - MIZAN.h(a - eps, b)) / (2 * eps)
            db = (MIZAN.h(a, b + eps) - MIZAN.h(a, b - eps)) / (2 * eps)
            self.assertGreaterEqual(da, 0.0)
            self.assertGreaterEqual(db, 0.0)


class BarrierTests(unittest.TestCase):
    def test_box_matches_its_formula(self):
        for a, b in ((0.9, 0.9), (0.7, 0.9), (0.4, 0.99), (THETA, THETA)):
            expected = min((a - THETA) / (1 - THETA), (b - THETA) / (1 - THETA))
            self.assertAlmostEqual(MIZAN.h(a, b), expected, places=12)

    def test_certificate_status_matches_safety(self):
        cases = [(0.95, 0.95, True), (0.65, 0.65, True), (0.60, 0.95, False)]
        for a, b, safe in cases:
            cert = MIZAN.verify(a, b)
            self.assertEqual(cert["safe"], safe, (a, b))
            self.assertEqual(cert["smt_status"], "unsat" if safe else "sat")
            if safe:
                self.assertIsNone(cert["witness"])
            else:
                self.assertEqual(
                    cert["witness"], {"A": round(a, 6), "B": round(b, 6)}
                )

    def test_binding_axis_is_the_weaker_party(self):
        self.assertEqual(MIZAN.binding(0.70, 0.90), "A")
        self.assertEqual(MIZAN.binding(0.90, 0.70), "B")

    def test_corridor_uses_union_barrier_with_three_lobes(self):
        barrier = corridor_barrier()
        self.assertEqual(barrier.name, "mizan_corridor")
        self.assertEqual(len(barrier.lobes), 3)
        self.assertEqual(
            [lobe.name for lobe in barrier.lobes],
            ["corridor_symmetric", "corridor_skew_a", "corridor_skew_b"],
        )

    def test_corridor_is_contained_in_the_box(self):
        violations = 0
        for a in np.linspace(0.0, 1.0, 41):
            for b in np.linspace(0.0, 1.0, 41):
                if (
                    corridor_certificate(a * 100.0, b * 100.0)["safe"]
                    and MIZAN.h(a, b) < 0
                ):
                    violations += 1
        self.assertEqual(violations, 0)


class ConservationTests(unittest.TestCase):
    def setUp(self):
        self.triad = get_preset("neighborhood")

    def test_conserving_operators_preserve_total_stock(self):
        for key in ("form_8", "form_3", "form_5", "form_10"):
            triad = self.triad.model_copy(update={"wazn": key})
            result = transfer(triad, rate=0.10)
            self.assertAlmostEqual(result.conserved_delta, 0.0, places=12, msg=key)
            self.assertAlmostEqual(
                sum(result.stocks.values()),
                sum(triad.stocks().values()),
                places=12,
            )

    def test_pinch_is_blocked(self):
        triad = self.triad.model_copy(update={"wazn": "form_8"})
        result = transfer(triad, rate=0.10)
        self.assertTrue(result.blocked)
        self.assertEqual(result.moved, 0.0)

    def test_catalyst_creates_exactly_its_declared_yield(self):
        triad = self.triad.model_copy(update={"wazn": "form_6"})
        result = transfer(triad, rate=0.10, eta=ETA)
        self.assertGreater(result.created, 0.0)
        self.assertAlmostEqual(result.conserved_delta, result.created, places=12)
        # created = eta * negative_share * rate, so it cannot exceed eta*rate.
        self.assertLessEqual(result.created, ETA * 0.10 + 1e-12)

    def test_stocks_stay_inside_bounds_under_repeated_transfer(self):
        for key in WAZN:
            triad = self.triad.model_copy(update={"wazn": key})
            for _ in range(25):
                result = transfer(triad, rate=0.10)
                triad = triad.with_stocks(result.stocks)
            for name, stock in triad.stocks().items():
                self.assertGreaterEqual(stock, STOCK_MIN - 1e-9, f"{key}/{name}")
                self.assertLessEqual(stock, STOCK_MAX + 1e-9, f"{key}/{name}")


class DragTests(unittest.TestCase):
    def test_random_drags_conserve_stock(self):
        triad = get_preset("neighborhood")
        stocks = triad.stocks()
        rng = np.random.default_rng(7)
        worst = 0.0
        for _ in range(1000):
            key = ["A", "M", "B"][int(rng.integers(0, 3))]
            delta = float(rng.uniform(-0.35, 0.35))
            before = sum(stocks.values())
            stocks, applied, unapplied = drag(stocks, key, delta)
            self.assertAlmostEqual(applied + unapplied, delta, places=12)
            worst = max(worst, abs(sum(stocks.values()) - before))
            for name, stock in stocks.items():
                self.assertGreaterEqual(stock, STOCK_MIN - 1e-12, name)
                self.assertLessEqual(stock, STOCK_MAX + 1e-12, name)
        self.assertLess(worst, 1e-12)

    def test_dragging_the_mediator_conserves_too(self):
        # Regression: an earlier version let dragging M create stock.
        stocks = {"A": 0.30, "M": 0.60, "B": 0.32}
        before = sum(stocks.values())
        stocks, applied, _ = drag(stocks, "M", 0.12)
        self.assertAlmostEqual(sum(stocks.values()), before, places=12)
        self.assertGreater(applied, 0.0)
        stocks, applied, _ = drag(stocks, "M", -0.20)
        self.assertAlmostEqual(sum(stocks.values()), before, places=12)
        self.assertLess(applied, 0.0)

    def test_drag_is_clamped_not_overflowing(self):
        stocks = {"A": 0.95, "M": 0.10, "B": 0.50}
        stocks, applied, unapplied = drag(stocks, "A", 0.50)
        self.assertLess(applied, 0.50)
        self.assertGreater(unapplied, 0.0)
        self.assertLessEqual(stocks["A"], STOCK_MAX + 1e-12)

    def test_unknown_holon_is_rejected(self):
        with self.assertRaises(KeyError):
            drag({"A": 0.3, "M": 0.5, "B": 0.3}, "Z", 0.1)


class EvaluationTests(unittest.TestCase):
    def test_report_shape_and_consistency(self):
        for key in PRESETS:
            report = evaluate_triad_physics(get_preset(key))
            self.assertEqual(set(report["scores"]), {"A", "M", "B"})
            self.assertEqual(report["safe"], report["cbf"]["safe"])
            self.assertAlmostEqual(report["cbf_hx"], report["cbf"]["h"], places=9)
            self.assertLessEqual(abs(report["torque_display_deg"]), 18.0)
            self.assertAlmostEqual(
                report["harmony"],
                (report["scores"]["A"] + report["scores"]["B"]) / 2.0,
                places=6,
            )
            for name in ("stock", "crown", "wall", "affect", "base", "wazn"):
                self.assertIn(name, report["slot_vectors"]["A"])

    def test_unsafe_preset_reports_a_witness(self):
        report = evaluate_triad_physics(get_preset("neighborhood"))
        self.assertFalse(report["safe"])
        self.assertIsNotNone(report["cbf"]["witness"])

    def test_dissonance_detects_a_lying_face(self):
        triad = get_preset("neighborhood")
        strained = triad.holons["A"].model_copy(
            update={"affect": "thriving", "stock": 0.10}
        )
        self.assertIsNotNone(expressive_dissonance(strained, triad.wazn))
        healthy = triad.holons["M"].model_copy(
            update={"affect": "calm", "stock": 0.95}
        )
        self.assertIsNone(expressive_dissonance(healthy, triad.wazn))


class ValidationTests(unittest.TestCase):
    def test_unknown_radical_is_rejected(self):
        from backend.glyphlang.radical_grammar import Holon

        with self.assertRaises(Exception):
            Holon(
                id="A",
                title="x",
                color="#ffffff",
                subject="x",
                crown="not_a_radical",
                wall="smooth",
                affect="calm",
                base="fulcrum",
                stock=0.5,
                organs=[],
                micro=["1 unit"],
            )

    def test_stock_outside_bounds_is_rejected(self):
        from backend.glyphlang.radical_grammar import Holon

        with self.assertRaises(Exception):
            Holon(
                id="A",
                title="x",
                color="#ffffff",
                subject="x",
                crown="sun_rain",
                wall="smooth",
                affect="calm",
                base="fulcrum",
                stock=1.40,
                organs=[],
                micro=["1 unit"],
            )

    def test_organ_without_a_threshold_is_rejected(self):
        from backend.glyphlang.radical_grammar import Organ

        with self.assertRaises(Exception):
            Organ(icon="x", name="no numbers here", rule="be nice", value=0.5)

    def test_validate_flags_a_hollow_leaf(self):
        triad = get_preset("neighborhood")
        self.assertEqual(validate_triad(triad), [])
        hollow = triad.holons["B"].model_copy(
            update={"organs": [], "micro": [], "children": None}
        )
        broken = triad.model_copy(
            update={"holons": {**triad.holons, "B": hollow}}
        )
        issues = validate_triad(broken)
        self.assertTrue(any("leaf" in issue for issue in issues), issues)


if __name__ == "__main__":
    unittest.main()
