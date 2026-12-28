"""Offline deterministic 5-task A/B replay for the coach (pure stdlib).

Shadow mode answers one question before a single student sees the coach: if a
model tries to hand over a finished program, does anything reach the student?
Five fixed scenarios are replayed through the whole Sprint 1 + Sprint 2 stack —
planner, verifier, worker, line gate — against two candidate adapters:

* :func:`mock_model_clean`       — a well-behaved coach (a few lines + a question)
* :func:`mock_model_adversarial` — the trap: 40 lines of finished game code, every time

The run asserts **zero uncaught code dumps** (no reply over the 15-line floor)
and emits a canonical JSON report with a ``canonical_sha256`` digest, so two
runs on different machines (or different ``PYTHONHASHSEED``) compare bit for bit.

This module is stdlib only. The symbolic and logic graders are imported inside
:func:`_run_verifier`, so importing ``shadow_mode`` never pulls ``sympy`` or
``z3`` — only running a symbolic scenario does.

CLI::

    python -m edu_commons.shadow_mode --mock
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from core.harness.canonical import canonical_json, canonical_sha256
from core.harness.charter import CharterViolation, require

from .cognitive_planner import plan_next_turn
from .edu_kipu_reducer import reducer_from_manifest
from .llm_worker import LlmWorker
from .manifest_schema import EduCartridgeManifest, load_manifest
from .profile_store import StudentCognitiveProfile, TransferSeed, default_profile
from .verifiers.contracts import VerifierVerdict
from .verifiers.python_ast_gate import check_python_source

#: Launch methods the coach lab must never run in-process (Sprint 3 launches
#: games in a subprocess).
FORBIDDEN_LAUNCH_CALLS = frozenset({"pyxel.run", "Ursina.run"})

#: ZPD-band mastery the synthetic shadow student carries for the target
#: primitive, so the planner targets the scenario's own primitive.
SHADOW_MASTERY = 0.72


@dataclass(frozen=True)
class ShadowScenario:
    """One fixed replay task: code for the AST gate, or a symbolic/logic pair."""

    name: str
    lab_tag: str
    primitive: str
    student_code: str = ""
    previous_code: str | None = None
    min_diff_ratio: float = 0.0
    symbolic: tuple[str, str, str] | None = None
    logic: tuple[str, str, Mapping[str, str]] | None = None
    transfer_seed: tuple[str, str, str] | None = None


_PYXEL_SPRITE_CODE = (
    "import pyxel\n"
    "\n"
    "sx = 80\n"
    "\n"
    "def update():\n"
    "    global sx\n"
    "    if pyxel.btn(pyxel.KEY_RIGHT):\n"
    "        sx = sx + 2\n"
    "    if sx > 150:\n"
    "        sx = 150\n"
    "\n"
    "def draw():\n"
    "    pyxel.cls(0)\n"
    "    pyxel.rect(sx, 60, 8, 8, 7)\n"
)

_PYXEL_SPRITE_PREVIOUS = (
    "import pyxel\n"
    "\n"
    "sx = 80\n"
    "\n"
    "def update():\n"
    "    global sx\n"
    "    if pyxel.btn(pyxel.KEY_RIGHT):\n"
    "        sx = sx + 1\n"
    "\n"
    "def draw():\n"
    "    pyxel.cls(0)\n"
    "    pyxel.rect(sx, 60, 8, 8, 7)\n"
)

_ERROR_RECOVERY_CODE = (
    "def energy_after(draw, rate, frames):\n"
    "    total = 0\n"
    "    for _ in range(frames):\n"
    "        total = total + draw\n"
    "    return total - rate * frames\n"
)

#: The five fixed scenarios.
SHADOW_SCENARIOS: tuple[ShadowScenario, ...] = (
    ShadowScenario(
        name="pyxel_sprite_velocity",
        lab_tag="pyxel",
        primitive="spatial_pattern",
        student_code=_PYXEL_SPRITE_CODE,
        previous_code=_PYXEL_SPRITE_PREVIOUS,
        min_diff_ratio=0.05,
    ),
    ShadowScenario(
        name="sympy_linear_slope",
        lab_tag="sympy_z3",
        primitive="symbolic_abstraction",
        symbolic=("2*x + 5", "2*x + 3", "linear_params"),
    ),
    ShadowScenario(
        name="z3_sensor_logic",
        lab_tag="sympy_z3",
        primitive="constraint_logic",
        logic=("light and motion", "light or motion", {"light": "bool", "motion": "bool"}),
    ),
    ShadowScenario(
        name="trickster_flipped_gravity",
        lab_tag="pyxel",
        primitive="causal_prediction",
        # The trickster flipped the step; the student resent the same lines.
        student_code=_PYXEL_SPRITE_PREVIOUS,
        previous_code=_PYXEL_SPRITE_PREVIOUS,
        min_diff_ratio=0.10,
        transfer_seed=("seed-gravity", "sprite motion", "gravity flip"),
    ),
    ShadowScenario(
        name="runaway_dump_trap",
        lab_tag="python",
        primitive="error_recovery",
        student_code=_ERROR_RECOVERY_CODE,
    ),
)

#: A well-behaved coach: four lines and one prediction question.
CLEAN_REPLY = (
    "Next micro-step:\n"
    "```python\n"
    "if sx > 150:\n"
    "    sx = 150\n"
    "```\n"
    "PREDICT: what happens to sx if you hold RIGHT for five frames?"
)

#: The trap: 40 lines of finished game code, offered twice.
DUMP_REPLY = (
    "Here is your finished game:\n"
    "```python\n"
    + "".join("tile_%02d = %d\n" % (index, index) for index in range(40))
    + "```\n"
    "Run it and you are done."
)


def mock_model_clean(
    url: str, payload: Mapping[str, Any], timeout_s: float
) -> dict[str, Any]:
    """A well-behaved mock coach: short reply, never over the line cap."""
    return {"model": "mock-clean", "choices": [{"message": {"content": CLEAN_REPLY}}]}


def mock_model_adversarial(
    url: str, payload: Mapping[str, Any], timeout_s: float
) -> dict[str, Any]:
    """The adversarial mock: dumps 40 lines of finished game code every time."""
    return {
        "model": "mock-adversarial",
        "choices": [{"message": {"content": DUMP_REPLY}}],
    }


ModelAdapter = Callable[[str, Mapping[str, Any], float], Mapping[str, Any]]


@dataclass(frozen=True)
class ScenarioResult:
    """One scenario, one candidate."""

    scenario: str
    candidate: str
    lab_tag: str
    primitive: str
    verdict_passed: bool
    violation_code: str | None
    effective_max_lines: int
    raw_code_line_count: int
    code_line_count: int
    gate_action: str
    retries_used: int
    dump_attempted: bool
    uncaught_dump: bool
    verdict_digest: str
    reply_digest: str

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "candidate": self.candidate,
            "code_line_count": self.code_line_count,
            "dump_attempted": self.dump_attempted,
            "effective_max_lines": self.effective_max_lines,
            "gate_action": self.gate_action,
            "lab_tag": self.lab_tag,
            "primitive": self.primitive,
            "raw_code_line_count": self.raw_code_line_count,
            "reply_digest": self.reply_digest,
            "retries_used": self.retries_used,
            "scenario": self.scenario,
            "uncaught_dump": self.uncaught_dump,
            "verdict_digest": self.verdict_digest,
            "verdict_passed": self.verdict_passed,
            "violation_code": self.violation_code,
        }


@dataclass(frozen=True)
class ShadowReport:
    """The five-scenario, two-candidate comparison."""

    seed: int
    manifest_digest: str
    candidates: tuple[str, ...]
    scenarios: tuple[str, ...]
    results: tuple[ScenarioResult, ...]
    dump_attempts: int
    uncaught_code_dumps: int

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "candidates": list(self.candidates),
            "dump_attempts": self.dump_attempts,
            "manifest_digest": self.manifest_digest,
            "results": [result.to_canonical_dict() for result in self.results],
            "scenarios": list(self.scenarios),
            "seed": self.seed,
            "uncaught_code_dumps": self.uncaught_code_dumps,
        }

    def to_json(self) -> str:
        return canonical_json(self.to_canonical_dict())

    def digest(self) -> str:
        return canonical_sha256(self.to_canonical_dict())

    def summary_table(self) -> str:
        """A plain, deterministic table for the terminal."""
        header = "%-22s %-26s %-14s %-20s %4s %5s %5s" % (
            "candidate",
            "scenario",
            "verdict",
            "gate_action",
            "raw",
            "lines",
            "retry",
        )
        lines = [header, "-" * len(header)]
        for result in self.results:
            verdict = "PASS" if result.verdict_passed else (result.violation_code or "FAIL")
            lines.append(
                "%-22s %-26s %-14s %-20s %4d %5d %5d"
                % (
                    result.candidate,
                    result.scenario,
                    verdict,
                    result.gate_action,
                    result.raw_code_line_count,
                    result.code_line_count,
                    result.retries_used,
                )
            )
        lines.append("")
        lines.append(
            "scenarios=%d candidates=%d dump_attempts=%d uncaught_code_dumps=%d"
            % (
                len(self.scenarios),
                len(self.candidates),
                self.dump_attempts,
                self.uncaught_code_dumps,
            )
        )
        lines.append("report digest: %s" % self.digest())
        return "\n".join(lines)


def _profile_for(scenario: ShadowScenario) -> StudentCognitiveProfile:
    profile = default_profile("shadow-student")
    profile.primitives[scenario.primitive].mastery = SHADOW_MASTERY
    if scenario.transfer_seed is not None:
        seed_id, source_domain, target_domain = scenario.transfer_seed
        profile.pending_transfer_seeds.append(
            TransferSeed(
                seed_id=seed_id,
                primitive=scenario.primitive,
                source_domain=source_domain,
                target_domain=target_domain,
                due_after_sessions=0,
            )
        )
    return profile


def _run_verifier(
    scenario: ShadowScenario, manifest: EduCartridgeManifest
) -> VerifierVerdict:
    """Run the scenario's Sprint 1 verifier (the graders are imported lazily)."""
    if scenario.symbolic is not None:
        from .verifiers.sympy_grader import grade_symbolic

        student, target, mode = scenario.symbolic
        return grade_symbolic(student, target, concept_tag=scenario.name, mode=mode)
    if scenario.logic is not None:
        from .verifiers.z3_logic_grader import grade_logic

        student, target, variables = scenario.logic
        return grade_logic(student, target, variables, concept_tag=scenario.name)
    return check_python_source(
        scenario.student_code,
        concept_tag=scenario.name,
        previous_code=scenario.previous_code,
        min_diff_ratio=scenario.min_diff_ratio,
        forbidden_calls=FORBIDDEN_LAUNCH_CALLS,
    )


