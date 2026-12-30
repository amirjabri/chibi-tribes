#!/usr/bin/env python3
"""Import-boundary lint for the tiered edu stack.

``core/`` is Tier 0-2: it must stay **pure Python stdlib**. This tool fails
the build if any file under ``core/`` imports ``torch``, ``pydantic``,
``pyxel``, ``ursina``, ``panda3d``, ``marimo``, ``sympy``, ``z3``, ``serial``
or ``fastapi`` — or any other third-party module. The Tier 3 modules that the
distro image has to import before its optional wheels are installed
(``manifest_schema``, ``hardware_probe``, the reducer, the stdlib verifiers)
are held to the same standard.

It also catches dynamic escapes: ``__import__("sympy")`` and
``importlib.import_module("sympy")`` with a literal argument are reported just
like a static import.

Usage::

    python tools/ast_lint.py            # lint the repo checkout
    python tools/ast_lint.py ROOT       # lint another tree (tests use this)

Exit code 0 = clean, 1 = at least one violation.
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Third-party modules that may never be imported from ``core/``.
BANNED_IN_CORE = frozenset(
    {
        "torch",
        "pydantic",
        "pyxel",
        "ursina",
        "panda3d",
        "marimo",
        "sympy",
        "z3",
        "serial",
        "fastapi",
    }
)

#: Top-level names that are first-party inside a tier, not third-party.
CORE_FIRST_PARTY = frozenset({"core"})
TIER3_FIRST_PARTY = frozenset({"core", "edu_commons", "edu_sdk"})

CORE_DIR = "core"

#: Tier 3 modules that must import cleanly with zero third-party wheels.
STDLIB_ONLY_MODULES = (
    "apps/edu-commons/src/edu_commons/__init__.py",
    "apps/edu-commons/src/edu_commons/manifest_schema.py",
    "apps/edu-commons/src/edu_commons/hardware_probe.py",
    "apps/edu-commons/src/edu_commons/edu_kipu_reducer.py",
    "apps/edu-commons/src/edu_commons/profile_store.py",
    "apps/edu-commons/src/edu_commons/cognitive_planner.py",
    "apps/edu-commons/src/edu_commons/llm_worker.py",
    "apps/edu-commons/src/edu_commons/shadow_mode.py",
    "apps/edu-commons/src/edu_commons/sim_archive.py",
    "apps/edu-commons/src/edu_commons/jepa_advisory.py",
    "apps/edu-commons/src/edu_commons/jepa_sidecar.py",
    "apps/edu-commons/src/edu_commons/dream_cycle.py",
    "apps/edu-commons/src/edu_commons/glyph_bus.py",
    "apps/edu-commons/src/edu_commons/tribal_circle.py",
    "apps/edu-commons/src/edu_commons/game_gateway.py",
    "apps/edu-commons/src/edu_commons/llama_launcher.py",
    "apps/edu-commons/src/edu_commons/studio_launcher.py",
    "apps/edu-commons/src/edu_sdk.py",
    "apps/edu-commons/src/edu_commons/verifiers/__init__.py",
    "apps/edu-commons/src/edu_commons/verifiers/contracts.py",
    "apps/edu-commons/src/edu_commons/verifiers/python_ast_gate.py",
    "apps/edu-commons/benchmarks/__init__.py",
    "apps/edu-commons/benchmarks/emergence_lab.py",
    "apps/edu-commons/sidecars/cloud_bridge.py",
    # UPBGE studio: the sprite generator is pure stdlib. pelican_component.py is
    # deliberately *not* listed — it imports UPBGE's builtin ``bge``/``blf``.
    "apps/edu-commons/upbge_studio/pelican_sprite_gen.py",
    # Chibi Tribes: Tier 3 pure-stdlib core. The HTTP relay is intentionally
    # excluded because optional transport dependencies are allowed there.
    "apps/chibi_tribes/__init__.py",
    "apps/chibi_tribes/comm_store.py",
    "apps/chibi_tribes/glyph_ir.py",
    "apps/chibi_tribes/sim_adapter.py",
)


def iter_imports(tree: ast.AST) -> Iterator[tuple[str, int, int]]:
    """Yield ``(top_level_name, relative_level, lineno)`` for every import.

    ``top_level_name`` is ``""`` for a relative import with a level; dynamic
    imports with a literal string argument are yielded as level-0 imports so
    they cannot smuggle a dependency past the gate.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".", 1)[0], 0, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                yield "", node.level, node.lineno
            else:
                yield (node.module or "").split(".", 1)[0], 0, node.lineno
        elif isinstance(node, ast.Call):
            name = _dynamic_import_name(node)
            if name:
                yield name, 0, node.lineno


