"""Standalone JEPA sidecar: engine, HTTP client/server, dream transitions, integration.

Covers the batched ``/step_tribe`` + ``/commit_tribe`` predictor loop, two-phase
VICReg/EMA + isolated-head offline training, loopback HTTP transport, dream
transition extraction, and the TribalCircle live-sidecar / analytic-fallback
path plus offline ``/api/tribe/dream`` status.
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

from edu_commons.dream_cycle import extract_jepa_transitions  # noqa: E402
from edu_commons.jepa_sidecar import (  # noqa: E402
    ORGANISMS,
    SELF_DIM,
    WORLD_DIM,
    JepaSidecar,
    JepaSidecarClient,
    create_sidecar_server,
    sidecar_client_from_env,
)
from edu_commons.manifest_schema import (  # noqa: E402
    DEFAULT_MANIFEST_PATH,
    load_manifest,
)
from edu_commons.server_mount import create_app  # noqa: E402
from edu_commons.sim_archive import SimArchive  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def _world_vec(shift: float = 0.0) -> list[float]:
    return [0.25, 0.0, 0.25, 0.25, 0.50 + shift, 0.50, 0.45, 0.55]


def _self_vecs(offset: float = 0.0) -> dict[str, list[float]]:
    return {
        "harbor_keeper": [
            round(0.45 + offset, 4),
            0.45,
            0.10,
            round(0.50 + offset, 4),
            0.55,
            0.25,
        ],
        "tide_weaver": [0.40, 0.42, 0.15, 0.52, 0.57, 0.25],
        "seat6_trickster": [0.45, 0.45, 0.20, 0.55, 0.45, 0.25],
    }


def _transitions_fixture() -> dict[str, list[dict]]:
    transitions: dict[str, list[dict]] = {}
    for index, organism in enumerate(ORGANISMS):
        samples = []
        for turn in range(2):
            base = [
                round(0.35 + 0.03 * turn + 0.01 * index, 4),
                0.40,
                round(0.10 + 0.05 * turn, 4),
                round(0.45 + 0.04 * turn, 4),
                round(0.60 - 0.02 * turn, 4),
                0.25,
            ]
            nxt = [
                min(1.0, base[0] + 0.05),
                min(1.0, base[1] + 0.04),
                max(0.0, base[2] + 0.02),
                min(1.0, base[3] + 0.02),
                min(1.0, base[4] + 0.03),
                0.25,
            ]
            samples.append(
                {
                    "glyph": "FLOW_TAILWIND",
                    "next_self_vec": nxt,
                    "organism_id": organism,
                    "self_vec": base,
                    "world_state_vec": _world_vec(),
                }
            )
        transitions[organism] = samples
    return transitions


class FakeWorker:
    def __init__(self, content: str | None = None):
        self.content = content
        self.calls: list[tuple[list, int]] = []

    def complete(self, messages, *, max_tokens: int = 180):
        self.calls.append(([dict(message) for message in messages], max_tokens))
        return self.content or "", "fake-sidecar-worker"


class ScriptedTransport:
    """Deterministic fake OpenAI-chat transport for tribal endpoint tests."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, url, payload, timeout_s):
        self.calls.append(dict(payload))
        if not url.endswith("/api/game/event"):
            pass
        return {
            "choices": [{"message": {"content": self.reply_for(payload)}}],
            "model": "sidecar-fake",
        }

    @staticmethod
    def reply_for(payload) -> str:
        messages = payload.get("messages") if isinstance(payload, dict) else None
        text = "\n".join(
            str(message.get("content", ""))
            for message in (messages or [])
            if isinstance(message, dict)
        )
        if "You are tide_weaver" in text:
            action = "FISH_DROP"
        elif "You are seat6_trickster" in text:
            action = "TRICKSTER_BUMP"
        else:
            action = "TAILWIND"
        return json.dumps(
            {
                "action": action,
                "mood": "steady",
                "belief_update": "hold steady and keep observing",
                "expected_delta": {
                    "cadence": "up",
                    "speed": "up",
                    "wobble": "down",
                },
                "line": "Spin steady.",
            }
        )


