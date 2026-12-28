"""The Python AST gate: parse student code, never run it (pure stdlib).

``ast.parse`` builds a tree; nothing here calls ``compile`` or ``exec`` on
student text. The gate refuses anything that could escape the lab sandbox —
disallowed imports, the introspection builtins, dunder attributes
(``().__class__.__bases__[0]``), oversized trees, runaway exponents
(``9**99999``) — and measures how much the code actually changed since the
previous turn so copy-paste does not count as work.
"""

from __future__ import annotations

import ast
import difflib
import time
from typing import Iterator

from .contracts import VerifierVerdict

#: Per-lab import allowlist. ``pyxel`` is allowed because the labs draw with it;
#: anything not listed here is refused.
DEFAULT_ALLOWED_IMPORTS = frozenset({"math", "random", "pyxel"})

#: Builtins that turn data into code or code into escape hatches.
BANNED_BUILTINS = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "input",
        "getattr",
        "setattr",
        "delattr",
        "globals",
        "locals",
        "vars",
        "breakpoint",
    }
)

BANNED_DUNDER_PREFIX = "__"

MAX_NODES = 400
MAX_DEPTH = 20
EXPONENT_CAP = 1000
VERIFIER = "python_ast_gate"


def compute_diff_ratio(previous_code: str | None, code: str) -> float:
    """How much of ``code`` is new relative to ``previous_code``.

    ``1 - SequenceMatcher.ratio()``: 1.0 means completely rewritten, 0.0 means
    a verbatim copy-paste. With no previous turn everything counts as new.
    """
    if previous_code is None:
        return 1.0
    similarity = difflib.SequenceMatcher(None, previous_code, code).ratio()
    return round(1.0 - similarity, 4)


def _code_line_count(source: str) -> int:
    """Lines that carry code: non-blank and not a bare comment."""
    return sum(
        1
        for line in source.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )


