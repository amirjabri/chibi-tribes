"""User preset store: validation, atomic writes, and built-in protection.

Every test redirects ``URP_PRESET_DIR`` at a temporary directory, so the working
tree is never modified — that is asserted explicitly at the end.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend.glyphlang import store
from backend.glyphlang.presets import get_preset
from backend.server import app


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"URP_PRESET_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(app)

    def spec(self, title="Custom motif"):
        return {"title": title, "triad": get_preset("neighborhood").model_dump()}

    def create(self, key, **overrides):
        body = {"key": key}
        body.update(self.spec())
        body.update(overrides)
        return self.client.post("/api/glyph/presets", json=body)

    def test_round_trip_writes_one_atomic_file(self):
        response = self.create("my_motif")
        self.assertEqual(response.status_code, 201, response.text)
        self.assertTrue((Path(self.tmp.name) / "my_motif.json").is_file())
        self.assertEqual(list(Path(self.tmp.name).glob("*.tmp")), [])
        self.assertEqual(response.json()["source"], "user")

    def test_listing_marks_the_source(self):
        self.create("my_motif")
        rows = self.client.get("/api/glyph/presets").json()["presets"]
        sources = {row["key"]: row["source"] for row in rows}
        self.assertEqual(sources["my_motif"], "user")
        self.assertEqual(sources["neighborhood"], "builtin")

    def test_user_preset_works_in_every_route(self):
        self.create("my_motif")
        trace = self.client.post("/api/glyph/trace", json={"preset": "my_motif"})
        self.assertEqual(trace.status_code, 200, trace.text)
        self.assertEqual(len(trace.json()["trace"]["steps"]), 4)
        node = self.client.post(
            "/api/glyph/presets/my_motif/node", json={"path": ["A"]}
        )
        self.assertEqual(node.status_code, 200, node.text)

    def test_builtin_keys_cannot_be_overwritten(self):
        response = self.create("neighborhood")
        self.assertEqual(response.status_code, 422)
        self.assertIn("built-in", response.json()["detail"])

    def test_fork_copies_a_builtin(self):
        response = self.client.post(
            "/api/glyph/presets/neighborhood/fork", json={"key": "hood_fork"}
        )
        self.assertEqual(response.status_code, 201, response.text)
        payload = response.json()
        self.assertEqual(payload["validation"], [])
        self.assertEqual(payload["source"], "user")
        self.assertIn("fork", payload["title"])

    def test_unknown_glyph_is_refused(self):
        spec = self.spec()
        spec["triad"]["holons"]["A"]["crown"] = "not_a_glyph"
        body = {"key": "broken", **spec}
        response = self.client.post("/api/glyph/presets", json=body)
        self.assertEqual(response.status_code, 422)
        self.assertIn("invalid triad", response.json()["detail"])

    def test_exactly_three_organs_are_required(self):
        spec = self.spec()
        spec["triad"]["holons"]["A"]["organs"] = spec["triad"]["holons"]["A"][
            "organs"
        ][:2]
        response = self.client.post("/api/glyph/presets", json={"key": "thin", **spec})
        self.assertEqual(response.status_code, 422)
        self.assertIn("organ", response.json()["detail"])

    def test_delete_and_the_limits_of_delete(self):
        self.create("temp_motif")
        self.assertEqual(
            self.client.delete("/api/glyph/presets/temp_motif").status_code, 200
        )
        self.assertEqual(
            self.client.delete("/api/glyph/presets/temp_motif").status_code, 404
        )
        self.assertEqual(
            self.client.delete("/api/glyph/presets/neighborhood").status_code, 403
        )

    def test_bad_slug_is_refused(self):
        response = self.create("../escape")
        self.assertEqual(response.status_code, 422)

    def test_tests_never_touch_the_repository_directory(self):
        self.assertEqual(str(store.preset_dir()), self.tmp.name)
        # The repo's presets/ may exist for user files, but a test run must not
        # have written anything into it.
        if store.DEFAULT_DIR.is_dir():
            self.assertEqual(list(store.DEFAULT_DIR.glob("*.json")), [])


if __name__ == "__main__":
    unittest.main()
