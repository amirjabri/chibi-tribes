"""ZPD adaptation, demurrage and the four-line directive (Sprint 2 gate 3).

``test_cognitive_planner_delayed_transfer_and_demurrage`` proves hint rung 3
earns ``+0.01`` while unassisted / transfer wins earn ``+0.08..+0.14``, that
session demurrage decays tactic weights toward ``0.50``, that the JEPA grace
valve shrinks the line budget, and that ``to_four_line_directive()`` is always
exactly four non-empty lines.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.harness.charter import CharterViolation  # noqa: E402
from edu_commons.cognitive_planner import (  # noqa: E402
    ASSISTED_HEAVY_DELTA,
    ASSISTED_LIGHT_DELTA,
    LearningOutcome,
    apply_session_demurrage,
    plan_next_turn,
    record_learning_outcome,
)
from edu_commons.manifest_schema import load_manifest  # noqa: E402
from edu_commons.profile_store import (  # noqa: E402
    PRIMITIVES,
    PacingPriors,
    TransferSeed,
    default_profile,
)

NOMINAL = {"reserves": 0.60, "heat": 0.30, "posture": "NOMINAL"}


class CognitivePlannerTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()

    def test_cognitive_planner_delayed_transfer_and_demurrage(self):
        profile = default_profile("student-001")
        for name in PRIMITIVES:
            profile.primitives[name].mastery = 0.50
        profile.primitives["causal_prediction"].mastery = 0.70
        profile.primitives["causal_prediction"].uncertainty = 0.25
        profile.primitives["causal_prediction"].last_transfer_sessions_ago = 4

        # -- 1. assisted passes are weak and never reset the transfer clock ---
        heavy = record_learning_outcome(
            profile,
            LearningOutcome(
                "causal_prediction",
                "assisted_pass",
                assisted_rung=3,
                tactic="scaffold_blanks",
            ),
        )
        self.assertEqual(heavy.delta, ASSISTED_HEAVY_DELTA)
        self.assertEqual(heavy.delta, 0.01)
        self.assertTrue(heavy.assisted)
        self.assertFalse(heavy.transfer_clock_reset)
        self.assertAlmostEqual(heavy.mastery, 0.71)
        self.assertEqual(profile.primitives["causal_prediction"].last_transfer_sessions_ago, 4)
        self.assertAlmostEqual(profile.primitives["causal_prediction"].uncertainty, 0.25)

        light = record_learning_outcome(
            profile, LearningOutcome("causal_prediction", "assisted_pass", assisted_rung=2)
        )
        self.assertEqual(light.delta, ASSISTED_LIGHT_DELTA)
        self.assertEqual(light.delta, 0.03)
        self.assertTrue(light.assisted)
        self.assertFalse(light.transfer_clock_reset)
        self.assertEqual(profile.primitives["causal_prediction"].last_transfer_sessions_ago, 4)

        # -- 2. unassisted wins are strong, shrink uncertainty, reset the clock
        win = record_learning_outcome(
            profile,
            LearningOutcome(
                "causal_prediction", "unassisted_pass", tactic="bridge_symbolic_first"
            ),
        )
        self.assertEqual(win.delta, 0.08)
        self.assertFalse(win.assisted)
        self.assertTrue(win.transfer_clock_reset)
        self.assertEqual(profile.primitives["causal_prediction"].last_transfer_sessions_ago, 0)
        self.assertLess(win.uncertainty, 0.25)
        self.assertAlmostEqual(profile.tactic_weights["bridge_symbolic_first"], 0.55)

        strong = {
            "counterexample_repair": record_learning_outcome(
                profile, LearningOutcome("constraint_logic", "counterexample_repair")
            ).delta,
            "trickster_diagnosis": record_learning_outcome(
                profile, LearningOutcome("spatial_pattern", "trickster_diagnosis")
            ).delta,
            "transfer_completed": record_learning_outcome(
                profile, LearningOutcome("error_recovery", "transfer_completed")
            ).delta,
        }
        self.assertEqual(
            strong,
            {
                "counterexample_repair": 0.10,
                "trickster_diagnosis": 0.10,
                "transfer_completed": 0.14,
            },
        )
        for delta in strong.values():
            self.assertGreaterEqual(delta, 0.08)
            self.assertLessEqual(delta, 0.14)

        failed = record_learning_outcome(
            profile, LearningOutcome("causal_prediction", "failed_attempt")
        )
        self.assertEqual(failed.delta, -0.02)
        self.assertFalse(failed.transfer_clock_reset)

        # mastery saturates at 1.0 rather than running past it
        profile.primitives["error_recovery"].mastery = 0.99
        capped = record_learning_outcome(
            profile, LearningOutcome("error_recovery", "transfer_completed")
        )
        self.assertEqual(capped.mastery, 1.0)

        # a completed transfer seed is consumed
        profile.pending_transfer_seeds.append(
            TransferSeed("seed-1", "causal_prediction", "pyxel", "sympy", due_after_sessions=2)
        )
        consumed = record_learning_outcome(
            profile,
            LearningOutcome("causal_prediction", "transfer_completed", seed_id="seed-1"),
        )
        self.assertEqual(consumed.seed_consumed, "seed-1")
        self.assertEqual(profile.pending_transfer_seeds, [])

        # an assisted pass without a rung never constructs
        with self.assertRaises(CharterViolation):
            LearningOutcome("causal_prediction", "assisted_pass", assisted_rung=0)
        with self.assertRaises(CharterViolation):
            LearningOutcome("causal_prediction", "not_a_kind")

        # -- 3. session demurrage decays tactic memory toward neutral ---------
        decay = default_profile("student-002")
        decay.tactic_weights["bridge_spatial_first"] = 0.90
        decay.tactic_weights["scaffold_socratic"] = 0.20
        for name in PRIMITIVES:
            decay.primitives[name].last_transfer_sessions_ago = 1
            decay.primitives[name].uncertainty = 0.25
        decay.pending_transfer_seeds.append(
            TransferSeed("seed-2", "constraint_logic", "pyxel", "sympy", due_after_sessions=1)
        )

        apply_session_demurrage(decay, self.manifest)
        factor = self.manifest.tunable_charter.demurrage_decay_factor
        self.assertAlmostEqual(factor, 0.85)
        self.assertAlmostEqual(
            decay.tactic_weights["bridge_spatial_first"], 0.5 + factor * (0.90 - 0.5)
        )
        self.assertAlmostEqual(
            decay.tactic_weights["scaffold_socratic"], 0.5 + factor * (0.20 - 0.5)
        )
        self.assertAlmostEqual(decay.tactic_weights["scaffold_blanks"], 0.5)
        # staleness increments, and two sessions without a win widens uncertainty
        self.assertEqual(decay.primitives["causal_prediction"].last_transfer_sessions_ago, 2)
        self.assertAlmostEqual(decay.primitives["causal_prediction"].uncertainty, 0.28)
        # pending seeds count down one session at a time
        self.assertEqual(decay.pending_transfer_seeds[0].due_after_sessions, 0)
        self.assertTrue(decay.pending_transfer_seeds[0].is_due)

        apply_session_demurrage(decay, self.manifest)
        self.assertAlmostEqual(decay.primitives["causal_prediction"].uncertainty, 0.31)

        # -- 4. the JEPA grace valve shrinks the line budget -------------------
        planner_profile = default_profile("student-003")
        planner_profile.primitives["symbolic_abstraction"].mastery = 0.72
        normal = plan_next_turn(
            planner_profile, self.manifest, NOMINAL, advisory_warning=False, seed=0
        )
        self.assertEqual(normal.primitive, "symbolic_abstraction")
        self.assertFalse(normal.grace_valve_prompt)
        self.assertEqual(normal.max_code_lines, 12)
        self.assertNotIn("grace_valve=true", normal.to_four_line_directive())
        self.assertAlmostEqual(normal.mastery, 0.72)

        grace = plan_next_turn(
            planner_profile, self.manifest, NOMINAL, advisory_warning=True, seed=0
        )
        self.assertTrue(grace.grace_valve_prompt)
        self.assertEqual(grace.max_code_lines, max(6, normal.max_code_lines - 4))
        self.assertLess(grace.max_code_lines, normal.max_code_lines)
        self.assertIn("grace_valve=true", grace.to_four_line_directive())

        # a six-line prior cannot be pushed below the six-line floor
        tight_profile = default_profile("student-004")
        tight_profile.pacing_priors = PacingPriors(
            optimal_chunk_lines=6,
            fallow_enter_reserves=0.30,
            fallow_release_reserves=0.72,
        )
        tight_profile.primitives["symbolic_abstraction"].mastery = 0.72
        tight = plan_next_turn(
            tight_profile, self.manifest, NOMINAL, advisory_warning=True, seed=0
        )
        self.assertEqual(tight.max_code_lines, 6)
        self.assertTrue(tight.grace_valve_prompt)

        # the FALLOW_LOCK posture opens the grace valve even without the flag
        locked = plan_next_turn(
            planner_profile,
            self.manifest,
            {"reserves": 0.25, "heat": 0.80, "posture": "FALLOW_LOCK"},
            advisory_warning=False,
            seed=0,
        )
        self.assertTrue(locked.grace_valve_prompt)
        self.assertEqual(locked.posture, "FALLOW_LOCK")
        self.assertEqual(locked.max_code_lines, 8)

        # -- 5. to_four_line_directive() is always exactly four non-empty lines
        for seed in range(12):
            for warning in (False, True):
                with self.subTest(seed=seed, warning=warning):
                    rx = plan_next_turn(
                        planner_profile,
                        self.manifest,
                        NOMINAL,
                        advisory_warning=warning,
                        seed=seed,
                    )
                    lines = rx.to_four_line_directive().splitlines()
                    self.assertEqual(len(lines), 4)
                    self.assertTrue(all(line.strip() for line in lines))
                    self.assertTrue(lines[0].startswith("TARGET: "))
                    self.assertTrue(lines[1].startswith("STRATEGY: "))
                    self.assertTrue(lines[2].startswith("BUDGET: "))
                    self.assertTrue(lines[3].startswith("CHECK: "))
                    self.assertIn("bridge=", lines[1])
                    self.assertIn("scaffold=", lines[1])
                    self.assertIn("max_code_lines=", lines[2])
                    # same inputs, same directive and same digest
                    again = plan_next_turn(
                        planner_profile,
                        self.manifest,
                        NOMINAL,
                        advisory_warning=warning,
                        seed=seed,
                    )
                    self.assertEqual(
                        rx.to_four_line_directive(), again.to_four_line_directive()
                    )
                    self.assertEqual(rx.digest(), again.digest())
                    self.assertEqual(len(rx.digest()), 64)

        # -- 6. a due transfer seed wins; a future one does not -----------------
        seeded = default_profile("student-005")
        seeded.primitives["causal_prediction"].mastery = 0.725  # dead centre of the band
        seeded.pending_transfer_seeds.append(
            TransferSeed("seed-due", "error_recovery", "pyxel", "sympy", due_after_sessions=0)
        )
        due = plan_next_turn(seeded, self.manifest, NOMINAL, seed=0)
        self.assertEqual(due.primitive, "error_recovery")
        self.assertEqual(due.seed_id, "seed-due")
        self.assertIn("seed=seed-due", due.to_four_line_directive().splitlines()[0])
        self.assertIn("pyxel", due.check_question)
        self.assertIn("sympy", due.check_question)

        seeded.pending_transfer_seeds = [
            TransferSeed("seed-later", "error_recovery", "pyxel", "sympy", due_after_sessions=2)
        ]
        band = plan_next_turn(seeded, self.manifest, NOMINAL, seed=0)
        self.assertEqual(band.primitive, "causal_prediction")
        self.assertIsNone(band.seed_id)
        self.assertIn("seed=none", band.to_four_line_directive().splitlines()[0])

        # -- 7. the bandit is seeded and does explore -------------------------
        seen = set()
        for seed in range(40):
            rx = plan_next_turn(planner_profile, self.manifest, NOMINAL, seed=seed)
            seen.add((rx.bridge, rx.scaffold))
            repeat = plan_next_turn(planner_profile, self.manifest, NOMINAL, seed=seed)
            self.assertEqual((rx.bridge, rx.scaffold), (repeat.bridge, repeat.scaffold))
        self.assertGreater(len(seen), 1, "the seeded bandit never explored in 40 seeds")

        # a KIPU reducer is accepted directly as the vitals source
        from edu_commons.edu_kipu_reducer import reducer_from_manifest

        reducer = reducer_from_manifest(self.manifest)
        via_reducer = plan_next_turn(planner_profile, self.manifest, reducer, seed=0)
        self.assertEqual(via_reducer.posture, "NOMINAL")
        self.assertAlmostEqual(via_reducer.reserves, 0.5)
        self.assertAlmostEqual(via_reducer.heat, 0.5)
        with self.assertRaises(CharterViolation):
            plan_next_turn(planner_profile, self.manifest, "not-a-kipu-state", seed=0)
        with self.assertRaises(CharterViolation):
            plan_next_turn(planner_profile, self.manifest, NOMINAL, seed="0")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
