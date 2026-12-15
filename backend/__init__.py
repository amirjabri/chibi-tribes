"""URP cyber-harness backend package.

Importing ``backend`` is cheap: the v1/v2 modules live under ``backend.legacy``
and every name exported here is resolved lazily, so importing the ``glyphlang``
kernel does not execute the legacy stack. ``glyphlang`` is the library;
``backend.legacy`` is the historical URP surface kept for ``/legacy`` and the
compatibility API.
"""

from __future__ import annotations

import importlib
from typing import Dict, Tuple

# Single source: the kernel owns the version; the harness re-exports it.
from glyphlang import __version__  # noqa: E402

# name -> (module, attribute): the v1/v2 surface, resolved on first access.
_LAZY: Dict[str, Tuple[str, str]] = {
    "AffineBarrier": (".legacy.hso", "AffineBarrier"),
    "BASINS": (".legacy.basins", "BASINS"),
    "BASIN_COUNT": (".legacy.basins", "BASIN_COUNT"),
    "CYBER_TORCH_AVAILABLE": (".legacy.cyber_harness", "TORCH_AVAILABLE"),
    "ConsensusFrame": (".legacy.consensus", "ConsensusFrame"),
    "ControlBarrierTelemetry": (".legacy.hso", "ControlBarrierTelemetry"),
    "EllipsoidBarrier": (".legacy.hso", "EllipsoidBarrier"),
    "EthologicalParams": (".legacy.hso", "EthologicalParams"),
    "FractalDependencyGraph": (".legacy.hso", "FractalDependencyGraph"),
    "HSO_PROTOCOL": (".legacy.hso_packet", "PROTOCOL"),
    "HolographicStateObject": (".legacy.hso", "HolographicStateObject"),
    "OCTAVE_BASINS": (".legacy.octave_topology", "BASINS"),
    "PersonalHolographicFilter": (".legacy.filter", "PersonalHolographicFilter"),
    "SCENARIO_KEYS": (".legacy.octave_topology", "SCENARIO_KEYS"),
    "SCENARIOS": (".legacy.octave_topology", "SCENARIOS"),
    "SOLFEGGIO": (".legacy.basins", "SOLFEGGIO"),
    "SafetyDecision": (".safety", "SafetyDecision"),
    "TORCH_AVAILABLE": (".legacy.harness", "TORCH_AVAILABLE"),
    "TopologicalRoot": (".legacy.hso", "TopologicalRoot"),
    "URPHarness": (".legacy.harness", "URPHarness"),
    "URPPipeline": (".legacy.pipeline", "URPPipeline"),
    "UnionBarrier": (".safety", "UnionBarrier"),
    "ZoomProfile": (".legacy.filter", "ZoomProfile"),
    "ZOOM_LEVELS": (".legacy.filter", "ZOOM_LEVELS"),
    "basin_distribution": (".legacy.pipeline", "basin_distribution"),
    "bifurcation_scan": (".legacy.jacobian", "bifurcation_scan"),
    "build_barrier": (".legacy.consensus", "build_barrier"),
    "build_harness": (".legacy.cyber_harness", "build_harness"),
    "build_packet": (".legacy.hso_packet", "build_packet"),
    "cyber_backend": (".legacy.cyber_harness", "cyber_backend"),
    "evaluate_state": (".legacy.state_engine", "evaluate_state"),
    "extract_hypergraph_sync": (".legacy.latent_extractor", "extract_hypergraph_sync"),
    "get_scenario": (".legacy.octave_topology", "get_scenario"),
    "harness_backend": (".legacy.harness", "harness_backend"),
    "input_jacobian": (".legacy.jacobian", "input_jacobian"),
    "latent_contribution": (".legacy.graph_metrics", "latent_contribution"),
    "phase_state": (".legacy.pipeline", "phase_state"),
    "priority_weights": (".legacy.pipeline", "priority_weights"),
    "proposal_points": (".legacy.consensus", "proposal_points"),
    "render_all": (".legacy.render", "render_all"),
    "render_bindings": (".legacy.render", "render_bindings"),
    "scenario_metrics": (".legacy.graph_metrics", "scenario_metrics"),
    "search_mizan": (".legacy.state_engine", "search_mizan"),
    "simulate_dynamics": (".legacy.dynamics", "simulate"),
    "solve_consensus": (".legacy.consensus", "solve"),
    "stability_report": (".legacy.jacobian", "stability_report"),
    "synthetic_hypergraph": (".legacy.latent_extractor", "synthetic_hypergraph"),
    "synthetic_residual": (".legacy.cyber_harness", "synthetic_residual"),
    "tipping_report": (".legacy.dynamics", "tipping_report"),
    "verify_chain": (".legacy.hso_packet", "verify_chain"),
}

__all__ = sorted(_LAZY)


def __getattr__(name: str):
    try:
        module_name, attribute = _LAZY[name]
    except KeyError:
        raise AttributeError("module %r has no attribute %r" % (__name__, name)) from None
    value = getattr(importlib.import_module(module_name, __name__), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
