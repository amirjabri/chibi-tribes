"""The public face of the kernel: ``import glyphlang`` and you have the engine.

Internal modules keep using ``backend.glyphlang.*`` -- that is the package the
server and the tests import -- while this module is the flat, stable surface a
library user sees.  Nothing is re-implemented here: every name below is the same
object the engine runs, so there is exactly one copy of the logic.

Layering (lower layers never import from higher ones)::

    glyphlang            this shim
    backend.glyphlang.*  L1 kernel, L2 compiler/proposer, L3 telemetry/federation
"""

from __future__ import annotations

from backend.glyphlang.compiler import (
    CompileError,
    CompiledTopology,
    TopologyCompiler,
    audit_topology,
    compile_topology,
    load_topology,
)
from backend.glyphlang.cot import TARGET_H, plan_steps, run_trace
from backend.glyphlang.dag import (
    BUILTIN_DAGS,
    COUPLING_BUDGET,
    DAGEdge,
    DAGNode,
    GlyphDAG,
    expand_node,
    run_dag_trace,
    validate_dag,
)
from backend.glyphlang.operators import embed, project_slots
from backend.glyphlang.proposer import (
    DeterministicReflexProposer,
    PlanProposer,
    verify_and_select,
)
from backend.glyphlang.physics_verifier import (
    MizanBarrier,
    evaluate_triad_physics,
    margin_report,
)
from backend.glyphlang.radical_grammar import (
    STOCK_MAX,
    STOCK_MIN,
    TRIAD_KEYS,
    WAZN,
    Holon,
    Triad,
    clamp_stock,
)
from backend.glyphlang.telemetry import (
    ChannelConfig,
    TelemetryBridge,
    map_to_stock,
    stock_to_channel,
)

__version__ = "0.2.0"

__all__ = [
    "BUILTIN_DAGS",
    "COUPLING_BUDGET",
    "ChannelConfig",
    "CompileError",
    "CompiledTopology",
    "DAGEdge",
    "DAGNode",
    "DeterministicReflexProposer",
    "PlanProposer",
    "GlyphDAG",
    "Holon",
    "MizanBarrier",
    "STOCK_MAX",
    "STOCK_MIN",
    "TARGET_H",
    "TRIAD_KEYS",
    "TelemetryBridge",
    "TopologyCompiler",
    "Triad",
    "WAZN",
    "__version__",
    "audit_topology",
    "clamp_stock",
    "compile_topology",
    "embed",
    "evaluate_triad_physics",
    "expand_node",
    "load_topology",
    "map_to_stock",
    "margin_report",
    "plan_steps",
    "project_slots",
    "run_dag_trace",
    "run_trace",
    "stock_to_channel",
    "validate_dag",
    "verify_and_select",
]
