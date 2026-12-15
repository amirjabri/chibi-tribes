"""glyphlang: a deterministic veto between an untrusted planner and a conserved graph.

``import glyphlang`` re-exports the stable public surface.  Every name below is
the same object the engine runs, so there is exactly one copy of the logic and
no shim layer to drift.  Layering (lower layers never import from higher ones)::

    L1 kernel        radical_grammar, operators, barriers, octave_frame,
                     physics_verifier, dag, cot
    L2 orchestration compiler, proposer, governor, llm_plan, presets, store
    L3 adapters      telemetry, federation/* (stdlib only)
    L4 surfaces      routes, the FastAPI app, frontend/studio
"""

from __future__ import annotations

#: Compiler names are resolved lazily so ``python -m glyphlang.compiler`` does
#: not find the module already imported by its own package.
_COMPILER_NAMES = frozenset(
    {
        "CompileError",
        "CompiledTopology",
        "TopologyCompiler",
        "audit_topology",
        "compile_topology",
        "load_topology",
    }
)

from .cot import TARGET_H, plan_steps, run_trace
from .dag import (
    BUILTIN_DAGS,
    COUPLING_BUDGET,
    DAGEdge,
    DAGNode,
    GlyphDAG,
    expand_node,
    run_dag_trace,
    validate_dag,
)
from .operators import embed, project_slots
from .physics_verifier import (
    MizanBarrier,
    evaluate_triad_physics,
    margin_report,
)
from .proposer import (
    DeterministicReflexProposer,
    PlanProposer,
    verify_and_select,
)
from .radical_grammar import (
    STOCK_MAX,
    STOCK_MIN,
    TRIAD_KEYS,
    WAZN,
    Holon,
    Triad,
    clamp_stock,
)
from .telemetry import (
    ChannelConfig,
    TelemetryBridge,
    map_to_stock,
    stock_to_channel,
)

__version__ = "0.2.0"


def __getattr__(name: str):
    if name in _COMPILER_NAMES:
        from . import compiler

        value = getattr(compiler, name)
        globals()[name] = value
        return value
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


def __dir__():
    return sorted(set(globals()) | set(__all__))


__all__ = [
    "BUILTIN_DAGS",
    "COUPLING_BUDGET",
    "ChannelConfig",
    "CompileError",
    "CompiledTopology",
    "DAGEdge",
    "DAGNode",
    "DeterministicReflexProposer",
    "GlyphDAG",
    "Holon",
    "MizanBarrier",
    "PlanProposer",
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
