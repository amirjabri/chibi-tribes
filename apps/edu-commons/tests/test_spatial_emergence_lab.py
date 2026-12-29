"""Spatial 2D embodied emergence lab verification tests."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
APP_ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT), str(SRC), str(APP_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from benchmarks.emergence_lab import (  # noqa: E402
    REPORT_JSON_FILENAME,
    REPORT_MD_FILENAME,
    render_markdown,
    run_emergence_experiment,
)
from edu_commons.tribal_circle import ORGANISM_ROSTER  # noqa: E402

SPATIAL_BLOCKS = (
    "resource_sustainability",
    "fallow_rescue",
    "spatial_dynamics",
    "communication_gating",
    "reputation_divergence",
)
SPATIAL_HEADINGS = (
    "## Spatial Ecology & Fallow Rescue",
    "## Spatial Clustering vs. Seat-6 Dispersion",
    "## Hearing Coverage & Distance-Gated Kula",
    "## Peer Reputation Matrix & Epoch Divergence",
)


def _assert_finite_numbers(test: unittest.TestCase, payload, path: str = "") -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            _assert_finite_numbers(test, value, "%s.%s" % (path, key))
    elif isinstance(payload, (list, tuple)):
        for index, value in enumerate(payload):
            _assert_finite_numbers(test, value, "%s[%d]" % (path, index))
    elif isinstance(payload, bool):
        return
    elif isinstance(payload, (int, float)):
        test.assertTrue(
            math.isfinite(float(payload)), "non-finite number at %s" % path
        )


class SpatialEmergenceLabTests(unittest.TestCase):
    def test_spatial_emergence_lab_analytic_metrics_and_conservation(self):
        rotating = run_emergence_experiment(
            ticks=60,
            dream_every=20,
            archetype="rotating_cohort",
            mode="analytic",
            seed=42,
            spatial_mode=True,
        )
        hoarding = run_emergence_experiment(
            ticks=60,
            dream_every=20,
            archetype="hoarding_sprinter",
            mode="analytic",
            seed=42,
            spatial_mode=True,
        )
        summaries = {"rotating_cohort": rotating, "hoarding_sprinter": hoarding}
        for name, summary in summaries.items():
            self.assertEqual(summary["mode"], "analytic")
            self.assertLessEqual(summary["conservation_max_err"], 1e-4)
            self.assertTrue(summary.get("spatial_mode"))
            metrics = summary.get("spatial_metrics") or {}
            self.assertEqual(set(metrics), set(SPATIAL_BLOCKS))
            _assert_finite_numbers(self, metrics)
            resource = metrics["resource_sustainability"]
            self.assertGreater(resource["mean_total_node_energy"], 0.0)
            self.assertLessEqual(resource["mean_total_node_energy"], 4.0)
            self.assertGreaterEqual(resource["min_total_node_energy"], 0.0)
            self.assertGreaterEqual(resource["final_total_node_energy"], 0.0)
            self.assertIn("collapse_free", resource)
            self.assertIsInstance(resource["collapse_free"], bool)
            self.assertGreaterEqual(resource["estimated_harvest_events"], 1)
            self.assertGreaterEqual(resource["node_depletion_ticks"], 0)
            self.assertEqual(
                sorted(metrics["reputation_divergence"]["final_reputation_matrix"]),
                sorted(ORGANISM_ROSTER),
            )
            for organism_id in ORGANISM_ROSTER:
                self.assertIn(
                    "player",
                    metrics["reputation_divergence"]["final_reputation_matrix"][
                        organism_id
                    ],
                )
            communication = metrics["communication_gating"]
            self.assertGreaterEqual(
                communication["mean_hearing_coverage"], 0.0
            )
            self.assertLessEqual(
                communication["mean_hearing_coverage"], 1.0
            )
            self.assertGreaterEqual(communication["full_hearing_rate"], 0.0)
            self.assertLessEqual(communication["full_hearing_rate"], 1.0)
            self.assertGreaterEqual(communication["blind_peer_events"], 0)
            self.assertGreaterEqual(communication["in_range_kula_handoffs"], 0)
            self.assertGreaterEqual(
                communication["out_of_range_kula_clamps"], 0
            )
            fallow = metrics["fallow_rescue"]
            self.assertGreaterEqual(fallow["rescue_rate"], 0.0)
            self.assertLessEqual(fallow["rescue_rate"], 1.0)
            self.assertGreaterEqual(fallow["recovery_rate"], 0.0)
            self.assertLessEqual(fallow["recovery_rate"], 1.0)
            dynamics = metrics["spatial_dynamics"]
            shares = dynamics["intent_shares"]
            self.assertEqual(
                sorted(shares),
                sorted(
                    (
                        "APPROACH_PEER",
                        "DORMANT_FALLOW",
                        "SEEK_HEARTH",
                        "SEEK_RESOURCE",
                        "SWARMALATOR_ORBIT",
                    )
                ),
            )
            self.assertAlmostEqual(sum(shares.values()), 1.0, places=2)
            for value in shares.values():
                self.assertGreaterEqual(value, 0.0)
                self.assertLessEqual(value, 1.0)
            self.assertGreaterEqual(dynamics["mean_pairwise_distance"], 0.0)
            self.assertLessEqual(
                dynamics["min_pairwise_distance"],
                dynamics["max_pairwise_distance"],
            )
            epochs = metrics["reputation_divergence"]["reputation_by_epoch"]
            self.assertEqual(len(epochs), summary["dreams_run"])
            self.assertGreaterEqual(
                communication["out_of_range_kula_clamps"]
                + communication["blind_peer_events"],
                1,
                "%s did not exercise any distance gating" % name,
            )
            for entry in epochs:
                self.assertIn("epoch", entry)
                self.assertIn("pairwise_reputation_l1", entry)
                self.assertIn("mean_org_reputation_spread", entry)
                for organism_id in ORGANISM_ROSTER:
                    self.assertIn(
                        organism_id, entry.get("trust_player") or {}
                    )

    def test_spatial_emergence_lab_compare_mode_with_live_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            result = run_emergence_experiment(
                ticks=60,
                dream_every=20,
                archetype="rotating_cohort",
                mode="compare",
                seed=42,
                out_dir=out_dir,
                spatial_mode=True,
            )
            self.assertEqual(result["mode"], "compare")
            self.assertTrue(result.get("spatial_mode"))
            for label in ("analytic", "sidecar"):
                summary = result[label]
                metrics = summary.get("spatial_metrics") or {}
                self.assertEqual(set(metrics), set(SPATIAL_BLOCKS))
                _assert_finite_numbers(self, metrics)
                self.assertGreater(
                    metrics["resource_sustainability"][
                        "mean_total_node_energy"
                    ],
                    0.0,
                )
                epochs = metrics["reputation_divergence"][
                    "reputation_by_epoch"
                ]
                self.assertEqual(len(epochs), summary["dreams_run"])
                for entry in epochs:
                    self.assertIn("epoch", entry)
                    self.assertIn("pairwise_reputation_l1", entry)
                    self.assertIn("mean_org_reputation_spread", entry)
                    self.assertIn(
                        entry["epoch"], range(1, summary["dreams_run"] + 1)
                    )
                    for organism_id in ORGANISM_ROSTER:
                        self.assertIn(
                            organism_id, entry.get("player_trust") or {}
                        )
                self.assertTrue(
                    (out_dir / label / REPORT_JSON_FILENAME).is_file()
                )
                self.assertTrue((out_dir / label / REPORT_MD_FILENAME).is_file())
            sidecar = result["sidecar"]
            training = sidecar["jepa_training_summary"]
            self.assertGreaterEqual(training["epochs_trained"], 2)
            self.assertGreaterEqual(training["offline_dream_epochs"], 2)
            self.assertGreater(training["min_dim_std"], 0.1)
            combined = json.loads(
                (out_dir / REPORT_JSON_FILENAME).read_text(encoding="utf-8")
            )
            self.assertIn("spatial_metrics", combined["comparison"])
            markdown = (out_dir / REPORT_MD_FILENAME).read_text(
                encoding="utf-8"
            )
            for heading in SPATIAL_HEADINGS:
                self.assertIn(heading, markdown)
            self.assertIn("| metric | analytic | sidecar | delta |", markdown)

    def test_spatial_emergence_lab_byte_identical_determinism_and_non_spatial_compat(
        self,
    ):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            first_dir = Path(first)
            second_dir = Path(second)
            for directory in (first_dir, second_dir):
                run_emergence_experiment(
                    ticks=40,
                    dream_every=20,
                    archetype="rotating_cohort",
                    mode="analytic",
                    seed=42,
                    out_dir=directory,
                    spatial_mode=True,
                )
            for filename in (REPORT_JSON_FILENAME, REPORT_MD_FILENAME):
                self.assertEqual(
                    (first_dir / filename).read_bytes(),
                    (second_dir / filename).read_bytes(),
                    "%s must be byte-identical across runs" % filename,
                )
            json_text = (first_dir / REPORT_JSON_FILENAME).read_text(
                encoding="utf-8"
            )
            self.assertNotIn(str(first_dir), json_text)
            self.assertNotIn("timestamp", json_text.lower())
            markdown = (first_dir / REPORT_MD_FILENAME).read_text(
                encoding="utf-8"
            )
            for heading in SPATIAL_HEADINGS:
                self.assertIn(heading, markdown)

        legacy = run_emergence_experiment(
            ticks=40,
            dream_every=20,
            archetype="rotating_cohort",
            mode="analytic",
            seed=42,
        )
        self.assertNotIn("spatial_metrics", legacy)
        self.assertNotIn("spatial_mode", legacy)
        for key in (
            "archetype",
            "audit_ticks",
            "broker_share",
            "conservation_max_err",
            "dream_every",
            "dreams_run",
            "epochs",
            "jepa_source_counts",
            "jepa_training_summary",
            "kula",
            "kuramoto",
            "mode",
            "predictor",
            "probe_divergence_by_epoch",
            "schema_version",
            "seat6",
            "seed",
            "ticks",
        ):
            self.assertIn(key, legacy)
        legacy_markdown = render_markdown(legacy)
        self.assertNotIn("Spatial Ecology & Fallow Rescue", legacy_markdown)
        self.assertNotIn(
            "Spatial Clustering vs. Seat-6 Dispersion", legacy_markdown
        )


if __name__ == "__main__":
    unittest.main()