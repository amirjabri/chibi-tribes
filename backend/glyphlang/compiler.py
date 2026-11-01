"""Declarative topology compiler: a spec dict -> ``(GlyphDAG, TelemetryBridge)``.

A user should not have to construct ``Holon`` or ``Triad`` objects to model a
system.  They describe nodes (a preset plus optional per-vessel overrides),
edges (one legal wazn operator per coupling) and sensor channels; this module
compiles that into the exact structures the engine runs.

Nothing on the way in is trusted.  Stock overrides are clamped through
``clamp_stock`` *before* validation (so a range that overshoots becomes ``0.98``
rather than a pydantic error), edge forms are checked against ``WAZN``,
per-source weights must sum to <= 1.0, and ``validate_dag`` has the final word:
a spec that would poison a trace is refused with every issue listed.

``audit_topology`` is the library's public claim rather than a test fixture.  It
returns Ostrom's eight institutional principles as measured checks, and
``python -m backend.glyphlang.compiler spec.json`` prints exactly that card.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from .cot import TARGET_H
from .dag import (
    COUPLING_BUDGET,
    DAGNode,
    GlyphDAG,
    expand_node,
    run_dag_trace,
    validate_dag,
)
from .operators import embed, project_slots
from .radical_grammar import STOCK_MAX, STOCK_MIN, WAZN, clamp_stock
from .telemetry import ChannelConfig, QUEUE_SIZE, TelemetryBridge

#: Slack for the "is this stock inside its bounds" comparisons.
EPS = 1e-6
#: A sensor that declares no range is assumed to be a normalized 0..1 signal.
DEFAULT_SENSOR_RANGE = (0.0, 1.0)


class CompileError(ValueError):
    """A topology spec could not be compiled into a valid graph."""


@dataclass
class CompiledTopology:
    """The runnable pair, plus the sensor bindings the spec declared."""

    dag: GlyphDAG
    bridge: TelemetryBridge
    sensors: List[ChannelConfig] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "key": self.dag.key,
            "title": self.dag.title,
            "nodes": [node.id for node in self.dag.nodes],
            "edges": [edge.id for edge in self.dag.edges],
            "sensors": [config.to_dict() for config in self.sensors],
            "bridge_preset": self.bridge.preset_key,
            "issues": list(self.issues),
        }


def _unwrap(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Accept a store envelope (``{kind, spec}``) or a flat spec."""
    if not isinstance(spec, dict):
        raise CompileError("a topology spec must be a JSON object")
    if isinstance(spec.get("spec"), dict):
        inner = dict(spec["spec"])
        inner.setdefault("key", spec.get("key", "compiled_mesh"))
        return inner
    return dict(spec)


def _clamp_overrides(nodes: List[dict]) -> List[dict]:
    """Clamp every ``override[*].stock`` into the vessel bounds."""
    clamped: List[dict] = []
    for node in nodes:
        item = dict(node)
        override = dict(item.get("override") or {})
        for vessel, fields in list(override.items()):
            if isinstance(fields, dict) and "stock" in fields:
                fields = dict(fields)
                try:
                    fields["stock"] = clamp_stock(float(fields["stock"]))
                except (TypeError, ValueError) as exc:
                    raise CompileError(
                        "node %s vessel %s: stock must be a number (%s)"
                        % (item.get("id"), vessel, exc)
                    ) from exc
                override[vessel] = fields
        if override:
            item["override"] = override
        clamped.append(item)
    return clamped


def _sensor_bindings(spec: Dict[str, Any]) -> List[ChannelConfig]:
    """Compile ``sensors`` entries into channel bindings."""
    bindings: List[ChannelConfig] = []
    for entry in spec.get("sensors") or []:
        if not isinstance(entry, dict):
            raise CompileError("each sensor must be an object")
        signal = str(entry.get("signal") or entry.get("channel") or "").strip()
        target = str(entry.get("vessel") or entry.get("target") or "").strip()
        low = entry.get("min_raw", entry.get("min_val", DEFAULT_SENSOR_RANGE[0]))
        high = entry.get("max_raw", entry.get("max_val", DEFAULT_SENSOR_RANGE[1]))
        try:
            bindings.append(ChannelConfig(target.rsplit(".", 1)[-1], signal, low, high))
        except ValueError as exc:
            raise CompileError("sensor %r: %s" % (signal or target, exc)) from exc
    return bindings


def _format_validation_error(exc: ValidationError) -> str:
    """One line per problem, so a CLI user can see every mistake at once."""
    parts = []
    for error in exc.errors():
        where = ".".join(str(step) for step in error.get("loc", ())) or "spec"
        parts.append("%s: %s" % (where, error.get("msg", "invalid")))
    return "; ".join(parts)


