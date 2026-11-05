#!/usr/bin/env python3
"""Scenario 3 — main house and backyard garden suite over a LoRa mesh.

Two buildings share one service drop and one street transformer, and there is no
control wire between them: trenching one is the cost this demo exists to avoid.
So the two exchange sealed frames over a sub-GHz radio, and each decides for
itself whether to help, hold or seal.

Three things are measured, not asserted:

* **the airtime** — every frame is counted as it goes on the air, because a LoRa
  deployment budgets bytes, not requests;
* **the compact** — ``policy.decide`` is a pure function of two ``h`` values, so
  the aid/hold/pinch branches can be shown exactly, including the branch that
  refuses to help (the non-sacrifice compact);
* **the anti-contagion proof** — when the suite is driven to its floors, the main
  house's ``h`` and stocks do not move, because no code path carries a
  neighbour's frame into a neighbour's triad.

One honest caveat, printed by the demo itself: a sealed frame is ~190 bytes,
which is large for LoRa. A real deployment sends a compact frame; the transport
protocol is two methods, so that is a one-line change — and the number is shown
so the cost is visible.

    python demo/smart_grid/scenarios/multisuite_lora_mesh.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.federation.envelope import open_frame, seal_frame
from backend.glyphlang.federation.mesh import MeshGateway, MeshNode
from backend.glyphlang.federation.policy import (
    AID_FORM,
    DONOR_FLOOR,
    ISLAND_FLOOR,
    PINCH_FORM,
    RECOVER_FLOOR,
    decide,
)
from backend.glyphlang.presets import get_preset
from demo.common.lora import LoRaRadio, LoRaTransport


def _coalition() -> List[MeshNode]:
    """The two buildings: a shocked main house and a starved garden suite."""
    return [
        MeshNode("main_house", get_preset("lab")),
        MeshNode(
            "garden_suite",
            get_preset("neighborhood").with_stocks({"A": 0.05, "B": 0.30}),
        ),
    ]


def _state(gateway: MeshGateway) -> Dict[str, Any]:
    state = gateway.state()
    return {
        "region_h": state["region_h"],
        "safe": state["safe"],
        "nodes": {
            key: {"h": row["h"], "stocks": row["stocks"], "islanded": row["islanded"]}
            for key, row in state["nodes"].items()
        },
    }


def _compact_table() -> List[Dict[str, Any]]:
    """``decide()`` across the threshold bands, measured live."""
    rows: List[Dict[str, Any]] = []
    for local, neighbour, islanded in (
        (0.30, 0.03, False),
        (0.20, 0.02, False),
        (0.06, 0.03, False),
        (0.03, 0.90, False),
        (0.06, 0.30, True),
        (0.09, 0.30, True),
    ):
        decision = decide(local, neighbour, islanded=islanded)
        rows.append(
            {
                "local_h": local,
                "neighbour_h": neighbour,
                "islanded": islanded,
                "action": decision.action,
                "form": decision.form,
                "flux": round(decision.flux, 6),
                "reasons": list(decision.reasons),
            }
        )
    return rows


def run() -> Dict[str, Any]:
    """Step the coalition and collect every measured fact."""
    radio = LoRaRadio()
    transport = LoRaTransport(radio)
    gateway = MeshGateway(_coalition(), transport=transport)

    before = _state(gateway)
    frames = gateway.broadcast()
    decisions = gateway.poll()
    isolated = gateway.isolate_breached()
    after_isolation = _state(gateway)

    # -- anti-contagion: drive the suite to its floors and step again ---------
    gateway2 = MeshGateway(_coalition(), transport=LoRaTransport(LoRaRadio()))
    pre = _state(gateway2)
    gateway2.nodes["garden_suite"].set_stocks({"A": 0.05, "M": 0.05, "B": 0.05})
    collapsed_h = round(gateway2.nodes["garden_suite"].h(), 6)
    gateway2.broadcast()
    post_decisions = gateway2.poll()
    post = _state(gateway2)
    unaffected = {
        node_id: {
            "h_before": pre["nodes"][node_id]["h"],
            "h_after": post["nodes"][node_id]["h"],
            "stocks_identical": pre["nodes"][node_id]["stocks"]
            == post["nodes"][node_id]["stocks"],
        }
        for node_id in ("main_house",)
    }

    # -- radio loss -----------------------------------------------------------
    airtime_before_cut = radio.to_dict()
    before_cut = _state(gateway)
    transport.cut()
    gateway.broadcast()
    cut_poll = gateway.poll()
    after_cut = _state(gateway)

    return {
        "thresholds": {
            "donor_floor": DONOR_FLOOR,
            "island_floor": ISLAND_FLOOR,
            "recover_floor": RECOVER_FLOOR,
            "aid_form": AID_FORM,
            "pinch_form": PINCH_FORM,
        },
        "before": before,
        "frames": [open_frame(frame) for frame in frames],
        "decision_count": len(decisions),
        "decisions": decisions,
        "isolated": isolated,
        "after_isolation": after_isolation,
        "compacts": _compact_table(),
        "collapse": {
            "node": "garden_suite",
            "collapsed_h": collapsed_h,
            "unaffected": unaffected,
            "post_decisions": post_decisions,
            "aid_towards_collapsed": [
                item
                for item in post_decisions
                if item["from"] == "garden_suite"
                and item["decision"]["action"] == "aid"
            ],
        },
        "radio": airtime_before_cut,
        "radio_cut": {
            "poll_returned": len(cut_poll),
            "link_up": transport.link_up,
            "nodes_unchanged": before_cut == after_cut,
            "stats": transport.stats(),
        },
        "sealed_frame_example": seal_frame(
            {"node": "main_house", "h": 0.0}, sender="main_house"
        ),
    }


def _rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def main() -> int:
    result = run()
    thresholds = result["thresholds"]

    _rule("act 1 - two buildings, one radio channel")
    for key, row in result["before"]["nodes"].items():
        print("%-13s h %+.6f  islanded=%s  stocks=%s"
              % (key, row["h"], row["islanded"], row["stocks"]))
    print("region_h      : %+.6f   safe: %s"
          % (result["before"]["region_h"], result["before"]["safe"]))
    print("thresholds    : donor %.3f  island %.3f  recover %.3f"
          % (thresholds["donor_floor"], thresholds["island_floor"],
             thresholds["recover_floor"]))

    _rule("act 2 - what went over the air")
    print("frames sealed and sent : %d" % len(result["frames"]))
    print("bytes on the air       : %d  (avg %.1f per frame)"
          % (result["radio"]["bytes_on_air"], result["radio"]["avg_frame_bytes"]))
    print("payload example        :", result["frames"][0])
    print("\n  A compact production frame would be a fraction of this; the transport")
    print("  protocol is two methods, so shrinking it changes nothing else.")

    _rule("act 3 - every node judges every neighbour")
    for item in result["decisions"]:
        print("  %-13s <- %-13s %-5s %s"
              % (item["node"], item["from"], item["decision"]["action"],
                 item["decision"]["reasons"]))

    _rule("act 4 - the compact, as a table")
    print("  local   neighbour  islanded  ->  action  form     flux    reason")
    for row in result["compacts"]:
        print("  %5.2f   %8.2f   %-8s  ->  %-6s  %-7s  %.3f   %s"
              % (row["local_h"], row["neighbour_h"], row["islanded"], row["action"],
                 row["form"] or "-", row["flux"], "; ".join(row["reasons"])))
    print("\n  Row 3 is the non-sacrifice compact: at h 0.06 with a neighbour at")
    print("  0.03 the answer is hold, not aid. Row 1 is the other half: at 0.30 a")
    print("  node does help, and the aid is clamped to the 0.05 tick budget.")

    _rule("act 5 - regional isolation")
    print("isolated      : %s" % result["isolated"])
    print("region_h      : %+.6f   safe: %s"
          % (result["after_isolation"]["region_h"],
             result["after_isolation"]["safe"]))
    print("\n  Isolation closes couplings. It does not lower h, retract safe, or")
    print("  invent a regional repair: the barrier is about the plant, not wires.")

    _rule("act 6 - zero cascade when the suite collapses")
    collapse = result["collapse"]
    print("garden_suite collapsed to its floors: h %+.6f" % collapse["collapsed_h"])
    for node_id, row in collapse["unaffected"].items():
        print("  %-13s h %+.6f -> %+.6f   stocks identical: %s"
              % (node_id, row["h_before"], row["h_after"], row["stocks_identical"]))
    print("decisions that answered with aid : %d"
          % len(collapse["aid_towards_collapsed"]))
    print("\n  No code path carries a neighbour's frame into a neighbour's triad:")
    print("  a frame can close a valve, never move a stock.")

    _rule("act 7 - the radio goes down")
    cut = result["radio_cut"]
    print("poll returned  : %d frames" % cut["poll_returned"])
    print("link_up        : %s" % cut["link_up"])
    print("frames dropped : %d of %d sent"
          % (cut["stats"]["frames_dropped"], cut["stats"]["frames_sent"]))
    print("nodes unchanged: %s" % cut["nodes_unchanged"])
    print("\n  With the radio gone the coalition simply stops hearing news, and")
    print("  every node keeps governing itself. That is why the reflex lives in")
    print("  the node and not in the network.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
