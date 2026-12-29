"""UPBGE HD-2D pelican demo — the Sprint 3 gate.

1. ``test_pelican_sprite_sheet_png_valid_and_deterministic``
2. ``test_pelican_sim_state_auto_telemetry_and_llm_actions``
3. ``test_pelican_telemetry_live_roundtrip_via_server_mount``
4. ``test_build_pelican_hd2d_syntax_and_optional_upbge_build``

Tests 1-3 run anywhere: the sim core is pure Python and the "live" roundtrip
goes through a FastAPI ``TestClient`` transport, so no display, GPU or Blender
is needed. Test 4 runs the real headless builder when UPBGE is installed
(``UPBGE_BIN`` or ``~/opt/upbge/blender``) and skips with a note otherwise.
"""

from __future__ import annotations

import ast
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
STUDIO = Path(__file__).resolve().parents[1] / "upbge_studio"
for _path in (str(ROOT), str(SRC), str(STUDIO)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.game_gateway import DIRECTOR_ACTIONS  # noqa: E402
from edu_commons.manifest_schema import load_manifest  # noqa: E402
from edu_commons.server_mount import create_app  # noqa: E402
from edu_commons.sim_archive import SimArchive  # noqa: E402
from edu_commons.studio_launcher import DEFAULT_UPBGE  # noqa: E402
from edu_sdk import DEFAULT_TIMEOUT_S, GameBridge  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pelican_component import (  # noqa: E402
    GLIDE_MIN_SPEED,
    TAILWIND_SECONDS,
    PelicanInputs,
    PelicanRuntime,
    PelicanSimState,
)
from pelican_sprite_gen import (  # noqa: E402
    FRAME_SIZE,
    SHEET_HEIGHT,
    SHEET_WIDTH,
    generate_pelican_sheet,
    sheet_sha256,
)


def decode_png(data: bytes) -> tuple[int, int, int, int, list[bytes]]:
    """Minimal PNG reader (IHDR + IDAT), enough to verify what we wrote."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("missing PNG signature")
    position = 8
    chunks: dict[bytes, bytes] = {}
    while position < len(data):
        length = struct.unpack(">I", data[position : position + 4])[0]
        kind = data[position + 4 : position + 8]
        payload = data[position + 8 : position + 8 + length]
        crc = struct.unpack(">I", data[position + 8 + length : position + 12 + length])[0]
        if crc != (zlib.crc32(kind + payload) & 0xFFFFFFFF):
            raise AssertionError("CRC mismatch in %r chunk" % kind)
        chunks[kind] = chunks.get(kind, b"") + payload
        position += 12 + length
    width, height, depth, colour_type = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    raw = zlib.decompress(chunks[b"IDAT"])
    stride = 1 + width * 4
    rows = [raw[index * stride + 1 : (index + 1) * stride] for index in range(height)]
    return width, height, depth, colour_type, rows


class MockBridge:
    """Stands in for :class:`edu_sdk.GameBridge` (synchronous, no sockets)."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.asks: list[tuple] = []
        self.ask_self_nodes: list[dict | None] = []
        self.outbox: list[dict] = []

    def emit_event(self, kind: str, **fields) -> None:
        self.events.append((kind, fields))

    def ask_npc(
        self,
        speaker="harbor_director",
        context=None,
        player_action="",
        allowed_actions=None,
        self_node=None,
    ):
        self.asks.append((speaker, dict(context or {}), player_action, list(allowed_actions or [])))
        self.ask_self_nodes.append(dict(self_node) if isinstance(self_node, dict) else self_node)

    def poll(self) -> list[dict]:
        items, self.outbox = self.outbox, []
        return items

    def kipu(self, name: str, default=False):
        return default

    def stats(self) -> dict:
        return {"events_sent": 0}

    def close(self) -> None:
        pass


class FakeOwner:
    """Just enough of a UPBGE owner for :class:`PelicanRuntime` (no bpy)."""

    def __init__(self) -> None:
        self.scene = None


class PelicanSpriteTests(unittest.TestCase):
    def test_pelican_sprite_sheet_png_valid_and_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a" / "pelican_bike_sheet.png"
            second = Path(tmp) / "b" / "pelican_bike_sheet.png"
            self.assertEqual(generate_pelican_sheet(first), first)
            data = first.read_bytes()
            self.assertGreater(len(data), 200)
            width, height, depth, colour_type, rows = decode_png(data)
            self.assertEqual((width, height), (SHEET_WIDTH, SHEET_HEIGHT))
            self.assertEqual((width, height), (256, 64))
            self.assertEqual((depth, colour_type), (8, 6), "8-bit RGBA expected")

            # every frame has both transparent background and an opaque pelican
            frame_digests = set()
            for frame in range(4):
                opaque = transparent = 0
                frame_bytes = bytearray()
                for y in range(FRAME_SIZE):
                    row = rows[y]
                    slice_ = row[frame * FRAME_SIZE * 4 : (frame + 1) * FRAME_SIZE * 4]
                    frame_bytes.extend(slice_)
                    for x in range(FRAME_SIZE):
                        if slice_[x * 4 + 3] == 0:
                            transparent += 1
                        else:
                            opaque += 1
                self.assertGreater(opaque, 300, "frame %d is nearly empty" % frame)
                self.assertGreater(transparent, 1000, "frame %d has no transparency" % frame)
                frame_digests.add(hashlib.sha256(bytes(frame_bytes)).hexdigest())
            self.assertEqual(len(frame_digests), 4, "the four frames must animate")

            # bit-exact across runs
            generate_pelican_sheet(second)
            self.assertEqual(
                hashlib.sha256(first.read_bytes()).hexdigest(),
                hashlib.sha256(second.read_bytes()).hexdigest(),
            )
            self.assertEqual(sheet_sha256(first), sheet_sha256(second))


class PelicanSimTests(unittest.TestCase):
    def test_pelican_sim_state_auto_telemetry_and_llm_actions(self):
        # -- automatic throttled telemetry + director asks -----------------
        bridge = MockBridge()
        sim = PelicanSimState(bridge=bridge, telemetry_interval_s=2.0)
        for _ in range(40):  # 10 seconds of pedalling at 0.25 s per tick
            sim.tick(0.25, PelicanInputs(forward=True))
        kinds = [kind for kind, _ in bridge.events]
        self.assertEqual(kinds.count("game.telemetry"), 5, "one record per 2 s interval")
        self.assertEqual(len(bridge.asks), 5, "every telemetry record asks the director")
        self.assertEqual(kinds.count("game.overpedal"), 1, "overpedal fires once per streak")
        self.assertEqual(bridge.asks[0][3], list(DIRECTOR_ACTIONS), "bounded action enum")
        self.assertEqual(bridge.asks[0][0], "harbor_director")
        self.assertGreater(sim.speed, 3.0)
        self.assertGreater(sim.distance_m, 10.0)
        self.assertIn(sim.pedal_phase, (0, 1, 2, 3))
        self.assertIn("heat", bridge.asks[0][1])
        self.assertIn("fallow_locked", bridge.asks[0][1])

        # -- every bounded action mutates physics / HUD cleanly ------------
        tailwind = PelicanSimState(bridge=MockBridge())
        tailwind.speed = 3.0
        tailwind.apply_action("TAILWIND", line="A tailwind is at your back.", speaker="harbor_director")
        self.assertAlmostEqual(tailwind.speed, 3.0 + 2.5)
        self.assertEqual(tailwind.tailwind_s, TAILWIND_SECONDS)
        self.assertEqual(tailwind.last_action, "TAILWIND")
        self.assertEqual(tailwind.last_line, "A tailwind is at your back.")
        tailwind.tick(0.1, PelicanInputs())
        self.assertGreater(tailwind.speed, 3.0 + 2.0)

        gust = PelicanSimState(bridge=MockBridge())
        gust.speed = 4.0
        gust.apply_action("GUST")
        for _ in range(5):
            gust.tick(0.2, PelicanInputs())
        self.assertGreater(gust.wobble, 0.0)
        self.assertLess(gust.speed, 4.0)
        self.assertGreater(gust.gust_s, 0.0)

        bump = PelicanSimState(bridge=MockBridge())
        bump.speed = 4.0
        bump.apply_action("TRICKSTER_BUMP", line="Which way will you correct?")
        self.assertGreaterEqual(bump.wobble, 0.35)
        self.assertEqual(bump.hud_note, "trickster bump")
        self.assertGreater(bump.trickster_s, 0.0)

        fish = PelicanSimState(bridge=MockBridge())
        fish.apply_action("FISH_DROP")
        self.assertEqual(fish.fish_streak, 1)
        self.assertEqual(fish.fish_collected, 1)
        self.assertGreater(fish.hop_velocity, 0.0, "FISH_DROP triggers a celebratory hop")

        breeze = PelicanSimState(bridge=MockBridge())
        breeze.speed = 6.0
        breeze.apply_action("FALLOW_BREEZE", line="Sea-breeze glide.")
        breeze.tick(0.1, PelicanInputs(forward=True))
        self.assertEqual(breeze.mode, "FALLOW_BREEZE")
        self.assertLess(breeze.speed, 6.0, "pedalling cannot push during the glide")
        self.assertEqual(breeze.hud_note, "sea-breeze glide")

        cheer = PelicanSimState(bridge=MockBridge())
        cheer.wobble = 0.4
        cheer.apply_action("CHEER")
        self.assertEqual(cheer.hud_note, "cheer")
        self.assertLess(cheer.wobble, 0.4)

        # an unknown action is refused, never applied
        rogue = PelicanSimState(bridge=MockBridge())
        rogue.apply_action("DROP_TABLE")
        self.assertEqual(rogue.last_action, "")
        self.assertIn("unknown action", rogue.hud_note)

        # -- fallow_locked forces the glide cooldown -----------------------
        locked = PelicanSimState(bridge=MockBridge())
        locked.speed = 8.0
        locked.wobble = 0.6
        locked.fallow_locked = True
        for _ in range(20):
            locked.tick(0.25, PelicanInputs(forward=True))
        self.assertEqual(locked.mode, "FALLOW_BREEZE")
        self.assertLess(locked.speed, 4.0)
        self.assertEqual(locked.wobble, 0.0)
        self.assertEqual(locked.overpedal_streak_s, 0.0)
        self.assertNotIn(
            "game.overpedal",
            [kind for kind, _ in locked.bridge.events],
            "a gliding bird cannot overpedal",
        )
        # long glide: the coast settles on the minimum glide speed, never higher
        for _ in range(80):
            locked.tick(0.25, PelicanInputs(forward=True, brake=True))
        self.assertAlmostEqual(locked.speed, GLIDE_MIN_SPEED)
        self.assertEqual(locked.mode, "FALLOW_BREEZE")

        # -- the harness's fallow flag wins once it has answered -----------
        answered = MockBridge()
        answered.stats = lambda: {"events_sent": 3}
        answered.kipu = lambda name, default=False: {
            "heat": 0.82,
            "reserves": 0.22,
            "fallow_locked": True,
        }.get(name, default)
        synced = PelicanSimState(bridge=answered)
        synced.tick(0.1, PelicanInputs(forward=True))
        self.assertTrue(synced.fallow_locked)
        self.assertEqual(synced.mode, "FALLOW_BREEZE")
        self.assertAlmostEqual(synced.heat, 0.82)

        # -- rest is edge-triggered and cools the graph --------------------
        rester = PelicanSimState(bridge=MockBridge())
        rester.heat = 0.8
        rester.tick(0.1, PelicanInputs(rest=True))
        rester.tick(0.1, PelicanInputs(rest=True))
        self.assertEqual([kind for kind, _ in rester.bridge.events], ["game.rest"])
        self.assertLess(rester.heat, 0.8)

        # -- polling an action from the bridge applies it ------------------
        poller = PelicanSimState(bridge=bridge)
        bridge.outbox.append({"action": "CHEER", "line": "nice riding", "speaker": "harbor_director"})
        poller.tick(0.1, PelicanInputs())
        self.assertEqual(poller.last_action, "CHEER")
        self.assertEqual(poller.last_line, "nice riding")

        # -- hop physics returns to the deck ------------------------------
        hopper = PelicanSimState(bridge=MockBridge())
        hopper.tick(0.1, PelicanInputs(hop=True))
        self.assertIn("game.jump", [kind for kind, _ in hopper.bridge.events])
        for _ in range(10):
            hopper.tick(0.1, PelicanInputs())
        self.assertEqual(hopper.hop_height, 0.0)
        self.assertEqual(hopper.hop_velocity, 0.0)

        # -- the adapter draws a HUD from the same state -------------------
        runtime = PelicanRuntime(FakeOwner(), {"mock_mode": True})
        self.addCleanup(runtime.dispose)
        lines = runtime.hud_lines()
        self.assertEqual(len(lines), 3)
        self.assertIn("SPEED", lines[0])
        self.assertIn("KIPU", lines[1])
        self.assertIn("DIRECTOR", lines[2])

    def test_pelican_runtime_bridge_timeout_is_configurable(self):
        previous = os.environ.pop("EDU_GAME_TIMEOUT_S", None)
        runtimes = []

        def build(settings):
            runtime = PelicanRuntime(FakeOwner(), dict(settings, mock_mode=True))
            runtimes.append(runtime)
            return runtime

        try:
            # Default stays 2.5s; a component arg or env var can widen it for a
            # slower model / dev bridge without touching GameBridge itself.
            self.assertAlmostEqual(build({}).bridge.timeout_s, DEFAULT_TIMEOUT_S)
            tuned = build({"timeout_s": 6.0})
            self.assertAlmostEqual(tuned.bridge.timeout_s, 6.0)
            os.environ["EDU_GAME_TIMEOUT_S"] = "5.0"
            self.assertAlmostEqual(build({}).bridge.timeout_s, 5.0)
            # env wins over the arg (UPBGE always passes the 2.5 default in args)
            self.assertAlmostEqual(build({"timeout_s": 6.0}).bridge.timeout_s, 5.0)
            self.assertAlmostEqual(
                build({"timeout_s": DEFAULT_TIMEOUT_S}).bridge.timeout_s, 5.0
            )
        finally:
            if previous is None:
                os.environ.pop("EDU_GAME_TIMEOUT_S", None)
            else:
                os.environ["EDU_GAME_TIMEOUT_S"] = previous
            for runtime in runtimes:
                runtime.dispose()

    def test_pelican_runtime_lite_graphics_disables_dof_and_shadows(self):
        import types

        def fake_owner():
            dof = types.SimpleNamespace(use_dof=True)
            eevee = types.SimpleNamespace(use_shadows=True)
            camera = types.SimpleNamespace(data=types.SimpleNamespace(dof=dof))
            scene = types.SimpleNamespace(post_draw=[], camera=camera, eevee=eevee)
            return types.SimpleNamespace(scene=scene), dof, eevee

        # lite_graphics setting: DoF + shadows off at play start
        owner, dof, eevee = fake_owner()
        runtime = PelicanRuntime(owner, {"mock_mode": True, "lite_graphics": True})
        self.addCleanup(runtime.dispose)
        runtime.start()
        self.assertTrue(runtime.lite_graphics)
        self.assertFalse(dof.use_dof)
        self.assertFalse(eevee.use_shadows)

        # default: the full bokeh look stays for hardware GL
        owner_default, dof_default, eevee_default = fake_owner()
        default_runtime = PelicanRuntime(owner_default, {"mock_mode": True})
        self.addCleanup(default_runtime.dispose)
        default_runtime.start()
        self.assertFalse(default_runtime.lite_graphics)
        self.assertTrue(dof_default.use_dof)
        self.assertTrue(eevee_default.use_shadows)

        # EDU_LITE_GRAPHICS=1 switches it on without a component arg
        previous = os.environ.get("EDU_LITE_GRAPHICS")
        os.environ["EDU_LITE_GRAPHICS"] = "1"
        try:
            owner_env, dof_env, eevee_env = fake_owner()
            env_runtime = PelicanRuntime(owner_env, {"mock_mode": True})
            self.addCleanup(env_runtime.dispose)
            env_runtime.start()
            self.assertTrue(env_runtime.lite_graphics)
            self.assertFalse(dof_env.use_dof)
            self.assertFalse(eevee_env.use_shadows)
        finally:
            if previous is None:
                os.environ.pop("EDU_LITE_GRAPHICS", None)
            else:
                os.environ["EDU_LITE_GRAPHICS"] = previous

    def test_pelican_runtime_kx_object_lists_and_rider_camera_motion(self):
        import types

        class ObjectList:
            """Mimics UPBGE's EXP_ListValue without a .get method."""

            def __init__(self, items):
                self._items = list(items)

            def __iter__(self):
                return iter(self._items)

            def __getitem__(self, key):
                if isinstance(key, int):
                    return self._items[key]
                for item in self._items:
                    if item.name == key:
                        return item
                raise KeyError(key)

        rider = types.SimpleNamespace(
            name="PelicanRider",
            worldPosition=types.SimpleNamespace(x=0.0, y=0.0, z=0.0),
        )
        camera = types.SimpleNamespace(
            name="HD2DCamera",
            worldPosition=types.SimpleNamespace(x=1.5, y=-10.0, z=4.2),
        )
        scene = types.SimpleNamespace(objects=ObjectList([rider, camera]))
        runtime = PelicanRuntime(types.SimpleNamespace(scene=scene), {"mock_mode": True})
        self.addCleanup(runtime.dispose)
        runtime.sim.distance_m = 12.5
        runtime.sim.hop_height = 0.75
        runtime.apply_visuals()
        self.assertAlmostEqual(rider.worldPosition.x, 12.5)
        self.assertAlmostEqual(rider.worldPosition.z, 0.75)
        self.assertAlmostEqual(camera.worldPosition.x, 14.0)

    def test_component_subclasses_kx_python_component_when_bge_is_present(self):
        # In the UPBGE player ``import bge`` succeeds (with no ``__component__``
        # attribute); the class must subclass bge.types.KX_PythonComponent or
        # the engine rejects it as "not a KX_PythonComponent subclass".
        code = (
            "import sys, types\n"
            "for p in (%r, %r, %r):\n"
            "    sys.path.insert(0, p)\n"
            "fake = types.ModuleType('bge')\n"
            "base = type('KX_PythonComponent', (object,), {})\n"
            "fake.types = types.SimpleNamespace(KX_PythonComponent=base)\n"
            "sys.modules['bge'] = fake\n"
            "import pelican_component\n"
            "assert not hasattr(fake, '__component__')\n"
            "assert issubclass(pelican_component.PelicanTelemetryComponent, base)\n"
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


class PelicanRoundtripTests(unittest.TestCase):
    def test_pelican_telemetry_live_roundtrip_via_server_mount(self):
        manifest = load_manifest()
        with tempfile.TemporaryDirectory() as tmp:
            archive = SimArchive(Path(tmp) / "sim_archive.jsonl")
            llm_calls: list[dict] = []

            def llm_transport(url, payload, timeout_s):
                """Deterministic stand-in for llama-server on 127.0.0.1:8080."""
                llm_calls.append(dict(payload))
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "TAILWIND | A tailwind is at your back — feel how light the pedals are?"
                            }
                        }
                    ],
                    "model": "mock-director",
                }

            app = create_app(manifest=manifest, archive=archive, transport=llm_transport)
            client = TestClient(app)

            def bridge_transport(url, payload, timeout_s):
                path = url.split("http://127.0.0.1:8000", 1)[-1]
                response = client.post(path, json=dict(payload))
                if response.status_code != 200:
                    raise AssertionError("%s -> %s %s" % (path, response.status_code, response.text))
                return response.json()

            bridge = GameBridge(
                student_id="demo",
                server_url="http://127.0.0.1:8000",
                transport=bridge_transport,
            )
            self.addCleanup(bridge.close)
            sim = PelicanSimState(bridge=bridge, telemetry_interval_s=1.0)
            for _ in range(12):  # 3 seconds of pedalling
                sim.tick(0.25, PelicanInputs(forward=True))

            deadline = time.monotonic() + 10.0
            while bridge.stats()["queued"] and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(
                bridge.stats()["queued"], 0, "the bridge thread did not drain its outbox"
            )
            self.assertEqual(bridge.stats()["events_failed"], 0)
            self.assertEqual(bridge.stats()["npc_failed"], 0)
            self.assertGreater(bridge.stats()["inbox"], 0, "director replies are waiting")

            sim.tick(0.25, PelicanInputs())  # poll() now applies the director's reply
            self.assertIn(sim.last_action, DIRECTOR_ACTIONS)
            self.assertEqual(sim.last_action, "TAILWIND")
            self.assertTrue(sim.last_line)
            self.assertLessEqual(len(sim.last_line), 140)
            self.assertTrue(llm_calls, "the director turn went to the model transport")

            # the harness really moved the KIPU graph and wrote evidence
            kipu = client.get("/api/kipu/state", params={"student_id": "demo"}).json()["kipu"]
            self.assertGreater(kipu["tick"], 0)
            self.assertIn(kipu["posture"], ("NOMINAL", "FALLOW_LOCK"))
            self.assertGreater(kipu["heat"], 0.5, "overpedalling raised heat through the reducer")

            records = archive.read_all()
            self.assertTrue(records, "sim_archive.jsonl stayed empty")
            kinds = [record["kind"] for record in records]
            self.assertIn("game_event", kinds)
            self.assertIn("director_turn", kinds)
            turns = [record for record in records if record["kind"] == "director_turn"]
            for turn in turns:
                self.assertIn(turn["decision"]["action"], DIRECTOR_ACTIONS)
                self.assertLessEqual(len(turn["decision"]["line"]), 140)
                self.assertIn(turn["decision"]["gate_action"], ("PASS", "OFFLINE_FALLBACK"))
            self.assertEqual(turns[0]["decision"]["source"], "llm")
            self.assertEqual(turns[0]["decision"]["model_id"], "mock-director")

            # a fallow-locked turn is answered without asking the model at all
            calls_before = len(llm_calls)
            fallow = client.post(
                "/api/game/npc",
                json={
                    "student_id": "demo",
                    "speaker": "harbor_director",
                    "context": {"fallow_locked": True, "heat": 0.9, "reserves": 0.2},
                    "allowed_actions": list(DIRECTOR_ACTIONS),
                },
            )
            self.assertEqual(fallow.status_code, 200)
            body = fallow.json()
            self.assertEqual(body["action"], "FALLOW_BREEZE")
            self.assertEqual(body["source"], "fallow")
            self.assertEqual(len(llm_calls), calls_before, "fallow short-circuits the model")

            # telemetry with an unknown kind is refused, not guessed at
            bad = client.post(
                "/api/game/event",
                json={"student_id": "demo", "event": {"kind": "game.teleport"}},
            )
            self.assertEqual(bad.status_code, 400)