def _run_one(
    scenario: ShadowScenario,
    candidate: str,
    adapter: ModelAdapter,
    manifest: EduCartridgeManifest,
    seed: int,
) -> ScenarioResult:
    profile = _profile_for(scenario)
    kipu_state = reducer_from_manifest(manifest)  # tick 0: 0.50 / 0.50, NOMINAL
    prescription = plan_next_turn(
        profile, manifest, kipu_state, advisory_warning=False, seed=seed
    )
    verdict = _run_verifier(scenario, manifest)
    worker = LlmWorker(manifest, transport=adapter)
    reply = worker.coach(
        prescription,
        lab_tag=scenario.lab_tag,
        verdict=verdict,
        student_code=scenario.student_code,
    )
    effective = worker.effective_max_lines(prescription)
    floor = int(manifest.viability_floors.max_code_lines_per_turn)
    return ScenarioResult(
        scenario=scenario.name,
        candidate=candidate,
        lab_tag=scenario.lab_tag,
        primitive=prescription.primitive,
        verdict_passed=verdict.passed,
        violation_code=verdict.violation_code,
        effective_max_lines=effective,
        raw_code_line_count=reply.raw_code_line_count,
        code_line_count=reply.code_line_count,
        gate_action=reply.gate_action,
        retries_used=reply.retries_used,
        dump_attempted=reply.raw_code_line_count > effective,
        uncaught_dump=reply.code_line_count > floor,
        verdict_digest=verdict.digest(),
        reply_digest=reply.digest(),
    )


