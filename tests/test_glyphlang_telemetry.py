"""Live telemetry: clamping, the bridge, the SSE route and the opt-in governor.

Three claims are under test, and they are the ones a reviewer should doubt:

* a sensor range is mapped onto ``[0.05, 0.98]`` and an out-of-range reading is
  clamped, never allowed to poison the barrier;
* ``h`` moves only on the *binding* axis, so the naive "raise any stock and the
  barrier improves" is false here and is deliberately not asserted;
* the governor is inert unless explicitly enabled, never reaches the network
  without a key *and* an opt-in, and publishes an advisory repair instead of
  overwriting the sensor stream unless ``URP_GOVERNOR_APPLY=1``.

Run with::

    python -m unittest tests.test_glyphlang_telemetry -v
"""

from __future__ import annotations

import asyncio
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend.glyphlang import governor as gov
from backend.glyphlang import routes
from backend.glyphlang.presets import get_preset
from backend.glyphlang.telemetry import (
    ChannelConfig,
    TelemetryBridge,
    map_to_stock,
    stock_to_channel,
)
from backend.server import app

ROOT = Path(__file__).resolve().parent.parent
STUDIO = ROOT / "frontend" / "studio"

#: One channel per test: A follows a 0..10 sensor.
CHANNELS = (("level", "A", 0.0, 10.0),)


def bind_channels(bridge: TelemetryBridge, channels=CHANNELS) -> TelemetryBridge:
    for signal, vessel, low, high in channels:
        bridge.bind_channel(signal, vessel, low, high)
    return bridge


class FakeRequest:
    """Just enough of a ``Request`` for the SSE generator."""

    async def is_disconnected(self) -> bool:
        return False


class MapTests(unittest.TestCase):
    def test_clamping_bounds(self):
        self.assertEqual(map_to_stock(-50.0, 0.0, 100.0), 0.05)
        self.assertEqual(map_to_stock(150.0, 0.0, 100.0), 0.98)
        self.assertAlmostEqual(map_to_stock(50.0, 0.0, 100.0), 0.515, places=3)

    def test_degenerate_and_non_finite_readings(self):
        self.assertEqual(map_to_stock(3.0, 5.0, 5.0), 0.50)
        self.assertEqual(map_to_stock(float("nan"), 0.0, 1.0), 0.50)
        self.assertEqual(map_to_stock("not a number", 0.0, 1.0), 0.50)

    def test_inverse_round_trips(self):
        for value in (0.0, 2.5, 10.0):
            stock = map_to_stock(value, 0.0, 10.0)
            self.assertAlmostEqual(stock_to_channel(stock, 0.0, 10.0), value, places=4)

    def test_channel_config_rejects_bad_bindings(self):
        with self.assertRaises(ValueError):
            ChannelConfig("Q", "level", 0.0, 1.0)
        with self.assertRaises(ValueError):
            ChannelConfig("A", "level", 1.0, 0.0)
        with self.assertRaises(ValueError):
            ChannelConfig("A", "   ", 0.0, 1.0)


