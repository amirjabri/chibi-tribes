"""Second-order self-referential loop: SDK, JEPA, gateway, dream cycle.

Covers the closed loop end to end:

1. ``PelicanSimState`` emits a bounded ``self_node`` and absorbs the reply's
   belief / surprise / regime / verdict fields; the HUD line stays <= 68 chars.
2. ``SelfReferentialWorldModel`` surprise attribution, regime codebook and CBF
   counterfactuals on an overpedal spike.
3. Hypothesis grading (CONFIRMED vs FALSIFIED) and JSON coercion in the
   gateway, including the zero-model-call Fallow short-circuit.
4. ``dream_cycle`` consolidates Kintsugi notes + error traces into
   ``MY_FIELD_JOURNAL.md`` / ``organism_priors.json`` and feeds the next turn.
5. Byte-identical archives and dream outputs across two runs.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
STUDIO = Path(__file__).resolve().parents[1] / "upbge_studio"
for _path in (str(ROOT), str(SRC), str(STUDIO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.dream_cycle import (  # noqa: E402
    JOURNAL_FILENAME,
    PRIORS_FILENAME,
    run_dream_cycle,
)
from edu_commons.game_gateway import (  # noqa: E402
    DIRECTOR_ACTIONS,
    MAX_DIRECTOR_TOKENS,
    grade_expected_delta,
    handle_npc_turn,
)
from edu_commons.jepa_advisory import SelfReferentialWorldModel  # noqa: E402
from edu_commons.llm_worker import LlmWorkerError  # noqa: E402
from edu_commons.manifest_schema import (  # noqa: E402
    DEFAULT_MANIFEST_PATH,
    load_manifest,
)
from edu_commons.server_mount import create_app  # noqa: E402
from edu_commons.sim_archive import SimArchive  # noqa: E402
from edu_sdk import GameBridge, sanitize_self_node  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pelican_component import (  # noqa: E402
    PelicanInputs,
    PelicanRuntime,
    PelicanSimState,
)


class FakeWorker:
    """Minimal ``LlmWorker`` stand-in with a call log."""

    def __init__(self, content: str | None = None, error: Exception | None = None):
        self.content = content
        self.error = error
        self.calls: list[tuple[list, int]] = []

    def complete(self, messages, *, max_tokens: int = MAX_DIRECTOR_TOKENS):
        self.calls.append(([dict(message) for message in messages], max_tokens))
        if self.error is not None:
            raise self.error
        return self.content or "", "fake-director"


class SelfLoopSdkTests(unittest.TestCase):
    def test_self_node_emitted_by_pelican_sim_state_and_bounded_by_edu_sdk(self):
        # 1. edu_sdk's sanitizer bounds keys, strings and expected_delta.
        big = {f"k{index}": "y" * 300 for index in range(20)}
        big["expected_delta"] = {f"d{index}": "up" for index in range(6)}
        big["nested"] = {"ignored": True}
        clean = sanitize_self_node(big)
        self.assertIsNotNone(clean)
        self.assertLessEqual(len(clean), 10)
        self.assertLessEqual(len(clean["expected_delta"]), 3)
        for value in clean.values():
            if isinstance(value, str):
                self.assertLessEqual(len(value), 120)
        self.assertNotIn("nested", clean)

        # 2. A live GameBridge mock transport receives the bounded self_node on
        #    telemetry events + director asks, and the sim adopts the reply.
        captured: list[tuple[str, dict]] = []

        def transport(url, payload, timeout_s):
            captured.append((url, dict(payload)))
            if url.endswith("/api/game/event"):
                return {"ok": True, "kipu": {"heat": 0.5, "reserves": 0.5}}
            return {
                "action": "CHEER",
                "line": "nice riding",
                "speaker": "harbor_director",
                "mood": "bright",
                "belief_update": "keep the wheels steady",
                "expected_delta": {
                    "heat": "down",
                    "reserves": "up",
                    "speed": "stable",
                },
                "surprise_l2": 0.31,
                "prev_hypothesis_verdict": "FALSIFIED",
                "regime": "OVERPEDAL_SPIRAL",
            }

        bridge = GameBridge(student_id="demo", transport=transport)
        self.addCleanup(bridge.close)
        sim = PelicanSimState(bridge=bridge, telemetry_interval_s=1.0)
        sim.heat = 0.72
        sim.reserves = 0.35
        sim.last_action = "TAILWIND"
        sim.last_mood = "bright"
        sim.active_belief = "b" * 300
        sim.expected_delta = {f"d{index}": "up" for index in range(6)}
        for _ in range(4):  # 1.0 s of pedalling -> one telemetry + director ask
            sim.tick(0.25, PelicanInputs(forward=True))

        deadline = time.monotonic() + 5.0
        while bridge.stats()["queued"] and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(bridge.stats()["queued"], 0)
        self.assertTrue(captured, "nothing reached the transport")
        for _url, payload in captured:
            self.assertIn("self_node", payload)
            node = payload["self_node"]
            self.assertLessEqual(len(node), 10)
            self.assertLessEqual(len(node.get("expected_delta", {})), 3)
            for value in node.values():
                if isinstance(value, str):
                    self.assertLessEqual(len(value), 120)
            self.assertEqual(node["last_action"], "TAILWIND")

        sim.tick(0.1, PelicanInputs())  # poll() applies + absorbs the reply
        self.assertEqual(sim.last_action, "CHEER")
        self.assertEqual(sim.last_mood, "bright")
        self.assertEqual(sim.active_belief, "keep the wheels steady")
        self.assertEqual(sim.last_surprise_l2, 0.31)
        self.assertEqual(sim.last_regime, "OVERPEDAL_SPIRAL")
        self.assertEqual(sim.last_hypothesis_verdict, "FALSIFIED")
        self.assertEqual(
            sim.expected_delta,
            {"heat": "down", "reserves": "up", "speed": "stable"},
        )
        self.assertEqual(sim.ticks_since_action, 0)

        # 3. The compact HUD telemetry line respects the 68-char lite cap.
        runtime = PelicanRuntime(types.SimpleNamespace(scene=None), {"mock_mode": True})
        self.addCleanup(runtime.dispose)
        runtime.sim = sim
        lines = runtime.hud_lines()
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertLessEqual(len(line), 68)
        joined = " | ".join(lines)
        self.assertIn("OVERPEDAL_SPIRAL", joined)
        self.assertIn("err=0.31", joined)
        self.assertIn("FALSIFIED", joined)


class SelfLoopJepaTests(unittest.TestCase):
    def test_jepa_surprise_l2_attribution_regime_and_cbf_counterfactuals(self):
        model = SelfReferentialWorldModel()
        model.reset()
        calm_telemetry = {"speed": 6.325, "cadence": 1.5, "wobble": 0.10}
        calm_kipu = {"heat": 0.35, "reserves": 0.55, "posture": "NOMINAL"}
        first = model.observe("s1", calm_telemetry, calm_kipu)
        self.assertEqual(first["surprise_l2"], 0.0)
        self.assertEqual(first["drifted_dims"], [])
        self.assertEqual(first["actual_deltas"], {})
        self.assertEqual(first["regime"], "CRUISING_FLOW")

        # Commit TAILWIND's counterfactual, then observe exactly that transition.
        counterfactuals = model.score_counterfactuals(
            first["observation"], ["TAILWIND", "FALLOW_BREEZE"], calm_kipu
        )
        tailwind = next(cf for cf in counterfactuals if cf["action"] == "TAILWIND")
        pred = tailwind["pred_vector"]
        model.commit_prediction("s1", "TAILWIND", counterfactuals)
        low = model.observe(
            "s1",
            {"speed": pred[0] * 11.5, "cadence": pred[1] * 3.0, "wobble": pred[2]},
            {"heat": pred[3], "reserves": pred[4], "posture": "NOMINAL"},
        )
        self.assertLess(
            low["surprise_l2"], 0.01, "predicted transition was not low-surprise"
        )
        self.assertEqual(low["drifted_dims"], [])

        # Overpedal spike: cadence + heat dominate the surprise attribution.
        spike_telemetry = {"speed": 6.9, "cadence": 2.7, "wobble": 0.35}
        spike_kipu = {"heat": 0.72, "reserves": 0.35, "posture": "NOMINAL"}
        spike = model.observe("s1", spike_telemetry, spike_kipu)
        self.assertGreater(spike["surprise_l2"], 0.25)
        self.assertIn("heat", spike["drifted_dims"])
        self.assertIn("cadence", spike["drifted_dims"])
        self.assertEqual(spike["regime"], "OVERPEDAL_SPIRAL")

        spike_cfs = model.score_counterfactuals(
            spike["observation"], list(DIRECTOR_ACTIONS), spike_kipu
        )
        by_action = {cf["action"]: cf for cf in spike_cfs}
        self.assertFalse(by_action["TAILWIND"]["cbf_ok"])
        self.assertTrue(by_action["FALLOW_BREEZE"]["cbf_ok"])
        self.assertLess(by_action["FALLOW_BREEZE"]["pred_heat"], 0.75)
        self.assertGreater(by_action["FALLOW_BREEZE"]["pred_reserves"], 0.30)

        # reset() clears per-student state
        model.reset("s1")
        fresh = model.observe("s1", spike_telemetry, spike_kipu)
        self.assertEqual(fresh["surprise_l2"], 0.0)


class SelfLoopGatewayTests(unittest.TestCase):
    def setUp(self):
        self.manifest = load_manifest()
        self.allowed = list(DIRECTOR_ACTIONS)

    def _payload(self, **overrides):
        payload = {
            "speaker": "harbor_director",
            "player_action": "pedal harder",
            "context": {
                "speed": 5.0,
                "cadence": 1.5,
                "wobble": 0.1,
                "heat": 0.4,
                "reserves": 0.7,
            },
            "allowed_actions": list(self.allowed),
            "self_node": {"last_action": "TAILWIND", "ticks_since_action": 2},
            "jepa_observation": {
                "observation": [0.5, 0.5, 0.1, 0.4, 0.7],
                "surprise_l2": 0.31,
                "drifted_dims": ["heat", "cadence"],
                "regime": "OVERPEDAL_SPIRAL",
                "counterfactuals": [
                    {
                        "action": "TAILWIND",
                        "pred_vector": [0.65, 0.62, 0.15, 0.50, 0.65],
                        "pred_heat": 0.50,
                        "pred_reserves": 0.65,
                        "pred_wobble": 0.15,
                        "cbf_ok": True,
                    }
                ],
            },
            "prev_hypothesis": {
                "verdict": "FALSIFIED",
                "reason": "heat predicted up but moved down",
                "prev_belief": "push harder",
            },
            "learned_priors": ["Falsified 2x in OVERPEDAL_SPIRAL with TAILWIND."],
        }
        payload.update(overrides)
        return payload

    def test_hypothesis_grading_and_belief_revision_via_gateway(self):
        # -- deterministic grade_expected_delta -----------------------------
        self.assertEqual(
            grade_expected_delta(
                {"heat": "up", "speed": "stable"}, {"heat": 0.2, "speed": 0.01}
            )[0],
            "CONFIRMED",
        )
        self.assertEqual(
            grade_expected_delta({"heat": "up"}, {"heat": -0.2})[0], "FALSIFIED"
        )
        self.assertEqual(
            grade_expected_delta({"heat": "stable"}, {"heat": 0.10})[0], "FALSIFIED"
        )
        self.assertEqual(grade_expected_delta({}, {"heat": 0.1})[0], "NONE")
        self.assertEqual(grade_expected_delta({"heat": "up"}, {})[0], "NONE")

        # -- JSON reply coercion --------------------------------------------
        reply = json.dumps(
            {
                "action": "TAILWIND",
                "mood": "bright",
                "belief_update": "```\nuse a gentle spin.\n```",
                "expected_delta": {
                    "heat": "up",
                    "speed": "up",
                    "cadence": "up",
                    "unknown": "up",
                    "wobble": "sideways",
                },
                "line": "Spin easy.",
            }
        )
        worker = FakeWorker(reply)
        decision = handle_npc_turn(
            self._payload(), manifest=self.manifest, worker=worker
        )
        self.assertEqual(decision.action, "TAILWIND")
        self.assertEqual(decision.source, "llm")
        self.assertEqual(decision.gate_action, "PASS")
        self.assertEqual(decision.line, "Spin easy.")
        self.assertEqual(decision.mood, "bright")
        self.assertNotIn("\n", decision.belief_update)
        self.assertIn("use a gentle spin.", decision.belief_update)
        self.assertLessEqual(len(decision.belief_update), 140)
        self.assertEqual(
            dict(decision.expected_delta),
            {"cadence": "up", "heat": "up", "speed": "up"},
        )
        self.assertEqual(decision.surprise_l2, 0.31)
        self.assertEqual(decision.prev_hypothesis_verdict, "FALSIFIED")
        self.assertEqual(decision.regime, "OVERPEDAL_SPIRAL")
        self.assertEqual(worker.calls[0][1], MAX_DIRECTOR_TOKENS)
        self.assertEqual(worker.calls[0][1], 180)
        system = worker.calls[0][0][0]["content"]
        user = worker.calls[0][0][1]["content"]
        self.assertIn("LEARNED PRIORS", system)
        self.assertIn("Falsified 2x in OVERPEDAL_SPIRAL", system)
        self.assertIn("self_referential_brief", user)
        self.assertIn("OVERPEDAL_SPIRAL", user)

        # missing/invalid fields get bounded deterministic defaults
        bare = FakeWorker(json.dumps({"action": "GUST", "line": "Ease off."}))
        minimal = handle_npc_turn(
            self._payload(), manifest=self.manifest, worker=bare
        )
        self.assertEqual(minimal.action, "GUST")
        self.assertTrue(minimal.belief_update)
        self.assertLessEqual(len(minimal.belief_update), 140)
        self.assertTrue(minimal.mood)
        self.assertTrue(1 <= len(minimal.expected_delta) <= 3)
        self.assertTrue(
            set(minimal.expected_delta)
            <= {"speed", "cadence", "wobble", "heat", "reserves"}
        )
        self.assertTrue(
            set(minimal.expected_delta.values()) <= {"up", "down", "stable"}
        )

        # legacy plain-text replies still work
        legacy = handle_npc_turn(
            self._payload(),
            manifest=self.manifest,
            worker=FakeWorker("TAILWIND | legacy line"),
        )
        self.assertEqual(legacy.action, "TAILWIND")
        self.assertEqual(legacy.line, "legacy line")
        self.assertEqual(legacy.gate_action, "PASS")

        # unparseable reply -> offline fallback belief + expected_delta
        garbled = handle_npc_turn(
            self._payload(),
            manifest=self.manifest,
            worker=FakeWorker("no action here"),
        )
        self.assertEqual(garbled.gate_action, "UNPARSEABLE_REPLY")
        self.assertEqual(garbled.source, "offline")
        self.assertIn(garbled.action, DIRECTOR_ACTIONS)
        self.assertTrue(garbled.belief_update)
        self.assertLessEqual(len(garbled.belief_update), 140)
        self.assertTrue(1 <= len(garbled.expected_delta) <= 3)

        # model failure -> OFFLINE_FALLBACK with grounded belief + delta
        broken = handle_npc_turn(
            self._payload(),
            manifest=self.manifest,
            worker=FakeWorker(error=LlmWorkerError("model down")),
        )
        self.assertEqual(broken.gate_action, "OFFLINE_FALLBACK")
        self.assertEqual(broken.model_id, "offline-director")
        self.assertTrue(broken.belief_update)
        self.assertIn("offline", broken.belief_update.lower())
        self.assertTrue(1 <= len(broken.expected_delta) <= 3)

        # -- fallow short-circuit: zero model calls, deterministic fields ----
        fallow_worker = FakeWorker(json.dumps({"action": "TAILWIND", "line": "nope"}))
        fallow_payload = self._payload(
            context={"fallow_locked": True, "heat": 0.9, "reserves": 0.2}
        )
        fallow = handle_npc_turn(
            fallow_payload, manifest=self.manifest, worker=fallow_worker
        )
        self.assertEqual(fallow.action, "FALLOW_BREEZE")
        self.assertEqual(fallow.source, "fallow")
        self.assertEqual(fallow.gate_action, "PASS")
        self.assertEqual(fallow_worker.calls, [], "fallow must never ask the model")
        self.assertEqual(
            dict(fallow.expected_delta),
            {"heat": "down", "reserves": "up", "speed": "down"},
        )
        self.assertTrue(fallow.belief_update)
        self.assertEqual(fallow.mood, "calm")
        self.assertEqual(fallow.surprise_l2, 0.31)
        self.assertEqual(fallow.prev_hypothesis_verdict, "FALSIFIED")
        self.assertEqual(fallow.regime, "OVERPEDAL_SPIRAL")


class ScriptedDirector:
    """Scripted OpenAI-chat transport for server-mount tests."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls: list[dict] = []

    def __call__(self, url, payload, timeout_s):
        self.calls.append(dict(payload))
        index = min(len(self.calls) - 1, len(self.replies) - 1)
        item = self.replies[index]
        if isinstance(item, Exception):
            raise item
        return {
            "choices": [{"message": {"content": item}}],
            "model": "scripted-director",
        }


