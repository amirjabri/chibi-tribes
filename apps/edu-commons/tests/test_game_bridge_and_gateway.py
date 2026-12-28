"""The Option-A gateway stack: SDK, director, archive, advisory, launcher.

These are the tests behind ``edu_sdk.py``, ``game_gateway.py``, ``sim_archive.py``,
``jepa_advisory.py`` and ``studio_launcher.py`` — the layers the UPBGE demo
rides on. Everything here is offline: no sockets, no llama-server, no Blender.
"""

from __future__ import annotations

import ast
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.harness.charter import CharterViolation  # noqa: E402
from edu_commons import studio_launcher  # noqa: E402
from edu_commons.edu_kipu_reducer import (  # noqa: E402
    POSTURE_FALLOW,
    reducer_from_manifest,
)
from edu_commons.game_gateway import (  # noqa: E402
    DIRECTOR_ACTIONS,
    MAX_DIRECTOR_TOKENS,
    MAX_LINE_CHARS,
    clamp_line,
    handle_npc_turn,
    kipu_event_for,
    normalize_telemetry,
    offline_director_action,
    parse_director_reply,
)
from edu_commons.jepa_advisory import (  # noqa: E402
    advisory_for,
    advisory_from_records,
    predict_next,
)
from edu_commons.llm_worker import LlmWorkerError  # noqa: E402
from edu_commons.manifest_schema import load_manifest  # noqa: E402
from edu_commons.sim_archive import (  # noqa: E402
    SimArchive,
    default_archive_path,
    record_director_turn,
    record_game_event,
)
from edu_commons.studio_launcher import (  # noqa: E402
    app_root,
    plan_launch,
    repo_root,
)
from edu_sdk import (  # noqa: E402
    DEFAULT_ALLOWED_ACTIONS,
    GameBridge,
    GameBridgeError,
    loopback_url_ok,
)


class FakeWorker:
    """Stands in for :class:`LlmWorker` (same ``complete`` signature)."""

    def __init__(self, content: str | None = None, error: Exception | None = None) -> None:
        self.content = content
        self.error = error
        self.calls: list[tuple[list, int]] = []

    def complete(self, messages, *, max_tokens: int = MAX_DIRECTOR_TOKENS):
        self.calls.append(([dict(message) for message in messages], max_tokens))
        if self.error is not None:
            raise self.error
        return self.content or "", "mock-4b"


class EduSdkTests(unittest.TestCase):
    def test_edu_sdk_bridge_refuses_non_loopback_and_bad_student_ids(self):
        self.assertTrue(loopback_url_ok("http://127.0.0.1:8000"))
        self.assertTrue(loopback_url_ok("http://localhost:8080"))
        self.assertTrue(loopback_url_ok("http://[::1]:8000"))
        self.assertFalse(loopback_url_ok("http://10.0.0.5:8000"))
        self.assertFalse(loopback_url_ok("https://api.example.com/v1"))
        self.assertFalse(loopback_url_ok("file:///etc/passwd"))
        self.assertFalse(loopback_url_ok(""))

        with self.assertRaises(GameBridgeError) as caught:
            GameBridge(student_id="demo", server_url="http://192.168.1.20:8000")
        self.assertIn("airgap_enforced", str(caught.exception))

        for bad_id in ("bad id!", "", "x" * 60, "demo\n"):
            with self.assertRaises(GameBridgeError):
                GameBridge(student_id=bad_id, mock_mode=True)

        self.assertEqual(
            [action for action in DEFAULT_ALLOWED_ACTIONS], list(DIRECTOR_ACTIONS)
        )

        bridge = GameBridge(mock_mode=True)
        self.assertIsNone(bridge._thread, "mock mode must not start a thread")
        self.assertEqual(bridge.poll(), [])
        self.assertEqual(bridge.pending(), 0)
        bridge.close()
        bridge.close()  # idempotent

    def test_edu_sdk_mock_mode_and_a_dead_harness_never_break_the_game(self):
        bridge = GameBridge(mock_mode=True)
        bridge.emit_event("game.overpedal", overpedal_streak=4)
        self.assertGreater(bridge.kipu("heat"), 0.5)
        self.assertLess(bridge.kipu("reserves"), 0.5)
        bridge.emit_event("game.rest")
        self.assertLess(bridge.kipu("heat"), 0.62)

        bridge.ask_npc(speaker="harbor_director", context={"fallow_locked": True})
        replies = bridge.poll()
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]["action"], "FALLOW_BREEZE")
        self.assertEqual(replies[0]["speaker"], "harbor_director")
        self.assertEqual(bridge.poll(), [], "poll() drains the inbox")
        bridge.close()

        # a harness that is down must never raise into the game loop
        attempts: list[str] = []

        def dead_transport(url, payload, timeout_s):
            attempts.append(url)
            raise ConnectionError("harness down")

        live = GameBridge(student_id="demo", transport=dead_transport)
        self.addCleanup(live.close)
        live.emit_event("game.telemetry", speed=1.0)
        live.ask_npc(context={"speed": 1.0})
        deadline = time.monotonic() + 5.0
        while live.pending() and time.monotonic() < deadline:
            time.sleep(0.02)
        stats = live.stats()
        self.assertEqual(stats["events_failed"], 1)
        self.assertEqual(stats["npc_failed"], 1)
        self.assertIn("ConnectionError", stats["last_error"])
        self.assertEqual(
            sorted(url.rsplit("127.0.0.1:8000", 1)[-1] for url in attempts),
            ["/api/game/event", "/api/game/npc"],
        )
        self.assertEqual(live.poll(), [])