def _dynamic_import_name(node: ast.Call) -> str:
    """Return the literal module name of ``__import__``/``import_module``."""
    func = node.func
    is_dynamic = (isinstance(func, ast.Name) and func.id == "__import__") or (
        isinstance(func, ast.Attribute) and func.attr == "import_module"
    )
    if not is_dynamic or not node.args:
        return ""
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value.split(".", 1)[0]
    return ""


def lint_source(
    source: str,
    relpath: str,
    *,
    mode: str = "core",
    max_relative_level: int = 2,
) -> list[str]:
    """Lint one module; returns a list of human-readable problems.

    ``mode`` is ``"core"`` (Tier 0-2: stdlib only) or ``"stdlib_only"``
    (Tier 3 modules that must stay importable before the wheels land).
    """
    try:
        tree = ast.parse(source, filename=relpath)
    except SyntaxError as exc:
        return ["%s:%s: syntax error: %s" % (relpath, exc.lineno, exc.msg)]

    first_party = CORE_FIRST_PARTY if mode == "core" else TIER3_FIRST_PARTY
    scope = "core/ (Tier 0-2)" if mode == "core" else "this stdlib-only module"
    problems: list[str] = []
    for top, level, lineno in iter_imports(tree):
        if level:
            if level > max_relative_level:
                problems.append(
                    "%s:%d: relative import level %d escapes %s"
                    % (relpath, lineno, level, scope)
                )
            continue
        if not top:
            continue
        if top in BANNED_IN_CORE:
            problems.append(
                "%s:%d: banned import %r — %s must stay pure stdlib"
                % (relpath, lineno, top, scope)
            )
        elif top in first_party or top in sys.stdlib_module_names:
            continue
        else:
            problems.append(
                "%s:%d: third-party import %r — %s must stay pure stdlib"
                % (relpath, lineno, top, scope)
            )
    return problems


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def lint_tree(root: Path = REPO_ROOT, *, include_tier3: bool = True) -> tuple[list[str], int]:
    """Lint ``root/core`` (and the stdlib-only Tier 3 modules)."""
    root = Path(root)
    problems: list[str] = []
    checked = 0

    core_dir = root / CORE_DIR
    if core_dir.is_dir():
        for path in sorted(core_dir.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            relpath = path.relative_to(root).as_posix()
            depth = len(path.relative_to(core_dir).parts) - 1
            checked += 1
            problems.extend(
                lint_source(
                    _read(path),
                    relpath,
                    mode="core",
                    max_relative_level=max(1, depth + 1),
                )
            )

    if include_tier3:
        for relpath in STDLIB_ONLY_MODULES:
            path = root / relpath
            if not path.is_file():
                problems.append("%s: stdlib-only module is missing" % relpath)
                continue
            checked += 1
            problems.extend(lint_source(_read(path), relpath, mode="stdlib_only"))

    return problems, checked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tier boundary lint (core/ is pure stdlib).")
    parser.add_argument(
        "root",
        nargs="?",
        default=str(REPO_ROOT),
        help="repository root to lint (default: this checkout)",
    )
    parser.add_argument(
        "--core-only",
        action="store_true",
        help="skip the stdlib-only Tier 3 modules",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    problems, checked = lint_tree(root, include_tier3=not args.core_only)

    if not (root / CORE_DIR).is_dir():
        print("ast_lint: no %s/ directory under %s — nothing to check" % (CORE_DIR, root))

    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(
            "ast_lint: FAILED — %d violation(s) across %d file(s)" % (len(problems), checked),
            file=sys.stderr,
        )
        return 1

    print(
        "ast_lint: OK — %d file(s) checked, core/ is pure stdlib, %d banned module(s) absent"
        % (checked, len(BANNED_IN_CORE))
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

