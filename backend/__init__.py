"""URP cyber-harness backend package."""

from .basins import BASINS, BASIN_COUNT, SOLFEGGIO
from .consensus import ConsensusFrame, build_barrier, proposal_points, solve as solve_consensus
from .filter import PersonalHolographicFilter, ZOOM_LEVELS, ZoomProfile
from .harness import TORCH_AVAILABLE, URPHarness, harness_backend
from .hso import (
    AffineBarrier,
    ControlBarrierTelemetry,
    EllipsoidBarrier,
    EthologicalParams,
    FractalDependencyGraph,
    HolographicStateObject,
    TopologicalRoot,
)
from .pipeline import URPPipeline, basin_distribution, phase_state, priority_weights
from .render import render_all, render_bindings
from .safety import SafetyDecision, UnionBarrier

__all__ = [
    "AffineBarrier",
    "BASINS",
    "BASIN_COUNT",
    "ConsensusFrame",
    "ControlBarrierTelemetry",
    "EllipsoidBarrier",
    "EthologicalParams",
    "FractalDependencyGraph",
    "HolographicStateObject",
    "PersonalHolographicFilter",
    "SOLFEGGIO",
    "SafetyDecision",
    "TORCH_AVAILABLE",
    "TopologicalRoot",
    "URPHarness",
    "URPPipeline",
    "UnionBarrier",
    "ZoomProfile",
    "ZOOM_LEVELS",
    "basin_distribution",
    "build_barrier",
    "harness_backend",
    "phase_state",
    "priority_weights",
    "proposal_points",
    "render_all",
    "render_bindings",
    "solve_consensus",
]

__version__ = "2.0.0"

# v2 surface (spec section 1).  Imported lazily-safe: every module here is
# stdlib/NumPy-only apart from ``cyber_harness`` and ``latent_extractor``,
# which degrade gracefully when torch or httpx are missing.
from .cyber_harness import (  # noqa: E402
    TORCH_AVAILABLE as CYBER_TORCH_AVAILABLE,
    build_harness,
    cyber_backend,
    synthetic_residual,
)
from .dynamics import simulate as simulate_dynamics, tipping_report  # noqa: E402
from .graph_metrics import latent_contribution, scenario_metrics  # noqa: E402
from .hso_packet import (  # noqa: E402
    PROTOCOL as HSO_PROTOCOL,
    build_packet,
    verify_chain,
)
from .jacobian import (  # noqa: E402
    bifurcation_scan,
    input_jacobian,
    stability_report,
)
from .latent_extractor import (  # noqa: E402
    extract_hypergraph_sync,
    synthetic_hypergraph,
)
from .octave_topology import (  # noqa: E402
    BASINS as OCTAVE_BASINS,
    SCENARIO_KEYS,
    SCENARIOS,
    get_scenario,
)
from .state_engine import evaluate_state, search_mizan  # noqa: E402

__all__ += [
    "CYBER_TORCH_AVAILABLE",
    "HSO_PROTOCOL",
    "OCTAVE_BASINS",
    "SCENARIO_KEYS",
    "SCENARIOS",
    "bifurcation_scan",
    "build_harness",
    "build_packet",
    "cyber_backend",
    "evaluate_state",
    "extract_hypergraph_sync",
    "get_scenario",
    "input_jacobian",
    "latent_contribution",
    "scenario_metrics",
    "search_mizan",
    "simulate_dynamics",
    "stability_report",
    "synthetic_hypergraph",
    "synthetic_residual",
    "tipping_report",
    "verify_chain",
]
