"""The public surface: ``import glyphlang`` must work, and must be the same objects.

A shim that re-exported *copies* would be worse than no shim at all, so the tests
assert identity against the kernel modules, not just that the names exist.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import glyphlang

ROOT = Path(__file__).resolve().parent.parent


class ShimTests(unittest.TestCase):
    def test_shim_reexports_the_kernel_objects(self):
        from backend.glyphlang import radical_grammar

        self.assertIs(glyphlang.Triad, radical_grammar.Triad)
        self.assertIs(glyphlang.Holon, radical_grammar.Holon)
        self.assertIs(glyphlang.clamp_stock, radical_grammar.clamp_stock)
        self.assertEqual(glyphlang.STOCK_MIN, 0.05)
        self.assertEqual(glyphlang.STOCK_MAX, 0.98)
        self.assertEqual(glyphlang.COUPLING_BUDGET, 0.05)
        for name in ("TopologyCompiler", "CompiledTopology", "TelemetryBridge"):
            self.assertIn(name, glyphlang.__all__)

    def test_pyproject_declares_the_real_dependency_floor(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('name = "glyphlang"', text)
        # The kernel is small, not dependency-free: saying otherwise would be a
        # lie the user meets on the first import.
        self.assertIn("pydantic", text)
        self.assertIn("numpy", text)
        for package in ("backend.glyphlang", "backend.glyphlang.federation", "glyphlang"):
            self.assertIn('"%s"' % package, text)

    def test_example_topology_compiles_through_the_shim(self):
        compiled = glyphlang.TopologyCompiler.from_file(
            ROOT / "examples" / "bioregion_mesh.json"
        ).compile()
        self.assertEqual(compiled.dag.key, "bioregion_mesh")
        self.assertEqual(len(compiled.dag.nodes), 3)
        self.assertTrue(glyphlang.audit_topology(compiled)["ok"])


if __name__ == "__main__":
    unittest.main()
