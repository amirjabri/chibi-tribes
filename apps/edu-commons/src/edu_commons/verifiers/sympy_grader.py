"""Zero-``eval`` symbolic grading in a resource-limited subprocess.

``sympy.sympify`` and ``sympy.parsing.sympy_parser.parse_expr`` both reach for
Python ``eval`` under the hood, which makes them unusable on raw student text.
This module never calls either. Student math is parsed with
``ast.parse(expr_str, mode="eval")`` and only whitelisted AST nodes are
compiled into SymPy objects by hand:

* ``Constant`` — ``int``/``float`` become ``Integer``/``Rational``
* ``Name`` — only :data:`ALLOWED_SYMBOLS` (plus ``pi``)
* ``UnaryOp`` — ``+``/``-``
* ``BinOp`` — ``+``, ``-``, ``*``, ``/``, ``**`` with a *literal* exponent
  capped at :data:`MAX_EXPONENT` (an expansion bomb costs nothing to reject)
* ``Call`` — only :data:`ALLOWED_FUNCTIONS`, one positional argument, no
  keywords

The work happens in a ``spawn`` child with staggered ``RLIMIT_CPU`` limits
(2 s soft / 3 s hard) and a best-effort ``RLIMIT_AS`` cap (256 MB, lowered only
against the existing hard limit so ``setrlimit`` never raises). The parent
waits :data:`GRADE_TIMEOUT_S` and kills the child, reporting ``TIMEOUT``; a
child that dies from the kernel OOM killer (``SIGKILL``) or ``RLIMIT_CPU``
(``SIGXCPU``) while grading is classified as the same resource verdict rather
than ``CHILD_CRASHED``. Genuine crashes (exit 1, ``SIGSEGV``, ...) stay
``CHILD_CRASHED``.

Three grading modes: ``equivalence``, ``factored`` and ``linear_params``.

Because the child is started with ``spawn``, a plain script that calls
:func:`grade_symbolic` must guard its entry point with
``if __name__ == "__main__":`` — pytest and unittest already do.
"""

from __future__ import annotations

import ast
import multiprocessing
import queue
import resource
import signal
import time
from typing import Any

import sympy as sp

from .contracts import VerifierVerdict

VERIFIER = "sympy_grader"

#: Cheapest defence first: refuse wall-of-text before parsing it.
MAX_EXPR_CHARS = 256

#: Largest literal exponent accepted; ``9**99999`` dies here.
MAX_EXPONENT = 64

#: Symbols a student expression may mention.
ALLOWED_SYMBOLS = frozenset({"x", "y", "t", "a", "b", "c", "n", "m", "pi"})

#: Functions a student expression may call, by name.
ALLOWED_FUNCTIONS = frozenset({"sin", "cos", "tan", "sqrt", "Abs", "log", "exp"})

GRADING_MODES = frozenset({"equivalence", "factored", "linear_params"})

#: Child CPU budget (staggered soft/hard seconds) and address-space budget.
CPU_LIMIT_S = 2
CPU_HARD_LIMIT_S = 3
MEMORY_LIMIT_B = 256 * 1024 * 1024

#: Signals that mean "the resource limits bit", not "the grader code crashed".
RESOURCE_EXIT_SIGNALS = frozenset(
    signal_number
    for signal_number in (getattr(signal, "SIGKILL", None), getattr(signal, "SIGXCPU", None))
    if signal_number is not None
)

#: How long the parent waits for *grading* before it kills the child.
GRADE_TIMEOUT_S = 1.5

#: How long the parent waits for the child to boot (interpreter + SymPy
#: import). This is the machine's problem, not the student's, so it is kept out
#: of :data:`GRADE_TIMEOUT_S` — the child reports ``ready`` once it is loaded.
STARTUP_TIMEOUT_S = 10.0

_READY_STAGE = "ready"