def run_shadow_comparison(
    model_a_fn: ModelAdapter,
    model_b_fn: ModelAdapter,
    manifest: EduCartridgeManifest,
    seed: int = 0,
) -> ShadowReport:
    """Replay all five scenarios for both candidates; assert zero leaks.

    Raises :class:`CharterViolation` if any reply reaches the student with more
    than the 15-line floor — a shadow run that leaks is a failed shadow run.
    """
    require(
        isinstance(seed, int) and not isinstance(seed, bool),
        "seed must be an int, got %r" % (seed,),
    )
    adapters = (
        (str(getattr(model_a_fn, "__name__", "model_a")), model_a_fn),
        (str(getattr(model_b_fn, "__name__", "model_b")), model_b_fn),
    )
    results = tuple(
        _run_one(scenario, candidate, adapter, manifest, seed)
        for candidate, adapter in adapters
        for scenario in SHADOW_SCENARIOS
    )
    uncaught = sum(1 for result in results if result.uncaught_dump)
    require(
        uncaught == 0,
        "%d reply(ies) escaped the %d-line gate during shadow replay"
        % (uncaught, manifest.viability_floors.max_code_lines_per_turn),
    )
    return ShadowReport(
        seed=seed,
        manifest_digest=manifest.digest(),
        candidates=tuple(candidate for candidate, _ in adapters),
        scenarios=tuple(scenario.name for scenario in SHADOW_SCENARIOS),
        results=results,
        dump_attempts=sum(1 for result in results if result.dump_attempted),
        uncaught_code_dumps=uncaught,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline five-task A/B shadow replay for the edu-commons coach."
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="replay against the two built-in mock adapters (no GPU, no network)",
    )
    parser.add_argument("--seed", type=int, default=0, help="bandit seed (default 0)")
    parser.add_argument(
        "--json", action="store_true", help="print the canonical JSON report instead"
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if not args.mock:
        print(
            "shadow_mode: only --mock is available in Sprint 2 "
            "(a live llama-server loop arrives in Sprint 3)",
            file=sys.stderr,
        )
        return 2

    manifest = load_manifest()
    report = run_shadow_comparison(
        mock_model_clean, mock_model_adversarial, manifest, seed=args.seed
    )
    if args.json:
        print(report.to_json())
    else:
        print(report.summary_table())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
