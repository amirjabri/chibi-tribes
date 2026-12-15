#!/usr/bin/env python3
"""The five-minute tour: every headless claim in the README, runnable in one go.

    python demo/tour.py

Runs the three deterministic demonstrations (the compiler invariant card, the
four smart-grid scenarios, the first library tutorial), prints the studio
commands for the interactive half, and exits non-zero if any step fails.
``tests/test_tour.py`` asserts that every line quoted in ``docs/TOUR.md`` is
really printed here, so the tour page cannot drift from the engine.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[1]

#: (title, display command, argv)
STEPS: List[Tuple[str, str, List[str]]] = [
    (
        "1. The compiler: eight Ostrom invariants, measured",
        "python -m glyphlang.compiler examples/bioregion_mesh.json",
        [sys.executable, "-m", "glyphlang.compiler", "examples/bioregion_mesh.json"],
    ),
    (
        "2. The field demos: four smart-grid scenarios",
        "python demo/smart_grid/run_all_scenarios.py",
        [sys.executable, "demo/smart_grid/run_all_scenarios.py"],
    ),
    (
        "3. The library: a conserved-flow DAG, four ticks",
        "python examples/tutorials/run_tutorial_1.py",
        [sys.executable, "examples/tutorials/run_tutorial_1.py"],
    ),
]

STUDIO = """\
4. The studio (interactive):

    python -m backend --serve            # http://127.0.0.1:8765/
    /              radical-algebra studio
    /?demo=1       silent demo: every word suppressed
    /?selftest=1   in-browser render self-test

5. The whole gate:

    python -m unittest discover -s tests
"""


def run_step(title: str, display: str, argv: List[str]) -> int:
    print("=" * 72)
    print(title)
    print("$ " + display)
    print("-" * 72)
    result = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True)
    if result.stdout.strip():
        print(result.stdout.rstrip())
    if result.stderr.strip():
        print(result.stderr.rstrip(), file=sys.stderr)
    if result.returncode:
        print("FAILED with exit code %d" % result.returncode)
    return result.returncode


def main() -> int:
    codes = [run_step(title, display, cmd) for title, display, cmd in STEPS]
    print("=" * 72)
    print(STUDIO.rstrip())
    return 1 if any(codes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
