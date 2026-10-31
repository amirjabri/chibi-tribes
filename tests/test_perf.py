"""P8 gates: p95 latency budgets and a keyless test suite.

Run with either runner::

    python -m unittest discover -s tests -v
    python -m pytest tests/test_perf.py -q          # optional, needs pytest

Set ``URP_SKIP_PERF=1`` on a loaded machine: a wall-clock assertion in a plain
unit suite is otherwise flaky, and a flaky gate gets deleted, not fixed.
"""

from __future__ import annotations

import os
import pathlib
import time
import unittest
from unittest import mock

import numpy as np

from backend.glyphlang.cot import compile_trace
from backend.glyphlang.operators import (
    basis,
    catalyst_rotation,
    describe,
    reciprocity_coupling,
    sieve_projector,
    vortex_contraction,
)
from backend.glyphlang.physics_verifier import evaluate_triad_physics
from backend.glyphlang.presets import PRESETS, get_preset

BUDGET_MS = 5.0
SAMPLES = 50
WARMUP = 5
TESTS = pathlib.Path(__file__).resolve().parent


def p95(times):
    ordered = sorted(times)
    index = min(len(ordered) - 1, max(0, int(round(0.95 * len(ordered))) - 1))
    return ordered[index]


def timed(call, samples=SAMPLES, warmup=WARMUP):
    for _ in range(warmup):
        call()
    times = []
    for _ in range(samples):
        started = time.perf_counter()
        call()
        times.append((time.perf_counter() - started) * 1000.0)
    return times


def skip_reason():
    if os.environ.get("URP_SKIP_PERF"):
        return "URP_SKIP_PERF is set"
    return None


@unittest.skipIf(skip_reason() is not None, skip_reason() or "")
class LatencyGateTests(unittest.TestCase):
    def test_compile_trace_p95_is_under_five_milliseconds(self):
        triad = get_preset("neighborhood")
        times = timed(lambda: compile_trace(triad))
        self.assertLessEqual(p95(times), BUDGET_MS, "p95 %.2fms" % p95(times))

    def test_physics_p95_is_under_five_milliseconds(self):
        triads = [get_preset(name) for name in PRESETS]
        times = timed(lambda: [evaluate_triad_physics(t) for t in triads])
        self.assertLessEqual(p95(times), BUDGET_MS, "p95 %.2fms" % p95(times))

    def test_operator_invariants_p95_is_under_five_milliseconds(self):
        times = timed(describe)
        self.assertLessEqual(p95(times), BUDGET_MS, "p95 %.2fms" % p95(times))

    def test_full_40x40_invariant_sweep_stays_in_budget(self):
        frame = basis()
        identity = np.eye(frame.shape[0])

        def sweep():
            assert np.linalg.norm(frame @ frame.T - identity) < 1e-9
            projector = sieve_projector()
            assert np.linalg.norm(projector @ projector - projector) < 1e-9
            rotation = catalyst_rotation()
            assert np.linalg.norm(rotation.T @ rotation - identity) < 1e-9
            assert np.linalg.norm(np.linalg.matrix_power(rotation, 4) - identity) < 1e-9
            vortex = vortex_contraction()
            assert float(np.max(np.abs(np.linalg.eigvals(vortex)))) < 1.0
            coupling = reciprocity_coupling()
            assert np.allclose(coupling, coupling.T)

        times = timed(sweep)
        self.assertLessEqual(p95(times), BUDGET_MS, "p95 %.2fms" % p95(times))

    def test_trace_latency_is_dominated_by_physics_not_io(self):
        triad = get_preset("lab")
        trace_ms = p95(timed(lambda: compile_trace(triad), samples=20))
        physics_ms = p95(timed(lambda: evaluate_triad_physics(triad), samples=20))
        # A trace is four physics evaluations plus a small amount of bookkeeping,
        # so it must not cost more than ~6x a single evaluation.
        self.assertLessEqual(trace_ms, max(physics_ms * 6.0, BUDGET_MS))


class KeylessTests(unittest.TestCase):
    """The suite must be green with no credentials present."""

    def test_no_test_module_reads_a_live_api_key(self):
        needle = "OPENROUTER" + "_API_KEY"
        offenders = [
            path.name
            for path in TESTS.glob("test_*.py")
            if needle in path.read_text()
        ]
        self.assertEqual(offenders, [])

    def test_llm_settings_report_unconfigured_without_the_variable(self):
        from backend.settings import LLMSettings

        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(LLMSettings().configured)

    def test_offline_llm_plan_degrades_without_network(self):
        import asyncio

        from backend.glyphlang.llm_plan import propose_plan

        with mock.patch("httpx.AsyncClient", side_effect=AssertionError("network")):
            result = asyncio.run(
                propose_plan("test", get_preset("neighborhood"), use_llm=False)
            )
        self.assertEqual(result.source, "deterministic")
        self.assertEqual(result.attempts, 0)


if __name__ == "__main__":
    unittest.main()