def compile_topology(
    spec: Dict[str, Any],
    resolver: Optional[Any] = None,
    queue_size: int = QUEUE_SIZE,
) -> CompiledTopology:
    """Compile a spec into a validated graph and a bound telemetry bridge.

    The bridge is bound to the *first* node's triad: one bridge owns one Triad.
    Per-node bridges belong to the federation layer (``MeshNode``), which is
    where a coalition actually needs more than one.
    """
    payload = _unwrap(spec)
    payload.setdefault("key", "compiled_mesh")
    payload.setdefault("title", payload["key"])
    if not payload.get("nodes"):
        raise CompileError("a topology needs at least one node")
    payload["nodes"] = _clamp_overrides([dict(node) for node in payload["nodes"]])
    payload["edges"] = [dict(edge) for edge in payload.get("edges") or []]

    try:
        dag = GlyphDAG.model_validate(
            {
                "key": payload["key"],
                "title": payload["title"],
                "nodes": payload["nodes"],
                "edges": payload["edges"],
            }
        )
    except ValidationError as exc:
        raise CompileError(_format_validation_error(exc)) from exc

    issues = validate_dag(dag, resolver)
    if issues:
        raise CompileError("; ".join(issues))

    sensors = _sensor_bindings(payload)
    base = expand_node(dag.nodes[0], resolver)
    bridge = TelemetryBridge(base, dag.nodes[0].preset, queue_size=queue_size)
    bridge.bind_channels(sensors)
    return CompiledTopology(dag=dag, bridge=bridge, sensors=sensors)