class JepaSidecarEngineTests(unittest.TestCase):
    def test_sidecar_engine_batched_step_commit_and_two_phase_training(self):
        engine = JepaSidecar()
        glyphs = ["FLOW_TAILWIND", "CROSSWIND_GUST", "PACE_CHEER", "FALLOW_HUSH"]
        first = engine.step_tribe(
            world_state_vec=_world_vec(),
            self_vecs=_self_vecs(),
            active_broker="harbor_keeper",
            seat6_audit_active=False,
            candidate_glyphs=glyphs,
            horizon=5,
            student_id="demo",
        )
        self.assertTrue(first["ok"])
        self.assertEqual(first["jepa_source"], "sidecar")
        self.assertEqual(first["mpc_horizon"], 5)
        self.assertEqual(list(first["mpc_scores"]), glyphs)
        for organism in ORGANISMS:
            item = first["organisms"][organism]
            self.assertEqual(item["surprise_l2"], 0.0)
            self.assertEqual(item["drifted_dims"], [])
            self.assertIn("regime", item)
            self.assertEqual(len(item["prediction"]), SELF_DIM)
        self.assertEqual(engine.step_count, 1)

        committed = engine.commit_tribe(
            {
                "glyph": "FLOW_TAILWIND",
                "issuer": "harbor_keeper",
                "legacy_action": "TAILWIND",
                "params": {
                    "coupling": 0.35,
                    "intensity": 0.6,
                    "kula_delta": 0.0,
                },
                "seq": 1,
                "target": "player",
            },
            student_id="demo",
        )
        self.assertTrue(committed["ok"])
        self.assertEqual(committed["committed"], 3)
        for organism in ORGANISMS:
            self.assertEqual(len(committed["predictions"][organism]), SELF_DIM)
        self.assertEqual(engine.commit_count, 1)

        second = engine.step_tribe(
            world_state_vec=_world_vec(),
            self_vecs=_self_vecs(offset=0.06),
            active_broker="tide_weaver",
            candidate_glyphs=["KULA_CIRCULATE", "KULA_OFFER"],
            student_id="demo",
        )
        self.assertGreater(second["organisms"]["harbor_keeper"]["surprise_l2"], 0.0)
        self.assertTrue(
            any(
                second["organisms"][organism]["drifted_dims"]
                for organism in ORGANISMS
            )
        )

        training = engine.train_offline(
            _transitions_fixture(), student_id="demo"
        )
        self.assertEqual(training["status"], "trained")
        self.assertEqual(training["total_transitions"], 6)
        self.assertTrue(training["phase1"]["ema_updated"])
        self.assertTrue(training["phase1"]["trunk_frozen"])
        self.assertGreaterEqual(training["phase1"]["vicreg_loss"], 0.0)
        self.assertAlmostEqual(training["phase1"]["ema_decay"], 0.9)
        self.assertTrue(training["phase2"]["frozen_trunk"])
        self.assertEqual(set(training["heads"]), set(ORGANISMS))
        for organism in ORGANISMS:
            head = training["heads"][organism]
            self.assertTrue(head["checked"])
            self.assertIn("promoted", head)
            self.assertIn("shadow_cbf", head)
            self.assertTrue(head["shadow_cbf"]["admitted"])
        self.assertTrue(training["checked"])
        self.assertTrue(training["promoted"])
        self.assertEqual(set(training["promoted_heads"]), set(ORGANISMS))
        self.assertEqual(engine.training_count, 1)
        self.assertEqual(engine.last_training, training)

        # Empty transitions are handled cleanly and deterministically.
        empty = JepaSidecar().train_offline({}, student_id="demo")
        self.assertEqual(empty["status"], "skipped_insufficient_transitions")
        self.assertFalse(empty["promoted"])


class JepaSidecarHttpTests(unittest.TestCase):
    def test_sidecar_http_server_and_client_loopback(self):
        engine = JepaSidecar()
        server = create_sidecar_server("127.0.0.1", 0, engine=engine)
        server.start_background()
        try:
            client = JepaSidecarClient(server.base_url, timeout_s=1.0)
            self.assertTrue(client.health())
            self.assertIsNone(sidecar_client_from_env({}))
            self.assertIsNone(
                sidecar_client_from_env({"EDU_JEPA_ENABLED": "0"})
            )
            self.assertIsNotNone(
                sidecar_client_from_env(
                    {
                        "EDU_JEPA_ENABLED": "1",
                        "EDU_JEPA_URL": server.base_url,
                    }
                )
            )
            step = client.step_tribe(
                _world_vec(),
                _self_vecs(),
                "harbor_keeper",
                False,
                ["FLOW_TAILWIND", "PACE_CHEER"],
                5,
                student_id="http",
            )
            self.assertIsNotNone(step)
            self.assertEqual(step["jepa_source"], "sidecar")
            self.assertEqual(step["mpc_horizon"], 5)
            commit = client.commit_tribe(
                {"glyph": "FLOW_TAILWIND", "legacy_action": "TAILWIND"},
                student_id="http",
            )
            self.assertEqual(commit["committed"], 3)
            training = client.train_offline(
                _transitions_fixture(), student_id="http"
            )
            self.assertEqual(training["status"], "trained")
            with self.assertRaises(ValueError):
                JepaSidecarClient("http://10.0.0.5:8787")
            with self.assertRaises(ValueError):
                create_sidecar_server("0.0.0.0", 0)
        finally:
            server.stop_background()
        self.assertFalse(client.health())
        self.assertIsNone(
            client.step_tribe(
                _world_vec(),
                _self_vecs(),
                "harbor_keeper",
                False,
                ["FLOW_TAILWIND"],
                5,
                student_id="http",
            )
        )