class GameGatewayTests(unittest.TestCase):
    def test_gateway_clamps_telemetry_and_maps_it_to_kipu_events(self):
        context = normalize_telemetry(
            {
                "speed": 999,
                "wobble": -3,
                "heat": "nope",
                "cadence": 9,
                "distance_m": 1e9,
                "fish_collected": 1000,
                "fallow_locked": "yes",
                "unexpected": "ignored",
            }
        )
        self.assertEqual(context["speed"], 30.0)
        self.assertEqual(context["wobble"], 0.0)
        self.assertEqual(context["heat"], 0.0)
        self.assertEqual(context["cadence"], 3.0)
        self.assertEqual(context["distance_m"], 100000.0)
        self.assertEqual(context["fish_collected"], 500)
        self.assertIs(context["fallow_locked"], True)
        self.assertNotIn("unexpected", context)
        self.assertEqual(normalize_telemetry(None)["speed"], 0.0)

        overpedal = kipu_event_for({"kind": "game.overpedal", "overpedal_streak": 6})
        self.assertEqual(overpedal["kind"], "tinker_step")
        self.assertEqual(overpedal["magnitude"], 1.0)
        self.assertEqual(overpedal["concept_tag"], "overpedal")
        self.assertEqual(
            kipu_event_for({"kind": "game.overpedal", "overpedal_streak": 0})["magnitude"],
            0.2,
        )
        self.assertEqual(kipu_event_for({"kind": "game.jump"})["kind"], "tinker_step")
        self.assertEqual(kipu_event_for({"kind": "game.rest"})["kind"], "idle")
        self.assertEqual(kipu_event_for({"kind": "game.fallow_breeze"})["kind"], "idle")
        self.assertEqual(kipu_event_for({"kind": "game.fish"})["kind"], "recall")
        self.assertIsNone(kipu_event_for({"kind": "game.telemetry"}))
        with self.assertRaises(CharterViolation):
            kipu_event_for({"kind": "game.teleport"})

    def test_gateway_director_turn_bounds_the_reply(self):
        manifest = load_manifest()
        worker = FakeWorker("TAILWIND | " + "x" * 400)
        decision = handle_npc_turn(
            {
                "speaker": "harbor_director",
                "context": {"speed": 1.0, "heat": 0.5},
                "player_action": "asked for help",
                "allowed_actions": ["CHEER", "TAILWIND"],
            },
            manifest=manifest,
            worker=worker,
        )
        self.assertEqual(decision.action, "TAILWIND")
        self.assertEqual(decision.source, "llm")
        self.assertEqual(decision.gate_action, "PASS")
        self.assertEqual(decision.model_id, "mock-4b")
        self.assertLessEqual(len(decision.line), MAX_LINE_CHARS)
        self.assertEqual(worker.calls[0][1], MAX_DIRECTOR_TOKENS, "100-token budget")
        messages = worker.calls[0][0]
        self.assertEqual([message["role"] for message in messages], ["system", "user"])
        self.assertIn("TAILWIND", messages[0]["content"])
        self.assertIn("asked for help", messages[1]["content"])
        self.assertEqual(len(decision.digest()), 64)

        # a reply holding no allowed token falls back offline, deterministically
        garbled = handle_npc_turn(
            {"context": {"speed": 1.0}, "allowed_actions": ["CHEER", "GUST"]},
            manifest=manifest,
            worker=FakeWorker("I would maybe say hello there."),
        )
        self.assertEqual(garbled.gate_action, "UNPARSEABLE_REPLY")
        self.assertEqual(garbled.source, "offline")
        self.assertIn(garbled.action, DIRECTOR_ACTIONS)

        # a dead model falls back offline instead of raising
        broken = handle_npc_turn(
            {"context": {"speed": 1.0}},
            manifest=manifest,
            worker=FakeWorker(error=LlmWorkerError("no model on 127.0.0.1:8080")),
        )
        self.assertEqual(broken.gate_action, "OFFLINE_FALLBACK")
        self.assertEqual(broken.source, "offline")
        self.assertEqual(broken.model_id, "offline-director")
        self.assertIn(broken.action, DIRECTOR_ACTIONS)
        self.assertLessEqual(len(broken.line), MAX_LINE_CHARS)

        # fallow short-circuits the model completely
        fallow_worker = FakeWorker("CHEER | keep going!")
        fallow = handle_npc_turn(
            {"context": {"fallow_locked": True}},
            manifest=manifest,
            worker=fallow_worker,
        )
        self.assertEqual(fallow.action, "FALLOW_BREEZE")
        self.assertEqual(fallow.source, "fallow")
        self.assertEqual(fallow.gate_action, "PASS")
        self.assertEqual(fallow_worker.calls, [], "fallow never asks the model")

        from_state = handle_npc_turn(
            {"context": {}},
            manifest=manifest,
            worker=fallow_worker,
            kipu_state={"posture": POSTURE_FALLOW},
        )
        self.assertEqual(from_state.action, "FALLOW_BREEZE")
        self.assertEqual(fallow_worker.calls, [])

        # the enum is enforced at the boundary
        with self.assertRaises(CharterViolation):
            handle_npc_turn(
                {"context": {}, "allowed_actions": ["DROP_TABLE"]},
                manifest=manifest,
                worker=FakeWorker("CHEER | hi"),
            )
        with self.assertRaises(CharterViolation):
            handle_npc_turn(
                {"context": {}, "allowed_actions": []},
                manifest=manifest,
                worker=FakeWorker("CHEER | hi"),
            )

        # helpers behave
        self.assertEqual(clamp_line("  too   many\nspaces "), "too many spaces")
        self.assertEqual(len(clamp_line("y" * 500)), MAX_LINE_CHARS)
        self.assertEqual(parse_director_reply("", ["CHEER"]), (None, ""))
        action, line = parse_director_reply(
            "SURE! GUST | hold on. TAILWIND later", ["CHEER", "GUST", "TAILWIND"]
        )
        self.assertEqual(action, "GUST", "the earliest allowed token wins")
        self.assertEqual(line, "hold on. TAILWIND later")

        context = {
            "heat": 0.6,
            "speed": 1.0,
            "wobble": 0.0,
            "fish_collected": 0,
            "fallow_locked": False,
        }
        self.assertEqual(
            offline_director_action(context, DIRECTOR_ACTIONS),
            offline_director_action(context, DIRECTOR_ACTIONS),
        )
        self.assertEqual(offline_director_action(context, ["CHEER", "GUST"]), "GUST")
        self.assertEqual(
            offline_director_action({"heat": 0.9, "fallow_locked": True}, DIRECTOR_ACTIONS),
            "FALLOW_BREEZE",
        )


