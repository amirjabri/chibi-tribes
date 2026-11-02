#!/usr/bin/env python3
"""Tutorial 2 -- wiring physical sensors to the telemetry bridge.

Companion script for ``docs/tutorials/02_telemetry_bridge.md``.  It binds two
raw industrial signals to vessels of one triad, maps bar and volts into the
normalized ``[0.05, 0.98]`` stock space, and shows the packet the bridge emits
to every subscriber -- the same packet the backend fans out over SSE.

No server and no network: the subscriber queue stands in for the SSE client.

Run from anywhere::

    python examples/tutorials/run_tutorial_2.py
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.presets import get_preset
from backend.glyphlang.radical_grammar import STOCK_MAX, STOCK_MIN, STOCK_SPAN
from backend.glyphlang.telemetry import (
    TelemetryBridge,
    map_to_stock,
    stock_to_channel,
)


def rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


async def main() -> int:
    # ---------------------------------------------------------------- step 1
    rule("1. one bridge owns one triad")
    bridge = TelemetryBridge(get_preset("lab"), preset_key="lab")
    print("preset:      ", bridge.preset_key)
    print("stocks:      ", {k: round(v, 6) for k, v in bridge.triad.stocks().items()})

    # ---------------------------------------------------------------- step 2
    rule("2. bind raw signals to vessels")
    bridge.bind_channel("pressure_bar", "A", 0.0, 100.0)   # 0..100 bar  -> A
    bridge.bind_channel("battery_v", "B", 10.0, 15.0)      # 10..15 V    -> B
    for row in bridge.channel_table():
        print(row)

    # ---------------------------------------------------------------- step 3
    rule("3. the affine map into stock space")
    print("stock range: [%.2f, %.2f], span %.2f" % (STOCK_MIN, STOCK_MAX, STOCK_SPAN))
    for bar in (0.0, 50.0, 85.0, 100.0):
        print("  %6.1f bar -> stock %.4f" % (bar, map_to_stock(bar, 0.0, 100.0)))
    print("and back:  stock 0.8405 -> %.2f bar" % stock_to_channel(0.8405, 0.0, 100.0))
    print("           stock 0.9800 -> %.2f volts" % stock_to_channel(0.98, 10.0, 15.0))

    # ---------------------------------------------------------------- step 4
    rule("4. ingest a frame, get a packet")
    queue = bridge.subscribe()
    print("subscribers:", bridge.subscriber_count())
    packet = await bridge.ingest_frame({"pressure_bar": 85.0, "battery_v": 12.4})
    for key in ("type", "seq", "preset", "channels", "stocks", "cbf_hx", "binding", "safe", "total_stock"):
        print("  %-12s %s" % (key, packet.get(key)))
    print("  operator    ", packet["operator"]["key"], packet["operator"]["pipe_op"])

    # ---------------------------------------------------------------- step 5
    rule("5. fan-out: every subscriber gets the same packet")
    delivered = queue.get_nowait()
    print("queue received the packet:", delivered is packet)
    print("subscribers after get:    ", bridge.subscriber_count())
    print("history rows kept:        ", len(bridge.history))

    # ---------------------------------------------------------------- step 6
    rule("6. out-of-range input is clamped, never trusted")
    over = await bridge.ingest_frame({"pressure_bar": 500.0})
    print("500 bar -> stock A =", over["stocks"]["A"], "(ceiling %.2f)" % STOCK_MAX)
    low = await bridge.ingest_frame({"battery_v": 0.0})
    print("0 volts -> stock B =", low["stocks"]["B"], "(floor %.2f)" % STOCK_MIN)

    # ---------------------------------------------------------------- step 7
    rule("7. what a dashboard reads")
    state = bridge.get_state()
    print("state keys:", sorted(state.keys()))
    print("latest stocks:", state["latest"], "| seq:", state["seq"])
    print("bindings:  ", state["bindings"])
    print("history rows:", state["history_count"], "| last normalized frame:", state["history"][-1])
    print("a packet is plain JSON:", len(json.dumps(bridge.snapshot())), "bytes")

    rule("done")
    print("Hold the mapping table in config, not in code: the backend's /bind route")
    print("calls rebind() with the same ChannelConfig objects this script built.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