class JepaTransitionExtractionTests(unittest.TestCase):
    def test_extract_jepa_transitions_from_isolated_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = SimArchive(root / "demo" / "sim_archive.jsonl")
            for index in range(3):
                archive.append(
                    {
                        "decree": {
                            "glyph": "FLOW_TAILWIND",
                            "legacy_action": "TAILWIND",
                            "params": {
                                "coupling": 0.35,
                                "intensity": 0.6,
                                "kula_delta": 0.0,
                            },
                        },
                        "kind": "game.self_turn",
                        "organism_id": "harbor_keeper",
                        "self_vec": [
                            round(0.4 + 0.02 * index, 4),
                            0.4,
                            0.1,
                            round(0.5 + 0.01 * index, 4),
                            0.55,
                            0.25,
                        ],
                        "student_id": "demo",
                        "surprise_l2": round(0.05 * index, 4),
                        "world_state_vec": _world_vec(),
                    }
                )
            transitions = extract_jepa_transitions("demo", root)
            self.assertEqual(len(transitions), 2)
            first = transitions[0]
            self.assertEqual(first["organism_id"], "harbor_keeper")
            self.assertEqual(first["glyph"], "FLOW_TAILWIND")
            self.assertEqual(first["legacy_action"], "TAILWIND")
            self.assertEqual(len(first["self_vec"]), SELF_DIM)
            self.assertEqual(len(first["next_self_vec"]), SELF_DIM)
            self.assertEqual(len(first["world_state_vec"]), WORLD_DIM)
            self.assertAlmostEqual(
                first["self_vec"][0], 0.4, places=4
            )
            self.assertAlmostEqual(
                first["next_self_vec"][0], 0.42, places=4
            )
            self.assertEqual(first["from_seq"], 1)
            self.assertEqual(first["to_seq"], 2)

            direct = extract_jepa_transitions(archive.path)
            self.assertEqual(direct, transitions)
            records = archive.read_all()
            self.assertEqual(
                len(extract_jepa_transitions(records)), 2
            )
            self.assertEqual(extract_jepa_transitions("missing", root), [])


