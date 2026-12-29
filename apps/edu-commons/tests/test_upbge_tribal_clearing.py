"""UPBGE 0.50.1 2.5D Spatial Tribal Clearing verification tests."""

from __future__ import annotations

import ast
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
STUDIO = Path(__file__).resolve().parents[1] / "upbge_studio"
for _path in (str(ROOT), str(SRC), str(STUDIO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_sdk import GameBridge  # noqa: E402
from tribal_clearing_component import (  # noqa: E402
    ARENA_RADIUS,
    CLEARING_DEFAULT_TIMEOUT_S,
    GLYPH_BEACON_COLORS,
    MAX_HUD_LINE,
    ClearingSimState,
    ClearingTelemetryComponent,
    compute_hearth_light,
    format_clearing_hud,
    resolve_clearing_config,
)

ORGANISM_IDS = ("harbor_keeper", "tide_weaver", "seat6_trickster")


def _tribal_reply(
    *,
    gate: str = "PASS",
    line: str = "A calm breeze refreshes the path ahead.",
    belief_update: str = "Cooling down aids long-term reserves.",
    source: str = "llm",
    model_id: str = "deepseek/deepseek-chat",
    active_broker: str = "harbor_keeper",
    glyph: str = "FLOW_TAILWIND",
    heard_by: list[str] | None = None,
    issuer_pos: list[float] | None = None,
    positions: dict[str, list[float]] | None = None,
    energies: dict[str, float] | None = None,
    gift_amount: float = 0.5,
) -> dict:
    heard_by = list(heard_by if heard_by is not None else ["tide_weaver"])
    positions = positions or {
        "harbor_keeper": [4.0, 2.0],
        "tide_weaver": [2.6, 3.2],
        "seat6_trickster": [1.0, -3.6],
    }
    energies = energies or {
        "node_N": 0.2,
        "node_S": 0.4,
        "node_E": 0.6,
        "node_W": 0.8,
    }
    issuer_pos = list(
        issuer_pos if issuer_pos is not None else positions[active_broker]
    )
    organisms = {}
    spatial_organisms = {}
    for organism_id in ORGANISM_IDS:
        peers = {
            peer: 0.5
            for peer in ("player",) + ORGANISM_IDS
            if peer != organism_id
        }
        organisms[organism_id] = {
            "active_belief": belief_update if organism_id == active_broker else "",
            "fallow_locked": False,
            "heat": 0.52,
            "reserves": 0.55,
            "intent": "SWARMALATOR_ORBIT",
            "peer_reputation": dict(peers),
            "x": positions[organism_id][0],
            "y": positions[organism_id][1],
        }
        spatial_organisms[organism_id] = {
            "heard_last_decree": organism_id in heard_by,
            "in_hearth": False,
            "intent": "SWARMALATOR_ORBIT",
            "peer_reputation": dict(peers),
            "pos": list(positions[organism_id]),
        }
    spatial_nodes = {
        node_id: {
            "energy": energy,
            "harvest_yield": 0.22,
            "max_energy": 1.0,
            "node_id": node_id,
            "regen_rate": 0.035,
            "x": 0.0,
            "y": 0.0,
        }
        for node_id, energy in energies.items()
    }
    return {
        "active_broker": active_broker,
        "belief_update": belief_update,
        "decree": {
            "cbf_proof": "PASS",
            "cbf_reason": "",
            "glyph": glyph,
            "heard_by": heard_by,
            "issuer": active_broker,
            "issuer_pos": issuer_pos,
            "legacy_action": "TAILWIND",
            "params": {"coupling": 0.35, "intensity": 0.6, "kula_delta": 0.0},
            "scope": "world.wind",
            "seq": 1,
            "shamanic_role": "STEWARD",
            "target": "player",
        },
        "gate": gate,
        "is_tribal": True,
        "kula": {
            "balances": {
                "harbor_keeper": 3.0,
                "player": 3.0,
                "seat6_trickster": 3.0,
                "tide_weaver": 3.0,
                "world_commons": 0.0,
            },
            "demurrage_events": [],
            "total": 12.0,
        },
        "kula_gift": {
            "amount": gift_amount,
            "from": "player",
            "status": "delivered",
            "to": active_broker,
        },
        "line": line,
        "model_id": model_id,
        "order_param_R": 0.81,
        "organisms": organisms,
        "player_gift_status": "delivered",
        "preempted_by_seat6": False,
        "seat6_audit_active": False,
        "settled_demurrage_events": [{"amount": 0.1, "from": "player", "to": "world_commons"}],
        "source": source,
        "spatial": {
            "active": True,
            "arena_radius": ARENA_RADIUS,
            "handoff_radius": 3.5,
            "harvest_radius": 1.6,
            "hearing_radius": 6.5,
            "hearth": {"radius": 2.6, "x": 0.0, "y": 0.0},
            "nodes": spatial_nodes,
            "organisms": spatial_organisms,
            "player_gift_status": "delivered",
            "player_pos": [1.0, 1.0],
            "spatial_mode": True,
        },
        "spatial_mode": True,
    }


class ScriptedBridge:
    """Minimal bridge stand-in for the 60 Hz clearing state."""

    def __init__(self, replies: list[dict] | None = None) -> None:
        self.replies = list(replies or [])
        self.asks: list[tuple[dict, str, dict]] = []

    def poll(self) -> list[dict]:
        items, self.replies = self.replies, []
        return items

    def ask_tribe(self, context, player_action, **kwargs) -> None:
        self.asks.append((dict(context), str(player_action), dict(kwargs)))


class TribalClearingSdkTests(unittest.TestCase):
    def test_edu_sdk_spatial_ask_tribe_exposes_top_level_decision_fields(self):
        # 1. deterministic mock mode: zero I/O, full spatial payload.
        mock_bridge = GameBridge(student_id="clearing_mock", mock_mode=True)
        self.assertIsNone(mock_bridge._thread)
        start = time.monotonic()
        mock_bridge.ask_tribe(
            {"speed": 3.2, "cadence": 1.1, "wobble": 0.1},
            "cruising_steady",
            spatial_mode=True,
            player_pos=[1.0, 1.0],
            kula_gift_to="harbor_keeper",
            kula_gift_amount=0.5,
        )
        self.assertLess(time.monotonic() - start, 0.2, "ask_tribe must not block")
        replies = mock_bridge.poll()
        self.assertEqual(len(replies), 1)
        mock_reply = replies[0]
        self.assertTrue(mock_reply["is_tribal"])
        self.assertEqual(mock_reply["gate"], "MOCK")
        self.assertEqual(mock_reply["source"], "mock")
        self.assertTrue(mock_reply["model_id"])
        self.assertTrue(mock_reply["line"])
        self.assertTrue(mock_reply["belief_update"])
        self.assertIn(mock_reply["active_broker"], ORGANISM_IDS)
        self.assertEqual(
            sorted(mock_reply["spatial"]["nodes"]),
            ["node_E", "node_N", "node_S", "node_W"],
        )
        for organism_id in ORGANISM_IDS:
            entry = mock_reply["spatial"]["organisms"][organism_id]
            self.assertEqual(len(entry["pos"]), 2)
            self.assertTrue(entry["intent"])
            self.assertIsInstance(entry["peer_reputation"], dict)
            self.assertIn("in_hearth", entry)
            self.assertIn("heard_last_decree", entry)
        self.assertIsInstance(mock_reply["decree"]["heard_by"], list)
        self.assertEqual(len(mock_reply["decree"]["issuer_pos"]), 2)
        self.assertIn(
            mock_reply["player_gift_status"],
            ("delivered", "out_of_handoff_range", "none"),
        )
        mock_bridge.close()

        # 2. top-level fields fall back to organisms[active_broker].
        fallback_payload = {
            "active_broker": "tide_weaver",
            "organisms": {
                "tide_weaver": {
                    "gate": "PASS",
                    "line": "Organism fallback line",
                    "belief_update": "Organism fallback belief",
                    "source": "llm",
                    "model_id": "fallback-model",
                }
            },
            "spatial": {
                "active": True,
                "nodes": {
                    "node_N": {"energy": 0.2},
                    "node_S": {"energy": 0.4},
                    "node_E": {"energy": 0.6},
                    "node_W": {"energy": 0.8},
                },
                "organisms": {
                    "tide_weaver": {
                        "pos": [1.0, 2.0],
                        "intent": "ORBIT",
                        "peer_reputation": {"player": 0.5},
                    }
                },
            },
        }

        def fallback_transport(url, payload, timeout_s):
            self.assertTrue(url.endswith("/api/tribe/step"))
            return fallback_payload

        fallback_bridge = GameBridge(
            student_id="clearing_fallback", transport=fallback_transport
        )
        self.addCleanup(fallback_bridge.close)
        fallback_bridge.ask_tribe(
            {"speed": 1.0}, "walking", spatial_mode=True, player_pos=[0.0, 0.0]
        )
        deadline = time.monotonic() + 5.0
        fallback_reply = None
        while time.monotonic() < deadline and fallback_reply is None:
            items = fallback_bridge.poll()
            if items:
                fallback_reply = items[0]
            else:
                time.sleep(0.02)
        self.assertIsNotNone(fallback_reply)
        self.assertEqual(fallback_reply["gate"], "PASS")
        self.assertEqual(fallback_reply["line"], "Organism fallback line")
        self.assertEqual(
            fallback_reply["belief_update"], "Organism fallback belief"
        )
        self.assertEqual(fallback_reply["source"], "llm")
        self.assertEqual(fallback_reply["model_id"], "fallback-model")
        self.assertEqual(
            fallback_reply["spatial"]["organisms"]["tide_weaver"]["pos"],
            [1.0, 2.0],
        )

        # 3. in-process loopback HTTP server: real daemon worker + O(1) poll.
        received: list[tuple[str, dict]] = []
        server_reply = _tribal_reply()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                received.append((self.path, body))
                raw = json.dumps(server_reply).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        live_bridge = GameBridge(
            student_id="clearing_loopback",
            server_url="http://127.0.0.1:%d" % port,
            timeout_s=2.0,
        )
        self.addCleanup(live_bridge.close)
        start = time.monotonic()
        live_bridge.ask_tribe(
            {"speed": 4.2, "cadence": 1.5, "wobble": 0.08},
            "cruising_steady",
            spatial_mode=True,
            player_pos=[1.25, -0.5],
            kula_gift_to="tide_weaver",
            kula_gift_amount=0.5,
        )
        self.assertLess(time.monotonic() - start, 0.2)
        deadline = time.monotonic() + 5.0
        replies = []
        while time.monotonic() < deadline and not replies:
            replies = live_bridge.poll()
            if not replies:
                time.sleep(0.02)
        self.assertEqual(len(replies), 1)
        live_reply = replies[0]
        self.assertTrue(live_reply["is_tribal"])
        self.assertEqual(live_reply["gate"], "PASS")
        self.assertEqual(live_reply["line"], server_reply["line"])
        self.assertEqual(live_reply["belief_update"], server_reply["belief_update"])
        self.assertEqual(live_reply["source"], "llm")
        self.assertEqual(live_reply["model_id"], "deepseek/deepseek-chat")
        self.assertEqual(
            sorted(live_reply["spatial"]["nodes"]),
            ["node_E", "node_N", "node_S", "node_W"],
        )
        self.assertIn("tide_weaver", live_reply["decree"]["heard_by"])
        for organism_id in ORGANISM_IDS:
            entry = live_reply["spatial"]["organisms"][organism_id]
            self.assertEqual(len(entry["pos"]), 2)
            self.assertTrue(entry["intent"])
            self.assertIsInstance(entry["peer_reputation"], dict)
        self.assertEqual(len(received), 1)
        path, payload = received[0]
        self.assertEqual(path, "/api/tribe/step")
        self.assertTrue(payload["spatial_mode"])
        self.assertEqual(payload["player_pos"], [1.25, -0.5])
        self.assertEqual(payload["kula_gift_to"], "tide_weaver")
        self.assertAlmostEqual(payload["kula_gift_amount"], 0.5)
        self.assertEqual(live_bridge.stats()["tribe_sent"], 1)


class TribalClearingSimTests(unittest.TestCase):
    def test_clearing_sim_state_60hz_steering_beacons_g_key_and_4line_hud(self):
        reply = _tribal_reply(
            positions={
                "harbor_keeper": [4.0, 2.0],
                "tide_weaver": [2.6, 3.2],
                "seat6_trickster": [1.0, -3.6],
            }
        )
        bridge = ScriptedBridge([reply])
        sim = ClearingSimState(bridge=bridge, poll_interval_s=1.5)
        initial = {
            organism_id: (
                sim.organisms[organism_id].x,
                sim.organisms[organism_id].y,
            )
            for organism_id in ORGANISM_IDS
        }
        initial_node_energy = sim.nodes["node_N"].energy

        sim.step_60hz(1.0 / 60.0, 1.0, -1.0, True, bridge)
        self.assertEqual(sim.pending_kula_gift_to, "seat6_trickster")
        self.assertAlmostEqual(sim.pending_kula_gift_amount, 0.5)
        self.assertGreater(sim.gift_cooldown, 0.0)
        self.assertEqual(sim.last_gate, "PASS")
        self.assertEqual(sim.last_source, "llm")
        self.assertEqual(sim.last_model_id, "deepseek/deepseek-chat")
        self.assertEqual(sim.last_line, reply["line"])
        self.assertEqual(sim.last_belief_update, reply["belief_update"])
        harbor = sim.organisms["harbor_keeper"]
        tide = sim.organisms["tide_weaver"]
        self.assertEqual(harbor.beacon_glyph, "FLOW_TAILWIND")
        self.assertGreater(harbor.beacon_timer, 0.0)
        self.assertEqual(
            GLYPH_BEACON_COLORS[harbor.beacon_glyph], (0.38, 0.85, 0.98)
        )
        self.assertGreater(tide.heard_pulse_timer, 0.0)
        self.assertGreater(sim.hearing_ring_timer, 0.0)
        self.assertGreater(sim.kula_pulse_timer, 0.0)
        self.assertEqual(sim.hearing_ring_pos, reply["decree"]["issuer_pos"])

        for organism_id in ORGANISM_IDS:
            target = reply["spatial"]["organisms"][organism_id]["pos"]
            before_x, before_y = initial[organism_id]
            visual = sim.organisms[organism_id]
            self.assertTrue(
                abs(visual.x - target[0]) < abs(before_x - target[0]),
                "organism %s did not smooth toward target x" % organism_id,
            )
            self.assertTrue(
                abs(visual.y - target[1]) < abs(before_y - target[1]),
                "organism %s did not smooth toward target y" % organism_id,
            )
            self.assertNotAlmostEqual(
                visual.x,
                target[0],
                places=4,
                msg="organism %s teleported in one frame" % organism_id,
            )
        self.assertNotAlmostEqual(sim.nodes["node_N"].energy, 0.2, places=4)
        self.assertLess(
            abs(sim.nodes["node_N"].energy - 0.2),
            abs(initial_node_energy - 0.2),
        )

        for _ in range(119):
            sim.step_60hz(1.0 / 60.0, 1.0, -1.0, False, bridge)

        self.assertLessEqual(
            math.hypot(sim.player_x, sim.player_y), ARENA_RADIUS + 1e-3
        )
        self.assertEqual(len(bridge.asks), 1)
        context, player_action, kwargs = bridge.asks[0]
        self.assertIn("speed", context)
        self.assertTrue(player_action)
        self.assertTrue(kwargs["spatial_mode"])
        self.assertEqual(len(kwargs["player_pos"]), 2)
        self.assertEqual(kwargs["kula_gift_to"], "seat6_trickster")
        self.assertAlmostEqual(kwargs["kula_gift_amount"], 0.5)
        self.assertIsNone(sim.pending_kula_gift_to)
        self.assertAlmostEqual(sim.pending_kula_gift_amount, 0.0)

        for organism_id in ORGANISM_IDS:
            target = reply["spatial"]["organisms"][organism_id]["pos"]
            visual = sim.organisms[organism_id]
            self.assertLess(
                abs(visual.x - target[0]),
                abs(initial[organism_id][0] - target[0]),
            )
            self.assertLess(
                abs(visual.y - target[1]),
                abs(initial[organism_id][1] - target[1]),
            )

        hud = format_clearing_hud(sim)
        self.assertEqual(len(hud), 4)
        for line in hud:
            self.assertLessEqual(len(line), MAX_HUD_LINE)
        self.assertIn("R=", hud[0])
        self.assertIn("KULA", hud[0])
        self.assertIn("[G]", hud[0])
        self.assertIn("SPK[HAR]", hud[1])
        self.assertIn("PASS", hud[1])
        self.assertIn("FLOW_TAILWIND", hud[1])
        self.assertTrue(hud[2].startswith("SAY:"))
        self.assertIn(reply["line"], hud[2])
        self.assertTrue(hud[3].startswith("BEL:"))
        self.assertIn(reply["belief_update"], hud[3])


class TribalClearingConfigAndLightingTests(unittest.TestCase):
    def test_timeout_default_20s_and_env_override_and_hearth_lighting(self):
        previous_timeout = os.environ.pop("EDU_GAME_TIMEOUT_S", None)
        previous_mock = os.environ.pop("EDU_CLEARING_MOCK", None)
        try:
            config = resolve_clearing_config({})
            self.assertAlmostEqual(config["timeout_s"], 20.0)
            self.assertAlmostEqual(CLEARING_DEFAULT_TIMEOUT_S, 20.0)
            self.assertFalse(config["mock_mode"])
            self.assertAlmostEqual(
                resolve_clearing_config({"timeout_s": 7.0})["timeout_s"], 7.0
            )
            os.environ["EDU_GAME_TIMEOUT_S"] = "5.0"
            self.assertAlmostEqual(
                resolve_clearing_config({"timeout_s": 7.0})["timeout_s"], 5.0
            )
            self.assertAlmostEqual(resolve_clearing_config({})["timeout_s"], 5.0)
            os.environ["EDU_CLEARING_MOCK"] = "1"
            self.assertTrue(
                resolve_clearing_config({"mock_mode": False})["mock_mode"]
            )
            os.environ["EDU_CLEARING_MOCK"] = "0"
            self.assertFalse(
                resolve_clearing_config({"mock_mode": True})["mock_mode"]
            )
        finally:
            if previous_timeout is None:
                os.environ.pop("EDU_GAME_TIMEOUT_S", None)
            else:
                os.environ["EDU_GAME_TIMEOUT_S"] = previous_timeout
            if previous_mock is None:
                os.environ.pop("EDU_CLEARING_MOCK", None)
            else:
                os.environ["EDU_CLEARING_MOCK"] = previous_mock

        launcher = (STUDIO / "run_tribal_clearing.sh").read_text(encoding="utf-8")
        self.assertIn('EDU_GAME_TIMEOUT_S="${EDU_GAME_TIMEOUT_S:-20}"', launcher)
        self.assertAlmostEqual(
            float(ClearingTelemetryComponent.args["timeout_s"]), 20.0
        )

        sim = ClearingSimState()
        sim.order_param_R = 0.0
        sim.kula_pulse_timer = 0.0
        sim.seat6_audit_active = False
        colour, energy = compute_hearth_light(sim, 0.0)
        self.assertEqual(colour, (1.00, 0.68, 0.36))
        self.assertAlmostEqual(energy, 24.0)
        sim.order_param_R = 1.0
        _, high_energy = compute_hearth_light(sim, 0.0)
        self.assertAlmostEqual(high_energy, 50.0)

        sim.kula_pulse_timer = 1.0
        pulsed, _ = compute_hearth_light(sim, 0.0)
        self.assertEqual(pulsed, (1.00, 0.84, 0.36))
        sim.kula_pulse_timer = 0.5
        half_pulsed, _ = compute_hearth_light(sim, 0.0)
        self.assertGreater(half_pulsed[1], 0.68)
        self.assertLess(half_pulsed[1], 0.84)

        sim.kula_pulse_timer = 0.0
        sim.seat6_audit_active = True
        audit_colour, audit_energy = compute_hearth_light(sim, 0.25)
        self.assertEqual(audit_colour, (0.92, 0.35, 0.98))
        self.assertAlmostEqual(
            audit_energy, 42.0 + 10.0 * math.sin(0.25 * 6.0), places=4
        )

        for organism in sim.organisms.values():
            organism.fallow_locked = True
        fallow_colour, fallow_energy = compute_hearth_light(sim, 0.25)
        self.assertEqual(fallow_colour, (0.50, 0.72, 1.00))
        self.assertAlmostEqual(fallow_energy, 18.0)

    def test_component_subclasses_kx_python_component_when_bge_is_present(self):
        code = (
            "import sys, types\n"
            "for p in (%r, %r, %r):\n"
            "    sys.path.insert(0, p)\n"
            "fake = types.ModuleType('bge')\n"
            "base = type('KX_PythonComponent', (object,), {})\n"
            "fake.types = types.SimpleNamespace(KX_PythonComponent=base)\n"
            "sys.modules['bge'] = fake\n"
            "import tribal_clearing_component\n"
            "assert not hasattr(fake, '__component__')\n"
            "assert issubclass(tribal_clearing_component.ClearingTelemetryComponent, base)\n"
            "print('SUBCLASS_OK')\n"
        ) % (str(ROOT), str(SRC), str(STUDIO))
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-1000:])
        self.assertIn("SUBCLASS_OK", completed.stdout)


