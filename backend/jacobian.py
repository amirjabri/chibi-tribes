"""State-space Jacobian, eigen-analysis and bifurcation scans.

The coupled node/edge ODE in :mod:`backend.dynamics` is non-linear and includes
hysteretic tipping latches, so there is no useful closed-form Jacobian.  This
module differentiates the shipped ``derivatives`` function numerically with
central differences and reports what control theory actually needs:

``spectral_radius``
    Largest eigenvalue magnitude.  ``< 1`` means the operating point is a
    stable fixed point of the discretised flow; ``>= 1`` means perturbations
    grow (a fold / tipping onset).
``damping``
    ``-Re(lambda_max) / |lambda_max|``; near 0 signals critical slowing down.
``timescale_years``
    ``1 / |ln|lambda_max||`` -- how long a perturbation takes to decay by 1/e.
``bifurcation_scan``
    Sweep ``u2`` and report the first value where the radius crosses 1.

Everything is deterministic and dependency-light (NumPy only), so the same code
serves the FastAPI route, the CLI and the tests.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .dynamics import (
    build_latches,
    derivatives,
    effective_targets,
    initial_state,
    split_state,
)
from .octave_topology import Scenario, get_scenario
from .state_engine import clamp

#: Default relative/absolute perturbation for the central difference.
DEFAULT_EPSILON = 1e-4
#: A spectral radius this close to 1 counts as "at the edge of stability".
STABILITY_MARGIN = 1e-3


def state_order(scenario: Scenario) -> List[str]:
    """Canonical ordering of the joint state vector (nodes first, then edges)."""
    order = [f"node:{node.id}" for node in scenario.nodes]
    order.extend(f"edge:{edge.id}" for edge in scenario.edges)
    return order


def vectorize(state: Dict[str, float], order: Sequence[str]) -> np.ndarray:
    """Flatten a state dict into a float64 vector following ``order``."""
    return np.asarray([float(state.get(key, 0.0)) for key in order], dtype=np.float64)


def unvectorize(vector: Sequence[float], order: Sequence[str]) -> Dict[str, float]:
    """Rebuild a state dict from a flat vector."""
    return {
        key: float(clamp(vector[i], 0.0, 100.0))
        for i, key in enumerate(order)
    }


def jacobian(
    scenario: Scenario,
    state: Dict[str, float],
    u1: float,
    u2: float,
    u3: float,
    latches: Optional[Dict[str, object]] = None,
    epsilon: float = DEFAULT_EPSILON,
) -> np.ndarray:
    """Central-difference Jacobian ``d(derivatives)/d(state)``.

    ``epsilon`` is applied as an absolute perturbation in gauge units; it is
    clamped so a perturbation never leaves the physical 0..100 box (the
    derivative there is one-sided but still finite).
    """
    if latches is None:
        latches = build_latches(scenario)
    order = state_order(scenario)
    base = vectorize(state, order)
    size = len(order)
    step = max(float(epsilon), 1e-6)
    matrix = np.zeros((size, size), dtype=np.float64)
    for column, key in enumerate(order):
        plus = dict(state)
        minus = dict(state)
        plus[key] = float(clamp(base[column] + step, 0.0, 100.0))
        minus[key] = float(clamp(base[column] - step, 0.0, 100.0))
        span = plus[key] - minus[key]
        if abs(span) < 1e-12:
            continue
        f_plus = derivatives(scenario, plus, u1, u2, u3, latches)
        f_minus = derivatives(scenario, minus, u1, u2, u3, latches)
        for row, target in enumerate(order):
            matrix[row, column] = (f_plus[target] - f_minus[target]) / span
    return matrix


def eigen_analysis(matrix: np.ndarray) -> Dict[str, object]:
    """Eigenvalues, spectral radius, damping ratio and dominant mode."""
    values = np.linalg.eigvals(np.asarray(matrix, dtype=np.float64))
    magnitudes = np.abs(values)
    if magnitudes.size == 0:
        return {
            "eigenvalues": [],
            "spectral_radius": 0.0,
            "stable": True,
            "damping": 1.0,
            "dominant_index": 0,
            "oscillatory": False,
            "timescale_years": None,
        }
    # Continuous-time criterion: a fixed point is stable when *every* eigenvalue
    # has a negative real part.  The delay-line modes sit at -1/lag (e.g. -2.0),
    # so a spectral radius above 1 is perfectly healthy here; judging stability
    # by |lambda| < 1 would be the discrete-time criterion and is wrong for this
    # ODE.  The "dominant" mode is therefore the one with the largest real part.
    index = int(np.argmax(values.real))
    dominant = complex(values[index])
    max_real = float(dominant.real)
    radius = float(max(magnitudes))
    magnitude = float(abs(dominant))
    damping = 0.0 if magnitude < 1e-12 else float(-dominant.real / magnitude)
    if abs(max_real) < 1e-12:
        timescale = None
    else:
        timescale = float(1.0 / abs(max_real))
    ordered = sorted(
        (
            {
                "real": round(float(z.real), 6),
                "imag": round(float(z.imag), 6),
                "magnitude": round(float(abs(z)), 6),
            }
            for z in values
        ),
        key=lambda item: item["real"],
        reverse=True,
    )
    return {
        "eigenvalues": ordered,
        "spectral_radius": round(radius, 6),
        "max_real": round(max_real, 6),
        "stable": bool(max_real < -STABILITY_MARGIN),
        "marginal": bool(abs(max_real) <= STABILITY_MARGIN),
        "damping": round(damping, 6),
        "dominant_index": index,
        "dominant_eigenvalue": {
            "real": round(dominant.real, 6),
            "imag": round(dominant.imag, 6),
        },
        "oscillatory": bool(abs(dominant.imag) > 1e-6),
        "timescale_years": None if timescale is None else round(timescale, 4),
        "dimension": int(magnitudes.size),
    }


def stability_report(
    scenario: Scenario,
    u1: float = 62.0,
    u2: float = 55.0,
    u3: float = 48.0,
    state: Optional[Dict[str, float]] = None,
    epsilon: float = DEFAULT_EPSILON,
) -> dict:
    """Full Jacobian + eigen-analysis at one operating point."""
    seed = dict(state) if state else initial_state(scenario)
    latches = build_latches(scenario)
    matrix = jacobian(scenario, seed, u1, u2, u3, latches, epsilon)
    analysis = eigen_analysis(matrix)
    _, delays = split_state(scenario, seed)
    targets = effective_targets(scenario, u1, u2, u3, delays, latches)
    return {
        "scenario": scenario.key,
        "title": scenario.title,
        "inputs": {
            "u1": round(float(u1), 4),
            "u2": round(float(u2), 4),
            "u3": round(float(u3), 4),
        },
        "epsilon": float(epsilon),
        "order": state_order(scenario),
        "dimension": len(state_order(scenario)),
        "matrix": [[round(float(v), 6) for v in row] for row in matrix],
        "analysis": analysis,
        "stable": bool(analysis["stable"]),
        "marginal": bool(analysis.get("marginal", False)),
        "spectral_radius": analysis["spectral_radius"],
        "max_real": analysis.get("max_real"),
        "damping": analysis["damping"],
        "oscillatory": analysis["oscillatory"],
        "state": {key: round(float(v), 4) for key, v in seed.items()},
        "targets": {key: round(float(v), 4) for key, v in targets.items()},
        "latches": [
            latches[edge.id].to_dict()
            for edge in scenario.edges
            if edge.id in latches
        ],
    }


def input_jacobian(
    scenario: Scenario,
    u1: float = 62.0,
    u2: float = 55.0,
    u3: float = 48.0,
    epsilon: float = 1e-3,
    state: Optional[Dict[str, float]] = None,
) -> dict:
    """``d(steady-state target)/d(u1,u2,u3)`` for every macro node.

    This is the *input* Jacobian: how far each node's equilibrium moves when a
    slider moves by one percentage point.  It feeds the sensitivity compass.
    """
    seed = dict(state) if state else initial_state(scenario)
    _, delays = split_state(scenario, seed)
    latches = build_latches(scenario)
    step = max(float(epsilon), 1e-6)
    base = effective_targets(scenario, u1, u2, u3, delays, latches)
    rows: List[dict] = []
    for node in scenario.nodes:
        row: Dict[str, float] = {}
        for name, delta in (
            ("u1", (step, 0.0, 0.0)),
            ("u2", (0.0, step, 0.0)),
            ("u3", (0.0, 0.0, step)),
        ):
            plus = (
                clamp(u1 + delta[0], 0.0, 100.0),
                clamp(u2 + delta[1], 0.0, 100.0),
                clamp(u3 + delta[2], 0.0, 100.0),
            )
            minus = (
                clamp(u1 - delta[0], 0.0, 100.0),
                clamp(u2 - delta[1], 0.0, 100.0),
                clamp(u3 - delta[2], 0.0, 100.0),
            )
            plus_value = effective_targets(
                scenario, plus[0], plus[1], plus[2], delays, latches
            )[node.id]
            minus_value = effective_targets(
                scenario, minus[0], minus[1], minus[2], delays, latches
            )[node.id]
            span = (plus[0] - minus[0]) + (plus[1] - minus[1]) + (plus[2] - minus[2])
            row[name] = (
                round((plus_value - minus_value) / span, 6)
                if abs(span) > 1e-12
                else 0.0
            )
        rows.append(
            {
                "node": node.id,
                "label": node.label,
                "owner": node.owner,
                "target": round(float(base[node.id]), 4),
                "d_u1": row["u1"],
                "d_u2": row["u2"],
                "d_u3": row["u3"],
                "dominant_axis": max(row, key=lambda key: abs(row[key])),
            }
        )
    return {
        "scenario": scenario.key,
        "inputs": {
            "u1": round(float(u1), 4),
            "u2": round(float(u2), 4),
            "u3": round(float(u3), 4),
        },
        "nodes": rows,
    }


def bifurcation_scan(
    scenario: Scenario,
    u1: float = 62.0,
    u3: float = 48.0,
    u2_values: Optional[Sequence[float]] = None,
    epsilon: float = DEFAULT_EPSILON,
) -> dict:
    """Sweep ``u2`` and locate the first unstable spectral radius."""
    values = list(u2_values) if u2_values is not None else [i * 5.0 for i in range(21)]
    rows: List[dict] = []
    onset: Optional[float] = None
    for u2 in values:
        state = initial_state(scenario)
        latches = build_latches(scenario)
        analysis = eigen_analysis(
            jacobian(scenario, state, u1, float(u2), u3, latches, epsilon)
        )
        rows.append(
            {
                "u2": round(float(u2), 3),
                "spectral_radius": analysis["spectral_radius"],
                "stable": analysis["stable"],
                "damping": analysis["damping"],
                "oscillatory": analysis["oscillatory"],
            }
        )
        if onset is None and not analysis["stable"]:
            onset = round(float(u2), 3)
    return {
        "scenario": scenario.key,
        "u1": round(float(u1), 3),
        "u3": round(float(u3), 3),
        "epsilon": float(epsilon),
        "scan": rows,
        "onset_u2": onset,
        "count": len(rows),
        "method": "central-difference Jacobian + eigen-analysis",
    }


def demo() -> dict:
    """Compact self-test used by ``python -m backend.jacobian``."""
    scenario = get_scenario("watershed")
    report = stability_report(scenario, 70.0, 30.0, 75.0)
    scan = bifurcation_scan(scenario, 70.0, 75.0, [0.0, 20.0, 40.0, 60.0, 80.0])
    return {
        "scenario": scenario.key,
        "dimension": report["dimension"],
        "spectral_radius": report["spectral_radius"],
        "stable": report["stable"],
        "oscillatory": report["oscillatory"],
        "onset_u2": scan["onset_u2"],
    }


__all__ = [
    "DEFAULT_EPSILON",
    "STABILITY_MARGIN",
    "bifurcation_scan",
    "demo",
    "eigen_analysis",
    "input_jacobian",
    "jacobian",
    "stability_report",
    "state_order",
    "unvectorize",
    "vectorize",
]


if __name__ == "__main__":
    import json

    print(json.dumps(demo(), indent=2))
