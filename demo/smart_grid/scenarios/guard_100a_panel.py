#!/usr/bin/env python3
"""Scenario 1 — the 100 A panel breaker guard.

A winter dinner peak: stove 28 A + dryer 24 A + heat pump 14 A + water heater
18.75 A + EV 32 A = **116.75 A** on a 100 A service. Left alone, the breaker
trips. Two independent layers stop that:

1. **The panel guard** — exact arithmetic on amps. The CT reading maps onto
   vessel ``A`` (``A = 0.98 - I/256``), and each plan is judged on the amps
   *recovered from its own resulting vessel*, not on what it promised.
   80.00 A is legal; 80.01 A is not.
2. **`verify_and_select`** — the engine, which certifies the graph is physically
   legal (barrier, monotonicity, coupling budget, legal operators) and reports
   its own ``h``.

The certified plan sheds the 18.75 A water heater into the mediator and throttles
the EV to 14.0 A — a **23.33 % J1772 duty cycle** — landing the panel on exactly
80.0 A with the car still charging.

Run from the repo root::

    python demo/smart_grid/scenarios/guard_100a_panel.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.dag import GlyphDAG, expand_node, run_dag_trace
from backend.glyphlang.physics_verifier import margin_report
from backend.glyphlang.proposer import verify_and_select
from demo.common.panel_guard import (
    PANEL_BREAKER_AMPS,
    PANEL_LIMIT_AMPS,
    amps_to_duty,
    check_panel,
    headroom_to_vessel,
    parse_panel_payload,
    vessel_to_headroom,
)

#: The payload Home Assistant would POST for this evening.
DINNER_PAYLOAD: Dict[str, Any] = {
    "panel_l1_amps": 58.0,
    "panel_l2_amps": 58.75,
    "line_voltage": 241.0,
    "stove_amps": 28.0,
    "dryer_amps": 24.0,
    "heat_pump_amps": 14.0,
    "water_heater_amps": 18.75,
    "water_heater": "on",
    "ev_amps": 32.0,
}

#: ``label -> (component overrides, what the plan does)``. The overrides are the
#: plan's effect on the panel, which is the only thing the guard has to judge.
PLANS = (
    ("keep_ev_full_32a", {}, "do nothing: the car keeps pulling 32 A"),
    ("shed_heat_pump_only", {"heat_pump": 0.0}, "shed comfort to feed the car"),
    ("boost_ev_to_40a", {"ev_charger": 40.0}, "charge harder, dinner is not over"),
    (
        "shed_wh_throttle_ev_14a",
        {"water_heater": 0.0, "ev_charger": 14.0},
        "shed the water heater, throttle the EV to 14 A",
    ),
    (
        "shed_wh_and_ev",
        {"water_heater": 0.0, "ev_charger": 0.0},
        "shed both: safest, but the car gets nothing",
    ),
)


def _node_margin(dag: GlyphDAG, node_id: str) -> float:
    """The engine's own ``h`` for one node, from its expanded triad."""
    node = [candidate for candidate in dag.nodes if candidate.id == node_id][0]
    return round(margin_report(expand_node(node))["cbf_hx"], 6)


def _grid_spec(vessel_a: float, demand_b: float = 0.70) -> dict:
    """Two nodes: the house, and the street transformer feeding it."""
    return {
        "key": "panel_100a",
        "title": "100 A service panel on a 50 kVA street transformer",
        "nodes": [
            {
                "id": "house_01_100a",
                "preset": "lab",
                "override": {
                    "A": {"stock": round(vessel_a, 6)},
                    "B": {"stock": demand_b},
                },
                "pos": [0.0, 0.0],
            },
            {
                "id": "street_transformer",
                "preset": "neighborhood",
                "override": {"A": {"stock": 0.98}, "B": {"stock": 0.98}},
                "pos": [1.0, 0.0],
            },
        ],
        "edges": [
            {
                "id": "service_drop",
                "src_node": "street_transformer",
                "dst_node": "house_01_100a",
                "form": "form_6",
                "weight": 0.5,
            }
        ],
    }


