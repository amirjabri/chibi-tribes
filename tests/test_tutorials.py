"""The deep-dive tutorials must still be true.

``docs/tutorials/index.md`` promises that every number quoted in a lesson is the
number this repository actually produces. That promise is only worth something if
it is checked, so this module runs each ``examples/tutorials/run_tutorial_N.py``
and asserts that every line of every ``text`` block in the matching lesson appears
verbatim in the script's output.

A code change that moves a number therefore fails here, naming the stale line,
instead of quietly turning the documentation into fiction.

Run with::

    python -m unittest tests.test_tutorials -v
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TUTORIALS = ROOT / "docs" / "tutorials"
SCRIPTS = ROOT / "examples" / "tutorials"

#: lesson file -> script that produces the numbers it quotes
PAIRS = {
    "library/01-first-dag.md": "run_tutorial_1.py",
    "library/02-telemetry-bridge.md": "run_tutorial_2.py",
    "library/03-llm-firewall.md": "run_tutorial_3.py",
    "library/04-mesh-federation.md": "run_tutorial_4.py",
}

#: ```text fenced blocks are program output and must match; ```python and ```json
#: are illustrative and are not checked.
TEXT_BLOCK = re.compile(r"```text\n(.*?)```", re.DOTALL)


def run_script(path: Path) -> tuple:
    """Import a tutorial script as a module and run its ``main`` in-process.

    Importing once and calling ``main()`` beats ``subprocess`` here by an order of
    magnitude: the heavy imports (pydantic, numpy) are paid once for all four
    lessons instead of four times.
    """
    spec = importlib.util.spec_from_file_location("tutorial_%s" % path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = module.main()
        if asyncio.iscoroutine(code):
            code = asyncio.run(code)
    return code, buffer.getvalue()


class TutorialTruthTests(unittest.TestCase):
    """Every quoted output line is real output of this working tree."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.runs = {lesson: run_script(SCRIPTS / script) for lesson, script in PAIRS.items()}

    def test_every_script_runs_cleanly(self):
        for lesson, (code, _output) in self.runs.items():
            self.assertEqual(code, 0, "%s returned %r" % (PAIRS[lesson], code))

    def test_quoted_output_is_verbatim(self):
        for lesson, (_code, produced) in self.runs.items():
            body = (TUTORIALS / lesson).read_text(encoding="utf-8")
            blocks = TEXT_BLOCK.findall(body)
            self.assertTrue(blocks, "%s quotes no measured output" % lesson)
            missing = []
            for block in blocks:
                for line in block.strip("\n").splitlines():
                    line = line.strip()
                    if line and line not in produced:
                        missing.append(line)
            self.assertEqual(
                missing,
                [],
                "%s quotes lines the script does not print (stale lesson): %s"
                % (lesson, missing),
            )

    def test_every_lesson_is_listed_in_the_index(self):
        index = (TUTORIALS / "index.md").read_text(encoding="utf-8")
        for lesson in PAIRS:
            self.assertIn("(%s)" % lesson, index, "index.md omits %s" % lesson)


if __name__ == "__main__":
    unittest.main()
