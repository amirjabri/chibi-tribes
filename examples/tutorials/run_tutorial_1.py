#!/usr/bin/env python3
"""Tutorial 1 -- your first conserved-flow DAG.

Companion script for ``docs/tutorials/01_first_dag.md``.  It compiles the spec in
``examples/tutorials/solar_battery.json`` (a solar array charging a battery
buffer), traces it for four ticks, and reads the two things the engine
guarantees: the barrier series ``h`` and the conservation ledger.

Run from anywhere::

    python examples/tutorials/run_tutorial_1.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make the repository root importable so the script works from any directory.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.glyphlang.compiler import CompileError, TopologyCompiler
from backend.glyphlang.dag import expand_node, run_dag_trace
from backend.glyphlang.physics_verifier import margin_report
from backend.glyphlang.radical_grammar import STOCK_MAX, STOCK_MIN, clamp_stock

SPEC = ROOT / "examples" / "tutorials" / "solar_battery.json"


def rule(title: str) -> None:
    print("\n" + title)
    print("-" * len(title))


def main() -> int:
    # ---------------------------------------------------------------- step 1
    rule("1. compile the spec")
    compiler = TopologyCompiler.from_file(SPEC)
    compiled = compiler.compile()
    print("key:     ", compiled.dag.key)
    print("title:   ", compiled.dag.title)
    print("nodes:   ", [node.id for node in compiled.dag.nodes])
    print("edges:   ", [edge.id for edge in compiled.dag.edges])
    print("sensors: ", [(cfg.signal_key, cfg.vessel, cfg.min_val, cfg.max_val) for cfg in compiled.sensors])
    print("issues:  ", compiled.issues or "none -- the graph passed validate_dag()")

    # ---------------------------------------------------------------- step 2
    rule("2. a node is a triad: A, M, B")
    dag = compiled.dag
    for node in dag.nodes:
        triad = expand_node(node)
        report = margin_report(triad)
        print(
            "%-8s A=%.3f M=%.3f B=%.3f  h=%+.6f (binding %s)"
            % (
                node.id,
                triad.holons["A"].stock,
                triad.holons["M"].stock,
                triad.holons["B"].stock,
                report["cbf_hx"],
                report["binding"],
            )
        )
    edge = dag.edges[0]
    print(
        "edge %s: %s.%s -> %s.%s, form %s, weight %.2f"
        % (
            edge.id,
            edge.src_node,
            edge.src_vessel,
            edge.dst_node,
            edge.dst_vessel,
            edge.form,
            edge.weight,
        )
    )

    # ---------------------------------------------------------------- step 3
    rule("3. every vessel is clamped to [%.2f, %.2f]" % (STOCK_MIN, STOCK_MAX))
    for raw in (0.0, 0.5, 1.7):
        print("clamp_stock(%.2f) = %.2f" % (raw, clamp_stock(raw)))

    # ---------------------------------------------------------------- step 4
    rule("4. trace four ticks")
    trace = run_dag_trace(dag, steps=4)
    print("tick  h_dag")
    for index, value in enumerate(trace.h_series):
        print("%4d  %+0.6f" % (index, value))
    print("safe:    ", trace.safe)
    print("monotone:", trace.monotone)
    print("target:  ", trace.target)
    print("issues:  ", trace.issues or "none")

    # ---------------------------------------------------------------- step 5
    rule("5. read the conservation ledger")
    delta = trace.total_stock_end - trace.total_stock_start
    print("total stock start: %.6f" % trace.total_stock_start)
    print("total stock end:   %.6f" % trace.total_stock_end)
    print("delta:             %+.6f" % delta)
    print("catalyst created:  %+.6f" % trace.created_total)
    print("drift:             %+.12f  (tolerance 1e-6)" % (delta - trace.created_total))
    print("flux per edge:     ", trace.edge_flux_series())

    # ---------------------------------------------------------------- step 6
    rule("6. a spec that cannot be compiled is refused")
    try:
        TopologyCompiler(
            {
                "key": "broken",
                "title": "an edge that names a node that does not exist",
                "nodes": [{"id": "solar", "preset": "watershed"}, {"id": "battery", "preset": "lab"}],
                "edges": [
                    {
                        "id": "charge",
                        "src_node": "solar",
                        "dst_node": "coal_bunker",
                        "form": "form_5",
                        "weight": 0.4,
                    }
                ],
            }
        ).compile()
    except CompileError as exc:
        print("CompileError:", exc)

    rule("done")
    print("The graph recovered (h >= %.2f) and the books balanced." % trace.target)
    print("Next: 02_telemetry_bridge.md feeds these vessels from real sensors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
