"""Sandboxed verifiers (gates 5-9).

* ``test_python_ast_blocks_escapes_and_checks_diff`` — the AST gate never runs
  student code and rejects the classic escapes.
* ``test_sympy_blocks_eval_injection`` — the symbolic grader has no ``eval``
  path at all.
* ``test_sympy_timeout_kills_blowup`` — a pathological expression is contained
  inside 2.5 s.
* ``test_sympy_equivalence_factored_and_linear`` — the three grading modes.
* ``test_z3_proves_equivalence_and_emits_counterexample`` — De Morgan passes,
  a non-equivalence yields a sorted deterministic counterexample, and the
  verdict digest is stable.
"""

from __future__ import annotations

import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.verifiers import sympy_grader  # noqa: E402
from edu_commons.verifiers.contracts import VerifierVerdict  # noqa: E402
from edu_commons.verifiers.python_ast_gate import (  # noqa: E402
    check_python_source,
    compute_diff_ratio,
)
from edu_commons.verifiers.sympy_grader import (  # noqa: E402
    ExpressionRejected,
    classify_child_exit,
    compile_expression,
    grade_symbolic,
)
from edu_commons.verifiers.z3_logic_grader import grade_logic  # noqa: E402

VALID_CODE = (
    "import math\n"
    "import random\n"
    "\n"
    "\n"
    "def area(radius):\n"
    "    jitter = random.uniform(-0.1, 0.1)\n"
    "    return math.pi * (radius + jitter) ** 2\n"
)

VALID_EDIT = (
    "import math\n"
    "\n"
    "\n"
    "def area(radius):\n"
    "    return math.pi * radius * radius\n"
)


class AstGateTests(unittest.TestCase):
    def test_python_ast_blocks_escapes_and_checks_diff(self):
        # 1. The classic sandbox escapes, none of which are executed.
        for code, expected in (
            ("x = ().__class__.__bases__[0]", "BANNED_DUNDER"),
            ("import os\n", "IMPORT_NOT_ALLOWED"),
            ("eval('1+1')", "BANNED_BUILTIN"),
            ("exec('import os')", "BANNED_BUILTIN"),
            ("__import__('os')", "BANNED_BUILTIN"),
            ("open('/etc/passwd')", "BANNED_BUILTIN"),
            ("getattr(object, 'x')", "BANNED_BUILTIN"),
            ("9**99999", "EXPONENT_CAP"),
            ("pow(9, 99999)", "EXPONENT_CAP"),
            ("from os import path", "IMPORT_NOT_ALLOWED"),
            ("from . import sibling", "IMPORT_NOT_ALLOWED"),
            ("def broken(:\n", "SYNTAX_ERROR"),
            ("", "EMPTY_SOURCE"),
        ):
            with self.subTest(code=code):
                verdict = check_python_source(code, concept_tag="sandbox")
                self.assertFalse(verdict.passed, code)
                self.assertEqual(verdict.violation_code, expected, verdict)
                self.assertIsNotNone(verdict.counterexample_or_error)

        # 2. Copy-paste is not work: the diff ratio floors at 0.0.
        copied = check_python_source(
            VALID_CODE,
            concept_tag="functions",
            previous_code=VALID_CODE,
            min_diff_ratio=0.10,
        )
        self.assertFalse(copied.passed)
        self.assertEqual(copied.violation_code, "MIN_DIFF_NOT_MET")
        self.assertEqual(copied.code_diff_ratio, 0.0)

        # 3. A genuine edit passes and reports how much changed.
        edited = check_python_source(
            VALID_EDIT,
            concept_tag="functions",
            previous_code=VALID_CODE,
            min_diff_ratio=0.10,
        )
        self.assertTrue(edited.passed, edited)
        self.assertIsNone(edited.violation_code)
        self.assertGreaterEqual(edited.code_diff_ratio, 0.10)
        self.assertEqual(
            edited.code_diff_ratio, compute_diff_ratio(VALID_CODE, VALID_EDIT)
        )

        # 4. Valid lab code passes with the default allowlist.
        clean = check_python_source(VALID_CODE, concept_tag="functions")
        self.assertTrue(clean.passed, clean)
        self.assertEqual(clean.verifier, "python_ast_gate")
        self.assertEqual(clean.concept_tag, "functions")
        self.assertIsNone(clean.counterexample_or_error)

        # 5. The per-lab allowlist and the tree budgets are enforced.
        pyxel = check_python_source("import pyxel\n", concept_tag="drawing")
        self.assertTrue(pyxel.passed)
        tight = check_python_source(
            "import pyxel\n", concept_tag="drawing", allowed_imports=frozenset({"math"})
        )
        self.assertEqual(tight.violation_code, "IMPORT_NOT_ALLOWED")
        deep = check_python_source("x = " + "- " * 30 + "1\n", concept_tag="deep")
        self.assertEqual(deep.violation_code, "MAX_DEPTH_EXCEEDED")
        wide = check_python_source(
            "total = 0\n" + "".join("total = total + %d\n" % i for i in range(80)),
            concept_tag="wide",
        )
        self.assertEqual(wide.violation_code, "MAX_NODES_EXCEEDED")
        over_budget = check_python_source(VALID_CODE, concept_tag="lines", max_lines=2)
        self.assertEqual(over_budget.violation_code, "LINE_BUDGET_EXCEEDED")

    def test_verdict_canonical_form_is_deterministic(self):
        first = VerifierVerdict(
            verifier="z3_logic_grader",
            passed=False,
            concept_tag="deMorgan",
            code_diff_ratio=0.123456,
            counterexample_or_error="counterexample",
            counterexample_model={"motion": True, "dark": False, "student": True},
            violation_code="COUNTEREXAMPLE",
            elapsed_ms=7,
        )
        second = VerifierVerdict(
            verifier="z3_logic_grader",
            passed=False,
            concept_tag="deMorgan",
            code_diff_ratio=0.123456,
            counterexample_or_error="counterexample",
            counterexample_model={"dark": False, "motion": True, "student": True},
            violation_code="COUNTEREXAMPLE",
            elapsed_ms=999,
        )
        canonical = first.to_canonical_dict()
        self.assertNotIn("elapsed_ms", canonical)
        self.assertEqual(canonical["code_diff_ratio"], 0.1235)
        self.assertEqual(
            list(canonical["counterexample_model"]), ["dark", "motion", "student"]
        )
        self.assertEqual(first.digest(), second.digest())
        self.assertEqual(len(first.digest()), 64)
        self.assertNotEqual(first, second)  # elapsed_ms still differs on the object