class SimArchiveTests(unittest.TestCase):
    def test_sim_archive_is_canonical_and_detects_corruption(self):
        self.assertEqual(
            default_archive_path({}),
            Path.home() / "edu-commons-saves" / "sim_archive.jsonl",
        )
        self.assertEqual(
            default_archive_path({"EDU_SAVES_DIR": "/tmp/saves"}),
            Path("/tmp/saves") / "sim_archive.jsonl",
        )
        self.assertEqual(
            default_archive_path(
                {"EDU_SAVES_DIR": "/tmp/saves", "EDU_ARCHIVE_DIR": "/tmp/archive"}
            ),
            Path("/tmp/archive") / "sim_archive.jsonl",
        )

        with tempfile.TemporaryDirectory() as tmp:
            archive = SimArchive(Path(tmp) / "sim_archive.jsonl")
            self.assertEqual(archive.count(), 0)
            self.assertEqual(archive.read_all(), [])

            first = record_game_event(
                archive,
                student_id="demo",
                event={"kind": "game.overpedal", "overpedal_streak": 4.0},
                kipu={"heat": 0.6, "reserves": 0.45, "posture": "NOMINAL"},
            )
            second = record_director_turn(
                archive,
                student_id="demo",
                request={"speaker": "harbor_director"},
                decision={"action": "TAILWIND", "line": "go"},
            )
            self.assertEqual((first["seq"], second["seq"]), (1, 2))
            records = archive.read_all()
            self.assertEqual(len(records), 2)
            self.assertEqual(records[0]["kind"], "game_event")
            self.assertEqual(records[0]["event"]["kind"], "game.overpedal")
            self.assertEqual(records[1]["decision"]["action"], "TAILWIND")
            self.assertEqual(archive.count(), 2)
            self.assertEqual(len(archive.tail(1)), 1)

            digest = archive.digest()
            self.assertEqual(len(digest), 64)
            self.assertEqual(digest, archive.digest())
            self.assertEqual(digest, SimArchive(archive.path).digest())

            # the same content in another file digests identically
            twin = SimArchive(Path(tmp) / "twin.jsonl")
            twin.append(
                {
                    "kind": "game_event",
                    "student_id": "demo",
                    "event": {"kind": "game.overpedal", "overpedal_streak": 4.0},
                    "kipu": {"heat": 0.6, "reserves": 0.45, "posture": "NOMINAL"},
                }
            )
            twin.append(
                {
                    "kind": "director_turn",
                    "student_id": "demo",
                    "request": {"speaker": "harbor_director"},
                    "decision": {"action": "TAILWIND", "line": "go"},
                }
            )
            self.assertEqual(twin.digest(), digest)

            archive.append({"kind": "note"})
            self.assertNotEqual(archive.digest(), digest)

            with self.assertRaises(CharterViolation):
                archive.append({"seq": 99, "kind": "smuggled"})

            corrupt = SimArchive(Path(tmp) / "corrupt.jsonl")
            corrupt.path.write_text('{"seq": 1}\nnot json\n', encoding="utf-8")
            with self.assertRaises(CharterViolation):
                corrupt.read_all()

            archive.clear()
            self.assertEqual(archive.count(), 0)
            self.assertEqual(archive.read_all(), [])


