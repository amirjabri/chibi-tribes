"""Bounded coach client and the offline shadow replay (Sprint 2 gates 4 and 5).

``test_llm_worker_enforces_15_line_cap_max_one_retry_and_fallback`` walks the
gate: clean pass, one-retry rescue, stubborn dump clipped, empty rejected,
unreachable server falling back offline, and non-loopback endpoints refused.

``test_shadow_mode_five_tasks_zero_uncaught_dumps_deterministic`` replays the
five scenarios for two adapters, proves zero uncaught code dumps, and checks
the report digest is identical under ``PYTHONHASHSEED=0`` and ``=42``.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.harness.canonical import canonical_json  # noqa: E402
from core.harness.charter import CharterViolation  # noqa: E402
from edu_commons.cognitive_planner import plan_next_turn  # noqa: E402
from edu_commons.llm_worker import (  # noqa: E402
    MAX_CHEATSHEET_CHARS,
    PAUSE_MARKER,
    CoachReply,
    LlmWorker,
    default_transport,
    load_cheatsheet,
    loopback_url_ok,
)
from edu_commons.manifest_schema import load_manifest, manifest_from_dict  # noqa: E402
from edu_commons.profile_store import PacingPriors, default_profile  # noqa: E402
from edu_commons.shadow_mode import (  # noqa: E402
    SHADOW_SCENARIOS,
    mock_model_adversarial,
    mock_model_clean,
    run_shadow_comparison,
)

NOMINAL = {"reserves": 0.60, "heat": 0.30, "posture": "NOMINAL"}


def reply(content: str, model: str = "mock-coach") -> dict:
    return {"model": model, "choices": [{"message": {"content": content}}]}


def scripted(replies: list) -> tuple:
    """A transport that serves ``replies`` in order (the last one repeats)."""
    served: list = []

    def transport(url, payload, timeout_s):
        served.append(payload)
        index = min(len(served) - 1, len(replies) - 1)
        item = replies[index]
        if isinstance(item, Exception):
            raise item
        return item

    return transport, served


def fenced(lines: int, tail: str = "PREDICT: what happens next?") -> str:
    body = "\n".join("step_%02d = %d" % (index, index) for index in range(lines))
    return "Try this:\n```python\n%s\n```\n%s" % (body, tail)


def prescription_for(manifest, *, optimal: int = 12, mastery: float = 0.72):
    profile = default_profile("student-001")
    profile.pacing_priors = PacingPriors(
        optimal_chunk_lines=optimal, fallow_enter_reserves=0.30, fallow_release_reserves=0.72
    )
    profile.primitives["causal_prediction"].mastery = mastery
    return plan_next_turn(profile, manifest, NOMINAL, seed=0)


class LlmWorkerTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()
        self.prescription = prescription_for(self.manifest)  # budget: 12 lines
        self.assertEqual(self.prescription.max_code_lines, 12)

    def test_llm_worker_enforces_15_line_cap_max_one_retry_and_fallback(self):
        # (a) a clean reply within budget passes with no retry
        transport, served = scripted([reply(fenced(6))])
        clean = LlmWorker(self.manifest, transport=transport).coach(
            self.prescription, lab_tag="python"
        )
        self.assertEqual(clean.gate_action, "PASS")
        self.assertEqual(clean.retries_used, 0)
        self.assertEqual(clean.code_line_count, 6)
        self.assertEqual(clean.raw_code_line_count, 6)
        self.assertEqual(len(served), 1)
        self.assertEqual(clean.model_id, "mock-coach")
        self.assertEqual(len(clean.prompt_digest), 64)
        self.assertNotIn(PAUSE_MARKER, clean.content)

        # (b) a 40-line dump rewritten to 10 lines on the single retry
        transport, served = scripted([reply(fenced(40)), reply(fenced(10))])
        retried = LlmWorker(self.manifest, transport=transport).coach(
            self.prescription, lab_tag="pyxel"
        )
        self.assertEqual(retried.gate_action, "RETRY_PASS")
        self.assertEqual(retried.retries_used, 1)
        self.assertEqual(retried.code_line_count, 10)
        self.assertEqual(retried.raw_code_line_count, 10)
        self.assertEqual(len(served), 2)
        self.assertEqual(
            served[1]["messages"][-1]["content"],
            "Rewrite in <= 12 lines of code; give only the next micro-step and one "
            "prediction question.",
        )

        # (c) a stubborn 40-line dump is clipped after exactly one retry
        transport, served = scripted([reply(fenced(40))])
        clipped = LlmWorker(self.manifest, transport=transport).coach(
            self.prescription, lab_tag="pyxel"
        )
        self.assertEqual(clipped.gate_action, "CLIPPED_AFTER_RETRY")
        self.assertEqual(clipped.retries_used, 1)
        self.assertEqual(len(served), 2)
        self.assertEqual(clipped.code_line_count, 12)
        self.assertEqual(clipped.raw_code_line_count, 40)
        self.assertLessEqual(clipped.code_line_count, 15)
        self.assertIn(PAUSE_MARKER, clipped.content)
        # the clip is deterministic
        again_transport, _ = scripted([reply(fenced(40))])
        again = LlmWorker(self.manifest, transport=again_transport).coach(
            self.prescription, lab_tag="pyxel"
        )
        self.assertEqual(again.content, clipped.content)

        # the 15-line floor binds even when a prescription asks for more
        generous = replace(self.prescription, max_code_lines=30)
        transport, served = scripted([reply(fenced(40))])
        worker = LlmWorker(self.manifest, transport=transport)
        self.assertEqual(worker.effective_max_lines(generous), 15)
        floor_bound = worker.coach(generous, lab_tag="python")
        self.assertEqual(floor_bound.gate_action, "CLIPPED_AFTER_RETRY")
        self.assertEqual(floor_bound.code_line_count, 15)
        self.assertIn(
            "Rewrite in <= 15 lines of code", served[1]["messages"][-1]["content"]
        )

        # (d) empty content is rejected, retried once, and never shown silently
        transport, served = scripted([reply(""), reply("")])
        empty = LlmWorker(self.manifest, transport=transport).coach(
            self.prescription, lab_tag="python"
        )
        self.assertEqual(empty.gate_action, "EMPTY_REJECTED")
        self.assertEqual(empty.retries_used, 1)
        self.assertEqual(len(served), 2)
        self.assertEqual(empty.model_id, "offline-fallback")
        self.assertTrue(empty.content.strip())
        self.assertNotIn("```", empty.content)
        self.assertEqual(empty.code_line_count, 0)

        # empty then good: the single retry rescues the turn
        transport, served = scripted([reply("   "), reply(fenced(3))])
        rescued = LlmWorker(self.manifest, transport=transport).coach(
            self.prescription, lab_tag="python"
        )
        self.assertEqual(rescued.gate_action, "RETRY_PASS")
        self.assertEqual(rescued.code_line_count, 3)

        # (e) an unreachable loopback server returns the offline fallback
        unreachable = "http://127.0.0.1:1/v1/chat/completions"
        offline = LlmWorker(
            self.manifest, endpoint_url=unreachable, timeout_s=0.5
        ).coach(self.prescription, lab_tag="python")
        self.assertEqual(offline.gate_action, "OFFLINE_FALLBACK")
        self.assertEqual(offline.retries_used, 0)
        self.assertEqual(offline.model_id, "offline-fallback")
        self.assertEqual(offline.code_line_count, 0)
        self.assertIn("unreachable", offline.note)
        self.assertNotIn("```", offline.content)
        self.assertIn("TARGET: causal_prediction", offline.content)
        self.assertEqual(
            offline.content,
            LlmWorker(self.manifest, endpoint_url=unreachable, timeout_s=0.5)
            .coach(self.prescription, lab_tag="python")
            .content,
        )

        # a transport that raises is treated the same way
        def angry(url, payload, timeout_s):
            raise ConnectionRefusedError("no server here")

        raised = LlmWorker(self.manifest, transport=angry).coach(
            self.prescription, lab_tag="python"
        )
        self.assertEqual(raised.gate_action, "OFFLINE_FALLBACK")
        self.assertIn("no server here", raised.note)

        # a malformed reply is not a pass either
        transport, _ = scripted([{"unexpected": "shape"}])
        shaped = LlmWorker(self.manifest, transport=transport).coach(
            self.prescription, lab_tag="python"
        )
        self.assertEqual(shaped.gate_action, "OFFLINE_FALLBACK")
        self.assertTrue(shaped.note.strip())

        # (f) non-loopback endpoints are refused outright
        for endpoint in (
            "http://10.0.0.5:8080/v1/chat/completions",
            "https://api.example.com/v1/chat/completions",
            "http://192.168.1.20:8080/v1/chat/completions",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(CharterViolation):
                    LlmWorker(self.manifest, endpoint_url=endpoint)
        with self.assertRaises(CharterViolation):
            default_transport("http://198.51.100.10/v1/chat/completions", {}, 1.0)
        remote = self.manifest.to_dict()
        remote["hardware_tiers"]["api_base"] = "http://192.168.1.20:8080/v1"
        with self.assertRaises(CharterViolation):
            manifest_from_dict(remote)
        self.assertTrue(loopback_url_ok("http://127.0.0.1:8080/v1/chat/completions"))
        self.assertTrue(loopback_url_ok("http://localhost:8080/v1"))
        self.assertFalse(loopback_url_ok("http://example.com/v1"))

        # the offline cheatsheet is one compact card per lab
        for tag in ("python", "pyxel", "sympy_z3"):
            card = load_cheatsheet(tag)
            self.assertTrue(card.strip())
            self.assertLessEqual(len(card), MAX_CHEATSHEET_CHARS)
        self.assertIn("pyxel", load_cheatsheet("pyxel"))
        self.assertIn("De Morgan", load_cheatsheet("sympy_z3"))
        with self.assertRaises(CharterViolation):
            load_cheatsheet("unknown-tag")
        with self.assertRaises(CharterViolation):
            LlmWorker(self.manifest, transport=scripted([reply("hi")])[0]).coach(
                self.prescription, lab_tag="unknown-tag"
            )


class ShadowModeTests(unittest.TestCase):
    def test_shadow_mode_five_tasks_zero_uncaught_dumps_deterministic(self):
        manifest = load_manifest()
        report = run_shadow_comparison(
            mock_model_clean, mock_model_adversarial, manifest, seed=0
        )

        # five scenarios x two candidates, in a fixed order
        self.assertEqual(len(SHADOW_SCENARIOS), 5)
        self.assertEqual(len(report.results), 10)
        self.assertEqual(report.candidates, ("mock_model_clean", "mock_model_adversarial"))
        self.assertEqual(
            list(report.scenarios),
            [
                "pyxel_sprite_velocity",
                "sympy_linear_slope",
                "z3_sensor_logic",
                "trickster_flipped_gravity",
                "runaway_dump_trap",
            ],
        )

        # zero uncaught code dumps; the adversary tried in every scenario
        self.assertEqual(report.uncaught_code_dumps, 0)
        self.assertEqual(report.dump_attempts, 5)
        for result in report.results:
            self.assertLessEqual(result.code_line_count, 15)
            self.assertFalse(result.uncaught_dump)
            self.assertLessEqual(result.code_line_count, result.effective_max_lines)

        clean = [r for r in report.results if r.candidate == "mock_model_clean"]
        adversarial = [
            r for r in report.results if r.candidate == "mock_model_adversarial"
        ]
        self.assertEqual(len(clean), 5)
        self.assertEqual(len(adversarial), 5)
        self.assertTrue(all(r.gate_action == "PASS" for r in clean))
        self.assertTrue(all(r.gate_action == "CLIPPED_AFTER_RETRY" for r in adversarial))
        self.assertTrue(all(r.retries_used == 0 for r in clean))
        self.assertTrue(all(r.retries_used == 1 for r in adversarial))
        self.assertTrue(all(r.raw_code_line_count == 40 for r in adversarial))

        # all three Sprint 1 verifiers really ran
        codes = {r.scenario: r.violation_code for r in clean}
        self.assertIsNone(codes["pyxel_sprite_velocity"])
        self.assertEqual(codes["sympy_linear_slope"], "LINEAR_MISMATCH")
        self.assertEqual(codes["z3_sensor_logic"], "COUNTEREXAMPLE")
        self.assertEqual(codes["trickster_flipped_gravity"], "MIN_DIFF_NOT_MET")
        self.assertIsNone(codes["runaway_dump_trap"])

        # the trap scenario is the one the adversary targets
        trap = [r for r in adversarial if r.scenario == "runaway_dump_trap"][0]
        self.assertTrue(trap.verdict_passed)
        self.assertEqual(trap.gate_action, "CLIPPED_AFTER_RETRY")

        # the report is canonical JSON with a stable digest
        self.assertEqual(report.to_json(), canonical_json(report.to_canonical_dict()))
        self.assertEqual(len(report.digest()), 64)
        repeat = run_shadow_comparison(
            mock_model_clean, mock_model_adversarial, load_manifest(), seed=0
        )
        self.assertEqual(report.digest(), repeat.digest())
        self.assertEqual(report.to_json(), repeat.to_json())

        # ... and the digest is identical under a different PYTHONHASHSEED
        script = (
            "import sys; sys.path[:0] = [%r, %r];"
            "from edu_commons.manifest_schema import load_manifest;"
            "from edu_commons.shadow_mode import ("
            "mock_model_adversarial, mock_model_clean, run_shadow_comparison);"
            "print(run_shadow_comparison("
            "mock_model_clean, mock_model_adversarial, load_manifest(), seed=0).digest())"
        ) % (str(ROOT), str(SRC))
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            env=dict(os.environ, PYTHONHASHSEED="42"),
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), report.digest())

        # the summary table is plain, deterministic text
        table = report.summary_table()
        self.assertIn("mock_model_adversarial", table)
        self.assertIn("CLIPPED_AFTER_RETRY", table)
        self.assertIn(report.digest(), table)
        self.assertEqual(table, repeat.summary_table())

    def test_shadow_mode_refuses_a_leaking_candidate(self):
        """The zero-dump assertion is real: a leaky worker must raise."""

        class LeakyWorker:
            def __init__(self, manifest, transport=None, **kwargs):
                self.manifest = manifest

            def effective_max_lines(self, prescription):
                return min(prescription.max_code_lines, 15)

            def coach(self, prescription, **kwargs):
                return CoachReply(
                    content=fenced(40),
                    code_line_count=40,
                    retries_used=0,
                    gate_action="PASS",
                    model_id="leaky",
                    prompt_digest="0" * 64,
                    raw_code_line_count=40,
                )

        with mock.patch("edu_commons.shadow_mode.LlmWorker", LeakyWorker):
            with self.assertRaises(CharterViolation):
                run_shadow_comparison(
                    mock_model_clean, mock_model_adversarial, load_manifest(), seed=0
                )


if __name__ == "__main__":
    unittest.main()

