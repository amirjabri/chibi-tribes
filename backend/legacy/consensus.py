"""Nonlinear coupling solver for the Mīzān consensus basin.

The dashboard shows two paths between stakeholder proposals:

* a straight **linear compromise** (coordinate-wise concession); and
* two **nonlinear coupling trajectories** that flow toward a shared consensus
  target under trust-weighted attraction and barrier repulsion.

Because the safe set is a union of lobes, the straight path can cross the gap
even when both proposals are safe.  The coupling trajectories are projected
onto the safe set at every step, so they remain inside ``h >= 0``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

import numpy as np

from .hso import EllipsoidBarrier
from ..safety import UnionBarrier

LOBE_CENTERS: Tuple[Tuple[float, float], ...] = ((0.30, 0.55), (0.70, 0.55))
CONSENSUS_TARGET: Tuple[float, float] = (0.50, 0.55)

#: Integrator settings shared with the JavaScript mirror.
K_PULL = 1.20
K_COUPLING = 0.60
K_COUPLING_TRUST = 3.00
DT = 0.02
MAX_STEPS = 400
TOL = 2.0e-3
PROJECT_MARGIN = 0.01
REPULSION_MARGIN = 0.02
REPULSION_GAIN = 4.0


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def lobe_radii(u3: float) -> Tuple[float, float]:
    """Consensus-basin aperture grows with coupling/trust ``u3``."""
    u3 = clamp01(u3)
    return 0.18 + 0.08 * u3, 0.16 + 0.08 * u3


def build_barrier(u3: float) -> UnionBarrier:
    radii = lobe_radii(u3)
    return UnionBarrier(
        name="mizan_union",
        lobes=[
            EllipsoidBarrier(f"mizan_lobe_{index}", center, radii)
            for index, center in enumerate(LOBE_CENTERS)
        ],
    )


def proposal_points(
    u1: float, u2: float, u3: float
) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """Map sliders to two stakeholder proposals above the consensus overlap."""
    u1, u2, u3 = clamp01(u1), clamp01(u2), clamp01(u3)
    y = 0.64 + 0.10 * u3
    proposal_a = (0.22 + 0.16 * u1, y)
    proposal_b = (0.78 - 0.16 * u2, y)
    return proposal_a, proposal_b


def _points(points: List[np.ndarray]) -> List[List[float]]:
    return [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in points]


def _line_samples(
    barrier: UnionBarrier, a: np.ndarray, b: np.ndarray, count: int = 61
) -> Tuple[List[np.ndarray], List[float]]:
    points = [a + (b - a) * (i / (count - 1)) for i in range(count)]
    return points, [float(barrier.h(p)) for p in points]


def _path_min_h(
    barrier: UnionBarrier, points: List[np.ndarray], per_segment: int = 4
) -> float:
    minimum = float("inf")
    for start, end in zip(points, points[1:]):
        for t in np.linspace(0.0, 1.0, per_segment, endpoint=False):
            minimum = min(minimum, float(barrier.h(start + (end - start) * t)))
    if points:
        minimum = min(minimum, float(barrier.h(points[-1])))
    return minimum


@dataclass
class ConsensusFrame:
    proposals: dict
    consensus: List[float]
    target: List[float]
    target_safe: bool
    converged: bool
    iterations: int
    coupling: float
    linear_points: List[List[float]]
    linear_h: List[float]
    linear_min_h: float
    linear_violations: List[List[float]]
    trajectory_a: List[List[float]]
    trajectory_b: List[List[float]]
    nonlinear_min_h: float
    consensus_h: float
    consensus_distance: float

    def to_dict(self) -> dict:
        return {
            "proposals": self.proposals,
            "consensus": self.consensus,
            "target": self.target,
            "target_safe": bool(self.target_safe),
            "converged": bool(self.converged),
            "iterations": int(self.iterations),
            "coupling": round(float(self.coupling), 6),
            "linear": {
                "points": self.linear_points,
                "h": [round(float(v), 6) for v in self.linear_h],
                "min_h": round(float(self.linear_min_h), 6),
                "violations": self.linear_violations,
            },
            "nonlinear": {
                "A": self.trajectory_a,
                "B": self.trajectory_b,
                "min_h": round(float(self.nonlinear_min_h), 6),
            },
            "consensus_h": round(float(self.consensus_h), 6),
            "consensus_distance": round(float(self.consensus_distance), 6),
        }


def solve(
    u1: float,
    u2: float,
    u3: float,
    steps: int = MAX_STEPS,
) -> ConsensusFrame:
    """Integrate both stakeholders toward the consensus target."""
    u1, u2, u3 = clamp01(u1), clamp01(u2), clamp01(u3)
    barrier = build_barrier(u3)
    proposal_a, proposal_b = proposal_points(u1, u2, u3)
    target = np.asarray(CONSENSUS_TARGET, dtype=np.float64)
    a = np.asarray(proposal_a, dtype=np.float64)
    b = np.asarray(proposal_b, dtype=np.float64)
    coupling = K_COUPLING + K_COUPLING_TRUST * u3

    linear_points, linear_h = _line_samples(barrier, a, b)
    linear_violations = _points(
        [point for point, value in zip(linear_points, linear_h) if value < 0.0]
    )
    linear_min_h = float(min(linear_h))

    def derivative(p: np.ndarray, q: np.ndarray) -> np.ndarray:
        pull = K_PULL * (target - p)
        couple = coupling * (q - p)
        repulsion = np.asarray(
            barrier.repulsion(p, margin=REPULSION_MARGIN, gain=REPULSION_GAIN),
            dtype=np.float64,
        )
        return pull + couple + repulsion

    trajectory_a: List[np.ndarray] = [a.copy()]
    trajectory_b: List[np.ndarray] = [b.copy()]
    converged = False
    iterations = 0

    for iteration in range(int(steps)):
        k1a = derivative(a, b)
        k1b = derivative(b, a)
        k2a = derivative(a + 0.5 * DT * k1a, b + 0.5 * DT * k1b)
        k2b = derivative(b + 0.5 * DT * k1b, a + 0.5 * DT * k1a)
        k3a = derivative(a + 0.5 * DT * k2a, b + 0.5 * DT * k2b)
        k3b = derivative(b + 0.5 * DT * k2b, a + 0.5 * DT * k2a)
        k4a = derivative(a + DT * k3a, b + DT * k3b)
        k4b = derivative(b + DT * k3b, a + DT * k3a)

        a_next = a + DT / 6.0 * (k1a + 2.0 * k2a + 2.0 * k3a + k4a)
        b_next = b + DT / 6.0 * (k1b + 2.0 * k2b + 2.0 * k3b + k4b)
        a = np.asarray(barrier.project(a_next, PROJECT_MARGIN).after)
        b = np.asarray(barrier.project(b_next, PROJECT_MARGIN).after)
        iterations = iteration + 1

        close = (
            float(np.linalg.norm(a - target)) < TOL
            and float(np.linalg.norm(b - target)) < TOL
            and float(np.linalg.norm(a - b)) < 2.0 * TOL
        )
        if iteration % 4 == 0 or close:
            trajectory_a.append(a.copy())
            trajectory_b.append(b.copy())
        if close:
            converged = True
            break

    midpoint = 0.5 * (a + b)
    nonlinear_min_h = min(
        _path_min_h(barrier, trajectory_a),
        _path_min_h(barrier, trajectory_b),
    )
    return ConsensusFrame(
        proposals={
            "A": [round(float(v), 6) for v in proposal_a],
            "B": [round(float(v), 6) for v in proposal_b],
            "h_A": round(float(barrier.h(proposal_a)), 6),
            "h_B": round(float(barrier.h(proposal_b)), 6),
        },
        consensus=[round(float(v), 6) for v in midpoint],
        target=[float(v) for v in CONSENSUS_TARGET],
        target_safe=bool(barrier.h(CONSENSUS_TARGET) >= 0.0),
        converged=converged,
        iterations=iterations,
        coupling=coupling,
        linear_points=_points(linear_points),
        linear_h=linear_h,
        linear_min_h=linear_min_h,
        linear_violations=linear_violations,
        trajectory_a=_points(trajectory_a),
        trajectory_b=_points(trajectory_b),
        nonlinear_min_h=nonlinear_min_h,
        consensus_h=float(barrier.h(midpoint)),
        consensus_distance=float(np.linalg.norm(midpoint - target)),
    )