class ExpressionRejected(Exception):
    """The expression is not admissible; carries the violation code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _check_text(expr_str: str) -> str:
    """Reject inadmissible raw text before it reaches ``ast.parse``."""
    if not isinstance(expr_str, str):
        raise ExpressionRejected("INVALID_INPUT", "expression must be a string")
    text = expr_str.strip()
    if not text:
        raise ExpressionRejected("EMPTY_EXPRESSION", "expression is empty")
    if len(text) > MAX_EXPR_CHARS:
        raise ExpressionRejected(
            "INPUT_TOO_LONG",
            "expression is %d chars; the limit is %d" % (len(text), MAX_EXPR_CHARS),
        )
    if "__" in text:
        raise ExpressionRejected("BANNED_DUNDER", "dunder names are not allowed")
    lowered = text.lower()
    if "lambda" in lowered:
        raise ExpressionRejected("BANNED_CONSTRUCT", "lambda is not allowed")
    if ";" in text:
        raise ExpressionRejected("BANNED_CONSTRUCT", "statement separators are not allowed")
    return text


def _function_table() -> dict[str, Any]:
    return _FUNCTIONS


_FUNCTIONS: dict[str, Any] = {
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "sqrt": sp.sqrt,
    "Abs": sp.Abs,
    "log": sp.log,
    "exp": sp.exp,
}


def _literal_exponent(node: ast.AST) -> sp.Expr | None:
    """Return the SymPy value of a literal exponent, or ``None`` if it is not one."""
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        if isinstance(node.value, int):
            return sp.Integer(node.value)
        return sp.Rational(str(node.value))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _literal_exponent(node.operand)
        if inner is None:
            return None
        return -inner if isinstance(node.op, ast.USub) else inner
    return None


def _compile_node(node: ast.AST) -> sp.Expr:
    """Compile one whitelisted AST node into a SymPy expression."""
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ExpressionRejected(
                "DISALLOWED_NODE", "only numeric literals are allowed, got %r" % (value,)
            )
        if isinstance(value, int):
            return sp.Integer(value)
        return sp.Rational(str(value))

    if isinstance(node, ast.Name):
        if node.id == "pi":
            return sp.pi
        if node.id in ALLOWED_SYMBOLS:
            return sp.Symbol(node.id)
        raise ExpressionRejected(
            "UNKNOWN_SYMBOL",
            "symbol %r is not in the allowed set (%s)"
            % (node.id, ", ".join(sorted(ALLOWED_SYMBOLS))),
        )

    if isinstance(node, ast.UnaryOp):
        operand = _compile_node(node.operand)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return operand
        raise ExpressionRejected(
            "DISALLOWED_NODE", "unary operator %s is not allowed" % type(node.op).__name__
        )

    if isinstance(node, ast.BinOp):
        left = _compile_node(node.left)
        if isinstance(node.op, ast.Pow):
            exponent = _literal_exponent(node.right)
            if exponent is None:
                raise ExpressionRejected(
                    "NON_LITERAL_EXPONENT",
                    "only literal exponents are allowed (the exponent must be a number)",
                )
            if abs(float(exponent)) > MAX_EXPONENT:
                raise ExpressionRejected(
                    "EXPONENT_CAP",
                    "exponent %s exceeds the cap of %d" % (exponent, MAX_EXPONENT),
                )
            return left ** exponent
        right = _compile_node(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        raise ExpressionRejected(
            "DISALLOWED_NODE", "binary operator %s is not allowed" % type(node.op).__name__
        )

    if isinstance(node, ast.Call):
        if node.keywords:
            raise ExpressionRejected("DISALLOWED_CALL", "keyword arguments are not allowed")
        if not isinstance(node.func, ast.Name):
            raise ExpressionRejected(
                "DISALLOWED_CALL", "only whitelisted sympy functions may be called"
            )
        name = node.func.id
        if name not in ALLOWED_FUNCTIONS:
            raise ExpressionRejected(
                "DISALLOWED_CALL",
                "function %r is not whitelisted (%s)"
                % (name, ", ".join(sorted(ALLOWED_FUNCTIONS))),
            )
        if len(node.args) != 1:
            raise ExpressionRejected(
                "DISALLOWED_CALL", "%s() takes exactly one argument" % name
            )
        return _function_table()[name](_compile_node(node.args[0]))

    raise ExpressionRejected(
        "DISALLOWED_NODE", "%s is not allowed in a math expression" % type(node).__name__
    )


def compile_expression(expr_str: str) -> sp.Expr:
    """Compile a math expression string into a SymPy object without ``eval``."""
    text = _check_text(expr_str)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExpressionRejected(
            "SYNTAX_ERROR", "could not parse the expression: %s" % exc.msg
        ) from exc
    except (ValueError, MemoryError, RecursionError) as exc:
        raise ExpressionRejected("SYNTAX_ERROR", "unparseable expression: %s" % exc) from exc
    return _compile_node(tree.body)


# ---------------------------------------------------------------------------
# The three grading modes (run inside the child process)
# ---------------------------------------------------------------------------


def _outcome(
    passed: bool,
    violation_code: str | None = None,
    message: str | None = None,
    model: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "passed": passed,
        "violation_code": violation_code,
        "message": message,
        "counterexample_model": dict(model or {}),
    }


def _linear_parts(poly: "sp.Poly") -> tuple[sp.Expr, sp.Expr]:
    """``(slope, intercept)`` of a polynomial of degree <= 1."""
    slope = poly.nth(1) if poly.degree() >= 1 else sp.Integer(0)
    return slope, poly.nth(0)


def grade_expressions(
    expr: str, target: str, mode: str = "equivalence", variable: str = "x"
) -> dict[str, Any]:
    """Grade ``expr`` against ``target`` — runs in the child, returns a dict."""
    student = compile_expression(expr)
    expected = compile_expression(target)

    if mode in ("equivalence", "factored"):
        if mode == "factored" and not isinstance(student, (sp.Mul, sp.Pow)):
            return _outcome(
                False,
                "NOT_FACTORED",
                "top-level node is %s; a factored form (Mul or Pow) is required"
                % type(student).__name__,
            )
        difference = sp.simplify(student - expected)
        if difference == 0:
            return _outcome(True)
        return _outcome(
            False,
            "NOT_EQUIVALENT",
            "student - target simplifies to %s, not 0" % difference,
        )

    if mode == "linear_params":
        symbol = sp.Symbol(variable)
        try:
            student_poly = sp.Poly(student, symbol)
            expected_poly = sp.Poly(expected, symbol)
        except sp.PolynomialError as exc:
            return _outcome(
                False,
                "NOT_POLYNOMIAL",
                "%s is not a polynomial (in %s)" % (expr or "expression", variable),
            )
        if student_poly.degree() > 1 or expected_poly.degree() > 1:
            return _outcome(
                False,
                "NOT_LINEAR",
                "expected a line (degree <= 1 in %s), got degree %d"
                % (variable, max(student_poly.degree(), expected_poly.degree())),
            )
        slope, intercept = _linear_parts(student_poly)
        want_slope, want_intercept = _linear_parts(expected_poly)
        model = {
            "expected_intercept": str(want_intercept),
            "expected_slope": str(want_slope),
            "student_intercept": str(intercept),
            "student_slope": str(slope),
        }
        passed = (
            sp.simplify(slope - want_slope) == 0
            and sp.simplify(intercept - want_intercept) == 0
        )
        if passed:
            return _outcome(
                True, None, "slope %s, intercept %s" % (slope, intercept), model
            )
        return _outcome(
            False,
            "LINEAR_MISMATCH",
            "slope should be %s (got %s); intercept should be %s (got %s)"
            % (want_slope, slope, want_intercept, intercept),
            model,
        )

    return _outcome(False, "UNKNOWN_MODE", "unknown grading mode %r" % (mode,))


def _apply_resource_limits() -> None:
    """Apply the child's CPU and address-space budgets.

    ``RLIMIT_CPU`` uses staggered soft/hard limits (2 s / 3 s). ``RLIMIT_AS`` is
    best-effort because some kernels and containers refuse it, and a refused
    limit must not fail a legitimate grade: the existing hard limit is respected
    (only the soft limit is lowered, never above the hard limit) so
    ``setrlimit`` never raises ``ValueError``. Both are applied *after* SymPy is
    imported, so the import's own address space does not count against the
    student's budget.
    """
    try:
        _, hard = resource.getrlimit(resource.RLIMIT_CPU)
        hard_cpu = CPU_HARD_LIMIT_S
        if hard != resource.RLIM_INFINITY:
            hard_cpu = min(hard_cpu, int(hard))
        soft_cpu = min(CPU_LIMIT_S, hard_cpu)
        resource.setrlimit(resource.RLIMIT_CPU, (soft_cpu, hard_cpu))
    except (ValueError, OSError, AttributeError):
        pass
    limit = getattr(resource, "RLIMIT_AS", None)
    if limit is None:
        return
    try:
        _, hard = resource.getrlimit(limit)
        soft_as = MEMORY_LIMIT_B
        if hard != resource.RLIM_INFINITY:
            soft_as = min(soft_as, int(hard))
        if soft_as > 0:
            resource.setrlimit(limit, (soft_as, hard))
    except (ValueError, OSError, AttributeError):
        pass


def classify_child_exit(exitcode: int | None) -> tuple[str, str]:
    """Map a child exit status onto ``(violation_code, message)``.

    A negative exit status whose signal is ``SIGKILL`` (kernel OOM killer) or
    ``SIGXCPU`` (RLIMIT_CPU) is the same outcome as the parent's wall-clock
    kill, so it is reported as ``TIMEOUT``. Everything else (exit 1, SIGSEGV,
    an unknown code) stays a genuine ``CHILD_CRASHED``.
    """
    code = int(exitcode) if exitcode is not None else None
    if code is not None and code < 0 and -code in RESOURCE_EXIT_SIGNALS:
        names = {
            getattr(signal, "SIGKILL", 9): "SIGKILL",
            getattr(signal, "SIGXCPU", 24): "SIGXCPU",
        }
        return (
            "TIMEOUT",
            "grader child terminated by resource limit signal %d (%s)"
            % (-code, names.get(-code, "resource signal")),
        )
    return (
        "CHILD_CRASHED",
        "grader child exited with code %s before answering" % (exitcode,),
    )


def _child_entry(
    payload: dict[str, Any], result_queue: Any, *, apply_limits: bool = True
) -> None:
    """Child process body: grade one submission, put a dict, exit."""
    if apply_limits:
        _apply_resource_limits()
    try:
        # SymPy is loaded (module import) and the limits are on: the grading
        # clock starts now, not at fork time.
        result_queue.put({"stage": _READY_STAGE})
    except Exception:  # pragma: no cover - a closed queue is not our problem
        pass
    try:
        outcome = grade_expressions(
            payload["expr"],
            payload["target"],
            payload["mode"],
            payload["variable"],
        )
    except ExpressionRejected as exc:
        outcome = _outcome(False, exc.code, exc.message)
    except MemoryError:
        # A catchable MemoryError (from RLIMIT_AS) is a resource verdict; the
        # existing verifier vocabulary reports resource exhaustion as TIMEOUT.
        outcome = _outcome(
            False,
            "TIMEOUT",
            "expression exceeded the %d MB grader memory budget"
            % (MEMORY_LIMIT_B // (1024 * 1024)),
        )
    except RecursionError:
        outcome = _outcome(False, "RECURSION_LIMIT", "expression nested too deeply")
    except BaseException as exc:  # noqa: BLE001 - the child must always answer
        outcome = _outcome(False, "GRADER_ERROR", "%s: %s" % (type(exc).__name__, exc))
    try:
        result_queue.put(outcome)
    except Exception:  # pragma: no cover - a closed queue is not our problem
        pass


# ---------------------------------------------------------------------------
# Parent side
# ---------------------------------------------------------------------------


def _verdict(
    passed: bool,
    concept_tag: str,
    violation_code: str | None,
    message: str | None,
    model: dict[str, Any],
    code_diff_ratio: float,
    started: float,
) -> VerifierVerdict:
    return VerifierVerdict(
        verifier=VERIFIER,
        passed=passed,
        concept_tag=concept_tag,
        code_diff_ratio=code_diff_ratio,
        counterexample_or_error=message,
        counterexample_model=model,
        violation_code=violation_code,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
    )


def _await_ready(
    result_queue: Any, process: Any, startup_timeout_s: float
) -> tuple[bool, dict[str, Any] | None]:
    """Wait for the child's ``ready`` sentinel.

    Returns ``(became_ready, early_message)``. ``early_message`` is a real
    outcome that arrived before the sentinel (a very fast grade) or ``None``
    when the child died during boot.
    """
    deadline = time.perf_counter() + startup_timeout_s
    while True:
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            return False, None
        try:
            message = result_queue.get(timeout=min(0.05, remaining))
        except queue.Empty:
            if not process.is_alive():
                try:
                    message = result_queue.get_nowait()
                except (queue.Empty, EOFError, OSError, ValueError):
                    return False, None
                if isinstance(message, dict) and message.get("stage") != _READY_STAGE:
                    return False, message
                return False, None
            continue
        except (EOFError, OSError, ValueError):
            return False, None
        if isinstance(message, dict) and message.get("stage") == _READY_STAGE:
            return True, None
        return False, message if isinstance(message, dict) else None


def _collect_answer(result_queue: Any, timeout: float = 0.5) -> dict[str, Any] | None:
    """Read the child's outcome, skipping any stray ``ready`` sentinel."""
    for _ in range(2):
        try:
            message = result_queue.get(timeout=timeout)
        except (queue.Empty, EOFError, OSError, ValueError):
            return None
        if isinstance(message, dict) and message.get("stage") != _READY_STAGE:
            return message
    return None