class TribalClearingBuildTests(unittest.TestCase):
    def test_tribal_clearing_blend_headless_build_and_inspection(self):
        scripts = (
            "tribal_clearing_component.py",
            "build_tribal_clearing.py",
            "attach_tribal_clearing_component.py",
        )
        sources: dict[str, str] = {}
        for name in scripts:
            path = STUDIO / name
            self.assertTrue(path.is_file(), "missing studio script %s" % name)
            sources[name] = path.read_text(encoding="utf-8")
            ast.parse(sources[name], filename=str(path))
        launcher = (STUDIO / "run_tribal_clearing.sh").read_text(encoding="utf-8")
        self.assertIn('EDU_GAME_TIMEOUT_S="${EDU_GAME_TIMEOUT_S:-20}"', launcher)

        builder = sources["build_tribal_clearing.py"]
        forbidden_ops = {
            "read_factory_settings",
            "sensor_add",
            "controller_add",
            "actuator_add",
            "python_component_register",
        }
        tree = ast.parse(builder)
        called = [
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in forbidden_ops
        ]
        self.assertEqual(
            called,
            [],
            "the headless builder must not call logic ops that crash UPBGE in --background",
        )
        component_source = sources["tribal_clearing_component.py"]
        for token in ("material_slots", "scene.eevee", "__component__"):
            self.assertNotIn(
                token,
                component_source,
                "forbidden UPBGE pattern %r in player component" % token,
            )
            self.assertNotIn(
                token,
                builder,
                "forbidden UPBGE pattern %r in builder" % token,
            )
        self.assertIn("KX_PythonComponent", component_source)
        self.assertIn("ClearingTelemetryComponent", component_source)
        self.assertIn(
            "ClearingTelemetryComponent",
            sources["attach_tribal_clearing_component.py"],
        )

        binary = os.environ.get("UPBGE_BIN") or str(
            Path.home() / "opt" / "upbge" / "blender"
        )
        if not binary or not Path(binary).is_file():
            self.skipTest("UPBGE not installed at ~/opt/upbge/blender")
        completed = subprocess.run(
            [
                binary,
                "--background",
                "--python",
                str(STUDIO / "build_tribal_clearing.py"),
            ],
            capture_output=True,
            text=True,
            timeout=600,
            cwd=str(STUDIO),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        self.assertIn("[clearing] built", completed.stdout)
        self.assertIn("saved=True", completed.stdout)
        self.assertIn("player=PlayerEntity", completed.stdout)
        blend = STUDIO / "tribal_clearing.blend"
        self.assertTrue(blend.is_file(), "builder did not write tribal_clearing.blend")
        self.assertGreater(blend.stat().st_size, 50_000)

        inspector_source = (
            "import bpy, json\n"
            "scene = bpy.context.scene\n"
            "player = bpy.data.objects.get('PlayerEntity')\n"
            "payload = {\n"
            "  'objects': sorted(obj.name for obj in bpy.data.objects),\n"
            "  'materials': sorted(mat.name for mat in bpy.data.materials),\n"
            "  'texts': sorted(text.name for text in bpy.data.texts),\n"
            "  'props': dict(player.items()) if player is not None else {},\n"
            "  'jump_in_game_cam': bool(getattr(scene, 'jump_in_game_cam', False)),\n"
            "  'resolution': [scene.render.resolution_x, scene.render.resolution_y],\n"
            "  'fps': scene.render.fps,\n"
            "  'camera': scene.camera.name if scene.camera else '',\n"
            "  'lens': float(scene.camera.data.lens) if scene.camera and scene.camera.data else 0.0,\n"
            "}\n"
            "print('CLEARING_INSPECT=' + json.dumps(payload, sort_keys=True))\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            inspector = Path(tmp) / "inspect_clearing.py"
            inspector.write_text(inspector_source, encoding="utf-8")
            inspected = subprocess.run(
                [binary, "--background", str(blend), "--python", str(inspector)],
                capture_output=True,
                text=True,
                timeout=180,
            )
        self.assertEqual(inspected.returncode, 0, inspected.stderr[-2000:])
        marker = [
            line.split("CLEARING_INSPECT=", 1)[1]
            for line in inspected.stdout.splitlines()
            if line.startswith("CLEARING_INSPECT=")
        ]
        self.assertTrue(marker, inspected.stdout[-2000:])
        info = json.loads(marker[-1])

        required_objects = {
            "ClearingGround",
            "HearthBase",
            "HearthRing",
            "HearthLight",
            "ClearingSun",
            "Node_N",
            "Node_S",
            "Node_E",
            "Node_W",
            "PlayerEntity",
            "Org_HarborKeeper",
            "Org_TideWeaver",
            "Org_Seat6Trickster",
            "Beacon_HarborKeeper",
            "Beacon_TideWeaver",
            "Beacon_Seat6Trickster",
            "HearingRing",
            "ClearingCamera",
        }
        self.assertTrue(
            required_objects.issubset(set(info["objects"])),
            sorted(required_objects - set(info["objects"])),
        )
        required_materials = {
            "Mat_Ground",
            "Mat_Hearth",
            "Mat_Player",
            "Mat_Org_HarborKeeper",
            "Mat_Org_TideWeaver",
            "Mat_Org_Seat6Trickster",
            "Mat_Beacon_HarborKeeper",
            "Mat_Beacon_TideWeaver",
            "Mat_Beacon_Seat6Trickster",
            "Mat_Node_N",
            "Mat_Node_S",
            "Mat_Node_E",
            "Mat_Node_W",
            "Mat_HearingRing",
        }
        self.assertTrue(
            required_materials.issubset(set(info["materials"])),
            sorted(required_materials - set(info["materials"])),
        )
        self.assertIn("tribal_clearing_component.py", info["texts"])
        props = info["props"]
        self.assertEqual(
            props.get("edu_component"),
            "tribal_clearing_component.ClearingTelemetryComponent",
        )
        component_args = json.loads(props.get("edu_component_args", "{}"))
        self.assertAlmostEqual(float(component_args["timeout_s"]), 20.0)
        self.assertFalse(bool(component_args["mock_mode"]))
        self.assertAlmostEqual(float(component_args["poll_interval_s"]), 1.5)
        self.assertTrue(info["jump_in_game_cam"])
        self.assertEqual(info["resolution"], [800, 450])
        self.assertEqual(info["fps"], 60)
        self.assertEqual(info["camera"], "ClearingCamera")
        self.assertAlmostEqual(float(info["lens"]), 32.0)
