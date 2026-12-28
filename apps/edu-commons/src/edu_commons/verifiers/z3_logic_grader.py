"""Logic grading by direct AST-to-Z3 compilation, zero ``eval``.

Student and target expressions are parsed with ``ast.parse(expr, mode="eval")``
and compiled node by node against the problem's declared
``variables: dict[str, Literal["bool", "int"]]``. Nothing is interpreted as
Python: the only names that exist are the declared variables, and the only
syntax that compiles is the boolean/arithmetic fragment the problem allows
(``And``/``Or``/``Not``, the six comparisons, ``+``/``-``/``*``).

Equivalence is decided by asking Z3 for a model of ``student != target``::

    unsat   -> the two are equivalent (pass)
    sat     -> a concrete counterexample, returned deterministically
    unknown -> the solver ran out of its 1,500 ms budget (TIMEOUT)

The solver timeout is set explicitly with ``solver.set("timeout", 1500)`` so a
pathological formula cannot pin a classroom machine.
"""

from __future__ import annotations

import ast
import time
from typing import Any, Mapping

import z3

from .contracts import VerifierVerdict

VERIFIER = "z3_logic_grader"

#: Cheapest defence first, same as the symbolic grader.
MAX_EXPR_CHARS = 256

#: Hard solver cutoff in milliseconds.
SOLVER_TIMEOUT_MS = 1500

VARIABLE_SORTS = frozenset({"bool", "int"})

_COMPARISONS = {
    ast.Eq: lambda left, right: left == right,
    ast.NotEq: lambda left, right: left != right,
    ast.Lt: lambda left, right: left < right,
    ast.LtE: lambda left, right: left <= right,
    ast.Gt: lambda left, right: left > right,
    ast.GtE: lambda left, right: left >= right,
}


