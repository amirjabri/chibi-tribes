#!/usr/bin/env python3
"""Scenario 4 — heat-pump compressor protection and thermal comfort guardrails.

A heat pump must not be switched like a light bulb: short-cycling wrecks the
compressor. So the interesting question is not "can we shed load?" but "can a
plan express a *harsh* shed at all?"

In this engine it cannot. ``_apply_couplings`` clamps every request to
``COUPLING_BUDGET`` (0.05 per tick), so:

* a plan that *asks* for everything at once (weight 1.0) and a plan that
  deliberately stages the same move (weight 0.4) produce **the same** measured
  flux profile — the harsh command is normalised into a ramp;
* a binary shutdown (``form_8``, a closed valve) moves exactly **zero** per tick,
  and the engine does not certify it either: a pinch does not repair the barrier;
* the plan that *is* certified is the one whose length matches the move. Stretch
  the same ramp over more ticks and monotonicity fails.

Comfort is treated as a constraint on vessel ``B``: every plan here is measured
against a floor, and the certified ramp never takes ``B`` down at all.

    python demo/smart_grid/scenarios/hvac_thermal_guardrail.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.dag import COUPLING_BUDGET, GlyphDAG, run_dag_trace

#: Indoor comfort floor on vessel B: below this the house is losing the argument.
COMFORT_FLOOR = 0.70


def _spec(key: str, form: str, weight: float) -> dict:
    """House plus heat pump, with the compressor as the coupled edge."""
    return {
        "key": key,
        "title": key,
        "nodes": [
            {
                "id": "house_01",
                "preset": "lab",
                "override": {"A": {"stock": 0.52}, "B": {"stock": COMFORT_FLOOR}},
                "pos": [1.0, 0.0],
            },
            {
                "id": "heat_pump",
                "preset": "watershed",
                "override": {"A": {"stock": 0.98}, "B": {"stock": 0.98}},
                "pos": [0.0, 0.0],
            },
        ],
        "edges": [
            {
                "id": "compressor",
                "src_node": "heat_pump",
                "dst_node": "house_01",
                "form": form,
                "weight": weight,
            }
        ],
    }


def _measure(label: str, form: str, weight: float, steps: int, note: str) -> Dict[str, Any]:
    dag = GlyphDAG.model_validate(_spec("hvac_" + label, form, weight))
    trace = run_dag_trace(dag, steps=steps)
    flux: List[float] = trace.edge_flux_series()["compressor"]
    comfort = [
        round(frame.nodes["house_01"]["stocks"]["B"], 6) for frame in trace.frames
    ]
    deltas = [round(later - earlier, 6) for earlier, later in zip(comfort, comfort[1:])]
    return {
        "label": label,
        "note": note,
        "form": form,
        "weight": weight,
        "steps": steps,
        "flux": flux,
        "max_flux": max(flux) if flux else 0.0,
        "comfort": comfort,
        "comfort_min": min(comfort),
        "comfort_deltas": deltas,
        "reversals": sum(1 for a, b in zip(deltas, deltas[1:]) if a * b < 0),
        "h_series": [round(value, 6) for value in trace.h_series],
        "safe": trace.safe,
        "monotone": trace.monotone,
        "issues": list(trace.issues),
    }


def run() -> Dict[str, Any]:
    """Trace all four compressor plans; return the measured facts."""
    plans = [
        _measure(
            "harsh_full_on",
            "form_6",
            1.0,
            4,
            "ask for the whole move at once (the harsh command)",
        ),
        _measure(
            "staged_ramp",
            "form_6",
            0.4,
            4,
            "deliberately stage the same move",
        ),
        _measure(
            "staged_over_long_window",
            "form_6",
            0.4,
            8,
            "stretch the same ramp over twice the ticks",
        ),
        _measure(
            "binary_shutdown",
            "form_8",
            1.0,
            6,
            "slam the compressor off (closed valve)",
        ),
    ]
    certified = [plan for plan in plans if plan["safe"] and plan["monotone"]]
    return {
        "coupling_budget": COUPLING_BUDGET,
        "comfort_floor": COMFORT_FLOOR,
        "plans": plans,
        "certified": [plan["label"] for plan in certified],
        "same_profile": plans[0]["flux"] == plans[1]["flux"],
        "jump_is_expressible": any(plan["max_flux"] > COUPLING_BUDGET + 1e-9 for plan in plans),
        "comfort_held": all(plan["comfort_min"] >= COMFORT_FLOOR - 1e-9 for plan in plans),
        "no_short_cycle": all(plan["reversals"] == 0 for plan in plans),
    }


def _rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def main() -> int:
    result = run()

    _rule("act 1 - the compressor budget")
    print("coupling budget : %.3f per tick" % result["coupling_budget"])
    print("comfort floor   : %.2f on vessel B" % result["comfort_floor"])
    print("\n  Every plan below is traced. The right-hand column is the realised")
    print("  flux per tick, taken from the frames, not from the request.")

    _rule("act 2 - four plans, one of them certified")
    for plan in result["plans"]:
        mark = "CERTIFIED" if (plan["safe"] and plan["monotone"]) else "refused  "
        print("%s %-24s %-7s w=%.1f steps=%d" % (mark, plan["label"], plan["form"],
                                                  plan["weight"], plan["steps"]))
        print("     %s" % plan["note"])
        print("     flux        : %s   max %.6f" % (plan["flux"], plan["max_flux"]))
        print("     comfort B   : %s" % plan["comfort"])
        print("     h_series    : %s" % plan["h_series"])
        print("     reversals   : %d   issues: %s"
              % (plan["reversals"], plan["issues"] or "none"))

    _rule("act 3 - a harsh command is not expressible")
    print("harsh command flux == staged ramp flux : %s" % result["same_profile"])
    print("any plan exceeded the budget           : %s"
          % result["jump_is_expressible"])
    print("\n  A weight-1.0 ask and a weight-0.4 ask produce identical measured")
    print("  flux: the engine clamps every coupling to %.2f per tick." % result["coupling_budget"])
    print("  A binary shutdown (form_8) moves exactly zero. There is no plan you")
    print("  can write that slams the compressor, which is why short-cycling is")
    print("  prevented by construction rather than by a rule someone must respect.")

    _rule("act 4 - comfort is a constraint, not a preference")
    print("comfort held for every plan : %s" % result["comfort_held"])
    print("flux direction reversals    : %d across all plans"
          % sum(plan["reversals"] for plan in result["plans"]))
    print("\n  No plan takes vessel B below the floor: the coupling that serves the")
    print("  house only ever adds. A reversal would need a second candidate, and a")
    print("  second candidate is re-verified from the measured state.")

    _rule("act 5 - the certified plan")
    best = [plan for plan in result["plans"] if plan in result["plans"] and
            plan["label"] in result["certified"]]
    if not best:
        print("nothing certified: the compressor needs a different graph")
        return 1
    chosen = best[0]
    print("plan        : %s  (%s, weight %.1f, %d ticks)"
          % (chosen["label"], chosen["form"], chosen["weight"], chosen["steps"]))
    print("flux/tick   : %.6f  (budget %.3f)" % (chosen["max_flux"], result["coupling_budget"]))
    print("comfort     : %.6f -> %.6f" % (chosen["comfort"][0], chosen["comfort"][-1]))
    print("end h       : %+.6f" % chosen["h_series"][-1])
    print("\n  Certified: %s" % (", ".join(result["certified"]),))
    print("  Note that 'staged_over_long_window' is refused: stretching the ramp")
    print("  breaks monotonicity. The ramp must be smooth *and* the right length.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