class SympyGraderTests(unittest.TestCase):
    def test_sympy_blocks_eval_injection(self):
        # Nothing reaches Python: each of these is refused at compile time.
        for text, expected in (
            ("__import__('os').system('id')", "BANNED_DUNDER"),
            ("lambda x: x", "BANNED_CONSTRUCT"),
            ("foo(x)", "DISALLOWED_CALL"),
            ("sin(x, y)", "DISALLOWED_CALL"),
            ("open('secret.txt')", "DISALLOWED_CALL"),
            ("x.__class__", "BANNED_DUNDER"),
            ("x ** 99999", "EXPONENT_CAP"),
            ("2**x", "NON_LITERAL_EXPONENT"),
            ("x; import os", "BANNED_CONSTRUCT"),
            ("[x for x in y]", "DISALLOWED_NODE"),
            ("x if y else 1", "DISALLOWED_NODE"),
            ("'a string'", "DISALLOWED_NODE"),
            ("q + 1", "UNKNOWN_SYMBOL"),
            ("x + ", "SYNTAX_ERROR"),
            ("x" * 300, "INPUT_TOO_LONG"),
        ):
            with self.subTest(text=text[:40]):
                with self.assertRaises(ExpressionRejected) as caught:
                    compile_expression(text)
                self.assertEqual(caught.exception.code, expected)

        # Through the process boundary, with a real side effect on the table.
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "pwned"
            injected = grade_symbolic(
                "__import__('os').system('touch %s')" % marker,
                "x",
                concept_tag="injection",
            )
            self.assertFalse(injected.passed)
            self.assertEqual(injected.violation_code, "BANNED_DUNDER")
            self.assertFalse(marker.exists(), "student code was executed")

            sneaky = grade_symbolic(
                "eval(\"open('%s', 'w').write('x')\")" % marker,
                "x",
                concept_tag="injection",
            )
            self.assertFalse(sneaky.passed)
            self.assertEqual(sneaky.violation_code, "DISALLOWED_CALL")
            self.assertFalse(marker.exists(), "student code was executed")

    def test_sympy_timeout_kills_blowup(self):
        started = time.perf_counter()
        capped = grade_symbolic("x ** 99999", "x", concept_tag="blowup")
        capped_seconds = time.perf_counter() - started
        self.assertFalse(capped.passed)
        self.assertEqual(capped.violation_code, "EXPONENT_CAP")
        self.assertLess(capped_seconds, 2.5)

        started = time.perf_counter()
        blowup = grade_symbolic(
            "(x+1)**64 * (y+1)**64 * (a+1)**64", "x", concept_tag="blowup"
        )
        blowup_seconds = time.perf_counter() - started
        self.assertFalse(blowup.passed)
        self.assertIn(blowup.violation_code, {"TIMEOUT", "EXPONENT_CAP"})
        self.assertIsNotNone(blowup.counterexample_or_error)
        self.assertLess(blowup_seconds, 2.5)

    def test_sympy_resource_signals_and_memory_error_are_timeouts_not_crashes(self):
        # Resource-limit exits (kernel OOM SIGKILL / RLIMIT_CPU SIGXCPU) are
        # deterministic TIMEOUT verdicts; genuine crashes stay CHILD_CRASHED.
        self.assertEqual(classify_child_exit(-signal.SIGKILL)[0], "TIMEOUT")
        self.assertEqual(classify_child_exit(-signal.SIGXCPU)[0], "TIMEOUT")
        self.assertEqual(classify_child_exit(1)[0], "CHILD_CRASHED")
        self.assertEqual(classify_child_exit(-signal.SIGSEGV)[0], "CHILD_CRASHED")
        self.assertEqual(classify_child_exit(None)[0], "CHILD_CRASHED")

        # A catchable MemoryError inside the worker becomes TIMEOUT, not a crash.
        class FakeQueue:
            def __init__(self):
                self.items = []

            def put(self, item):
                self.items.append(item)

        queue = FakeQueue()
        payload = {
            "expr": "x",
            "target": "x",
            "mode": "equivalence",
            "variable": "x",
        }
        with mock.patch.object(
            sympy_grader, "grade_expressions", side_effect=MemoryError()
        ):
            sympy_grader._child_entry(payload, queue, apply_limits=False)
        answers = [
            message
            for message in queue.items
            if message.get("stage") != sympy_grader._READY_STAGE
        ]
        self.assertEqual(len(answers), 1)
        self.assertFalse(answers[0]["passed"])
        self.assertEqual(answers[0]["violation_code"], "TIMEOUT")
        self.assertIn("memory budget", answers[0]["message"])

    def test_sympy_equivalence_factored_and_linear(self):
        equivalent = grade_symbolic(
            "(x - 1)*(x + 1)", "x**2 - 1", concept_tag="factor", mode="equivalence"
        )
        self.assertTrue(equivalent.passed, equivalent)
        self.assertEqual(equivalent.verifier, "sympy_grader")

        expanded = grade_symbolic(
            "x**2 - 1", "x**2 - 1", concept_tag="factor", mode="factored"
        )
        self.assertFalse(expanded.passed)
        self.assertEqual(expanded.violation_code, "NOT_FACTORED")
        self.assertIn("Mul or Pow", expanded.counterexample_or_error)

        factored = grade_symbolic(
            "(x - 1)*(x + 1)", "x**2 - 1", concept_tag="factor", mode="factored"
        )
        self.assertTrue(factored.passed, factored)

        wrong_line = grade_symbolic(
            "2*x + 5", "2*x + 3", concept_tag="slope", mode="linear_params"
        )
        self.assertFalse(wrong_line.passed)
        self.assertEqual(wrong_line.violation_code, "LINEAR_MISMATCH")
        self.assertEqual(
            dict(wrong_line.counterexample_model),
            {
                "expected_intercept": "3",
                "expected_slope": "2",
                "student_intercept": "5",
                "student_slope": "2",
            },
        )
        self.assertIn("intercept should be 3", wrong_line.counterexample_or_error)

        right_line = grade_symbolic(
            "3 + 2*x", "2*x + 3", concept_tag="slope", mode="linear_params"
        )
        self.assertTrue(right_line.passed, right_line)
        self.assertEqual(right_line.counterexample_model["student_slope"], "2")
        self.assertEqual(right_line.counterexample_model["student_intercept"], "3")

        not_linear = grade_symbolic(
            "x**2 + 1", "2*x + 3", concept_tag="slope", mode="linear_params"
        )
        self.assertFalse(not_linear.passed)
        self.assertEqual(not_linear.violation_code, "NOT_LINEAR")

        # The verdict digest ignores wall-clock time, so a re-grade matches.
        regraded = grade_symbolic(
            "(x - 1)*(x + 1)", "x**2 - 1", concept_tag="factor", mode="equivalence"
        )
        self.assertEqual(equivalent.digest(), regraded.digest())


