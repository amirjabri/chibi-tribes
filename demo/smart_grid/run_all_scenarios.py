#!/usr/bin/env python3
"""Run all four smart-grid scenarios and assert their safety verdicts.

Each scenario module exposes ``run() -> dict`` with the facts it measured, which
is what this runner checks. Nothing is scraped from stdout, so the human output
and the asserted output cannot drift apart.

    python demo/smart_grid/run_all_scenarios.py          # summary table
    python demo/smart_grid/run_all_scenarios.py --verbose  # also print details

Exit code is 0 only when every scenario passes its own checks.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCENARIOS = ROOT / "demo" / "smart_grid" / "scenarios"


def _load(name: str):
    """Import a sibling scenario module by path (no package needed)."""
    path = SCENARIOS / ("%s.py" % name)
    spec = importlib.util.spec_from_file_location("scenario_%s" % name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# -- one check per scenario, each returning (passed, headline) ----------------
def _check_panel(result: Dict[str, Any]) -> Tuple[bool, str]:
    chosen = result["chosen"]
    if chosen is None:
        return False, "no plan certified at all"
    ok = (
        result["panel_amps"] > result["panel_limit_amps"]
        and chosen["panel_amps"] <= result["panel_limit_amps"]
        and chosen["ev_amps"] > 0
        and result["trace"]["safe"]
    )
    return (
        bool(ok),
        "%.2f A peak -> %.2f A certified, EV %.2f A (duty %.2f %%)"
        % (
            result["panel_amps"],
            chosen["panel_amps"],
            chosen["ev_amps"],
            chosen["ev_duty"],
        ),
    )


def _check_allostatic(result: Dict[str, Any]) -> Tuple[bool, str]:
    allostatic = result["allostatic"]
    if allostatic is None:
        return False, "no dusk SOC up to 0.98 was certified"
    ok = (
        allostatic["monotone"]
        and allostatic["safe"]
        and result["min_h_gain"] > 0
        and result["end_h_gain"] > 0
        and result["certified_at"] >= result["forecast"]["required_dusk_soc"]
    )
    return (
        bool(ok),
        "certified at SOC %.4f after %d attempt(s); worst point %+.6f (%+.6f vs reactive)"
        % (
            result["certified_at"],
            len(result["attempts"]),
            allostatic["min_h"],
            result["min_h_gain"],
        ),
    )


def _check_mesh(result: Dict[str, Any]) -> Tuple[bool, str]:
    collapse = result["collapse"]
    unaffected = collapse["unaffected"]["main_house"]
    ok = (
        unaffected["stocks_identical"]
        and unaffected["h_before"] == unaffected["h_after"]
        and not collapse["aid_towards_collapsed"]
        and result["radio_cut"]["poll_returned"] == 0
        and result["radio_cut"]["nodes_unchanged"]
        and result["decision_count"] > 0
    )
    return (
        bool(ok),
        "%d frames / %d bytes, %d decisions, 0 cascade, radio cut survived"
        % (
            len(result["frames"]),
            result["radio"]["bytes_on_air"],
            result["decision_count"],
        ),
    )


def _check_hvac(result: Dict[str, Any]) -> Tuple[bool, str]:
    ok = (
        not result["jump_is_expressible"]
        and result["same_profile"]
        and result["comfort_held"]
        and result["no_short_cycle"]
        and bool(result["certified"])
    )
    return (
        bool(ok),
        "no plan exceeds %.2f/tick, comfort held, certified: %s"
        % (result["coupling_budget"], ", ".join(result["certified"])),
    )


CASES: List[Tuple[str, Callable[[], Dict[str, Any]], Callable[[Dict[str, Any]], Tuple[bool, str]]]] = [
    ("100 A panel breaker guard", lambda: _load("guard_100a_panel").run(), _check_panel),
    (
        "allostatic solar islanding",
        lambda: _load("allostatic_solar_island").run(),
        _check_allostatic,
    ),
    ("multi-suite LoRa mesh", lambda: _load("multisuite_lora_mesh").run(), _check_mesh),
    ("HVAC thermal guardrail", lambda: _load("hvac_thermal_guardrail").run(), _check_hvac),
]


def main(argv: List[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    verbose = "--verbose" in argv or "-v" in argv

    failures = 0
    print("smart-grid scenarios")
    print("=" * 78)
    for name, runner, check in CASES:
        try:
            result = runner()
        except Exception as exc:  # noqa: BLE001 - a broken scenario is a failure
            print("FAIL  %-30s raised %s: %s" % (name, type(exc).__name__, exc))
            failures += 1
            continue
        passed, headline = check(result)
        print("%s  %-30s %s" % ("PASS" if passed else "FAIL", name, headline))
        if not passed:
            failures += 1
        if verbose:
            for key, value in sorted(result.items()):
                if isinstance(value, (int, float, str, bool)):
                    print("        %-16s %s" % (key, value))
    print("=" * 78)
    print("%d/%d scenarios passed" % (len(CASES) - failures, len(CASES)))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