class SelfLoopDreamTests(unittest.TestCase):
    def test_dream_cycle_consolidates_kintsugi_notes_and_feeds_next_session(self):
        manifest = load_manifest()
        manifest_bytes = DEFAULT_MANIFEST_PATH.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = SimArchive(root / "sim_archive.jsonl")
            reply = json.dumps(
                {
                    "action": "TAILWIND",
                    "mood": "bright",
                    "belief_update": "keep pushing",
                    "expected_delta": {
                        "speed": "up",
                        "cadence": "up",
                        "wobble": "down",
                    },
                    "line": "Spin up.",
                }
            )
            director = ScriptedDirector(
                [reply, reply, reply, RuntimeError("model down"), reply]
            )
            app = create_app(manifest=manifest, archive=archive, transport=director)
            client = TestClient(app)
            contexts = [
                {
                    "speed": 6.0,
                    "cadence": 1.6,
                    "wobble": 0.10,
                    "heat": 0.5,
                    "reserves": 0.5,
                    "fallow_locked": False,
                },
                {
                    "speed": 5.0,
                    "cadence": 1.5,
                    "wobble": 0.85,
                    "heat": 0.5,
                    "reserves": 0.5,
                    "fallow_locked": False,
                },
                {
                    "speed": 4.6,
                    "cadence": 1.4,
                    "wobble": 0.90,
                    "heat": 0.5,
                    "reserves": 0.5,
                    "fallow_locked": False,
                },
            ]

            def post_npc(context):
                return client.post(
                    "/api/game/npc",
                    json={
                        "student_id": "demo",
                        "speaker": "harbor_director",
                        "context": context,
                        "allowed_actions": list(DIRECTOR_ACTIONS),
                        "self_node": {
                            "last_action": "TAILWIND",
                            "ticks_since_action": 1,
                        },
                    },
                )

            bodies = []
            for context in contexts:
                response = post_npc(context)
                self.assertEqual(response.status_code, 200, response.text)
                bodies.append(response.json())
            # 4th transport raises -> OFFLINE_FALLBACK error trace
            response = post_npc(contexts[-1])
            self.assertEqual(response.status_code, 200, response.text)
            bodies.append(response.json())
            self.assertEqual(bodies[3]["gate_action"], "OFFLINE_FALLBACK")
            self.assertIn(
                "FALSIFIED",
                [body["prev_hypothesis_verdict"] for body in bodies],
            )
            state_before = client.get(
                "/api/game/self_state", params={"student_id": "demo"}
            ).json()
            self.assertEqual(state_before["learned_priors"], [])

            response = client.post(
                "/api/dream/consolidate", json={"student_id": "demo"}
            )
            self.assertEqual(response.status_code, 200, response.text)
            report = response.json()
            self.assertGreaterEqual(report["falsified_count"], 1)
            self.assertGreaterEqual(report["error_trace_count"], 1)
            self.assertTrue(report["learned_priors"])
            self.assertLessEqual(len(report["learned_priors"]), 3)
            journal_path = Path(report["paths"]["journal"])
            priors_path = Path(report["paths"]["priors"])
            self.assertEqual(journal_path.name, JOURNAL_FILENAME)
            self.assertEqual(priors_path.name, PRIORS_FILENAME)
            self.assertTrue(journal_path.is_file())
            self.assertTrue(priors_path.is_file())
            journal = journal_path.read_text(encoding="utf-8")
            for heading in (
                "## Session Summary",
                "## Regime Breakdown",
                "## Kintsugi Field Notes",
                "## Distilled Causal Priors",
            ):
                self.assertIn(heading, journal)
            self.assertIn("ERROR_TRACE", journal)
            self.assertIn("OFFLINE_FALLBACK", journal)
            self.assertIn("FALSIFIED", journal)
            priors_doc = json.loads(priors_path.read_text(encoding="utf-8"))
            self.assertIs(priors_doc["auto_merge"], False)
            self.assertEqual(priors_doc["learned_priors"], report["learned_priors"])
            self.assertTrue(
                all(
                    isinstance(prior, str) and len(prior) <= 120
                    for prior in priors_doc["learned_priors"]
                )
            )
            self.assertEqual(DEFAULT_MANIFEST_PATH.read_bytes(), manifest_bytes)

            state = client.get(
                "/api/game/self_state", params={"student_id": "demo"}
            ).json()
            self.assertEqual(state["learned_priors"], report["learned_priors"])
            self.assertIn(
                state["last_hypothesis_verdict"], ("NONE", "CONFIRMED", "FALSIFIED")
            )
            self.assertTrue(state["active_belief"])
            self.assertLessEqual(len(state["expected_delta"]), 3)
            self.assertIn("regime", state)
            self.assertIn("last_surprise_l2", state)
            self.assertIn("drifted_dims", state)

            # next session turn receives the learned priors in its prompt
            calls_before = len(director.calls)
            response = post_npc(contexts[-1])
            self.assertEqual(response.status_code, 200, response.text)
            self.assertGreater(len(director.calls), calls_before)
            messages = director.calls[-1]["messages"]
            joined = "\n".join(message["content"] for message in messages)
            self.assertTrue(
                any(prior in joined for prior in report["learned_priors"])
            )

    def _run_deterministic_session(self, root: Path) -> tuple[bytes, bytes, bytes]:
        manifest = load_manifest()
        archive = SimArchive(root / "sim_archive.jsonl")
        reply = json.dumps(
            {
                "action": "GUST",
                "mood": "wary",
                "belief_update": "ease off the pedals",
                "expected_delta": {
                    "heat": "down",
                    "speed": "down",
                    "wobble": "up",
                },
                "line": "Hold steady.",
            }
        )
        director = ScriptedDirector([reply])
        app = create_app(manifest=manifest, archive=archive, transport=director)
        client = TestClient(app)
        contexts = [
            {
                "speed": 6.0,
                "cadence": 1.6,
                "wobble": 0.10,
                "heat": 0.5,
                "reserves": 0.5,
                "fallow_locked": False,
            },
            {
                "speed": 3.0,
                "cadence": 0.8,
                "wobble": 0.70,
                "heat": 0.5,
                "reserves": 0.5,
                "fallow_locked": False,
            },
            {
                "speed": 5.0,
                "cadence": 1.4,
                "wobble": 0.30,
                "heat": 0.5,
                "reserves": 0.5,
                "fallow_locked": False,
            },
        ]
        for context in contexts:
            response = client.post(
                "/api/game/npc",
                json={
                    "student_id": "demo",
                    "speaker": "harbor_director",
                    "context": context,
                    "allowed_actions": list(DIRECTOR_ACTIONS),
                    "self_node": {
                        "last_action": "GUST",
                        "ticks_since_action": 2,
                    },
                },
            )
            self.assertEqual(response.status_code, 200, response.text)
        response = client.post("/api/dream/consolidate", json={"student_id": "demo"})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        journal_bytes = Path(report["paths"]["journal"]).read_bytes()
        priors_bytes = Path(report["paths"]["priors"]).read_bytes()
        # a second dream cycle over the same archive is byte-idempotent
        again = run_dream_cycle("demo", root)
        self.assertEqual(Path(again["paths"]["journal"]).read_bytes(), journal_bytes)
        self.assertEqual(Path(again["paths"]["priors"]).read_bytes(), priors_bytes)
        return archive.path.read_bytes(), priors_bytes, journal_bytes

    def test_deterministic_archive_and_dream_outputs(self):
        with tempfile.TemporaryDirectory() as first_tmp, tempfile.TemporaryDirectory() as second_tmp:
            first = self._run_deterministic_session(Path(first_tmp))
            second = self._run_deterministic_session(Path(second_tmp))
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[1], second[1])
        self.assertEqual(first[2], second[2])
        archive_bytes, priors_bytes, journal_bytes = first
        self.assertIn(b"game.self_turn", archive_bytes)
        self.assertIn(b'"auto_merge":false', priors_bytes.replace(b" ", b""))
        self.assertIn(b"## Kintsugi Field Notes", journal_bytes)
        self.assertNotIn(b"timestamp", journal_bytes.lower())


if __name__ == "__main__":
    unittest.main()
