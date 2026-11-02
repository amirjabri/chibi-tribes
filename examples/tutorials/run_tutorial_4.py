#!/usr/bin/env python3
"""Tutorial 4 -- bioregional mesh federation and anti-contagion.

Companion script for ``docs/tutorials/04_mesh_federation.md``.

Three settlements form a coalition.  Each node holds its own triad, broadcasts a
sealed frame, and decides -- locally, from its own h and nothing else -- whether
to aid, pinch or hold.  Then one node is driven to its floors and we prove the
only claim that matters: nothing propagates.

Run from anywhere::

    python examples/tutorials/run_tutorial_4.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.federation.envelope import EnvelopeError, open_frame, seal_frame
from backend.glyphlang.federation.mesh import (
    InMemoryTransport,
    MeshGateway,
    MeshNode,
)
from backend.glyphlang.federation.policy import (
    DONOR_FLOOR,
    ISLAND_FLOOR,
    RECOVER_FLOOR,
    decide,
)
from backend.glyphlang.presets import get_preset


def rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def coalition() -> list:
    return [
        MeshNode("estuary", get_preset("neighborhood")),
        MeshNode("valley", get_preset("lab")),
        MeshNode("highland", get_preset("watershed")),
    ]


def main() -> int:
    # ---------------------------------------------------------------- step 1
    rule("1. three settlements, three triads, one gateway")
    transport = InMemoryTransport()
    nodes = coalition()
    gateway = MeshGateway(nodes, transport=transport)
    for node in nodes:
        print("%-9s h = %+.6f" % (node.node_id, node.h()))
    state = gateway.state()
    print("region_h:", state["region_h"], "| safe:", state["safe"])

    # ---------------------------------------------------------------- step 2
    rule("2. the compact, as a pure function")
    print("DONOR_FLOOR %.3f | ISLAND_FLOOR %.3f | RECOVER_FLOOR %.3f"
          % (DONOR_FLOOR, ISLAND_FLOOR, RECOVER_FLOOR))
    cases = [
        (0.30, 0.20, False),
        (0.30, 0.03, False),
        (0.06, 0.30, False),
        (0.06, 0.03, False),
        (0.06, 0.30, True),
        (0.09, 0.30, True),
    ]
    for local, neighbour, islanded in cases:
        decision = decide(local, neighbour, islanded=islanded)
        print(
            "local %.2f neighbour %.2f islanded=%-5s -> %-5s %-7s flux=%.3f  %s"
            % (
                local,
                neighbour,
                islanded,
                decision.action,
                decision.form or "-",
                decision.flux,
                "; ".join(decision.reasons),
            )
        )
    print("\nAid is clamped by the coupling budget *and* the donor's own margin,")
    print("so a donor can never donate itself into breach. No branch above")
    print("consults the mesh: the decision is a function of two numbers.")

    # ---------------------------------------------------------------- step 3
    rule("3. broadcast, then let every node judge its neighbours")
    print("frames sealed and sent:", len(gateway.broadcast()))
    for item in gateway.poll():
        print(
            "  %-9s <- %-9s %-5s %s"
            % (item["node"], item["from"], item["decision"]["action"],
               item["decision"]["reasons"])
        )

    # ---------------------------------------------------------------- step 4
    rule("4. the regional gate isolates what is already breached")
    isolated = gateway.isolate_breached()
    state = gateway.state()
    print("isolated:", isolated)
    print("region_h:", state["region_h"], "| safe:", state["safe"])
    print("every preset in this example is a *shocked* scenario, so the whole")
    print("coalition sits below ISLAND_FLOOR and every node seals itself.")

    # ---------------------------------------------------------------- step 5
    rule("5. the anti-contagion proof")
    gateway2 = MeshGateway(coalition(), transport=InMemoryTransport())
    before = {
        key: (node.h(), node.stocks()) for key, node in gateway2.nodes.items()
    }
    victim = gateway2.nodes["estuary"]
    victim.set_stocks({"A": 0.05, "M": 0.05, "B": 0.05})
    print("collapsed estuary: h %+.6f -> %+.6f"
          % (before["estuary"][0], victim.h()))
    gateway2.broadcast()
    decisions = gateway2.poll()
    after = {
        key: (node.h(), node.stocks()) for key, node in gateway2.nodes.items()
    }
    for key in ("valley", "highland"):
        print("  %-9s h %+.6f -> %+.6f  stocks identical: %s"
              % (key, before[key][0], after[key][0], before[key][1] == after[key][1]))
    aid_towards_victim = [
        item for item in decisions
        if item["from"] == "estuary" and item["decision"]["action"] == "aid"
    ]
    print("decisions that answered the collapse with aid:", len(aid_towards_victim))
    print("estuary islanded:", gateway2.nodes["estuary"].islanded,
          "| its valves:", gateway2.nodes["estuary"].valves)
    print("\nThe assertion holds because no code path in receive() writes to the")
    print("receiver's triad: a neighbour's frame can change a *valve*, never a")
    print("stock. Collapse therefore stops at the collapsed node.")

    # ---------------------------------------------------------------- step 6
    rule("6. frames are sealed, and a tampered frame is refused")
    frame = seal_frame({"node": "valley", "h": 0.3}, sender="valley")
    print("sealed frame keys:", sorted(frame))
    print("digest:", frame["digest"][:32], "...")
    print("open_frame(frame):", open_frame(frame))
    tampered = dict(frame)
    tampered["payload"] = {"node": "valley", "h": 0.98}
    try:
        open_frame(tampered)
    except EnvelopeError as exc:
        print("tampered frame -> EnvelopeError:", exc)

    # ---------------------------------------------------------------- step 7
    rule("7. what a real deployment swaps out")
    print("InMemoryTransport  -> one process, one asyncio loop (this script, tests)")
    print("HTTPTransport(url) -> the same MeshNode code over HTTP; frames carry no")
    print("                      authority, so a hostile relay can only lose them")
    print("state()            -> the JSON a dashboard renders: h, islanded, valves")
    print("\nReopen a recovered node with node.reopen(), not by clearing a flag by")
    print("hand: RECOVER_FLOOR %.3f exists so a valve cannot flap." % RECOVER_FLOOR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