def _max_depth(tree: ast.AST) -> int:
    """Deepest AST nesting, computed iteratively so it cannot recurse away."""
    deepest = 0
    stack: list[tuple[ast.AST, int]] = [(tree, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > deepest:
            deepest = depth
        for child in ast.iter_child_nodes(node):
            stack.append((child, depth + 1))
    return deepest


def _literal_number(node: ast.AST) -> float | None:
    """Return the numeric value of a literal (optionally signed), else None."""
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _literal_number(node.operand)
        if inner is None:
            return None
        return -inner if isinstance(node.op, ast.USub) else inner
    return None


def dotted_callable(func: ast.AST) -> str:
    """Best-effort dotted name of a callee: ``pyxel.run`` / ``Ursina.run``.

    ``Ursina().run()`` and ``pyxel.run(...)`` both resolve to ``<name>.<attr>``
    so a lab can forbid a launch method without forbidding the module.
    """
    parts: list[str] = []
    node: ast.AST = func
    while True:
        if isinstance(node, ast.Call):
            node = node.func
            continue
        if isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
            continue
        if isinstance(node, ast.Name):
            parts.append(node.id)
        break
    return ".".join(reversed(parts))


def _iter_imports(tree: ast.AST) -> Iterator[tuple[str, int, int]]:
    """Yield ``(top_level_name, relative_level, lineno)`` for every import."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".", 1)[0], 0, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                yield "", node.level, node.lineno
            else:
                yield (node.module or "").split(".", 1)[0], 0, node.lineno


def _first_construct_problem(
    tree: ast.AST,
    allowed_imports: frozenset[str],
    exponent_cap: float,
    forbidden_calls: frozenset[str] = frozenset(),
) -> tuple[str, str] | None:
    """Return ``(violation_code, message)`` for the first banned construct."""
    for name, level, lineno in _iter_imports(tree):
        if level:
            return (
                "IMPORT_NOT_ALLOWED",
                "line %d: relative imports are not allowed in lab code" % lineno,
            )
        if name and name not in allowed_imports:
            return (
                "IMPORT_NOT_ALLOWED",
                "line %d: import %r is not on this lab's allowlist (%s)"
                % (lineno, name, ", ".join(sorted(allowed_imports)) or "none"),
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if node.id in BANNED_BUILTINS:
                return (
                    "BANNED_BUILTIN",
                    "line %d: %s() is not available in this sandbox" % (node.lineno, node.id),
                )
            if node.id.startswith(BANNED_DUNDER_PREFIX):
                return (
                    "BANNED_DUNDER",
                    "line %d: dunder name %r is not available in this sandbox"
                    % (node.lineno, node.id),
                )
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith(BANNED_DUNDER_PREFIX):
                return (
                    "BANNED_DUNDER",
                    "line %d: dunder attribute %r is blocked" % (node.lineno, node.attr),
                )
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            exponent = _literal_number(node.right)
            if exponent is not None and abs(exponent) > exponent_cap:
                return (
                    "EXPONENT_CAP",
                    "line %d: exponent %g exceeds the cap of %g"
                    % (node.lineno, exponent, exponent_cap),
                )
        elif isinstance(node, ast.Call):
            func = node.func
            if forbidden_calls:
                callee = dotted_callable(func)
                if callee in forbidden_calls:
                    return (
                        "FORBIDDEN_CALL",
                        "line %d: %s() may not be called here (this lab only displays that code)"
                        % (node.lineno, callee),
                    )
            if (
                isinstance(func, ast.Name)
                and func.id == "pow"
                and len(node.args) >= 2
            ):
                exponent = _literal_number(node.args[1])
                if exponent is not None and abs(exponent) > exponent_cap:
                    return (
                        "EXPONENT_CAP",
                        "line %d: pow exponent %g exceeds the cap of %g"
                        % (node.lineno, exponent, exponent_cap),
                    )
    return None


def check_python_source(
    code: str,
    *,
    concept_tag: str,
    allowed_imports: frozenset[str] = DEFAULT_ALLOWED_IMPORTS,
    max_nodes: int = MAX_NODES,
    max_depth: int = MAX_DEPTH,
    exponent_cap: float = EXPONENT_CAP,
    max_lines: int | None = None,
    previous_code: str | None = None,
    min_diff_ratio: float = 0.0,
    forbidden_calls: frozenset[str] = frozenset(),
) -> VerifierVerdict:
    """Gate one student submission without executing a single instruction.

    ``max_lines`` is opt-in: pass the manifest's ``max_code_lines_per_turn``
    floor to enforce the per-turn code budget. ``min_diff_ratio`` is
    opt-in too: 0.0 means "do not require a change this turn".
    ``forbidden_calls`` lists dotted callees a lab must not run in-process —
    the Marimo coach passes ``{"pyxel.run", "Ursina.run"}`` because Sprint 3
    launches games in a subprocess, never inside the notebook.
    """
    started = time.perf_counter()
    source = code or ""
    diff_ratio = compute_diff_ratio(previous_code, source)

    def verdict(passed: bool, violation: str | None = None, message: str | None = None):
        return VerifierVerdict(
            verifier=VERIFIER,
            passed=passed,
            concept_tag=concept_tag,
            code_diff_ratio=diff_ratio,
            counterexample_or_error=message,
            violation_code=violation,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
        )

    if not source.strip():
        return verdict(False, "EMPTY_SOURCE", "no code was submitted")
    try:
        tree = ast.parse(source, filename="<student>")
    except SyntaxError as exc:
        return verdict(
            False, "SYNTAX_ERROR", "line %s: %s" % (exc.lineno or "?", exc.msg)
        )
    except (ValueError, MemoryError, RecursionError) as exc:
        return verdict(False, "SYNTAX_ERROR", "unparseable source: %s" % exc)

    if max_lines is not None and _code_line_count(source) > max_lines:
        return verdict(
            False,
            "LINE_BUDGET_EXCEEDED",
            "%d code lines exceeds the per-turn budget of %d"
            % (_code_line_count(source), max_lines),
        )

    construct = _first_construct_problem(
        tree, allowed_imports, exponent_cap, forbidden_calls
    )
    if construct is not None:
        return verdict(False, construct[0], construct[1])

    nodes = sum(1 for _ in ast.walk(tree))
    if nodes > max_nodes:
        return verdict(
            False,
            "MAX_NODES_EXCEEDED",
            "%d AST nodes exceeds the cap of %d" % (nodes, max_nodes),
        )

    depth = _max_depth(tree)
    if depth > max_depth:
        return verdict(
            False,
            "MAX_DEPTH_EXCEEDED",
            "AST depth %d exceeds the cap of %d" % (depth, max_depth),
        )

    if previous_code is not None and diff_ratio < min_diff_ratio:
        return verdict(
            False,
            "MIN_DIFF_NOT_MET",
            "only %.4f of the code changed; at least %.4f is required this turn"
            % (diff_ratio, min_diff_ratio),
        )

    return verdict(True)