def load_topology(path: str | Path) -> Dict[str, Any]:
    """Read a topology JSON file and return its (unwrapped) spec."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CompileError("%s is not JSON: %s" % (path, exc)) from exc
    return _unwrap(body)


class TopologyCompiler:
    """Object form of :func:`compile_topology`, for callers that want a handle."""

    def __init__(
        self,
        spec: Dict[str, Any],
        resolver: Optional[Any] = None,
        queue_size: int = QUEUE_SIZE,
    ) -> None:
        self.spec = spec
        self.resolver = resolver
        self.queue_size = queue_size

    @classmethod
    def from_file(cls, path: str | Path, **kwargs: Any) -> "TopologyCompiler":
        return cls(load_topology(path), **kwargs)

    def compile(self) -> CompiledTopology:
        return compile_topology(self.spec, self.resolver, self.queue_size)

    def audit(self, steps: int = 4) -> Dict[str, Any]:
        return audit_topology(self.compile(), steps=steps)




def _starved_copy(dag: GlyphDAG) -> GlyphDAG:
    """Every node pinned to its floors: a plan with nothing left to draw on.

    The negative control for the gate: if the engine accepted *this*, the gate
    would be decorative.
    """
    return GlyphDAG(
        key=dag.key,
        title=dag.title,
        nodes=[
            DAGNode(
                id=node.id,
                preset=node.preset,
                override={
                    **(node.override or {}),
                    "A": {"stock": STOCK_MIN},
                    "M": {"stock": STOCK_MIN},
                    "B": {"stock": STOCK_MIN},
                },
                pos=node.pos,
            )
            for node in dag.nodes
        ],
        edges=list(dag.edges),
    )


def audit_topology(
    compiled: CompiledTopology, steps: int = 4, target: float = TARGET_H
) -> Dict[str, Any]:
    """Ostrom's eight principles, measured against this topology.

    Every value is produced by running the real engine, so the card cannot drift
    from the behaviour it claims to describe.
    """
    dag = compiled.dag
    trace = run_dag_trace(dag, steps=steps, target=target)
    series = [round(value, 6) for value in trace.h_series]
    checks: Dict[str, dict] = {}

    # 1. Clearly defined boundaries.
    stocks = [
        value
        for frame in trace.frames
        for node in frame.nodes.values()
        for value in node["stocks"].values()
    ]
    checks["boundary"] = {
        "ok": bool(stocks)
        and min(stocks) >= STOCK_MIN - EPS
        and max(stocks) <= STOCK_MAX + EPS,
        "min": round(min(stocks), 6) if stocks else None,
        "max": round(max(stocks), 6) if stocks else None,
    }

    # 2. Congruence with local conditions (overrides survive expansion).
    mismatched = []
    for node in dag.nodes:
        triad = expand_node(node)
        for vessel, fields in (node.override or {}).items():
            if isinstance(fields, dict) and "stock" in fields:
                expected = clamp_stock(float(fields["stock"]))
                if abs(triad.holons[vessel].stock - expected) > EPS:
                    mismatched.append("%s.%s" % (node.id, vessel))
    checks["congruence"] = {
        "ok": not mismatched,
        "overridden_nodes": sum(1 for node in dag.nodes if node.override),
        "mismatched": mismatched,
    }

    # 3. Collective choice as explicit vectors.
    forms = sorted({edge.form for edge in dag.edges})
    projections = {}
    for form in forms:
        vector = embed(expand_node(dag.nodes[0]).holons["M"], form)
        projections[form] = {
            key: round(value, 6) for key, value in project_slots(vector).items()
        }
    checks["vector_choice"] = {
        "ok": all(form in WAZN for form in forms)
        and all(
            all(value >= 0.0 for value in row.values()) for row in projections.values()
        ),
        "forms": forms,
    }

    # 4. Monitoring: the channel map is affine and clamps drift.
    channel_rows = []
    telemetry_ok = True
    for config in compiled.bridge.channels.values():
        at_min = config.to_stock(config.min_val)
        at_max = config.to_stock(config.max_val)
        under = config.to_stock(config.min_val - 1e6)
        over = config.to_stock(config.max_val + 1e6)
        row_ok = (
            abs(at_min - STOCK_MIN) < 1e-9
            and abs(at_max - STOCK_MAX) < 1e-9
            and abs(under - STOCK_MIN) < 1e-9
            and abs(over - STOCK_MAX) < 1e-9
        )
        telemetry_ok = telemetry_ok and row_ok
        channel_rows.append(
            {
                "signal": config.signal_key,
                "vessel": config.vessel,
                "at_min": at_min,
                "at_max": at_max,
                "ok": row_ok,
            }
        )
    checks["telemetry"] = {"ok": telemetry_ok, "channels": channel_rows}


    # 5. Graduated sanctions: a pinched operator admits nothing.
    pinched = sorted(
        {edge.id for edge in dag.edges if WAZN[edge.form].pipe_op == "pinch"}
    )
    leaking = [
        "%d:%s" % (frame.index, flow["edge"])
        for frame in trace.frames
        for flow in frame.flows
        if flow["edge"] in pinched and flow["flux"] > EPS
    ]
    checks["sanctions"] = {"ok": not leaking, "pinched": pinched, "leaking": leaking}

    # 6. Conflict resolution: an unfundable plan is refused, not blessed.
    starved = run_dag_trace(_starved_copy(dag), steps=steps, target=target)
    checks["pareto_gate"] = {
        "ok": not starved.safe,
        "h_final": round(starved.h_series[-1], 6),
        "issues": len(starved.issues),
    }

    # 7. The regional barrier.
    monotone = all(later >= earlier - EPS for earlier, later in zip(series, series[1:]))
    checks["regional_barrier"] = {
        "ok": bool(trace.safe and monotone and series and series[-1] >= target - EPS),
        "h_series": series,
        "monotone": monotone,
        "h_final": series[-1] if series else None,
    }

    # 8. Anti-contagion: neighbours survive, and no source over-donates.
    edge_source = {edge.id: edge.src_node for edge in dag.edges}
    per_source: Dict[str, float] = {}
    for frame in trace.frames:
        totals: Dict[str, float] = {}
        for flow in frame.flows:
            source = edge_source.get(flow["edge"])
            if source is None:
                continue
            totals[source] = totals.get(source, 0.0) + flow["flux"]
        for source, total in totals.items():
            per_source[source] = max(per_source.get(source, 0.0), total)
    final_h = {
        node_id: round(node["h"], 6)
        for node_id, node in trace.frames[-1].nodes.items()
    }
    checks["anti_contagion"] = {
        "ok": all(value >= target - EPS for value in final_h.values())
        and all(total <= COUPLING_BUDGET + EPS for total in per_source.values()),
        "final_h": final_h,
        "max_source_flux": {key: round(value, 6) for key, value in per_source.items()},
    }

    return {
        "ok": all(check["ok"] for check in checks.values()),
        "key": dag.key,
        "checks": checks,
        "trace": {
            "h_series": series,
            "safe": trace.safe,
            "created": round(trace.created_total, 9),
            "edge_flux": trace.edge_flux_series(),
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    """``python -m backend.glyphlang.compiler spec.json`` -> invariant card."""
    parser = argparse.ArgumentParser(
        prog="python -m backend.glyphlang.compiler",
        description="Compile a topology spec and print the Ostrom invariant card.",
    )
    parser.add_argument("spec", help="path to a topology JSON file")
    parser.add_argument(
        "--steps", type=int, default=4, help="recovery ticks to simulate (default 4)"
    )
    args = parser.parse_args(argv)
    try:
        compiled = compile_topology(load_topology(args.spec))
    except (OSError, CompileError) as exc:
        print("compile failed: %s" % exc, file=sys.stderr)
        return 2
    report = audit_topology(compiled, steps=args.steps)
    print(
        "topology %s  nodes=%d edges=%d sensors=%d"
        % (
            compiled.dag.key,
            len(compiled.dag.nodes),
            len(compiled.dag.edges),
            len(compiled.sensors),
        )
    )
    for name, check in report["checks"].items():
        print("  %-16s %s" % (name, "PASS" if check["ok"] else "FAIL"))
    print("  h_series         %s" % report["trace"]["h_series"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CompileError",
    "CompiledTopology",
    "TopologyCompiler",
    "audit_topology",
    "compile_topology",
    "load_topology",
    "main",
]

