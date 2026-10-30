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

__version__ = "1.1.0"