class LogicRejected(Exception):
    """The expression is not admissible; carries the violation code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_variables(variables: Mapping[str, str]) -> dict[str, str]:
    """Validate ``{name: "bool" | "int"}`` and return it sorted by name."""
    if not isinstance(variables, Mapping) or not variables:
        raise LogicRejected(
            "BAD_VARIABLES", "variables must be a non-empty mapping of name -> 'bool'|'int'"
        )
    normalized: dict[str, str] = {}
    for name, sort in variables.items():
        if not isinstance(name, str) or not name.isidentifier():
            raise LogicRejected("BAD_VARIABLES", "variable name %r is not an identifier" % (name,))
        if sort not in VARIABLE_SORTS:
            raise LogicRejected(
                "BAD_VARIABLES",
                "variable %r has sort %r; expected one of %s"
                % (name, sort, sorted(VARIABLE_SORTS)),
            )
        normalized[name] = sort
    return {name: normalized[name] for name in sorted(normalized)}


def _check_text(expr_str: str) -> str:
    if not isinstance(expr_str, str):
        raise LogicRejected("INVALID_INPUT", "expression must be a string")
    text = expr_str.strip()
    if not text:
        raise LogicRejected("EMPTY_EXPRESSION", "expression is empty")
    if len(text) > MAX_EXPR_CHARS:
        raise LogicRejected(
            "INPUT_TOO_LONG",
            "expression is %d chars; the limit is %d" % (len(text), MAX_EXPR_CHARS),
        )
    if "__" in text:
        raise LogicRejected("BANNED_DUNDER", "dunder names are not allowed")
    lowered = text.lower()
    if "lambda" in lowered:
        raise LogicRejected("BANNED_CONSTRUCT", "lambda is not allowed")
    if ";" in text:
        raise LogicRejected("BANNED_CONSTRUCT", "statement separators are not allowed")
    return text


def _z3_variable(name: str, sort: str) -> Any:
    return z3.Bool(name) if sort == "bool" else z3.Int(name)


def _compile_node(node: ast.AST, variables: Mapping[str, str]) -> Any:
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, bool):
            return z3.BoolVal(value)
        if isinstance(value, int):
            return z3.IntVal(value)
        raise LogicRejected(
            "DISALLOWED_NODE", "only bool and int literals are allowed, got %r" % (value,)
        )

    if isinstance(node, ast.Name):
        if node.id in variables:
            return _z3_variable(node.id, variables[node.id])
        raise LogicRejected(
            "UNKNOWN_VARIABLE",
            "variable %r is not declared (%s)"
            % (node.id, ", ".join("%s:%s" % item for item in sorted(variables.items()))),
        )

    if isinstance(node, ast.BoolOp):
        operands = [_compile_node(value, variables) for value in node.values]
        if isinstance(node.op, ast.And):
            return z3.And(*operands)
        if isinstance(node.op, ast.Or):
            return z3.Or(*operands)
        raise LogicRejected(
            "DISALLOWED_NODE", "boolean operator %s is not allowed" % type(node.op).__name__
        )

    if isinstance(node, ast.UnaryOp):
        operand = _compile_node(node.operand, variables)
        if isinstance(node.op, ast.Not):
            return z3.Not(operand)
        if isinstance(node.op, ast.USub):
            return -operand
        raise LogicRejected(
            "DISALLOWED_NODE", "unary operator %s is not allowed" % type(node.op).__name__
        )

    if isinstance(node, ast.Compare):
        if len(node.ops) != 1 or len(node.comparators) != 1:
            raise LogicRejected(
                "UNSUPPORTED_COMPARISON",
                "chained comparisons are not supported; write them as separate clauses",
            )
        build = _COMPARISONS.get(type(node.ops[0]))
        if build is None:
            raise LogicRejected(
                "DISALLOWED_NODE",
                "comparison %s is not allowed" % type(node.ops[0]).__name__,
            )
        return build(
            _compile_node(node.left, variables),
            _compile_node(node.comparators[0], variables),
        )

    if isinstance(node, ast.BinOp):
        left = _compile_node(node.left, variables)
        right = _compile_node(node.right, variables)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        raise LogicRejected(
            "DISALLOWED_NODE", "operator %s is not allowed" % type(node.op).__name__
        )

    raise LogicRejected(
        "DISALLOWED_NODE", "%s is not allowed in a logic expression" % type(node).__name__
    )


def compile_logic(expr_str: str, variables: Mapping[str, str]) -> Any:
    """Compile a logic expression into a Z3 formula (no Python ``eval``)."""
    text = _check_text(expr_str)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise LogicRejected(
            "SYNTAX_ERROR", "could not parse the expression: %s" % exc.msg
        ) from exc
    except (ValueError, MemoryError, RecursionError) as exc:
        raise LogicRejected("SYNTAX_ERROR", "unparseable expression: %s" % exc) from exc
    return _compile_node(tree.body, variables)


def _concrete(value: Any, sort: str) -> Any:
    """Render a Z3 model value as a plain JSON-safe Python value."""
    if sort == "bool":
        if z3.is_true(value):
            return True
        if z3.is_false(value):
            return False
        return str(value)
    if z3.is_int_value(value):
        return value.as_long()
    return str(value)


def _verdict(
    passed: bool,
    concept_tag: str,
    violation_code: str | None,
    message: str | None,
    model: Mapping[str, Any],
    code_diff_ratio: float,
    started: float,
) -> VerifierVerdict:
    return VerifierVerdict(
        verifier=VERIFIER,
        passed=passed,
        concept_tag=concept_tag,
        code_diff_ratio=code_diff_ratio,
        counterexample_or_error=message,
        counterexample_model=dict(model),
        violation_code=violation_code,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
    )


def grade_logic(
    student_expr: str,
    target_expr: str,
    variables: Mapping[str, str],
    *,
    concept_tag: str,
    timeout_ms: int = SOLVER_TIMEOUT_MS,
    code_diff_ratio: float = 0.0,
) -> VerifierVerdict:
    """Prove (or refute) that ``student_expr`` matches ``target_expr``.

    ``variables`` declares every name the two expressions may mention, with its
    sort (``"bool"`` or ``"int"``). A counterexample comes back with the
    student's and the expected value side by side, keys sorted so the verdict
    digests identically on every run.
    """
    started = time.perf_counter()
    try:
        normalized = normalize_variables(variables)
        student = compile_logic(student_expr, normalized)
        expected = compile_logic(target_expr, normalized)
        if not (z3.is_bool(student) and z3.is_bool(expected)):
            raise LogicRejected(
                "NOT_BOOLEAN", "both the student and the target must be boolean formulas"
            )
        solver = z3.Solver()
        solver.set("timeout", int(timeout_ms))
        solver.add(student != expected)
        result = solver.check()
    except LogicRejected as exc:
        return _verdict(
            False, concept_tag, exc.code, exc.message, {}, code_diff_ratio, started
        )
    except z3.Z3Exception as exc:
        return _verdict(
            False, concept_tag, "TYPE_ERROR", str(exc), {}, code_diff_ratio, started
        )

    if result == z3.unsat:
        return _verdict(True, concept_tag, None, None, {}, code_diff_ratio, started)

    if result == z3.sat:
        solver_model = solver.model()
        entries: dict[str, Any] = {}
        for name in sorted(normalized):
            sort = normalized[name]
            variable = _z3_variable(name, sort)
            entries[name] = _concrete(
                solver_model.eval(variable, model_completion=True), sort
            )
        student_value = z3.is_true(solver_model.eval(student, model_completion=True))
        expected_value = z3.is_true(solver_model.eval(expected, model_completion=True))
        entries["expected"] = expected_value
        entries["student"] = student_value
        assignment = ", ".join(
            "%s=%s" % (name, entries[name]) for name in sorted(normalized)
        )
        message = "counterexample: %s -> student=%s, expected=%s" % (
            assignment,
            student_value,
            expected_value,
        )
        return _verdict(
            False,
            concept_tag,
            "COUNTEREXAMPLE",
            message,
            {key: entries[key] for key in sorted(entries)},
            code_diff_ratio,
            started,
        )

    return _verdict(
        False,
        concept_tag,
        "TIMEOUT",
        "solver returned unknown after %d ms (%s)"
        % (int(timeout_ms), solver.reason_unknown()),
        {},
        code_diff_ratio,
        started,
    )
