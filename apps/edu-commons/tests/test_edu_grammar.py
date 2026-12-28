"""The Tier 2 PRIMM machine (gate 4).

``test_edu_grammar_enforces_primm_and_fallow`` proves three invariants that are
enforced in ``core/``, not in a prompt: ``PLAN`` needs two recorded interview
choices, ``VERIFY`` is blocked until a non-empty prediction exists, and
``FALLOW_LOCK`` latches and releases strictly across the two-threshold
deadband (releasing only when reserves *and* heat are both satisfied).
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

from core.harness.canonical import canonical_json, canonical_sha256  # noqa: E402
from core.harness.charter import CharterViolation  # noqa: E402
from core.harness.edu_grammar_ext import (  # noqa: E402
    ALLOWED_TRANSITIONS,
    MIN_INTERVIEW_CHOICES,
    FallowThresholds,
    PrimSession,
    PrimState,
    TransitionBlocked,
)


class PrimmGrammarTests(unittest.TestCase):
    def test_edu_grammar_enforces_primm_and_fallow(self):
        session = PrimSession()
        self.assertIs(session.state, PrimState.INTERVIEW)

        # -- INTERVIEW -> PLAN needs two recorded choices -------------------
        self.assertEqual(MIN_INTERVIEW_CHOICES, 2)
        with self.assertRaises(TransitionBlocked):
            session.request_plan()
        session.record_choice("route", "solar first")
        with self.assertRaises(TransitionBlocked):
            session.request_plan()
        with self.assertRaises(TransitionBlocked):
            session.record_choice("   ")
        self.assertIs(session.record_choice("budget"), PrimState.INTERVIEW)
        self.assertIs(session.request_plan(), PrimState.PLAN)
        with self.assertRaises(TransitionBlocked):
            session.request_plan()  # INTERVIEW -> PLAN only once

        # -- VERIFY is blocked until a prediction is recorded --------------
        self.assertIs(session.offer_step("slope-1"), PrimState.STEP_OFFER)
        with self.assertRaises(TransitionBlocked):
            session.enter_verify()
        with self.assertRaises(TransitionBlocked):
            session.record_prediction("   ")
        self.assertIs(session.state, PrimState.STEP_OFFER)
        self.assertIs(session.record_prediction("the line rises by 2"), PrimState.PREDICT)
        self.assertIs(session.enter_verify(), PrimState.VERIFY)

        # -- a failed verify escalates hints and keeps the error trace ------
        self.assertIs(
            session.submit_verification(False, "off by one"), PrimState.HINT_ESCALATE
        )
        self.assertEqual(len(session.errors), 1)
        self.assertEqual(session.errors[0]["error"], "off by one")
        self.assertEqual(session.errors[0]["prediction"], "the line rises by 2")
        self.assertEqual(session.hint_rung, 1)
        self.assertIs(session.request_hint(), PrimState.HINT_ESCALATE)
        self.assertIs(session.request_hint(), PrimState.HINT_ESCALATE)
        self.assertEqual(session.hint_rung, 3)
        with self.assertRaises(TransitionBlocked):
            session.request_hint()  # ladder exhausted at max_hint_rung

        # -- a passing verify lands back on STEP_OFFER ---------------------
        self.assertIs(session.record_prediction("the line rises by 2"), PrimState.PREDICT)
        self.assertIs(session.enter_verify(), PrimState.VERIFY)
        self.assertIs(session.submit_verification(True), PrimState.STEP_OFFER)
        self.assertEqual(session.steps_completed, 1)

        # -- two passing steps in a row flip the trickster -----------------
        self.assertIs(session.offer_step("slope-2"), PrimState.STEP_OFFER)
        self.assertIs(session.record_prediction("steeper"), PrimState.PREDICT)
        self.assertIs(session.enter_verify(), PrimState.VERIFY)
        self.assertIs(session.submit_verification(True), PrimState.STEP_OFFER)
        self.assertEqual(session.steps_since_trickster, 2)
        self.assertIs(session.offer_step("slope-3"), PrimState.STEP_OFFER)
        self.assertIs(session.record_prediction("steeper still"), PrimState.PREDICT)
        self.assertIs(session.enter_verify(), PrimState.VERIFY)
        self.assertIs(
            session.submit_verification(False, "sign flip"), PrimState.TRICKSTER_FLIP
        )
        self.assertIs(session.offer_step("slope-3"), PrimState.STEP_OFFER)

        # -- DREAM_CONSOLIDATE closes the cycle ----------------------------
        self.assertIs(session.consolidate_dream(), PrimState.DREAM_CONSOLIDATE)
        self.assertEqual(session.dream_cycles, 1)
        self.assertIs(session.begin_new_cycle(), PrimState.INTERVIEW)
        self.assertEqual(session.choices, [])

        # Every edge actually taken is in the declared transition table.
        for source, target in session.transition_log:
            self.assertIn(PrimState(target), ALLOWED_TRANSITIONS[PrimState(source)])

    def test_fallow_lock_latches_preempts_and_releases_across_the_deadband(self):
        self.assertEqual(
            ALLOWED_TRANSITIONS[PrimState.INTERVIEW],
            frozenset({PrimState.PLAN}),
            "INTERVIEW must stay exempt from FALLOW_LOCK",
        )
        session = PrimSession()

        # Drain and heat while onboarding: INTERVIEW is exempt, so no latch.
        while not session.fallow_should_enter:
            session.update_vitals(reserves=0.30, heat=0.90)
        self.assertIs(session.state, PrimState.INTERVIEW)
        self.assertFalse(session.fallow_locked)

        # PLAN unlocks; the next STEP_OFFER is preempted by FALLOW_LOCK.
        session.record_choice("route")
        session.record_choice("budget")
        self.assertIs(session.request_plan(), PrimState.PLAN)
        self.assertIs(session.offer_step("slope-1"), PrimState.FALLOW_LOCK)
        self.assertTrue(session.fallow_locked)
        with self.assertRaises(TransitionBlocked):
            session.offer_step("slope-2")  # nothing is offered while locked
        with self.assertRaises(TransitionBlocked):
            session.record_prediction("guess")

        # Cool down into the deadband: 0.35 < heat < 0.75 -> lock holds.
        for _ in range(4):
            session.update_vitals(reserves=0.40, heat=0.30)
        self.assertLessEqual(session.heat, session.thresholds.release_heat)
        self.assertLess(session.reserves, session.thresholds.release_reserves)
        self.assertIs(session.state, PrimState.FALLOW_LOCK)
        with self.assertRaises(TransitionBlocked):
            session.release_fallow()  # heat is fine, reserves are not

        # Refill reserves but let heat climb back: still locked (needs both).
        for _ in range(4):
            session.update_vitals(reserves=0.80, heat=0.50)
        self.assertGreaterEqual(session.reserves, session.thresholds.release_reserves)
        self.assertGreater(session.heat, session.thresholds.release_heat)
        self.assertIs(session.state, PrimState.FALLOW_LOCK)

        # Cool the last band off: both conditions hold, release to PLAN.
        self.assertIs(session.update_vitals(reserves=0.80, heat=0.30), PrimState.PLAN)
        self.assertFalse(session.fallow_locked)
        self.assertIs(session.offer_step("slope-1"), PrimState.STEP_OFFER)

    def test_thresholds_and_canonical_state_are_guarded(self):
        with self.assertRaises(CharterViolation):
            FallowThresholds(enter_reserves=0.80, release_reserves=0.50)
        with self.assertRaises(CharterViolation):
            FallowThresholds(enter_heat=0.30, release_heat=0.60)
        with self.assertRaises(CharterViolation):
            FallowThresholds(enter_reserves=0.30, release_reserves=0.72, enter_heat=1.5)
        with self.assertRaises(CharterViolation):
            PrimSession(preserve_error_traces=False)
        with self.assertRaises(CharterViolation):
            PrimSession(max_hint_rung=0)

        def play() -> PrimSession:
            session = PrimSession()
            session.record_choice("route")
            session.record_choice("budget")
            session.request_plan()
            session.offer_step("slope-1")
            session.record_prediction("twice as steep")
            session.enter_verify()
            session.submit_verification(False, "not quite")
            return session

        first = play()
        second = play()
        self.assertEqual(first.to_canonical_dict(), second.to_canonical_dict())
        self.assertEqual(first.digest(), second.digest())
        self.assertEqual(first.digest(), canonical_sha256(first.to_canonical_dict()))
        self.assertIsInstance(canonical_json(first.to_canonical_dict()), str)
        self.assertEqual(first.to_canonical_dict()["state"], "HINT_ESCALATE")
        self.assertIsInstance(first.to_canonical_dict()["reserves"], float)

    def test_sprint1_step_offer_cannot_skip_predict_verify(self):
        """Sprint 2 audit: STEP_OFFER -> STEP_OFFER may not advance milestones.

        The self-loop is only a soft re-offer of the *open* milestone; opening a
        new one before PREDICT -> VERIFY completes raises TransitionBlocked.
        Also proves the SymPy grader reaps its child on a pre-ready failure.
        """
        session = PrimSession()
        session.record_choice("route")
        session.record_choice("budget")
        session.request_plan()

        self.assertIs(session.offer_step("slope-1"), PrimState.STEP_OFFER)
        self.assertEqual(session.milestone_index, 1)
        self.assertEqual(session.open_milestone, "slope-1")

        # A same-state re-offer of the open milestone is allowed ...
        self.assertIs(session.offer_step("slope-1"), PrimState.STEP_OFFER)
        self.assertEqual(session.milestone_index, 1, "a soft re-offer must not advance")

        # ... but it cannot be used to open the next one.
        with self.assertRaises(TransitionBlocked):
            session.offer_step("slope-2")
        self.assertEqual(session.milestone_index, 1)
        self.assertEqual(session.open_milestone, "slope-1")

        # Recording PREDICT alone does not open the gate either.
        session.record_prediction("rises by 2")
        with self.assertRaises(TransitionBlocked):
            session.offer_step("slope-2")
        session.enter_verify()
        with self.assertRaises(TransitionBlocked):
            session.offer_step("slope-2")  # still inside VERIFY

        # Only a passed VERIFY clears the open milestone.
        session.submit_verification(True)
        self.assertIsNone(session.open_milestone)
        self.assertIs(session.offer_step("slope-2"), PrimState.STEP_OFFER)
        self.assertEqual(session.milestone_index, 2)

        # A failed verify keeps the milestone open, keeps the hint rung, and
        # only the same milestone may be re-offered.
        session.record_prediction("falls by 1")
        session.enter_verify()
        self.assertIs(session.submit_verification(False, "off by one"), PrimState.HINT_ESCALATE)
        with self.assertRaises(TransitionBlocked):
            session.offer_step("slope-3")
        self.assertIs(session.offer_step("slope-2"), PrimState.STEP_OFFER)
        self.assertEqual(session.milestone_index, 2)
        self.assertEqual(session.hint_rung, 1)
        self.assertEqual(session.open_milestone, "slope-2")

        # -- sympy_grader: no child survives a pre-ready failure -------------
        import multiprocessing
        from unittest import mock

        from edu_commons.verifiers import sympy_grader

        self.assertEqual(multiprocessing.active_children(), [])
        with mock.patch.object(sympy_grader, "STARTUP_TIMEOUT_S", 0.0001):
            starved = sympy_grader.grade_symbolic("x + 1", "x + 1", concept_tag="cleanup")
        self.assertFalse(starved.passed)
        self.assertEqual(starved.violation_code, "TIMEOUT")
        self.assertIn("never became ready", starved.counterexample_or_error or "")
        self.assertEqual(
            multiprocessing.active_children(),
            [],
            "a pre-ready child was left running or unreaped",
        )

        # A normal grade also leaves nothing behind.
        graded = sympy_grader.grade_symbolic("x + 1", "1 + x", concept_tag="cleanup")
        self.assertTrue(graded.passed, graded)
        self.assertEqual(multiprocessing.active_children(), [])


if __name__ == "__main__":
    unittest.main()