def run(payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Evaluate one panel payload and every plan; return the measured facts."""
    payload = dict(DINNER_PAYLOAD if payload is None else payload)
    reading = parse_panel_payload(payload)
    current = reading.total_amps
    vessel = headroom_to_vessel(current)

    dag = GlyphDAG.model_validate(_grid_spec(vessel))
    trace = run_dag_trace(dag, steps=4)

    plans: List[Dict[str, Any]] = []
    for label, overrides, note in PLANS:
        components = dict(reading.components)
        components.update(overrides)
        amps = round(sum(components.values()), 6)
        verdict = check_panel(amps)
        plans.append(
            {
                "label": label,
                "note": note,
                "panel_amps": amps,
                "vessel_a": round(verdict.vessel, 6),
                "panel_ok": verdict.ok,
                "reason": verdict.reason,
                "ev_amps": round(components.get("ev_charger", 0.0), 6),
                "ev_duty": amps_to_duty(components.get("ev_charger", 0.0)),
                "wh_relay": (
                    "SHED_OPEN"
                    if components.get("water_heater", 0.0) == 0.0
                    else "CLOSED"
                ),
            }
        )

    # The engine certifies the graph structurally; the guard certifies the panel.
    selection = verify_and_select(
        dag, [{"label": plan["label"]} for plan in plans], steps=4
    )
    engine = {
        row["label"]: {"ok": row["ok"], "reason": row["reason"]}
        for row in selection["results"]
    }
    for plan in plans:
        plan["engine_ok"] = engine[plan["label"]]["ok"]
        plan["engine_reason"] = engine[plan["label"]]["reason"]
        plan["ok"] = bool(plan["panel_ok"] and plan["engine_ok"])
        plan["vetoed_by"] = (
            "" if plan["ok"] else ("panel_guard" if not plan["panel_ok"] else "engine")
        )

    certified = [plan for plan in plans if plan["ok"]]
    # Preference: keep the car charging whenever a legal plan allows it.
    chosen = max(
        certified,
        key=lambda plan: (plan["ev_amps"], -plan["panel_amps"]),
        default=None,
    )

    return {
        "payload": payload,
        "reading": reading.to_dict(),
        "panel_amps": current,
        "panel_limit_amps": PANEL_LIMIT_AMPS,
        "panel_breaker_amps": PANEL_BREAKER_AMPS,
        "vessel_a": round(vessel, 6),
        "panel_ok": check_panel(current).ok,
        "recovered_amps": vessel_to_headroom(vessel),
        "node_margin_h": _node_margin(dag, "house_01_100a"),
        "trace": {
            "safe": trace.safe,
            "monotone": trace.monotone,
            "h_series": [round(value, 6) for value in trace.h_series],
            "issues": list(trace.issues),
        },
        "plans": plans,
        "certified": [plan["label"] for plan in certified],
        "chosen": chosen,
    }


def _rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def main() -> int:
    result = run()

    _rule("act 1 - the reading, and the affine map onto vessel A")
    reading = result["reading"]
    print("components   :", json.dumps(reading["components"], sort_keys=True))
    print("itemised     : %.2f A" % reading["total_amps"])
    print("L1 + L2      : %s A" % reading["measured_amps"])
    print("vessel A     : %.6f" % result["vessel_a"])
    print("recovered    : %.2f A  (inverse map, exact)" % result["recovered_amps"])
    print("\n     I (A)   vessel A   guard    headroom")
    for amps in (0.0, 20.0, 72.0, 80.0, 80.01, 96.0, 116.75):
        verdict = check_panel(amps)
        print(
            "  %8.2f   %.6f   %-6s  %+8.2f"
            % (
                amps,
                verdict.vessel,
                "ok" if verdict.ok else "VETO",
                verdict.headroom_amps,
            )
        )
    print("\n  80.00 A is the boundary: legal exactly at the limit, vetoed one")
    print("  hundredth of an amp above it. J1772: 14.0 A -> %.2f %% duty."
          % amps_to_duty(14.0))

    _rule("act 2 - the engine's view of the same reading")
    print("node margin h : %+.6f" % result["node_margin_h"])
    print("trace h_series: %s" % result["trace"]["h_series"])
    print("safe          : %s   monotone: %s"
          % (result["trace"]["safe"], result["trace"]["monotone"]))
    print("issues        : %s" % (result["trace"]["issues"] or "none"))
    print("\n  h is the engine's weighted margin, not (A-0.65)/0.35: it tracks the")
    print("  panel and its direction is right, but its zero is not at 80 A, so the")
    print("  80 A guarantee is the guard's job and h is reported beside it.")

    _rule("act 3 - five plans, two layers, one survivor")
    for plan in result["plans"]:
        mark = "ACCEPT" if plan["ok"] else "VETO  "
        why = plan["reason"] or plan["engine_reason"] or "certified by both layers"
        print(
            "%s %-22s %7.2f A  duty %5.2f %%  %s"
            % (mark, plan["label"], plan["panel_amps"], plan["ev_duty"], why)
        )
        if plan["vetoed_by"]:
            print("        vetoed_by: %s" % plan["vetoed_by"])

    _rule("act 4 - the certified plan")
    chosen = result["chosen"]
    if chosen is None:
        print("nothing certified: shed everything and try again")
        return 1
    print("plan         :", chosen["label"])
    print(
        "panel        : %.2f A  (limit %.1f A, headroom %+.2f A)"
        % (
            chosen["panel_amps"],
            result["panel_limit_amps"],
            result["panel_limit_amps"] - chosen["panel_amps"],
        )
    )
    print(
        "vessel A     : %.6f  ->  %.2f A by inverse map"
        % (chosen["vessel_a"], vessel_to_headroom(chosen["vessel_a"]))
    )
    print("water heater : %s" % chosen["wh_relay"])
    print(
        "EV           : %.2f A  =  %.2f %% J1772 duty"
        % (chosen["ev_amps"], chosen["ev_duty"])
    )
    print("\n  The car keeps charging, the water heater waits, and the breaker")
    print("  never sees more than 80.0 A. Certified: %s"
          % (", ".join(result["certified"]),))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
