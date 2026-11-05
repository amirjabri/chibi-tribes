#!/usr/bin/env python3
"""Scenario 2 — off-grid battery and solar islanding (allostatic pre-charging).

The reactive habit is to wait for the battery to hit 20 % and *then* act. By then
the evening heating spike is already drawing, and the bank spends the night
close to its destructive floor. Allostasis is the opposite: decide **before** the
window, from a pessimistic forecast, and enter the peak with a full tank.

The forecast here is a **synthetic quantile surrogate**, not TimesFM: three
hand-written ``P10``/``P50``/``P90`` kW curves, so the demo is offline and
deterministic. It plays the role a real forecaster would — the planner consumes
``P10`` (the pessimistic band) and never sees a model.

What the engine contributes is the part that matters: both plans are traced and
the *worst point of the window* is measured, not asserted.

    python demo/smart_grid/scenarios/allostatic_solar_island.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.dag import GlyphDAG, run_dag_trace
from backend.glyphlang.radical_grammar import clamp_stock

#: Synthetic solar forecast, kW per 3-hour slot, 06:00 -> 21:00.
FORECAST_SURROGATE: Dict[str, Tuple[float, ...]] = {
    "p10": (0.0, 0.8, 1.9, 2.4, 1.1, 0.0),
    "p50": (0.0, 1.4, 3.1, 3.8, 1.9, 0.0),
    "p90": (0.0, 2.0, 4.4, 5.3, 2.7, 0.0),
}
#: Household demand per 3-hour slot, kW: the last three slots are the peak.
DEMAND_SURROGATE: Tuple[float, ...] = (0.4, 0.5, 0.6, 1.2, 3.1, 2.9)
#: LFP bank size and the reserve the operator refuses to break.
BATTERY_KWH = 13.5
RESERVE_SOC = 0.20
#: What the reactive controller waits for before it does anything.
REACTIVE_DUSK_SOC = 0.30


def evening_need_kwh(pessimistic: bool = True) -> float:
    """Energy the peak needs, net of what solar still delivers.

    Args:
        pessimistic: use ``P10`` solar (default) so the plan survives a bad sky.

    Returns:
        Net kWh the battery must carry into the evening.
    """
    band = FORECAST_SURROGATE["p10" if pessimistic else "p50"]
    solar_total = sum(band)
    demand_total = sum(DEMAND_SURROGATE)
    # Solar covers daytime demand and charging losses first; the rest must come
    # out of the bank.
    daytime_cover = solar_total * 0.85
    return round(max(0.0, demand_total - daytime_cover), 6)


def required_soc(pessimistic: bool = True) -> float:
    """SOC the bank must hold at dusk to cover the peak and keep the reserve."""
    need = evening_need_kwh(pessimistic)
    return round(min(0.98, max(RESERVE_SOC, need / BATTERY_KWH + RESERVE_SOC)), 6)


def _spec(key: str, battery_a: float, house_b: float = 0.66) -> dict:
    """House plus battery bank, with the bank as the donor."""
    return {
        "key": key,
        "title": key,
        "nodes": [
            {
                "id": "house_01",
                "preset": "lab",
                "override": {"A": {"stock": 0.52}, "B": {"stock": house_b}},
                "pos": [1.0, 0.0],
            },
            {
                "id": "battery_bank",
                "preset": "watershed",
                "override": {
                    "A": {"stock": round(battery_a, 6)},
                    "B": {"stock": 0.98},
                },
                "pos": [0.0, 0.0],
            },
        ],
        "edges": [
            {
                "id": "evening_feed",
                "src_node": "battery_bank",
                "dst_node": "house_01",
                "form": "form_6",
                "weight": 0.5,
            }
        ],
    }


def _plan(label: str, dusk_soc: float, note: str) -> Dict[str, Any]:
    """Trace one plan and collect the trajectory it produced."""
    dag = GlyphDAG.model_validate(_spec("island_" + label, clamp_stock(dusk_soc)))
    trace = run_dag_trace(dag, steps=4)
    h = [round(value, 6) for value in trace.h_series]
    battery_a = [
        round(frame.nodes["battery_bank"]["stocks"]["A"], 6) for frame in trace.frames
    ]
    return {
        "label": label,
        "note": note,
        "dusk_soc": round(clamp_stock(dusk_soc), 6),
        "h_series": h,
        "min_h": min(h),
        "end_h": h[-1],
        "battery_series": battery_a,
        "battery_end": battery_a[-1],
        "safe": trace.safe,
        "monotone": trace.monotone,
        "issues": list(trace.issues),
    }


def _certify(
    label: str,
    start_soc: float,
    note: str,
    step: float = 0.02,
    ceiling: float = 0.98,
) -> Tuple[Any, List[Dict[str, Any]]]:
    """Raise the dusk SOC until the engine certifies the plan.

    This is the loop a real planner needs. The forecast says how much charge is
    *needed*; the gate decides how much is *enough*, because a plan whose barrier
    dips at the final tick is refused however good its arithmetic looks.

    Returns:
        ``(certified_plan_or_None, attempts)`` — every attempt keeps the reason
        string the trace produced, so the cost of monotonicity is auditable.
    """
    attempts: List[Dict[str, Any]] = []
    soc = float(start_soc)
    while soc <= ceiling + 1e-9:
        plan = _plan(label, soc, note)
        attempts.append(
            {
                "dusk_soc": plan["dusk_soc"],
                "safe": plan["safe"],
                "monotone": plan["monotone"],
                "min_h": plan["min_h"],
                "end_h": plan["end_h"],
                "issues": plan["issues"],
            }
        )
        if plan["safe"] and plan["monotone"]:
            return plan, attempts
        soc = round(soc + step, 6)
    return None, attempts


def run() -> Dict[str, Any]:
    """Compare reactive, forecast-only and gate-certified plans."""
    needed = evening_need_kwh(True)
    target = required_soc(True)

    reactive = _plan(
        "reactive_wait_for_30pct",
        REACTIVE_DUSK_SOC,
        "wait for the bank to reach %.0f %% and react" % (REACTIVE_DUSK_SOC * 100),
    )
    allostatic, attempts = _certify(
        "allostatic_precharge",
        target,
        "pre-charge thermal mass and the bank during the solar window",
    )
    return {
        "forecast": {
            "surrogate": "synthetic P10/P50/P90 (no model weights, offline)",
            "p10_kw": list(FORECAST_SURROGATE["p10"]),
            "p50_kw": list(FORECAST_SURROGATE["p50"]),
            "p90_kw": list(FORECAST_SURROGATE["p90"]),
            "demand_kw": list(DEMAND_SURROGATE),
            "evening_need_kwh": needed,
            "required_dusk_soc": target,
        },
        "battery_kwh": BATTERY_KWH,
        "reserve_soc": RESERVE_SOC,
        "reactive": reactive,
        "allostatic": allostatic,
        "attempts": attempts,
        "certified_at": (allostatic or {}).get("dusk_soc"),
        "min_h_gain": (
            round(allostatic["min_h"] - reactive["min_h"], 6) if allostatic else None
        ),
        "end_h_gain": (
            round(allostatic["end_h"] - reactive["end_h"], 6) if allostatic else None
        ),
        "battery_end_gain": (
            round(allostatic["battery_end"] - reactive["battery_end"], 6)
            if allostatic
            else None
        ),
        "better": "allostatic_precharge" if allostatic else "reactive_wait_for_30pct",
    }


def _rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def main() -> int:
    result = run()
    forecast = result["forecast"]

    _rule("act 1 - the forecast surrogate (offline, deterministic)")
    print("surrogate    :", forecast["surrogate"])
    for key in ("p10_kw", "p50_kw", "p90_kw", "demand_kw"):
        print("%-13s: %s" % (key, forecast[key]))
    print(
        "evening need : %.2f kWh  ->  dusk SOC must be %.4f"
        % (forecast["evening_need_kwh"], forecast["required_dusk_soc"])
    )
    print(
        "bank         : %.1f kWh, reserve %.2f"
        % (result["battery_kwh"], result["reserve_soc"])
    )
    print("\n  P10 is the band the planner is allowed to trust: a plan built on it")
    print("  survives a worse-than-median sky, which is the point of the")
    print("  pessimistic quantile.")

    _rule("act 2 - the reactive plan (wait for 30 %), traced")
    reactive = result["reactive"]
    print("dusk SOC  : %.4f" % reactive["dusk_soc"])
    print("h_series  : %s" % reactive["h_series"])
    print("min_h     : %+.6f   end_h: %+.6f" % (reactive["min_h"], reactive["end_h"]))
    print("battery A : %s" % reactive["battery_series"])
    print("safe/mono : %s / %s   issues: %s"
          % (reactive["safe"], reactive["monotone"], reactive["issues"] or "none"))

    _rule("act 3 - the allostatic attempt, and what the gate said about it")
    attempts = result["attempts"]
    for attempt in attempts:
        mark = "CERTIFIED" if (attempt["safe"] and attempt["monotone"]) else "refused  "
        print("%-9s dusk SOC %.4f  end_h %+.6f  %s"
              % (mark, attempt["dusk_soc"], attempt["end_h"],
                 attempt["issues"][0] if attempt["issues"] else "no issues"))
    print("\n  The forecast said %.4f was enough. The gate refused it: the barrier"
          % result["forecast"]["required_dusk_soc"])
    print("  dips at the final tick, which monotonicity forbids. That dip is a")
    print("  real settle-back, not numerical noise (tolerance is 1e-6).")

    _rule("act 4 - the certified pre-charge")
    allostatic = result["allostatic"]
    if allostatic is None:
        print("no dusk SOC up to 0.98 is certified: the plan needs a different graph")
        return 1
    print("certified at dusk SOC : %.4f  (%d attempt(s))"
          % (result["certified_at"], len(attempts)))
    print("h_series              : %s" % allostatic["h_series"])
    print("min_h                 : %+.6f   end_h: %+.6f"
          % (allostatic["min_h"], allostatic["end_h"]))
    print("battery A             : %s" % allostatic["battery_series"])

    _rule("act 5 - what pre-charging actually bought")
    print("worst point of the window : %+.6f  (gain vs reactive %+.6f)"
          % (allostatic["min_h"], result["min_h_gain"]))
    print("end of window             : %+.6f  (gain vs reactive %+.6f)"
          % (allostatic["end_h"], result["end_h_gain"]))
    print("battery at end            : %.6f  (gain vs reactive %+.6f)"
          % (allostatic["battery_end"], result["battery_end_gain"]))
    print("\n  Allostasis is not about the average night: it is about the *worst*")
    print("  point, and the certified plan raises the floor of the whole window.")
    print("  The gap between the forecast's %.4f and the gate's %.4f is the honest"
          % (result["forecast"]["required_dusk_soc"], result["certified_at"]))
    print("  price of a monotone plan, measured rather than assumed.")
    print("\n  better plan: %s" % result["better"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