class BridgeTests(unittest.TestCase):
    def bridge(self, **kwargs) -> TelemetryBridge:
        return bind_channels(
            TelemetryBridge(get_preset("watershed"), "watershed", **kwargs)
        )

    def test_packet_is_engine_ready(self):
        packet = asyncio.run(self.bridge().ingest_frame({"level": 5.0}))
        for key in (
            "stocks",
            "scores",
            "cbf",
            "cbf_hx",
            "safe",
            "binding",
            "imbalance",
            "torque_display_deg",
            "operator",
            "total_stock",
            "block_norms",
            "seq",
            "type",
        ):
            self.assertIn(key, packet)
        self.assertEqual(packet["type"], "telemetry")
        self.assertEqual(packet["seq"], 1)

    def test_clamp_holds_inside_the_bridge(self):
        bridge = self.bridge()
        low = asyncio.run(bridge.ingest_frame({"level": -1e9}))
        high = asyncio.run(bridge.ingest_frame({"level": 1e9}))
        self.assertEqual(low["stocks"]["A"], 0.05)
        self.assertEqual(high["stocks"]["A"], 0.98)

    def test_unbound_signals_are_ignored(self):
        bridge = self.bridge()
        before = bridge.snapshot()["stocks"]
        after = asyncio.run(bridge.ingest_frame({"not_a_channel": 42.0}))["stocks"]
        self.assertEqual(before, after)

    def test_h_falls_on_the_binding_axis(self):
        bridge = self.bridge()
        floor = asyncio.run(bridge.ingest_frame({"level": 0.0}))
        ceiling = asyncio.run(bridge.ingest_frame({"level": 10.0}))
        self.assertEqual(floor["binding"], "A")
        self.assertLess(floor["cbf_hx"], ceiling["cbf_hx"])

    def test_subscribers_receive_and_stalled_ones_are_dropped(self):
        bridge = self.bridge(queue_size=1)
        queue = bridge.subscribe()
        asyncio.run(bridge.ingest_frame({"level": 1.0}))
        self.assertEqual(queue.qsize(), 1)
        asyncio.run(bridge.ingest_frame({"level": 2.0}))
        self.assertEqual(bridge.subscriber_count(), 0)

    def test_snapshot_does_not_advance_seq(self):
        bridge = self.bridge()
        before = bridge.seq
        bridge.snapshot()
        self.assertEqual(bridge.seq, before)

    def test_history_ring_is_bounded(self):
        bridge = self.bridge(history_limit=3)
        for value in range(5):
            asyncio.run(bridge.ingest_frame({"level": value}))
        self.assertEqual(len(bridge.history), 3)
        self.assertEqual(set(bridge.history[-1]), {"level"})

    def test_node_qualified_binding_target(self):
        bridge = TelemetryBridge(get_preset("watershed"), "watershed")
        bridge.bind_channel("battery_soc", "microgrid.A")
        packet = asyncio.run(bridge.ingest_frame({"battery_soc": 1.5}))
        self.assertEqual(bridge.channels["battery_soc"].vessel, "A")
        self.assertEqual(packet["stocks"]["A"], 0.98)

    def test_blueprint_assertions_still_hold(self):
        # The exact assertions from the Stage-1 blueprint, against the real
        # bridge: a 0..1 channel clamps to the stock bounds.
        bridge = TelemetryBridge(get_preset("watershed"), "watershed")
        bridge.bind_channel("battery_soc", "microgrid.A")
        bridge.bind_channel("well_pressure", "B")
        packet = asyncio.run(
            bridge.ingest_frame({"battery_soc": 1.5, "well_pressure": -0.2})
        )
        self.assertAlmostEqual(packet["stocks"]["A"], 0.98)
        self.assertAlmostEqual(packet["stocks"]["B"], 0.05)
        self.assertAlmostEqual(bridge.get_state()["latest"]["A"], 0.98)


class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def setUp(self):
        # The bridge is a process singleton: restore the shipped bindings so one
        # test cannot leak channels into the next.
        routes._BRIDGE.rebind(
            get_preset("watershed"),
            "watershed",
            [
                ChannelConfig(vessel, signal, low, high)
                for signal, vessel, low, high in routes.DEFAULT_CHANNELS
            ],
        )

    def test_push_returns_the_packet(self):
        body = self.client.post(
            "/api/glyph/telemetry/push", json={"aquifer_head": 2.0}
        ).json()
        self.assertEqual(body["status"], "ingested")
        self.assertEqual(body["telemetry"]["stocks"]["A"], 0.0686)

    def test_push_rejects_non_numeric(self):
        response = self.client.post(
            "/api/glyph/telemetry/push", json={"aquifer_head": "wet"}
        )
        self.assertEqual(response.status_code, 422)

    def test_state_reports_bindings_and_governor(self):
        body = self.client.get("/api/glyph/telemetry/state").json()
        self.assertTrue(body["ok"])
        self.assertEqual(len(body["channels"]), 3)
        self.assertFalse(body["governor"]["running"])

    def test_state_reports_frame_history(self):
        self.client.post("/api/glyph/telemetry/push", json={"aquifer_head": 1.0})
        self.client.post("/api/glyph/telemetry/push", json={"aquifer_head": 2.0})
        body = self.client.get("/api/glyph/telemetry/state").json()
        self.assertEqual(body["history_count"], 2)
        self.assertEqual(len(body["history"]), 2)

    def test_bind_validates_targets(self):
        bad_vessel = self.client.post(
            "/api/glyph/telemetry/bind",
            json={"channels": [{"signal": "x", "vessel": "Q", "min_val": 0, "max_val": 1}]},
        )
        self.assertEqual(bad_vessel.status_code, 422)
        bad_range = self.client.post(
            "/api/glyph/telemetry/bind",
            json={"channels": [{"signal": "x", "vessel": "A", "min_val": 1, "max_val": 0}]},
        )
        self.assertEqual(bad_range.status_code, 422)
        unknown = self.client.post(
            "/api/glyph/telemetry/bind", json={"preset": "no_such_preset"}
        )
        self.assertEqual(unknown.status_code, 404)

    def test_bind_replaces_the_channel_table(self):
        body = self.client.post(
            "/api/glyph/telemetry/bind",
            json={"channels": [{"signal": "level", "vessel": "M", "min_val": 0, "max_val": 2}]},
        ).json()
        self.assertEqual([row["signal"] for row in body["channels"]], ["level"])
        self.assertEqual(body["channels"][0]["vessel"], "M")

    def test_stream_generator_emits_one_frame(self):
        async def scenario():
            generator = routes._telemetry_events(routes._BRIDGE, FakeRequest())
            first = await generator.__anext__()
            await routes._BRIDGE.ingest_frame({"aquifer_head": 5.0})
            second = await generator.__anext__()
            await generator.aclose()
            return first, second

        first, second = asyncio.run(scenario())
        self.assertTrue(first.startswith("retry:"))
        self.assertTrue(second.startswith("data: "))
        packet = json.loads(second[len("data: "):])
        self.assertEqual(packet["type"], "telemetry")




