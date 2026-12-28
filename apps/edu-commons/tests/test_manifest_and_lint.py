"""The two governance gates: the import lint and the charter manifest.

``test_ast_lint_blocks_edu_deps_in_core`` proves ``tools/ast_lint.py`` passes on
the checkout and rejects a temp file in ``core/`` that imports ``sympy``,
``z3``, ``pydantic``, ``marimo``, ``pyxel`` or ``torch``.

``test_manifest_rejects_floor_tampering_and_bad_hysteresis`` proves the
immutable floors cannot be weakened and that inverted hysteresis bands raise
``CharterViolation``.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
TOOLS = ROOT / "tools"
for _path in (str(ROOT), str(SRC), str(TOOLS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import ast_lint  # noqa: E402
from edu_commons.manifest_schema import (  # noqa: E402
    CharterViolation,
    ManifestParseError,
    StoragePaths,
    StorageZones,
    load_manifest,
    manifest_from_dict,
    parse_manifest_text,
)


class AstLintGateTests(unittest.TestCase):
    def test_ast_lint_blocks_edu_deps_in_core(self):
        completed = subprocess.run(
            [sys.executable, str(TOOLS / "ast_lint.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("ast_lint: OK", completed.stdout)

        # Every banned module is refused when it appears inside core/.
        for module in ("sympy", "z3", "pydantic", "marimo", "pyxel", "torch"):
            with self.subTest(module=module):
                problems = ast_lint.lint_source(
                    "import %s\n" % module, "core/harness/bad.py", mode="core"
                )
                self.assertTrue(
                    any("banned import %r" % module in problem for problem in problems),
                    problems,
                )

        # A temp tree with one offending core/ module fails the CLI too.
        with tempfile.TemporaryDirectory() as tmp:
            bad_dir = Path(tmp) / "core" / "harness"
            bad_dir.mkdir(parents=True)
            (bad_dir / "bad.py").write_text("import sympy\n", encoding="utf-8")
            problems, checked = ast_lint.lint_tree(Path(tmp), include_tier3=False)
            self.assertEqual(checked, 1)
            self.assertEqual(len(problems), 1, problems)
            self.assertIn("banned import 'sympy'", problems[0])

            cli = subprocess.run(
                [sys.executable, str(TOOLS / "ast_lint.py"), tmp, "--core-only"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cli.returncode, 1)
            self.assertIn("ast_lint: FAILED", cli.stderr)

    def test_ast_lint_covers_the_whole_banned_list_and_dynamic_imports(self):
        for module in sorted(ast_lint.BANNED_IN_CORE):
            with self.subTest(module=module):
                self.assertTrue(
                    ast_lint.lint_source("import %s\n" % module, "core/x.py", mode="core")
                )
                self.assertTrue(
                    ast_lint.lint_source("from %s import thing\n" % module, "core/x.py")
                )
                self.assertTrue(
                    ast_lint.lint_source(
                        '__import__("%s")\n' % module, "core/x.py", mode="core"
                    )
                )
        # stdlib and first-party imports in core/ are fine.
        clean = "import json\nfrom . import canonical\nfrom core.harness import charter\n"
        self.assertEqual(ast_lint.lint_source(clean, "core/harness/ok.py", mode="core"), [])
        # The Tier 3 graders are deliberately *not* held to stdlib-only.
        self.assertNotIn(
            "apps/edu-commons/src/edu_commons/verifiers/sympy_grader.py",
            ast_lint.STDLIB_ONLY_MODULES,
        )


class ManifestCharterTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()

    def test_manifest_rejects_floor_tampering_and_bad_hysteresis(self):
        floors = self.manifest.viability_floors
        self.assertTrue(floors.airgap_enforced)
        self.assertEqual(floors.max_code_lines_per_turn, 15)
        self.assertAlmostEqual(floors.max_slew_per_event, 0.15)
        self.assertTrue(floors.deterministic_grading_required)
        self.assertTrue(floors.preserve_error_traces)
        self.assertTrue(floors.solo_demurrage_bypass)

        tunables = self.manifest.tunable_charter
        self.assertAlmostEqual(tunables.fallow_enter_reserves, 0.30)
        self.assertAlmostEqual(tunables.fallow_enter_heat, 0.75)
        self.assertAlmostEqual(tunables.fallow_release_reserves, 0.72)
        self.assertAlmostEqual(tunables.fallow_release_heat, 0.35)
        self.assertEqual(tunables.max_hint_rung, 3)
        self.assertEqual(tunables.trickster_interval_steps, 2)
        self.assertAlmostEqual(tunables.demurrage_decay_factor, 0.85)
        self.assertEqual(tunables.kula_ring_min_hops, 3)
        self.assertAlmostEqual(tunables.exploration_epsilon, 0.15)
        self.assertEqual(self.manifest.storage_paths.packs_dir, "/var/lib/edu-packs")
        self.assertEqual(self.manifest.storage_paths.saves_dir, "/mnt/student_saves")

        # Every attempt to weaken a floor is refused.
        for override in (
            {"airgap_enforced": False},
            {"deterministic_grading_required": False},
            {"preserve_error_traces": False},
            {"solo_demurrage_bypass": False},
            {"max_code_lines_per_turn": 40},
            {"max_slew_per_event": 0.30},
            {"max_code_lines_per_turn": True},
            {"not_a_floor": True},
        ):
            with self.subTest(override=override):
                with self.assertRaises(CharterViolation):
                    self.manifest.override(viability_floors=override)

        # A stricter floor is allowed, and the manifest is immutable.
        stricter = self.manifest.override(
            viability_floors={"max_code_lines_per_turn": 10, "max_slew_per_event": 0.10}
        )
        self.assertEqual(stricter.viability_floors.max_code_lines_per_turn, 10)
        self.assertAlmostEqual(stricter.viability_floors.max_slew_per_event, 0.10)
        self.assertEqual(self.manifest.viability_floors.max_code_lines_per_turn, 15)

        # Inverted hysteresis bands are refused.
        for override in (
            {"fallow_enter_reserves": 0.55, "fallow_release_reserves": 0.50},
            {"fallow_enter_reserves": 0.50, "fallow_release_reserves": 0.50},
            {"fallow_enter_heat": 0.45, "fallow_release_heat": 0.60},
            {"fallow_enter_heat": 0.60, "fallow_release_heat": 0.60},
        ):
            with self.subTest(override=override):
                with self.assertRaises(CharterViolation):
                    self.manifest.override(tunable_charter=override)

        # Out-of-bounds and unknown tunables are refused.
        for override in (
            {"max_hint_rung": 9},
            {"max_hint_rung": 2.5},
            {"trickster_interval_steps": 0},
            {"exploration_epsilon": 0.90},
            {"kula_ring_min_hops": 1},
            {"demurrage_decay_factor": 0.10},
            {"max_slew_per_event": 0.90},
        ):
            with self.subTest(override=override):
                with self.assertRaises(CharterViolation):
                    self.manifest.override(tunable_charter=override)

        # A legal hot reload lands, and leaves the base manifest untouched.
        reloaded = self.manifest.override(
            tunable_charter={"max_hint_rung": 2, "exploration_epsilon": 0.20}
        )
        self.assertEqual(reloaded.tunable_charter.max_hint_rung, 2)
        self.assertAlmostEqual(reloaded.tunable_charter.exploration_epsilon, 0.20)
        self.assertEqual(self.manifest.tunable_charter.max_hint_rung, 3)
        self.assertNotEqual(reloaded.digest(), self.manifest.digest())

        # A tampered manifest on disk is refused at parse time.
        raw = json.loads(json.dumps(self.manifest.to_dict()))
        raw["viability_floors"]["airgap_enforced"] = False
        with self.assertRaises(CharterViolation):
            manifest_from_dict(raw)
        raw = json.loads(json.dumps(self.manifest.to_dict()))
        raw["tunable_charter"]["fallow_enter_reserves"] = 0.80
        with self.assertRaises(CharterViolation):
            manifest_from_dict(raw)

    def test_manifest_round_trips_and_parses_json_compatible_yaml(self):
        payload = self.manifest.to_dict()
        self.assertEqual(manifest_from_dict(payload).digest(), self.manifest.digest())
        self.assertEqual(len(self.manifest.digest()), 64)

        # JSON is a subset of YAML: the same manifest written as JSON parses.
        from_json = parse_manifest_text(json.dumps(payload))
        self.assertEqual(manifest_from_dict(from_json).digest(), self.manifest.digest())

        # The YAML subset parser rejects what it cannot represent.
        with self.assertRaises(ManifestParseError):
            parse_manifest_text("viability_floors:\n\tairgap_enforced: true\n")
        with self.assertRaises(ManifestParseError):
            parse_manifest_text("- just\n- a list\n")
        with self.assertRaises(ManifestParseError):
            parse_manifest_text("tunable_charter:\n  max_hint_rung: 3\n   extra: 1\n")

        tiers = self.manifest.hardware_tiers
        self.assertEqual(tiers.api_base, "http://127.0.0.1:8080/v1")
        self.assertTrue(tiers.force_nonempty_content)
        self.assertAlmostEqual(tiers.temperature, 0.25)
        self.assertEqual(tiers.port, 8080)
        self.assertEqual(tiers.tier("gpu_vulkan").ctx_size, 8192)
        self.assertEqual(tiers.tier("gpu_cuda").n_gpu_layers, 99)
        self.assertTrue(tiers.tier("gpu_vulkan").flash_attn)
        self.assertEqual(tiers.tier("cpu_fallback").ctx_size, 4096)
        self.assertEqual(tiers.tier("cpu_fallback").n_gpu_layers, 0)
        self.assertFalse(tiers.tier("cpu_fallback").flash_attn)

        # airgap: a remote api_base is refused outright.
        remote = json.loads(json.dumps(payload))
        remote["hardware_tiers"]["api_base"] = "https://api.example.com/v1"
        with self.assertRaises(CharterViolation):
            manifest_from_dict(remote)

    def test_storage_zones_keep_code_packs_and_saves_apart(self):
        zones = self.manifest.storage_zones(env={}, app_root="/srv/edu-commons")
        self.assertEqual(zones.packs_dir, Path("/var/lib/edu-packs"))
        self.assertEqual(zones.saves_dir, Path("/mnt/student_saves"))
        self.assertEqual(zones.app_root, Path("/srv/edu-commons"))
        self.assertFalse(zones.packs_available)

        overridden = self.manifest.storage_zones(
            env={"EDU_PACKS_DIR": "/srv/packs", "EDU_SAVES_DIR": "/media/usb/saves"},
            app_root="/srv/edu-commons",
        )
        self.assertEqual(overridden.packs_dir, Path("/srv/packs"))
        self.assertEqual(overridden.saves_dir, Path("/media/usb/saves"))

        # A writable zone inside a read-only one is refused.
        with self.assertRaises(CharterViolation):
            self.manifest.storage_zones(
                env={"EDU_SAVES_DIR": "/srv/edu-commons/saves"}, app_root="/srv/edu-commons"
            )
        with self.assertRaises(CharterViolation):
            self.manifest.storage_zones(
                env={"EDU_SAVES_DIR": "/var/lib/edu-packs/saves"}, app_root="/srv/edu-commons"
            )
        with self.assertRaises(CharterViolation):
            StoragePaths(packs_dir="relative/packs", saves_dir="/mnt/student_saves")
        with self.assertRaises(CharterViolation):
            StorageZones(
                app_root=Path("/srv/edu-commons"),
                packs_dir=Path("/var/lib/edu-packs"),
                saves_dir=Path("relative/saves"),
            )


if __name__ == "__main__":
    unittest.main()

