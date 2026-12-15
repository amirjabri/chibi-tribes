"""Import boundaries, enforced instead of asserted in prose.

``docs/ARCHITECTURE.md`` claims four rings and ``docs/glyphlang.md`` claims the
kernel needs only pydantic + numpy and that the adapters add nothing. These
tests parse every ring module and fail on an upward import, a web dependency in
the kernel, a third-party dependency in the adapters, or an eager legacy load.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Kernel modules: may import stdlib, numpy, pydantic and siblings only.
KERNEL = (
    "radical_grammar.py",
    "operators.py",
    "physics_verifier.py",
    "dag.py",
    "cot.py",
    "octave_frame.py",
    "barriers.py",
    "config.py",
)
#: Adapters: stdlib + siblings only (no third-party at all).
ADAPTERS = ("telemetry.py",)
WEB = frozenset({"fastapi", "starlette", "uvicorn"})
FORBIDDEN_EVERYWHERE = WEB | {"httpx", "flask", "requests"}


def package_dir() -> Path:
    real = ROOT / "glyphlang"
    if (real / "radical_grammar.py").is_file():
        return real
    return ROOT / "backend" / "glyphlang"


def _imports(path: Path):
    """Yield ``(top_level_name, relative_level)`` for every import in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".", 1)[0], 0
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                yield None, node.level
            else:
                yield (node.module or "").split(".", 1)[0], 0


class RingTests(unittest.TestCase):
    def ceiling(self, filename: str) -> int:
        # Federation subpackages sit one level deeper, so ``..sibling`` is
        # still inside the library; top-level modules may only use ``.sibling``.
        return 2 if filename.startswith("federation/") else 1

    def violations(self, filenames, allowed_third_party):
        base = package_dir()
        problems = []
        for filename in filenames:
            path = base / filename
            for top, level in _imports(path):
                if level:
                    if level > self.ceiling(filename):
                        problems.append("%s: relative level %d escapes the library" % (filename, level))
                    continue
                if top in FORBIDDEN_EVERYWHERE or top == "backend":
                    problems.append("%s: imports %s" % (filename, top))
                elif top not in sys.stdlib_module_names and top not in allowed_third_party:
                    problems.append("%s: unexpected dependency %s" % (filename, top))
        return problems

    def test_kernel_has_no_web_or_legacy_dependency(self):
        problems = self.violations(KERNEL, {"numpy", "pydantic"})
        self.assertEqual(problems, [], "kernel ring violations: %s" % problems)

    def test_adapters_add_no_third_party_dependency(self):
        base = package_dir()
        files = list(ADAPTERS) + [
            "federation/" + path.name for path in sorted((base / "federation").glob("*.py"))
        ]
        problems = self.violations(files, set())
        self.assertEqual(problems, [], "adapter ring violations: %s" % problems)

    def test_importing_the_library_does_not_pull_the_web_stack(self):
        package = "glyphlang"
        if not (ROOT / "glyphlang" / "radical_grammar.py").is_file():
            package = "backend.glyphlang"
        probe = (
            "import sys; "
            "sys.path.insert(0, %r); "
            "import %s; "
            "print('fastapi=' + str('fastapi' in sys.modules)); "
            "print('httpx=' + str('httpx' in sys.modules))"
        ) % (str(ROOT), package)
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("fastapi=False", result.stdout)
        self.assertIn("httpx=False", result.stdout)


if __name__ == "__main__":
    unittest.main()
