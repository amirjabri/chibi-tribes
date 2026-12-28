"""The Kipu graph reducer (gate 10).

``test_edu_kipu_reducer_snapshot_and_determinism`` covers the slew clamp
(``<= 0.15`` per event), the two-threshold fallow hysteresis, the solo
demurrage bypass, a validated round trip through ``snapshot_from_dict`` —
including the Tier 3B sidecar — and bit-exact replay digests.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.harness.canonical import canonical_sha256  # noqa: E402
from core.harness.charter import CharterViolation  # noqa: E402
from core.harness.graph_snapshot import SnapshotError, snapshot_from_dict  # noqa: E402
from edu_commons.edu_kipu_reducer import (  # noqa: E402
    HEARTH_NODES,
    EventSchemaError,
    HearthConfig,
    POSTURE_FALLOW,
    POSTURE_NOMINAL,
    reducer_from_manifest,
)
from edu_commons.manifest_schema import load_manifest  # noqa: E402

HEX64 = re.compile(r"^[0-9a-f]{64}$")

REPLAY_EVENTS = (
    {"kind": "concept_verified", "magnitude": 0.8, "concept_tag": "slope"},
    {"kind": "tinker_step", "peer_count": 1},
    {"kind": "remix"},
    {"kind": "peer_sync", "peer_count": 3},
    {"kind": "kula_pulse", "peer_count": 3},
    {"kind": "kula_pulse", "peer_count": 2},
    {"kind": "idle", "magnitude": 0.5},
    {"kind": "recall"},
    {"kind": "tinker_step", "peer_count": 2},
    {"kind": "concept_verified"},
)


def load_sidecar():
    """Load apps/dialectic-lab/jepa_sidecar.py by path (the dir has a hyphen)."""
    path = ROOT / "apps" / "dialectic-lab" / "jepa_sidecar.py"
    spec = importlib.util.spec_from_file_location("edu_jepa_sidecar", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class KipuReducerTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()

    def test_edu_kipu_reducer_snapshot_and_determinism(self):
        # -- 1. slew clamp: a raw +0.20 delta lands as +0.15 ----------------
        reducer = reducer_from_manifest(self.manifest)
        outcome = reducer.apply(
            {"kind": "concept_verified", "magnitude": 1.0, "concept_tag": "slope"}
        )
        deltas = dict(outcome.applied_deltas)
        self.assertEqual(deltas["desk"], 0.15)
        self.assertEqual(deltas["memory_jar"], 0.14)
        for _, delta in outcome.applied_deltas:
            self.assertLessEqual(abs(delta), 0.15)
        self.assertEqual(outcome.tick, 1)
        self.assertEqual(outcome.posture, POSTURE_NOMINAL)

        # -- 2. fallow hysteresis: latch, deadband, release ----------------
        reducer = reducer_from_manifest(self.manifest)
        for _ in range(4):
            outcome = reducer.apply({"kind": "tinker_step"})
        self.assertEqual(outcome.posture, POSTURE_FALLOW)
        self.assertGreaterEqual(outcome.heat, 0.75)

        # Cooling below the enter band is not enough: the deadband holds.
        outcome = reducer.apply({"kind": "idle"})
        self.assertLess(outcome.heat, 0.75)
        self.assertGreater(outcome.heat, 0.35)
        self.assertEqual(outcome.posture, POSTURE_FALLOW)

        # Cool right down: heat is fine, reserves are still too low.
        for _ in range(4):
            outcome = reducer.apply({"kind": "idle"})
        self.assertLessEqual(outcome.heat, 0.35)
        self.assertLess(outcome.reserves, 0.72)
        self.assertEqual(outcome.posture, POSTURE_FALLOW)

        # Refill reserves: the third verified concept crosses 0.72 and releases.
        releases = [reducer.apply({"kind": "concept_verified"}) for _ in range(3)]
        self.assertEqual(
            [item.posture for item in releases],
            [POSTURE_FALLOW, POSTURE_FALLOW, POSTURE_NOMINAL],
        )

        # -- 3. solo demurrage bypass --------------------------------------
        solo = reducer_from_manifest(self.manifest)
        solo.apply({"kind": "recall", "peer_count": 1})
        self.assertEqual(solo.banked_credit, 0.05)  # 0.5 * raw memory gain, no decay

        crowd = reducer_from_manifest(self.manifest)
        crowd.apply({"kind": "recall", "peer_count": 2})
        self.assertEqual(crowd.banked_credit, 0.0425)  # 0.05 * 0.85 demurrage

        solo_remix = reducer_from_manifest(self.manifest)
        outcome = solo_remix.apply({"kind": "remix", "peer_count": 1})
        self.assertTrue(outcome.kula_pulse)
        self.assertEqual(outcome.outcome, "applied_solo_kula_pulse")
        self.assertEqual(solo_remix.kula_pulses, 1)

        crowd_remix = reducer_from_manifest(self.manifest)
        outcome = crowd_remix.apply({"kind": "remix", "peer_count": 2})
        self.assertFalse(outcome.kula_pulse)
        self.assertEqual(crowd_remix.kula_pulses, 0)

        # A peer-ring Kula pulse needs kula_ring_min_hops (3) peers.
        too_few = reducer_from_manifest(self.manifest)
        outcome = too_few.apply({"kind": "kula_pulse", "peer_count": 2})
        self.assertEqual(outcome.outcome, "kula_rejected_insufficient_peers")
        self.assertEqual(outcome.applied_deltas, ())
        self.assertEqual(too_few.kula_pulses, 0)
        enough = reducer_from_manifest(self.manifest)
        self.assertTrue(enough.apply({"kind": "kula_pulse", "peer_count": 3}).kula_pulse)
        self.assertEqual(enough.kula_pulses, 1)

        # -- 4. snapshot round trip through snapshot_from_dict -------------
        snapshot = reducer.to_cybernetic_graph_snapshot()
        payload = snapshot.to_dict()
        self.assertEqual(
            sorted(payload),
            [
                "counters",
                "digest",
                "edges",
                "nodes",
                "posture",
                "scalars",
                "tick",
                "version",
            ],
        )
        self.assertEqual(sorted(payload["nodes"]), sorted(HEARTH_NODES))
        self.assertEqual(payload["version"], 1)
        self.assertTrue(snapshot.verify_digest())
        self.assertEqual(snapshot.digest, canonical_sha256(snapshot.payload()))
        self.assertEqual(snapshot_from_dict(payload), snapshot)
        self.assertEqual(snapshot_from_dict(json.loads(json.dumps(payload))), snapshot)

        sidecar = load_sidecar()
        decoded = sidecar.decode(payload)
        self.assertEqual(decoded.digest, snapshot.digest)
        features = sidecar.encode_snapshot(decoded)
        self.assertEqual(len(features), sidecar.FEATURE_DIM)
        self.assertEqual(features, sidecar.encode_snapshot(snapshot_from_dict(payload)))

        tampered = json.loads(json.dumps(payload))
        tampered["nodes"]["desk"] = 0.01
        with self.assertRaises(SnapshotError):
            snapshot_from_dict(tampered)
        with self.assertRaises(SnapshotError):
            snapshot_from_dict({key: payload[key] for key in payload if key != "digest"})
        with self.assertRaises(SnapshotError):
            snapshot_from_dict(dict(payload, extra="nope"))

        # -- 5. bit-exact replay -------------------------------------------
        first = reducer_from_manifest(self.manifest)
        second = reducer_from_manifest(self.manifest)
        first_outcomes = first.apply_all(REPLAY_EVENTS)
        second_outcomes = second.apply_all(REPLAY_EVENTS)
        self.assertEqual(len(first.digest_chain()), len(REPLAY_EVENTS))
        self.assertEqual(first.digest_chain(), second.digest_chain())
        self.assertEqual(
            [item.to_canonical_dict() for item in first_outcomes],
            [item.to_canonical_dict() for item in second_outcomes],
        )
        for digest in first.digest_chain():
            self.assertRegex(digest, HEX64)
        replay = reducer_from_manifest(self.manifest)
        replay.apply_all(REPLAY_EVENTS)
        self.assertEqual(replay.digest_chain(), first.digest_chain())
        self.assertEqual(replay.digest, first.digest)

    def test_reducer_config_and_events_are_guarded(self):
        with self.assertRaises(CharterViolation):
            HearthConfig(max_slew_per_event=0.40)
        with self.assertRaises(CharterViolation):
            HearthConfig(solo_demurrage_bypass=False)
        with self.assertRaises(CharterViolation):
            HearthConfig(demurrage_decay_factor=1.5)
        with self.assertRaises(CharterViolation):
            HearthConfig(kula_ring_min_hops=1)
        with self.assertRaises(EventSchemaError):
            reducer_from_manifest(self.manifest).apply({"kind": "not_a_kind"})
        with self.assertRaises(EventSchemaError):
            reducer_from_manifest(self.manifest).apply({"kind": "idle", "extra": 1})
        with self.assertRaises(CharterViolation):
            reducer_from_manifest(self.manifest).apply({"magnitude": 0.5})


if __name__ == "__main__":
    unittest.main()

