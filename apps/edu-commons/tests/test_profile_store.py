"""Portable save slots (Sprint 2 gate 2).

``test_profile_store_atomic_save_and_path_traversal_blocked`` proves the atomic
round trip (temp file + fsync + replace, nothing left behind), that ``../escape``
style ids and zone-escaping symlinks are refused, and that manifest overrides
which weaken ``viability_floors`` — or supply an unsafe pacing prior — raise
``CharterViolation``.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.harness.canonical import canonical_json  # noqa: E402
from core.harness.charter import CharterViolation  # noqa: E402
from edu_commons.manifest_schema import load_manifest  # noqa: E402
from edu_commons.profile_store import (  # noqa: E402
    PRIMITIVES,
    TACTICS,
    PacingPriors,
    ProfileStore,
    ProfileStoreError,
    StudentCognitiveProfile,
    TransferSeed,
    apply_profile_priors_to_manifest,
    atomic_write_text,
    default_profile,
    profile_path,
)


class ProfileStoreTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.saves = root / "saves"
        self.packs = root / "packs"
        self.zones = self.manifest.storage_zones(
            env={"EDU_SAVES_DIR": str(self.saves), "EDU_PACKS_DIR": str(self.packs)},
            app_root="/srv/edu-commons",
        )

    def test_profile_store_atomic_save_and_path_traversal_blocked(self):
        store = ProfileStore(self.zones)

        # -- schema shape --------------------------------------------------
        profile = default_profile("student-001")
        self.assertEqual(
            sorted(profile.to_dict()),
            [
                "pacing_priors",
                "pending_transfer_seeds",
                "primitives",
                "schema_version",
                "sessions_completed",
                "student_id",
                "tactic_weights",
            ],
        )
        self.assertEqual(sorted(profile.to_dict()["primitives"]), sorted(PRIMITIVES))
        self.assertEqual(sorted(profile.to_dict()["tactic_weights"]), sorted(TACTICS))
        self.assertEqual(profile.schema_version, "1.0")
        self.assertEqual(set(profile.tactic_weights.values()), {0.5})
        for name in PRIMITIVES:
            state = profile.primitives[name]
            self.assertEqual(
                (state.mastery, state.uncertainty, state.last_transfer_sessions_ago),
                (0.5, 0.25, 0),
            )

        # -- mutate, then atomic round trip --------------------------------
        profile.sessions_completed = 3
        profile.primitives["causal_prediction"].mastery = 0.72
        profile.primitives["causal_prediction"].uncertainty = 0.18
        profile.primitives["causal_prediction"].last_transfer_sessions_ago = 2
        profile.tactic_weights["bridge_symbolic_first"] = 0.80
        profile.pacing_priors = PacingPriors(
            optimal_chunk_lines=10,
            fallow_enter_reserves=0.25,
            fallow_release_reserves=0.75,
        )
        profile.pending_transfer_seeds.append(
            TransferSeed(
                "seed-1", "constraint_logic", "pyxel", "sympy", due_after_sessions=2
            )
        )

        path = store.save(profile)
        self.assertEqual(path, self.saves / "student-001" / "student_cognitive_profile.json")
        self.assertEqual(
            [entry.name for entry in path.parent.iterdir()],
            [path.name],
            "an atomic save must leave no temp file behind",
        )
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        envelope = json.loads(text)
        self.assertEqual(sorted(envelope), ["digest", "profile"])
        self.assertEqual(canonical_json(envelope), text.strip())

        loaded = store.load("student-001")
        self.assertEqual(loaded.to_dict(), profile.to_dict())
        self.assertEqual(loaded.digest(), profile.digest())
        self.assertEqual(
            store.load("student-999").digest(), default_profile("student-999").digest()
        )
        with self.assertRaises(ProfileStoreError):
            store.load("student-999", create_if_missing=False)

        # -- tampering is caught by the digest -----------------------------
        tampered = json.loads(text)
        tampered["profile"]["primitives"]["causal_prediction"]["mastery"] = 0.99
        path.write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(CharterViolation):
            store.load("student-001")

        # -- bounds are enforced on load too --------------------------------
        broken = profile.to_dict()
        broken["primitives"]["causal_prediction"]["uncertainty"] = 0.90
        with self.assertRaises(CharterViolation):
            StudentCognitiveProfile.from_dict(broken)
        missing = profile.to_dict()
        del missing["tactic_weights"]["scaffold_socratic"]
        with self.assertRaises(CharterViolation):
            StudentCognitiveProfile.from_dict(missing)

        # -- path traversal and bad ids are refused before any I/O ---------
        for bad_id in (
            "../escape",
            "a/b",
            "..",
            "",
            "x" * 49,
            "student 001",
            "student/../../etc",
            "student-001\n",
        ):
            with self.subTest(student_id=bad_id):
                with self.assertRaises(CharterViolation):
                    profile_path(bad_id, self.zones)

        # -- a symlink that escapes the save zone is refused ----------------
        self.saves.mkdir(parents=True, exist_ok=True)
        self.packs.mkdir(parents=True, exist_ok=True)
        (self.saves / "linked").symlink_to("/etc")
        (self.saves / "sneaky").symlink_to(self.packs)
        for escape_id in ("linked", "sneaky"):
            with self.subTest(student_id=escape_id):
                with self.assertRaises(CharterViolation):
                    profile_path(escape_id, self.zones)

        # -- a failed replace cleans up its temp file ----------------------
        blocked = self.saves / "blocked"
        blocked.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(OSError):
            atomic_write_text(blocked, "data")
        self.assertEqual(
            [entry.name for entry in self.saves.iterdir() if entry.name.startswith(".")],
            [],
        )

        # -- floors cannot be weakened through an override ------------------
        for override in (
            {"airgap_enforced": False},
            {"deterministic_grading_required": False},
            {"preserve_error_traces": False},
            {"solo_demurrage_bypass": False},
            {"max_code_lines_per_turn": 99},
            {"max_slew_per_event": 0.90},
        ):
            with self.subTest(override=override):
                with self.assertRaises(CharterViolation):
                    self.manifest.override(viability_floors=override)

        # -- a prior merge only touches tunable_charter ---------------------
        merged = apply_profile_priors_to_manifest(profile, self.manifest)
        self.assertAlmostEqual(merged.tunable_charter.fallow_enter_reserves, 0.25)
        self.assertAlmostEqual(merged.tunable_charter.fallow_release_reserves, 0.75)
        self.assertEqual(
            merged.viability_floors.to_dict(), self.manifest.viability_floors.to_dict()
        )
        self.assertAlmostEqual(self.manifest.tunable_charter.fallow_enter_reserves, 0.30)

        # -- an unsafe prior raises instead of taking effect ----------------
        unsafe = default_profile("student-002")
        unsafe.pacing_priors = PacingPriors(
            optimal_chunk_lines=10,
            fallow_enter_reserves=0.90,
            fallow_release_reserves=0.95,
        )
        with self.assertRaises(CharterViolation):
            apply_profile_priors_to_manifest(unsafe, self.manifest)
        with self.assertRaises(CharterViolation):
            PacingPriors(
                optimal_chunk_lines=10,
                fallow_enter_reserves=0.80,
                fallow_release_reserves=0.30,
            )
        with self.assertRaises(CharterViolation):
            PacingPriors(optimal_chunk_lines=40)


if __name__ == "__main__":
    unittest.main()