class TribalSidecarIntegrationTests(unittest.TestCase):
    def test_tribal_circle_endpoints_use_live_sidecar_and_fall_back_when_down(self):
        manifest = load_manifest()
        manifest_bytes = DEFAULT_MANIFEST_PATH.read_bytes()
        engine = JepaSidecar()
        server = create_sidecar_server("127.0.0.1", 0, engine=engine)
        server.start_background()
        stopped = False
        try:
            self.assertTrue(
                JepaSidecarClient(server.base_url, timeout_s=1.0).health()
            )
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                transport = ScriptedTransport()
                app = create_app(
                    manifest=manifest,
                    archive=SimArchive(root / "sim_archive.jsonl"),
                    transport=transport,
                    env={
                        "EDU_JEPA_ENABLED": "1",
                        "EDU_JEPA_TIMEOUT_S": "1.0",
                        "EDU_JEPA_URL": server.base_url,
                        "EDU_SAVES_DIR": str(root),
                    },
                )
                client = TestClient(app)
                contexts = [
                    {
                        "speed": 4.5,
                        "cadence": 1.1,
                        "wobble": 0.05,
                        "heat": 0.35,
                        "reserves": 0.65,
                    },
                    {
                        "speed": 5.5,
                        "cadence": 1.4,
                        "wobble": 0.10,
                        "heat": 0.40,
                        "reserves": 0.60,
                    },
                    {
                        "speed": 3.5,
                        "cadence": 0.8,
                        "wobble": 0.35,
                        "heat": 0.45,
                        "reserves": 0.55,
                    },
                    {
                        "speed": 6.0,
                        "cadence": 1.5,
                        "wobble": 0.15,
                        "heat": 0.40,
                        "reserves": 0.60,
                    },
                ]
                snapshots = []
                for context in contexts:
                    response = client.post(
                        "/api/tribe/step",
                        json={
                            "student_id": "demo",
                            "player_action": "cruising_steady",
                            "context": context,
                        },
                    )
                    self.assertEqual(response.status_code, 200, response.text)
                    body = response.json()
                    self.assertEqual(body["jepa_source"], "sidecar")
                    self.assertTrue(body["mpc_scores"])
                    self.assertEqual(
                        set(body["organisms"]),
                        set(ORGANISMS),
                    )
                    for organism in ORGANISMS:
                        self.assertEqual(
                            body["organisms"][organism]["jepa_source"],
                            "sidecar",
                        )
                    self.assertEqual(body["kula"]["total"], 12.0)
                    snapshots.append(body)
                self.assertGreaterEqual(engine.step_count, 4)
                self.assertGreaterEqual(engine.commit_count, 4)

                state = client.get(
                    "/api/tribe/state", params={"student_id": "demo"}
                ).json()
                self.assertEqual(state["jepa_source"], "sidecar")
                self.assertEqual(
                    state["mpc_scores"], snapshots[-1]["mpc_scores"]
                )

                dream = client.post(
                    "/api/tribe/dream", json={"student_id": "demo"}
                )
                self.assertEqual(dream.status_code, 200, dream.text)
                report = dream.json()
                training = report["jepa_training"]
                self.assertEqual(training["status"], "trained")
                self.assertGreaterEqual(training["total_transitions"], 4)
                self.assertGreaterEqual(training["phase1"]["vicreg_loss"], 0.0)
                self.assertTrue(training["phase1"]["trunk_frozen"])
                self.assertTrue(training["phase2"]["frozen_trunk"])
                heads = training["heads"]
                self.assertEqual(set(heads), set(ORGANISMS))
                for organism in ORGANISMS:
                    head = heads[organism]
                    self.assertTrue(head["checked"])
                    self.assertIn("promoted", head)
                    self.assertIn("shadow_cbf", head)
                self.assertTrue(training["checked"])
                self.assertTrue(
                    any(head["promoted"] for head in heads.values())
                )
                self.assertGreaterEqual(engine.training_count, 1)

                # Training metrics never leak into deterministic dream files.
                files_text = []
                for organism in ORGANISMS:
                    organism_report = report["organisms"][organism]
                    for path_key in ("journal", "priors"):
                        path = Path(organism_report["paths"][path_key])
                        self.assertTrue(path.is_file())
                        files_text.append(path.read_text(encoding="utf-8"))
                files_text.append(
                    Path(report["chronicle_path"]).read_text(encoding="utf-8")
                )
                joined = "\n".join(files_text)
                self.assertNotIn("vicreg", joined.lower())
                self.assertNotIn("baseline_loss", joined.lower())

                # Shut the sidecar down: the next tick flips to analytic fallback.
                server.stop_background()
                stopped = True
                fallback = client.post(
                    "/api/tribe/step",
                    json={
                        "student_id": "demo",
                        "player_action": "cruising_steady",
                        "context": contexts[0],
                    },
                )
                self.assertEqual(fallback.status_code, 200, fallback.text)
                fallback_body = fallback.json()
                self.assertEqual(
                    fallback_body["jepa_source"], "analytic_fallback"
                )
                self.assertEqual(fallback_body["mpc_scores"], {})
                self.assertEqual(fallback_body["kula"]["total"], 12.0)
                for organism in ORGANISMS:
                    self.assertEqual(
                        fallback_body["organisms"][organism]["jepa_source"],
                        "analytic_fallback",
                    )

                offline_dream = client.post(
                    "/api/tribe/dream", json={"student_id": "demo"}
                )
                self.assertEqual(offline_dream.status_code, 200)
                self.assertEqual(
                    offline_dream.json()["jepa_training"],
                    {"status": "skipped_sidecar_offline"},
                )
                self.assertEqual(
                    DEFAULT_MANIFEST_PATH.read_bytes(), manifest_bytes
                )
        finally:
            if not stopped:
                server.stop_background()


if __name__ == "__main__":
    unittest.main()

