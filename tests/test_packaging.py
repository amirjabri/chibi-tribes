"""The public surface: ``import glyphlang`` must work and be the real package.

The kernel used to live at ``backend.glyphlang`` behind a shim; it is now the
top-level ``glyphlang`` package, ``backend`` is the harness that imports it, and
the wheel ships the library only.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import glyphlang

ROOT = Path(__file__).resolve().parent.parent


class PackagingTests(unittest.TestCase):
    def test_public_names_are_the_kernel_objects(self):
        from glyphlang import radical_grammar

        self.assertIs(glyphlang.Triad, radical_grammar.Triad)
        self.assertIs(glyphlang.Holon, radical_grammar.Holon)
        self.assertIs(glyphlang.clamp_stock, radical_grammar.clamp_stock)
        self.assertEqual(glyphlang.STOCK_MIN, 0.05)
        self.assertEqual(glyphlang.STOCK_MAX, 0.98)
        self.assertEqual(glyphlang.COUPLING_BUDGET, 0.05)
        for name in ("TopologyCompiler", "CompiledTopology", "TelemetryBridge"):
            self.assertIn(name, glyphlang.__all__)

    def test_the_kernel_package_owns_its_modules(self):
        self.assertTrue((ROOT / "glyphlang" / "radical_grammar.py").is_file())
        self.assertFalse((ROOT / "backend" / "glyphlang").exists())

    def test_pyproject_declares_the_real_dependency_floor(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "glyphlang"', text)
        # The kernel is small, not dependency-free: saying otherwise would be a
        # lie the user meets on the first import.
        self.assertIn("pydantic", text)
        self.assertIn("numpy", text)
        for package in ("glyphlang", "glyphlang.federation"):
            self.assertIn('"%s"' % package, text)
        # The harness is not part of the wheel: it runs from a checkout.
        self.assertNotIn('"backend"', text.split("[tool.setuptools]", 1)[1])

    def test_backend_reexports_the_kernel_version(self):
        import backend

        self.assertEqual(backend.__version__, glyphlang.__version__)

    def test_example_topology_compiles_through_the_public_api(self):
        compiled = glyphlang.TopologyCompiler.from_file(
            ROOT / "examples" / "bioregion_mesh.json"
        ).compile()
        self.assertEqual(compiled.dag.key, "bioregion_mesh")
        self.assertEqual(len(compiled.dag.nodes), 3)
        self.assertTrue(glyphlang.audit_topology(compiled)["ok"])


if __name__ == "__main__":
    unittest.main()
