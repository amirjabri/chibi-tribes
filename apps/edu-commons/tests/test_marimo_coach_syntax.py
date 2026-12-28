"""The Marimo coach notebook (Sprint 2 gate 6).

``test_marimo_coach_notebook_compiles_and_no_pyxel_run`` proves the notebook
parses cleanly, contains no ``pyxel.run()`` / ``Ursina().run()`` call, is a real
Marimo app (``mo.App`` + ``@app.cell`` + the ``__main__`` guard), that the AST
gate really refuses launch calls in student code, and that importing
``edu_commons`` never pulls ``marimo``, ``sympy`` or ``z3``.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.verifiers.python_ast_gate import (  # noqa: E402
    check_python_source,
    dotted_callable,
)

NOTEBOOK = ROOT / "apps" / "edu-commons" / "hub_marimo" / "01_game_coach.py"
LAUNCH_CALLS = frozenset({"pyxel.run", "Ursina.run"})


class MarimoCoachNotebookTests(unittest.TestCase):
    def test_marimo_coach_notebook_compiles_and_no_pyxel_run(self):
        self.assertTrue(NOTEBOOK.is_file(), "the coach notebook is missing")
        source = NOTEBOOK.read_text(encoding="utf-8")

        # 1. it parses cleanly as Python
        tree = ast.parse(source, filename=str(NOTEBOOK))

        # 2. no pyxel.run() / Ursina().run() anywhere; the only `.run` is app.run()
        run_calls = []
        launches = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Attribute) or node.func.attr != "run":
                continue
            callee = dotted_callable(node.func)
            run_calls.append(callee)
            if callee in LAUNCH_CALLS or callee.endswith(("pyxel.run", "Ursina.run")):
                launches.append((node.lineno, callee))
        self.assertEqual(launches, [], "the notebook launches a game in-process")
        self.assertEqual(run_calls, ["app.run"])

        # the app.run() call sits inside the __main__ guard
        guards = [
            node
            for node in tree.body
            if isinstance(node, ast.If)
            and isinstance(node.test, ast.Compare)
            and isinstance(node.test.left, ast.Name)
            and node.test.left.id == "__name__"
        ]
        self.assertEqual(len(guards), 1)
        guarded_calls = [
            dotted_callable(node.func)
            for node in ast.walk(guards[0])
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "run"
        ]
        self.assertEqual(guarded_calls, ["app.run"])

        # 3. it is a Marimo app: mo.App, @app.cell cells, marimo import
        self.assertIn("import marimo", source)
        self.assertIn("app = marimo.App(", source)
        cell_count = sum(
            1
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and any(
                isinstance(decorator, ast.Attribute) and decorator.attr == "cell"
                for decorator in node.decorator_list
            )
        )
        self.assertGreaterEqual(cell_count, 15, "expected a multi-cell coach lab")
        self.assertEqual(source.count("@app.cell"), cell_count)

        # 4. the notebook wires the Sprint 1 + Sprint 2 modules, not a copy of them
        for needed in (
            "edu_commons.cognitive_planner",
            "edu_commons.edu_kipu_reducer",
            "edu_commons.llm_worker",
            "edu_commons.profile_store",
            "edu_commons.verifiers.python_ast_gate",
            "core.harness.edu_grammar_ext",
        ):
            self.assertIn(needed, source, "notebook does not use %s" % needed)

        # 5. the AST gate really refuses a launch call in student code
        refused = check_python_source(
            "import pyxel\npyxel.run(update, draw)\n",
            concept_tag="launch",
            forbidden_calls=LAUNCH_CALLS,
        )
        self.assertFalse(refused.passed)
        self.assertEqual(refused.violation_code, "FORBIDDEN_CALL")
        self.assertIn("pyxel.run", refused.counterexample_or_error or "")

        refused_ursina = check_python_source(
            "from ursina import Ursina\nUrsina().run()\n",
            concept_tag="launch",
            allowed_imports=frozenset({"ursina"}),
            forbidden_calls=LAUNCH_CALLS,
        )
        self.assertEqual(refused_ursina.violation_code, "FORBIDDEN_CALL")
        self.assertIn("Ursina.run", refused_ursina.counterexample_or_error or "")

        # ... while ordinary sprite code still passes
        still_ok = check_python_source(
            "import pyxel\n\nsx = 80\n\ndef update():\n    global sx\n    sx = sx + 2\n",
            concept_tag="sprite",
            forbidden_calls=LAUNCH_CALLS,
        )
        self.assertTrue(still_ok.passed, still_ok)

        # 6. importing the package root never pulls marimo / sympy / z3
        probe = (
            "import sys; sys.path[:0] = [%r, %r];"
            "import edu_commons;"
            "print('marimo=%%s sympy=%%s z3=%%s' %% ("
            "'marimo' in sys.modules, 'sympy' in sys.modules, 'z3' in sys.modules))"
        ) % (str(ROOT), str(SRC))
        completed = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "marimo=False sympy=False z3=False")

        # 7. the optional UI extra pins marimo past the CVE floor, not as a core dep
        pyproject = (NOTEBOOK.parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('ui = ["marimo>=0.23.0"]', pyproject)
        core_deps = pyproject.split("dependencies = [", 1)[1].split("]", 1)[0]
        self.assertNotIn("marimo", core_deps)


if __name__ == "__main__":
    unittest.main()
