#!/usr/bin/env python3
"""Render the four scenarios as one self-contained, animated HTML page.

No server, no CDN, no JavaScript build: the file embeds the JSON that the
scenarios measured and draws it with inline SVG. Open it by double-clicking and
press play to watch the logic run tick by tick.

    python demo/smart_grid/visualise.py            # writes out/smart_grid_dashboard.html
    python demo/smart_grid/visualise.py --open     # ... and opens it

The page is a *view* of the same ``run()`` dictionaries the tests assert on, so
it cannot show anything the engine did not produce.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import webbrowser
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
for entry in (str(ROOT), str(HERE)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import dashboard_page  # noqa: E402 - needs HERE on sys.path first

SCENARIOS = ROOT / "demo" / "smart_grid" / "scenarios"
OUT_DIR = ROOT / "demo" / "smart_grid" / "out"
OUT_FILE = OUT_DIR / "smart_grid_dashboard.html"


def load(name: str):
    """Import a sibling scenario module by path."""
    spec = importlib.util.spec_from_file_location("viz_%s" % name, SCENARIOS / ("%s.py" % name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def collect() -> Dict[str, Any]:
    """Run all four scenarios and return only what the page needs."""
    panel = load("guard_100a_panel").run()
    solar = load("allostatic_solar_island").run()
    mesh = load("multisuite_lora_mesh").run()
    hvac = load("hvac_thermal_guardrail").run()
    return {
        "generated_by": "demo/smart_grid/visualise.py",
        "panel": {
            "panel_amps": panel["panel_amps"],
            "panel_limit_amps": panel["panel_limit_amps"],
            "vessel_a": panel["vessel_a"],
            "h_series": panel["trace"]["h_series"],
            "node_margin_h": panel["node_margin_h"],
            "plans": [
                {
                    "label": plan["label"],
                    "panel_amps": plan["panel_amps"],
                    "ev_duty": plan["ev_duty"],
                    "ev_amps": plan["ev_amps"],
                    "wh_relay": plan["wh_relay"],
                    "ok": plan["ok"],
                    "vetoed_by": plan["vetoed_by"],
                    "reason": plan["reason"],
                }
                for plan in panel["plans"]
            ],
            "chosen": panel["chosen"]["label"],
            "certified": panel["certified"],
        },
        "solar": {
            "required_dusk_soc": solar["forecast"]["required_dusk_soc"],
            "certified_at": solar["certified_at"],
            "reactive": {
                "h_series": solar["reactive"]["h_series"],
                "battery": solar["reactive"]["battery_series"],
                "end_h": solar["reactive"]["end_h"],
            },
            "allostatic": {
                "h_series": solar["allostatic"]["h_series"],
                "battery": solar["allostatic"]["battery_series"],
                "end_h": solar["allostatic"]["end_h"],
                "min_h": solar["allostatic"]["min_h"],
            },
            "attempts": [
                {"soc": a["dusk_soc"], "end_h": a["end_h"],
                 "ok": bool(a["safe"] and a["monotone"])}
                for a in solar["attempts"]
            ],
            "min_h_gain": solar["min_h_gain"],
            "battery_end_gain": solar["battery_end_gain"],
        },
        "mesh": {
            "nodes": mesh["before"]["nodes"],
            "region_h": mesh["before"]["region_h"],
            "bytes_on_air": mesh["radio"]["bytes_on_air"],
            "avg_frame_bytes": mesh["radio"]["avg_frame_bytes"],
            "decisions": [
                {"node": d["node"], "from": d["from"],
                 "action": d["decision"]["action"],
                 "form": d["decision"]["form"],
                 "reason": (d["decision"]["reasons"] or [""])[0]}
                for d in mesh["decisions"]
            ],
            "compacts": mesh["compacts"],
            "collapse": mesh["collapse"],
            "radio_cut": mesh["radio_cut"],
        },
        "hvac": {
            "coupling_budget": hvac["coupling_budget"],
            "comfort_floor": hvac["comfort_floor"],
            "plans": [
                {
                    "label": plan["label"],
                    "flux": plan["flux"],
                    "comfort": plan["comfort"],
                    "max_flux": plan["max_flux"],
                    "safe": plan["safe"],
                    "monotone": plan["monotone"],
                    "weight": plan["weight"],
                    "form": plan["form"],
                }
                for plan in hvac["plans"]
            ],
            "certified": hvac["certified"],
            "same_profile": hvac["same_profile"],
        },
    }


def render(target: Path = OUT_FILE) -> Path:
    """Build the dashboard, write it, and return the path."""
    html = dashboard_page.build_html(collect())
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return target


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(OUT_FILE), help="where to write the page")
    parser.add_argument("--open", action="store_true", help="open it in a browser")
    args = parser.parse_args(argv)

    path = render(Path(args.out))
    print("wrote %s (%d bytes)" % (path, path.stat().st_size))
    print("open it directly: no server, no network, no build step")
    if args.open:
        webbrowser.open(path.resolve().as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
