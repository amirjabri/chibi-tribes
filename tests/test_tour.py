"""The tour page must stay true to what ``demo/tour.py`` actually prints.

``docs/TOUR.md`` quotes the output of the three headless tour steps. This test
runs the tour once and asserts that every line of every ```text block appears
verbatim, so a number that moves fails here instead of quietly turning the tour
into fiction.
"""

from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOUR_DOC = ROOT / "docs" / "TOUR.md"
TEXT_BLOCK = re.compile(r"```text\n(.*?)```", re.DOTALL)


class TourTruthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        result = subprocess.run(
            [sys.executable, "demo/tour.py"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        cls.code = result.returncode
        cls.output = result.stdout

    def test_tour_exits_cleanly(self):
        self.assertEqual(self.code, 0, self.output[-2000:])

    def test_quoted_output_is_verbatim(self):
        body = TOUR_DOC.read_text(encoding="utf-8")
        blocks = TEXT_BLOCK.findall(body)
        self.assertTrue(blocks, "docs/TOUR.md quotes no measured output")
        missing = []
        for block in blocks:
            for line in block.strip("\n").splitlines():
                line = line.strip()
                if line and line not in self.output:
                    missing.append(line)
        self.assertEqual(missing, [], "TOUR.md quotes lines the tour does not print: %s" % missing)

    def test_readme_links_the_tour(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/TOUR.md", readme)


if __name__ == "__main__":
    unittest.main()
