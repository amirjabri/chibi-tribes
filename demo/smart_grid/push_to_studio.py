#!/usr/bin/env python3
"""Load a scenario's graph into the running studio and print the URL.

The studio (``python -m backend --serve`` &rarr; http://127.0.0.1:8765/) renders a
graph as a live canvas and steps its trace frames. This script pushes one of the
demo specifications into it through the public API:

    python -m backend --serve &          # the server, in another shell
    python demo/smart_grid/push_to_studio.py panel_100a
    # then open http://127.0.0.1:8765/?dag=panel_100a

``POST /api/glyph/dags`` stores the graph, so it also appears in the studio's
graph list afterwards. Nothing here reaches into ``backend/``: it is the same
route the browser uses.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any, Dict, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SCENARIOS = ROOT / "demo" / "smart_grid" / "scenarios"
BASE = "http://127.0.0.1:8765/api/glyph"


def load(name: str):
    spec = importlib.util.spec_from_file_location(
        "studio_%s" % name, SCENARIOS / ("%s.py" % name)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def graph_for(choice: str) -> Tuple[Dict[str, Any], int]:
    """Return ``(dag dict, steps)`` for one demo choice."""
    from backend.glyphlang.dag import GlyphDAG

    if choice in {"panel_100a", "panel"}:
        module = load("guard_100a_panel")
        result = module.run()
        dag = GlyphDAG.model_validate(module._grid_spec(result["vessel_a"]))
        return dag.model_dump(mode="json"), 4
    if choice in {"island_30pct", "solar"}:
        module = load("allostatic_solar_island")
        soc = module.REACTIVE_DUSK_SOC
        dag = GlyphDAG.model_validate(module._spec("studio_island", soc))
        return dag.model_dump(mode="json"), 4
    if choice in {"island_allostatic", "allostatic"}:
        module = load("allostatic_solar_island")
        result = module.run()
        soc = result["certified_at"]
        dag = GlyphDAG.model_validate(module._spec("studio_allostatic", soc))
        return dag.model_dump(mode="json"), 4
    if choice in {"hvac", "hvac_guardrail"}:
        module = load("hvac_thermal_guardrail")
        dag = GlyphDAG.model_validate(module._spec("studio_hvac", "form_6", 0.4))
        # 4 ticks is the certified ramp; asking for 8 is refused for
        # monotonicity, and the server says so. Try ``--steps 8`` to see it.
        return dag.model_dump(mode="json"), 4
    raise SystemExit(
        "unknown choice %r; try panel_100a, solar, allostatic or hvac" % (choice,)
    )


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "choice",
        nargs="?",
        default="panel_100a",
        help="panel_100a | solar | allostatic | hvac",
    )
    parser.add_argument("--base", default="http://127.0.0.1:8765")
    parser.add_argument("--steps", type=int, default=0, help="override the tick count")
    args = parser.parse_args(argv)

    import httpx

    base = args.base.rstrip("/") + "/api/glyph"
    payload, steps = graph_for(args.choice)
    steps = args.steps or steps

    with httpx.Client(timeout=60.0) as client:
        try:
            client.get(base + "/presets").raise_for_status()
        except Exception as exc:  # noqa: BLE001
            print("the server is not answering on %s (%s)" % (args.base, exc))
            print("start it with:  python -m backend --serve")
            return 1

        created = client.post(base + "/dags", json=payload)
        if created.status_code >= 400:
            print("POST /dags ->", created.status_code, created.text[:300])
            return 1
        trace = client.post(
            base + "/dags/trace",
            json={"key": payload["key"], "steps": steps, "use_llm": False},
        )
        body = trace.json()
        frames = body.get("trace", {}).get("frames", [])

    print("graph   : %s (%d nodes, %d edges)" % (
        payload["key"], len(payload["nodes"]), len(payload["edges"])))
    print("stored  : POST /dags -> %d" % created.status_code)
    if trace.status_code >= 400:
        detail = body.get("detail") if isinstance(body, dict) else None
        issues = None
        if isinstance(detail, dict):
            issues = detail.get("issues") or (detail.get("trace") or {}).get("issues")
        issues = issues or detail or ["(no issues reported)"]
        print("trace   : REFUSED (%d) steps=%d" % (trace.status_code, steps))
        for issue in issues:
            print("          %s" % (issue,))
        print("open    : %s/?dag=%s   (the canvas shows the refusal)"
              % (args.base.rstrip("/"), payload["key"]))
        return 0

    print("trace   : %d frames, h_series %s"
          % (len(frames), body.get("trace", {}).get("h_series")))
    print("open    : %s/?dag=%s" % (args.base.rstrip("/"), payload["key"]))
    print("\nthe canvas steps these frames; the numbers are the ones the CLI prints")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
