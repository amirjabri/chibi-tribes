"""Headless tribal emergence lab: analytic metrics, live sidecar, determinism."""

from __future__ import annotations

import json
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
    run_emergence_experiment,
)
from edu_commons.tribal_circle import ORGANISM_ROSTER  # noqa: E402


class EmergenceLabTests(unittest.TestCase):
    def test_emergence_lab_analytic_metrics_and_conservation(self):
        rotating = run_emergence_experiment(
            ticks=60,
            dream_every=20,
            archetype="rotating_cohort",
            mode="analytic",
            seed=42,
        )
        hoarding = run_emergence_experiment(
            ticks=60,
            dream_every=20,
            archetype="hoarding_sprinter",
            mode="analytic",
            seed=42,
        )
        for summary in (rotating, hoarding):
            self.assertEqual(summary["mode"], "analytic")
            self.assertLessEqual(summary["conservation_max_err"], 1e-4)
            self.assertGreaterEqual(summary["mean_gini"], 0.0)
            self.assertLessEqual(summary["mean_gini"], 1.0)
            self.assertGreater(summary["pairwise_surprise_l1"], 0.0)
            for organism_id in ORGANISM_ROSTER:
                self.assertIn(organism_id, summary["broker_share"])
                self.assertGreater(
                    summary["broker_share"][organism_id], 0.0
                )
            self.assertEqual(
                summary["jepa_source_counts"]["sidecar"], 0
            )
            self.assertEqual(
                summary["jepa_source_counts"]["analytic_fallback"], 60
            )
        self.assertGreaterEqual(hoarding["audit_ticks"], 1)
        self.assertGreaterEqual(hoarding["preemption_count"], 1)
        self.assertGreaterEqual(hoarding["demurrage_events"], 1)
        self.assertGreaterEqual(hoarding["seat6_damp_count"], 1)
        self.assertEqual(hoarding["conservation_max_err"], 0.0)
        self.assertGreater(hoarding["total_kula_circulated"], 0.0)

    def test_emergence_lab_compare_mode_with_live_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            result = run_emergence_experiment(
                ticks=60,
                dream_every=20,
                archetype="rotating_cohort",
                mode="compare",
                seed=42,
                out_dir=out_dir,
            )
            self.assertEqual(result["mode"], "compare")
            self.assertIn("analytic", result)
            self.assertIn("sidecar", result)
            analytic = result["analytic"]
            sidecar = result["sidecar"]
            self.assertEqual(analytic["mode"], "analytic")
            self.assertEqual(sidecar["mode"], "sidecar")
            self.assertGreater(
                sidecar["jepa_source_counts"].get("sidecar", 0), 0
            )
            self.assertEqual(
                sidecar["jepa_source_counts"].get("sidecar"), 60
            )
            self.assertEqual(
                sidecar["jepa_source_counts"].get("analytic_fallback", 0),
                0,
            )
            training = sidecar["jepa_training_summary"]
            self.assertGreaterEqual(training["epochs_trained"], 2)
            self.assertGreaterEqual(training["offline_dream_epochs"], 2)
            self.assertGreater(training["min_dim_std"], 0.1)
            self.assertGreater(training["final_min_dim_std"], 0.1)
            self.assertTrue(training["min_dim_std_by_epoch"])
            for value in training["min_dim_std_by_epoch"]:
                self.assertGreater(value, 0.1)
            self.assertTrue(sidecar["probe_divergence_by_epoch"])
            self.assertEqual(
                len(sidecar["probe_divergence_by_epoch"]),
                sidecar["dreams_run"],
            )
            self.assertTrue(
                (out_dir / "analytic" / REPORT_JSON_FILENAME).is_file()
            )
            self.assertTrue(
                (out_dir / "sidecar" / REPORT_MD_FILENAME).is_file()
            )
            self.assertTrue((out_dir / REPORT_JSON_FILENAME).is_file())
            self.assertTrue((out_dir / REPORT_MD_FILENAME).is_file())
            combined = json.loads(
                (out_dir / REPORT_JSON_FILENAME).read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(combined["mode"], "compare")
            self.assertIn("comparison", combined)

    def test_emergence_lab_byte_identical_determinism(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            first_dir = Path(first)
            second_dir = Path(second)
            run_emergence_experiment(
                ticks=40,
                dream_every=20,
                archetype="rotating_cohort",
                mode="analytic",
                seed=42,
                out_dir=first_dir,
            )
            run_emergence_experiment(
                ticks=40,
                dream_every=20,
                archetype="rotating_cohort",
                mode="analytic",
                seed=42,
                out_dir=second_dir,
            )
            for filename in (
                REPORT_JSON_FILENAME,
                REPORT_MD_FILENAME,
            ):
                self.assertEqual(
                    (first_dir / filename).read_bytes(),
                    (second_dir / filename).read_bytes(),
                )
            text = (first_dir / REPORT_JSON_FILENAME).read_text(
                encoding="utf-8"
            )
            self.assertNotIn(str(first_dir), text)
            self.assertNotIn("timestamp", text.lower())
            markdown = (first_dir / REPORT_MD_FILENAME).read_text(
                encoding="utf-8"
            )
            self.assertIn("Kuramoto Stability", markdown)
            self.assertIn("Kula Circulation", markdown)
            self.assertIn("Seat-6 / Fallow Activity", markdown)
            self.assertIn("Epoch Surprise Trajectory", markdown)
            self.assertIn("Predictor & Prior Divergence", markdown)


if __name__ == "__main__":
    unittest.main()