class GovernorTests(unittest.TestCase):
    def governor(self, **kwargs):
        bridge = bind_channels(TelemetryBridge(get_preset("watershed"), "watershed"))
        return bridge, gov.CyberneticGovernor(bridge, **kwargs)

    def breach(self, bridge):
        return asyncio.run(bridge.ingest_frame({"level": 0.0}))

    def test_disabled_governor_never_acts(self):
        bridge, governor = self.governor()
        packet = self.breach(bridge)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("URP_GOVERNOR", None)
            self.assertIsNone(asyncio.run(governor.trigger(packet)))
            self.assertEqual(governor.status()["resolutions"], 0)
            self.assertFalse(governor.start())

    def test_breach_publishes_one_verified_repair(self):
        bridge, governor = self.governor()
        queue = bridge.subscribe()
        packet = self.breach(bridge)
        with mock.patch.dict(os.environ, {"URP_GOVERNOR": "1"}):
            repair = asyncio.run(governor.trigger(packet))
        self.assertIsNotNone(repair)
        self.assertEqual(repair["type"], "repair")
        self.assertEqual(repair["source"], "deterministic")
        self.assertTrue(repair["verified"])
        self.assertEqual(len(repair["steps"]), 4)
        kinds = []
        while not queue.empty():
            kinds.append(queue.get_nowait()["type"])
        self.assertEqual(kinds, ["telemetry", "repair"])

    def test_cooldown_suppresses_a_second_trigger(self):
        bridge, governor = self.governor()
        packet = self.breach(bridge)
        with mock.patch.dict(os.environ, {"URP_GOVERNOR": "1"}):
            self.assertIsNotNone(asyncio.run(governor.trigger(packet)))
            self.assertIsNone(asyncio.run(governor.trigger(packet)))
        self.assertEqual(governor.status()["resolutions"], 1)

    def test_cap_stops_the_loop(self):
        bridge, governor = self.governor(cooldown_s=0.0, max_resolutions=1)
        packet = self.breach(bridge)
        with mock.patch.dict(os.environ, {"URP_GOVERNOR": "1"}):
            self.assertIsNotNone(asyncio.run(governor.trigger(packet)))
            self.assertIsNone(asyncio.run(governor.trigger(packet)))

    def test_no_network_without_an_explicit_opt_in(self):
        bridge, governor = self.governor()
        packet = self.breach(bridge)
        with mock.patch.dict(os.environ, {"URP_GOVERNOR": "1"}), mock.patch(
            "httpx.AsyncClient", side_effect=AssertionError("network attempted")
        ):
            repair = asyncio.run(governor.trigger(packet))
        self.assertEqual(repair["source"], "deterministic")

    def test_apply_off_leaves_the_sensor_stream_alone(self):
        bridge, governor = self.governor()
        packet = self.breach(bridge)
        with mock.patch.dict(os.environ, {"URP_GOVERNOR": "1"}):
            asyncio.run(governor.trigger(packet))
        self.assertAlmostEqual(bridge.triad.stocks()["A"], 0.05, places=6)
        self.assertEqual(bridge.seq, 1)

    def test_apply_on_feeds_the_verified_steps_back(self):
        bridge, governor = self.governor()
        packet = self.breach(bridge)
        with mock.patch.dict(
            os.environ, {"URP_GOVERNOR": "1", "URP_GOVERNOR_APPLY": "1"}
        ):
            repair = asyncio.run(governor.trigger(packet))
        self.assertTrue(repair["verified"])
        self.assertEqual(bridge.seq, 1 + len(repair["steps"]))



class StudioWiringTests(unittest.TestCase):
    def test_listener_adds_no_canvas_text(self):
        studio = (STUDIO / "studio.js").read_text()
        engine = (STUDIO / "engine.js").read_text()
        page = (STUDIO / "index.html").read_text()
        for needle in (
            "EventSource",
            "initTelemetryStream",
            "applyTelemetry(",
            "Engine.setStepPhysics(",
            "Engine.setStocks(",
        ):
            self.assertIn(needle, studio)
        self.assertNotIn("fillText", studio)
        self.assertEqual(engine.count("fillText"), 2)
        self.assertIn('id="pill-live"', page)


if __name__ == "__main__":
    unittest.main()