class JepaAdvisoryTests(unittest.TestCase):
    def test_jepa_advisory_predicts_and_flags_the_grace_valve(self):
        manifest = load_manifest()
        self.assertEqual(predict_next([], []), (0.5, 0.5))
        self.assertEqual(predict_next([0.5, 0.4], [0.5, 0.7]), (0.35, 0.8))
        self.assertEqual(predict_next([0.2], [0.9]), (0.2, 0.9))

        reducer = reducer_from_manifest(manifest)
        calm = advisory_for(manifest, reducer)
        self.assertFalse(calm.grace_valve)
        self.assertEqual(calm.posture, "NOMINAL")
        self.assertIsNone(calm.ticks_to_fallow)
        self.assertIn("steady", calm.note)
        self.assertLess(calm.drift, 1.0)
        self.assertEqual(len(calm.digest()), 64)

        hot = advisory_for(
            manifest, {"reserves": 0.25, "heat": 0.80, "posture": "NOMINAL"}
        )
        self.assertTrue(hot.grace_valve)
        self.assertEqual(hot.ticks_to_fallow, 1)
        self.assertIn("drift", hot.note.lower())
        self.assertGreater(hot.drift, calm.drift)

        locked = advisory_for(
            manifest, {"reserves": 0.2, "heat": 0.9, "posture": POSTURE_FALLOW}
        )
        self.assertTrue(locked.grace_valve)
        self.assertEqual(locked.ticks_to_fallow, 0)
        self.assertIn("FALLOW_LOCK", locked.note)
        self.assertEqual(locked.to_canonical_dict()["posture"], POSTURE_FALLOW)

        rebuilt = advisory_from_records(
            [
                {"kipu": {"reserves": 0.5, "heat": 0.5, "posture": "NOMINAL"}},
                {"kipu": {"reserves": 0.3, "heat": 0.7, "posture": "NOMINAL"}},
            ],
            manifest,
        )
        self.assertTrue(rebuilt.grace_valve)
        self.assertIn(rebuilt.ticks_to_fallow, (0, 1))
        self.assertFalse(advisory_from_records([], manifest).grace_valve)