class Z3GraderTests(unittest.TestCase):
    BOOLS = {"dark": "bool", "motion": "bool"}

    def test_z3_proves_equivalence_and_emits_counterexample(self):
        # De Morgan's Law: no model of (student != target) -> unsat -> pass.
        proven = grade_logic(
            "not (dark or motion)",
            "(not dark) and (not motion)",
            self.BOOLS,
            concept_tag="deMorgan",
        )
        self.assertTrue(proven.passed, proven)
        self.assertIsNone(proven.violation_code)
        self.assertIsNone(proven.counterexample_or_error)
        self.assertEqual(proven.verifier, "z3_logic_grader")

        # A non-equivalence must come back with a counterexample, keys sorted.
        first = grade_logic(
            "dark or motion", "dark and motion", self.BOOLS, concept_tag="deMorgan"
        )
        self.assertFalse(first.passed)
        self.assertEqual(first.violation_code, "COUNTEREXAMPLE")
        model = dict(first.counterexample_model)
        self.assertEqual(
            list(first.counterexample_model), ["dark", "expected", "motion", "student"]
        )
        self.assertIsInstance(model["dark"], bool)
        self.assertIsInstance(model["motion"], bool)
        self.assertTrue(model["student"])
        self.assertFalse(model["expected"])
        self.assertIn("counterexample: dark=", first.counterexample_or_error)

        # Same question, same answer, same digest.
        second = grade_logic(
            "dark or motion", "dark and motion", self.BOOLS, concept_tag="deMorgan"
        )
        self.assertEqual(first.to_canonical_dict(), second.to_canonical_dict())
        self.assertEqual(first.digest(), second.digest())
        self.assertEqual(len(first.digest()), 64)

        # Integer sorts produce integer counterexamples.
        ints = {"n": "int"}
        self.assertTrue(
            grade_logic("n + 1 > 3", "n > 2", ints, concept_tag="inequality").passed
        )
        off_by_one = grade_logic("n > 2", "n >= 2", ints, concept_tag="inequality")
        self.assertFalse(off_by_one.passed)
        self.assertEqual(
            dict(off_by_one.counterexample_model),
            {"expected": True, "n": 2, "student": False},
        )

        # Hygiene: unknown names, dunders, wrong sorts and bad declarations.
        unknown = grade_logic("unknown_name", "dark", self.BOOLS, concept_tag="h")
        self.assertEqual(unknown.violation_code, "UNKNOWN_VARIABLE")
        dunder = grade_logic("__import__('os')", "dark", self.BOOLS, concept_tag="h")
        self.assertEqual(dunder.violation_code, "BANNED_DUNDER")
        wrong_sort = grade_logic("dark + 1", "dark", self.BOOLS, concept_tag="h")
        self.assertEqual(wrong_sort.violation_code, "NOT_BOOLEAN")
        bad_vars = grade_logic("dark", "dark", {}, concept_tag="h")
        self.assertEqual(bad_vars.violation_code, "BAD_VARIABLES")
        longer = grade_logic("dark", "dark " * 60, self.BOOLS, concept_tag="h")
        self.assertEqual(longer.violation_code, "INPUT_TOO_LONG")


if __name__ == "__main__":
    unittest.main()