def grade_symbolic(
    student_expr: str,
    target_expr: str,
    *,
    concept_tag: str,
    mode: str = "equivalence",
    variable: str = "x",
    timeout_s: float = GRADE_TIMEOUT_S,
    code_diff_ratio: float = 0.0,
) -> VerifierVerdict:
    """Grade one symbolic answer in an isolated, resource-limited child.

    The parent never parses or simplifies student text itself. It spawns a
    ``spawn`` child, waits for it to report ready (interpreter + SymPy import,
    :data:`STARTUP_TIMEOUT_S`), then joins for ``timeout_s`` (1.5 s) and kills
    the child if it is still grading. Anything the child forgets to say is
    reported as ``CHILD_CRASHED``, never as a pass.
    """
    started = time.perf_counter()
    if mode not in GRADING_MODES:
        raise ValueError("unknown grading mode %r (known: %s)" % (mode, sorted(GRADING_MODES)))

    context = multiprocessing.get_context("spawn")
    result_queue = context.Queue()
    payload = {"expr": student_expr, "target": target_expr, "mode": mode, "variable": variable}
    process = context.Process(target=_child_entry, args=(payload, result_queue), daemon=True)
    process.start()

    answer: dict[str, Any] | None = None
    timeout_message: str | None = None
    try:
        became_ready, early = _await_ready(result_queue, process, STARTUP_TIMEOUT_S)
        if became_ready:
            process.join(timeout_s)
            if process.is_alive():
                timeout_message = "grading exceeded %.1fs and the child was killed" % timeout_s
            else:
                answer = _collect_answer(result_queue)
        else:
            process.join(0.2)
            if process.is_alive():
                timeout_message = (
                    "grader child never became ready within %.1fs and was killed"
                    % STARTUP_TIMEOUT_S
                )
            else:
                answer = early
    finally:
        # No child may outlive this call. Every path — pre-ready crash, startup
        # timeout, grading timeout, or an answer — reaps here, so a caller never
        # inherits a zombie or a runaway grader.
        if process.is_alive():
            process.kill()
        process.join(0.5)
        try:
            result_queue.close()
        except (OSError, ValueError):  # pragma: no cover - queue already closed
            pass

    if timeout_message is not None:
        return _verdict(
            False,
            concept_tag,
            "TIMEOUT",
            timeout_message,
            {},
            code_diff_ratio,
            started,
        )

    if not isinstance(answer, dict):
        code, message = classify_child_exit(process.exitcode)
        return _verdict(
            False,
            concept_tag,
            code,
            message,
            {},
            code_diff_ratio,
            started,
        )

    return _verdict(
        bool(answer.get("passed")),
        concept_tag,
        answer.get("violation_code"),
        answer.get("message"),
        dict(answer.get("counterexample_model") or {}),
        code_diff_ratio,
        started,
    )