class StudioLauncherTests(unittest.TestCase):
    def test_studio_launcher_whitelists_targets_without_a_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "blender"
            binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            binary.chmod(0o755)
            blend = Path(tmp) / "pelican_hd2d.blend"
            blend.write_bytes(b"BLENDER-v500")

            plan = plan_launch(
                "pelican_hd2d",
                environ={"UPBGE_BIN": str(binary), "EDU_SERVER_URL": "http://127.0.0.1:8000"},
                blend_path=blend,
            )
            self.assertEqual(plan.argv[0], str(binary))
            self.assertEqual(plan.argv[1], str(blend))
            self.assertIn("--python", plan.argv)
            self.assertTrue(plan.argv[-1].endswith("attach_pelican_component.py"))
            environment = plan.environment()
            self.assertEqual(environment["EDU_SERVER_URL"], "http://127.0.0.1:8000")
            self.assertEqual(environment["EDU_COMMONS_SRC"], str(app_root() / "src"))
            parts = environment["PYTHONPATH"].split(os.pathsep)
            self.assertIn(str(app_root() / "src"), parts)
            self.assertIn(str(repo_root()), parts)
            self.assertEqual(plan.to_canonical_dict()["target"], "pelican_hd2d")

            with self.assertRaises(CharterViolation):
                plan_launch(
                    "hammer_time",
                    environ={"UPBGE_BIN": str(binary)},
                    blend_path=blend,
                )
            with self.assertRaises(CharterViolation) as caught:
                plan_launch(
                    "pelican_hd2d",
                    environ={"UPBGE_BIN": str(Path(tmp) / "not-there")},
                    blend_path=blend,
                )
            self.assertIn("UPBGE_BIN", str(caught.exception))
            with self.assertRaises(CharterViolation):
                plan_launch(
                    "pelican_hd2d",
                    environ={"UPBGE_BIN": str(binary)},
                    blend_path=Path(tmp) / "missing.blend",
                )

            # never a shell: every subprocess.run() must pass shell=False
            source = Path(studio_launcher.__file__).read_text(encoding="utf-8")
            tree = ast.parse(source)
            runs = [
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "run"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "subprocess"
            ]
            self.assertEqual(len(runs), 1, "expected exactly one subprocess.run()")
            shell_keywords = [
                keyword for keyword in runs[0].keywords if keyword.arg == "shell"
            ]
            self.assertTrue(shell_keywords, "subprocess.run must state shell explicitly")
            self.assertIsInstance(shell_keywords[0].value, ast.Constant)
            self.assertIs(shell_keywords[0].value.value, False)


if __name__ == "__main__":
    unittest.main()

