"""Documentation integrity.

A README screenshot that 404s is the cheapest way for a project to look
abandoned, so every local link and image referenced from the docs is checked
against the filesystem, and the tutorial index must list every lesson.

Run with::

    python -m unittest tests.test_docs -v
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TUTORIALS = ROOT / "docs" / "tutorials"

#: ``[text](target)`` and ``![alt](target)``; targets may carry a ``#anchor``.
LINK = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
REMOTE = ("http://", "https://", "mailto:", "#")


def markdown_files():
    files = [ROOT / "README.md"]
    if (ROOT / "docs").is_dir():
        files.extend(sorted((ROOT / "docs").rglob("*.md")))
    return [path for path in files if path.exists()]


class DocLinkTests(unittest.TestCase):
    def test_every_local_link_and_image_resolves(self):
        missing = []
        for path in markdown_files():
            for target in LINK.findall(path.read_text(encoding="utf-8")):
                if target.startswith(REMOTE):
                    continue
                clean = target.split("#", 1)[0].strip()
                if not clean:
                    continue
                if not (path.parent / clean).resolve().exists():
                    missing.append(
                        "%s -> %s" % (path.relative_to(ROOT), target)
                    )
        self.assertEqual(missing, [], "broken local links: %s" % missing)

    def test_tutorial_index_lists_every_lesson(self):
        index = (TUTORIALS / "index.md").read_text(encoding="utf-8")
        lessons = sorted(
            str(path.relative_to(TUTORIALS))
            for path in TUTORIALS.rglob("*.md")
            if path.name != "index.md"
        )
        self.assertTrue(lessons, "no tutorial lessons found")
        for name in lessons:
            self.assertIn("(%s)" % name, index, "index.md omits %s" % name)

    def test_readme_links_the_tutorials(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/tutorials/index.md", readme)

    def test_hero_image_is_committed(self):
        # The README embeds it, so the file has to exist in the tree.
        self.assertTrue((ROOT / "docs" / "silent_demo.png").is_file())

    def test_readme_lists_every_kernel_module(self):
        # The layout section must not silently omit a new kernel module.
        package = ROOT / "glyphlang"
        if not (package / "radical_grammar.py").is_file():
            package = ROOT / "backend" / "glyphlang"
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        modules = sorted(
            path.name
            for path in package.glob("*.py")
            if path.name != "__init__.py"
        )
        missing = [name for name in modules if name not in readme]
        self.assertEqual(missing, [], "README layout omits kernel modules: %s" % missing)


if __name__ == "__main__":
    unittest.main()