class PelicanBuildTests(unittest.TestCase):
    def test_build_pelican_hd2d_syntax_and_optional_upbge_build(self):
        # 1. every studio script parses (they run in UPBGE's bundled Python 3.11)
        scripts = (
            "pelican_sprite_gen.py",
            "pelican_component.py",
            "build_pelican_hd2d.py",
            "attach_pelican_component.py",
            "render_pelican_clip.py",
        )
        sources = {}
        for name in scripts:
            path = STUDIO / name
            self.assertTrue(path.is_file(), "missing studio script %s" % name)
            sources[name] = path.read_text(encoding="utf-8")
            ast.parse(sources[name], filename=str(path))

        # 2. the builder targets the Blender 5.0 API, not the removed ones
        builder = sources["build_pelican_hd2d.py"]
        self.assertIn("surface_render_method", builder)
        self.assertIn('"DITHERED"', builder)
        self.assertIn("GREATER_THAN", builder)
        self.assertIn('"Closest"', builder)
        self.assertNotIn("scene.node_tree", builder)
        self.assertNotIn("import bgl", sources["pelican_component.py"])
        # Blender 5.0 exposes FFMPEG only when media_type is VIDEO; this is the
        # exact API trap that broke the first clip render.
        renderer = sources["render_pelican_clip.py"]
        self.assertIn('media_type = "VIDEO"', renderer)
        self.assertIn('file_format = "FFMPEG"', renderer)

        # 3. it never calls the operators that segfault in UPBGE 0.50.1 --background
        forbidden = {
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
            and node.func.attr in forbidden
        ]
        self.assertEqual(
            called,
            [],
            "the headless builder must not call the logic ops that crash UPBGE in --background",
        )

        # 4. the real headless build, when UPBGE is installed
        binary = os.environ.get("UPBGE_BIN") or (
            str(DEFAULT_UPBGE) if Path(DEFAULT_UPBGE).is_file() else ""
        )
        if not binary or not Path(binary).is_file():
            self.skipTest("UPBGE not installed (set UPBGE_BIN to ~/opt/upbge/blender)")
        if os.environ.get("EDU_SKIP_UPBGE_BUILD") == "1":
            self.skipTest("EDU_SKIP_UPBGE_BUILD=1")
        completed = subprocess.run(
            [binary, "--background", "--python", str(STUDIO / "build_pelican_hd2d.py")],
            capture_output=True,
            text=True,
            timeout=600,
            cwd=str(STUDIO),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        self.assertIn("[pelican] built", completed.stdout)
        self.assertIn("saved=True", completed.stdout)
        self.assertIn("rider=PelicanRider", completed.stdout)
        blend = STUDIO / "assets" / "pelican_hd2d.blend"
        self.assertTrue(blend.is_file(), "the builder did not write the .blend")
        self.assertGreater(blend.stat().st_size, 100_000)
        sheet = STUDIO / "assets" / "pelican_bike_sheet.png"
        self.assertTrue(sheet.is_file())


if __name__ == "__main__":
    unittest.main()

