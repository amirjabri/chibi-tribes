"""Closed-form URP v2 state engine (0-100 control scale).

This module owns every scalar the dashboard displays.  It is deliberately
dependency-free (standard library only) and is mirrored line-for-line by
``frontend/app.js`` so the standalone canvas and the FastAPI backend produce
identical numbers.

Mathematics (spec sections 3 and 6)
-----------------------------------
``S      = u1 * u3 / 100``
``X_eng  = clamp(28 + .35u1 + .42u2 + .42S - .35 max(0, u2-55), 15, 99)``
``Y_eco  = clamp(22 + .52u1 + .45S - .72u2, 5, 99)``
``h(x)   = min((X-78)/22, (Y-75)/25)``
``kappa  = clamp((h+0.5)/1.2, 0.1, 1.0)``

Routing precedence is explicit and unit-tested: a violated barrier always routes
to Node 7 (Al-Ihsan / friction) *before* the Mizan condition can fire.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .octave_topology import BASINS, OCTAVE_SIZE, ScenarioNode, get_basin

X_MIN, X_MAX = 15.0, 99.0
Y_MIN, Y_MAX = 5.0, 99.0
MIZAN_X, MIZAN_X_SPAN = 78.0, 22.0
MIZAN_Y, MIZAN_Y_SPAN = 75.0, 25.0
KAPPA_MIN, KAPPA_MAX = 0.1, 1.0

#: Extraction above this percentage sharpens the owning node into a warning glyph.
EXTRACTION_SPIKE_U2 = 45.0
#: Any node whose gauge value falls below this threshold sharpens as well.
COLLAPSE_SPIKE_VALUE = 60.0

#: Mizan outcome conditions (spec section 2B).
MIZAN_U1_MIN = 70.0
MIZAN_U3_MIN = 70.0
MIZAN_U2_MAX = 35.0

#: Default softmax aperture shared with ``hso_packet`` and the dashboard.
DEFAULT_TAU = 0.09

#: Margin the auto-find search treats as "comfortably safe" (h is dimensionless).
MARGIN_TARGET = 0.20

NODE_AL_IHSAN = 7
NODE_AL_MIZAN = 4


def clamp(value: float, low: float, high: float) -> float:
    """Clamp ``value`` into ``[low, high]``; NaN collapses to ``low``."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return float(low)
    if math.isnan(v):
        return float(low)
    return float(low) if v < low else float(high) if v > high else v


def clamp100(value: float) -> float:
    return clamp(value, 0.0, 100.0)


# ---------------------------------------------------------------------------
# Scalar model
# ---------------------------------------------------------------------------


def synergy_coupling(u1: float, u3: float) -> float:
    """``S = u1 * u3 / 100`` - the non-linear bridge term."""
    return clamp100(u1) * clamp100(u3) / 100.0


def engineering_score(u1: float, u2: float, u3: float) -> float:
    """``X_eng`` - Person B's engineering metric."""
    u1, u2 = clamp100(u1), clamp100(u2)
    s = synergy_coupling(u1, u3)
    raw = 28.0 + 0.35 * u1 + 0.42 * u2 + 0.42 * s - 0.35 * max(0.0, u2 - 55.0)
    return clamp(raw, X_MIN, X_MAX)


def ecological_score(u1: float, u2: float, u3: float) -> float:
    """``Y_eco`` - Person A's ecological/community metric."""
    u1, u2 = clamp100(u1), clamp100(u2)
    s = synergy_coupling(u1, u3)
    raw = 22.0 + 0.52 * u1 + 0.45 * s - 0.72 * u2
    return clamp(raw, Y_MIN, Y_MAX)


def barrier_margins(x: float, y: float) -> Tuple[float, float]:
    """Normalised margins for the two half-planes of the barrier."""
    return ((float(x) - MIZAN_X) / MIZAN_X_SPAN, (float(y) - MIZAN_Y) / MIZAN_Y_SPAN)


def barrier_h(x: float, y: float) -> float:
    """``h(x) = min((X-78)/22, (Y-75)/25)``; ``h >= 0`` means inside Mizan."""
    mx, my = barrier_margins(x, y)
    return min(mx, my)


def kindchenschema_kappa(h: float) -> float:
    """Map the barrier margin to the neotenic roundness coefficient."""
    return clamp((float(h) + 0.5) / 1.2, KAPPA_MIN, KAPPA_MAX)


def octave_logits(u1: float, u2: float, u3: float) -> Tuple[float, ...]:
    """Deterministic 8-way logits driven by the three controls.

    Node 7 (friction) rises with extraction, Node 4 (order) rises with the
    synergy bridge, Node 1/6 (latent/gestation) with retention.  The values are
    on a 0..~1.5 scale and are L2-normalised before the temperature division,
    exactly as in the v1 harness.
    """
    u1, u2, u3 = clamp100(u1), clamp100(u2), clamp100(u3)
    s = synergy_coupling(u1, u3)
    x = engineering_score(u1, u2, u3)
    y = ecological_score(u1, u2, u3)
    h = barrier_h(x, y)
    return (
        0.30 + 0.60 * (1.0 - u2 / 100.0),                 # 1 Al-Ghayb
        0.35 + 0.55 * (u2 / 100.0),                       # 2 Al-Khalq
        0.30 + 0.70 * (1.0 - abs(u1 - u3) / 100.0),       # 3 Al-Wahy
        0.30 + 0.90 * (s / 100.0),                        # 4 Al-Mizan
        0.35 + 0.65 * (u1 / 100.0),                       # 5 Al-Nur
        0.35 + 0.55 * ((u1 + u3) / 200.0),                # 6 Al-Rahmah
        0.30 + 0.95 * (u2 / 100.0) - 0.35 * (s / 100.0),  # 7 Al-Ihsan
        0.35 + 0.50 * max(0.0, -h),                       # 8 Al-Ma'ad
    )


def softmax(values: Sequence[float], tau: float = DEFAULT_TAU) -> Tuple[float, ...]:
    """Numerically stable softmax with a positive aperture ``tau``."""
    t = max(1e-4, float(tau))
    shifted = [float(v) / t for v in values]
    peak = max(shifted)
    exps = [math.exp(v - peak) for v in shifted]
    total = sum(exps) or 1.0
    return tuple(v / total for v in exps)


def octave_field(
    u1: float, u2: float, u3: float, tau: float = DEFAULT_TAU
) -> Tuple[float, ...]:
    """Probability distribution across the eight macro-basins."""
    logits = octave_logits(u1, u2, u3)
    norm = math.sqrt(sum(v * v for v in logits)) or 1.0
    return softmax([v / norm for v in logits], tau)


def entropy(probabilities: Sequence[float]) -> float:
    return -sum(p * math.log(p + 1e-12) for p in probabilities if p > 0.0)


def carrier_hz(probabilities: Sequence[float]) -> float:
    return sum(p * BASINS[i].solfeggio_hz for i, p in enumerate(probabilities))


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def route_basin(
    u1: float, u2: float, u3: float, probabilities: Optional[Sequence[float]] = None
) -> Tuple[int, str]:
    """Return ``(node_index, reason)`` under the spec's explicit precedence.

    1. ``h(x) < 0``               -> Node 7 (Al-Ihsan / friction)
    2. ``u1>=70, u3>=70, u2<=35`` -> Node 4 (Al-Mizan / order)
    3. otherwise                  -> argmax of the octave field
    """
    u1, u2, u3 = clamp100(u1), clamp100(u2), clamp100(u3)
    x = engineering_score(u1, u2, u3)
    y = ecological_score(u1, u2, u3)
    if barrier_h(x, y) < 0.0:
        return NODE_AL_IHSAN, "barrier_violation"
    if u1 >= MIZAN_U1_MIN and u3 >= MIZAN_U3_MIN and u2 <= MIZAN_U2_MAX:
        return NODE_AL_MIZAN, "mizan_condition"
    probs = tuple(probabilities) if probabilities is not None else octave_field(u1, u2, u3)
    index = max(range(len(probs)), key=lambda i: probs[i]) + 1
    return index, "argmax"


@dataclass(frozen=True)
class StateVector:
    """Complete scalar state for one ``(u1, u2, u3)`` operating point."""

    u1: float
    u2: float
    u3: float
    synergy: float
    x_eng: float
    y_eco: float
    cbf_hx: float
    margin_x: float
    margin_y: float
    kappa: float
    safe: bool
    routed_node: int
    routed_basin: str
    routed_trigram: str
    routed_color: str
    routing_reason: str
    probabilities: Tuple[float, ...]
    entropy: float
    carrier_hz: float

    def to_dict(self) -> dict:
        return {
            "inputs": {
                "u1": round(self.u1, 4),
                "u2": round(self.u2, 4),
                "u3": round(self.u3, 4),
            },
            "synergy": round(self.synergy, 6),
            "x_eng": round(self.x_eng, 4),
            "y_eco": round(self.y_eco, 4),
            "cbf_hx": round(self.cbf_hx, 6),
            "margin_x": round(self.margin_x, 6),
            "margin_y": round(self.margin_y, 6),
            "kappa": round(self.kappa, 6),
            "safe": bool(self.safe),
            "routed_node": self.routed_node,
            "routed_basin": self.routed_basin,
            "routed_trigram": self.routed_trigram,
            "routed_color": self.routed_color,
            "routing_reason": self.routing_reason,
            "probabilities": [round(p, 6) for p in self.probabilities],
            "entropy": round(self.entropy, 6),
            "carrier_hz": round(self.carrier_hz, 3),
        }


def evaluate_state(
    u1: float, u2: float, u3: float, tau: float = DEFAULT_TAU
) -> StateVector:
    """Evaluate every scalar the dashboard needs for one operating point."""
    u1, u2, u3 = clamp100(u1), clamp100(u2), clamp100(u3)
    s = synergy_coupling(u1, u3)
    x = engineering_score(u1, u2, u3)
    y = ecological_score(u1, u2, u3)
    mx, my = barrier_margins(x, y)
    h = min(mx, my)
    probs = octave_field(u1, u2, u3, tau)
    node, reason = route_basin(u1, u2, u3, probs)
    basin = get_basin(node)
    return StateVector(
        u1=u1, u2=u2, u3=u3,
        synergy=s,
        x_eng=x, y_eco=y,
        cbf_hx=h, margin_x=mx, margin_y=my,
        kappa=kindchenschema_kappa(h),
        safe=h >= 0.0,
        routed_node=node,
        routed_basin=basin.arabic,
        routed_trigram=basin.trigram,
        routed_color=basin.color,
        routing_reason=reason,
        probabilities=probs,
        entropy=entropy(probs),
        carrier_hz=carrier_hz(probs),
    )


# ---------------------------------------------------------------------------
# Node gauges, shape morphing, gradients
# ---------------------------------------------------------------------------


def owner_component(owner: str, u1: float, u2: float, u3: float) -> float:
    """Owner-specific 0..100 component before anchoring to the node baseline."""
    u1, u2, u3 = clamp100(u1), clamp100(u2), clamp100(u3)
    s = synergy_coupling(u1, u3)
    if owner == "A":
        return 20.0 + 0.55 * u1 + 0.35 * s - 0.45 * u2
    if owner == "B":
        return 25.0 + 0.60 * u2 + 0.30 * s - 0.55 * max(0.0, u2 - 55.0)
    return 15.0 + 0.70 * u3 + 0.25 * u1


def node_value(node: ScenarioNode, u1: float, u2: float, u3: float) -> float:
    """Gauge value for a macro node: owner dynamics anchored to its baseline."""
    base = owner_component(node.owner, u1, u2, u3)
    return clamp(0.7 * base + 0.3 * float(node.capacity), 0.0, 100.0)


def latent_value(octave_vector: Sequence[float]) -> float:
    """Gauge value for an LLM-excavated latent node (no owner physics)."""
    peak = max((float(v) for v in octave_vector), default=0.0)
    return clamp(30.0 + 60.0 * peak, 0.0, 100.0)


def node_shape(node: ScenarioNode, value: float, u2: float) -> Tuple[str, str]:
    """Return ``(shape, reason)`` for the ethological boundary morphing.

    ``spiky12`` fires when extraction exceeds 45% on an extraction node, or when
    any node's gauge falls below 60%.
    """
    u2 = clamp100(u2)
    if node.role == "extraction" and u2 > EXTRACTION_SPIKE_U2:
        return "spiky12", "extraction_pressure"
    if value < COLLAPSE_SPIKE_VALUE:
        return "spiky12", "capacity_collapse"
    return "round", "healthy"


def gradient(u1: float, u2: float, u3: float) -> Dict[str, Dict[str, float]]:
    """Analytic Jacobian of ``(X_eng, Y_eco)`` with respect to the controls.

    Saturated scores report a zero derivative (clamp sub-gradient), which is what
    the phase-space force vectors must show.
    """
    u1, u2, u3 = clamp100(u1), clamp100(u2), clamp100(u3)
    s = synergy_coupling(u1, u3)
    x_raw = 28.0 + 0.35 * u1 + 0.42 * u2 + 0.42 * s - 0.35 * max(0.0, u2 - 55.0)
    y_raw = 22.0 + 0.52 * u1 + 0.45 * s - 0.72 * u2

    dx_du1 = 0.35 + 0.42 * u3 / 100.0
    dx_du2 = 0.42 - (0.35 if u2 > 55.0 else 0.0)
    dx_du3 = 0.42 * u1 / 100.0
    dy_du1 = 0.52 + 0.45 * u3 / 100.0
    dy_du2 = -0.72
    dy_du3 = 0.45 * u1 / 100.0

    if x_raw <= X_MIN or x_raw >= X_MAX:
        dx_du1 = dx_du2 = dx_du3 = 0.0
    if y_raw <= Y_MIN or y_raw >= Y_MAX:
        dy_du1 = dy_du2 = dy_du3 = 0.0

    return {
        "x": {"u1": dx_du1, "u2": dx_du2, "u3": dx_du3},
        "y": {"u1": dy_du1, "u2": dy_du2, "u3": dy_du3},
        "point": {"x": engineering_score(u1, u2, u3), "y": ecological_score(u1, u2, u3)},
    }


def finite_difference_gradient(
    u1: float, u2: float, u3: float, step: float = 0.05
) -> Dict[str, Dict[str, float]]:
    """Central-difference reference used by the Jacobian unit tests."""
    out: Dict[str, Dict[str, float]] = {"x": {}, "y": {}}
    for name, fn in (("x", engineering_score), ("y", ecological_score)):
        out[name]["u1"] = (fn(u1 + step, u2, u3) - fn(u1 - step, u2, u3)) / (2 * step)
        out[name]["u2"] = (fn(u1, u2 + step, u3) - fn(u1, u2 - step, u3)) / (2 * step)
        out[name]["u3"] = (fn(u1, u2, u3 + step) - fn(u1, u2, u3 - step)) / (2 * step)
    out["point"] = {"x": engineering_score(u1, u2, u3), "y": ecological_score(u1, u2, u3)}
    return out


# ---------------------------------------------------------------------------
# Auto-find Mizan consensus
# ---------------------------------------------------------------------------


def _linspace(start: float, stop: float, step: float) -> List[float]:
    values: List[float] = []
    v = start
    while v <= stop + 1e-9:
        values.append(v)
        v += step
    return values


def search_mizan(
    u1_start: float = 62.0,
    u2_start: float = 55.0,
    u3_start: float = 48.0,
    coarse_step: float = 10.0,
    fine_radius: float = 9.0,
) -> Dict[str, object]:
    """Deterministic coarse-to-fine search for the safest operating point.

    Ranking is lexicographic ``(safe, min(h, 0.20), -disruption, -u2, u1+u3)``:
    prefer the Mīzān basin, then a comfortable margin, then the gentlest nudge
    away from the current sliders, then the least extraction and widest bridge.
    ``frontend/app.js`` implements the identical algorithm in ``autoFindMizan``
    so the button lands on the same point either way.
    """
    best: Optional[Dict[str, object]] = None

    def consider(a: float, b: float, c: float) -> None:
        nonlocal best
        x = engineering_score(a, b, c)
        y = ecological_score(a, b, c)
        score = barrier_h(x, y)
        disruption = (
            abs(a - u1_start) + abs(b - u2_start) + abs(c - u3_start)
        )
        key = (
            1 if score >= 0.0 else 0,
            round(min(score, MARGIN_TARGET), 9),
            -round(disruption, 6),
            -round(b, 6),
            round(a + c, 6),
        )
        if best is None or key > best["key"]:  # type: ignore[operator]
            best = {"key": key, "u1": a, "u2": b, "u3": c, "x": x, "y": y, "h": score}

    grid = _linspace(0.0, 100.0, coarse_step)
    for a in grid:
        for b in _linspace(0.0, 55.0, coarse_step):
            for c in grid:
                consider(a, b, c)
    assert best is not None  # the coarse grid always yields a candidate
    centre = (float(best["u1"]), float(best["u2"]), float(best["u3"]))  # type: ignore[arg-type]
    for a in _linspace(centre[0] - fine_radius, centre[0] + fine_radius, 1.0):
        for b in _linspace(centre[1] - fine_radius, centre[1] + fine_radius, 1.0):
            for c in _linspace(centre[2] - fine_radius, centre[2] + fine_radius, 1.0):
                consider(clamp100(a), clamp100(b), clamp100(c))

    start_h = barrier_h(
        engineering_score(u1_start, u2_start, u3_start),
        ecological_score(u1_start, u2_start, u3_start),
    )
    return {
        "u1": round(float(best["u1"]), 3),  # type: ignore[arg-type]
        "u2": round(float(best["u2"]), 3),  # type: ignore[arg-type]
        "u3": round(float(best["u3"]), 3),  # type: ignore[arg-type]
        "x_eng": round(float(best["x"]), 4),  # type: ignore[arg-type]
        "y_eco": round(float(best["y"]), 4),  # type: ignore[arg-type]
        "h": round(float(best["h"]), 6),  # type: ignore[arg-type]
        "safe": bool(float(best["h"]) >= 0.0),  # type: ignore[arg-type]
        "start_h": round(float(start_h), 6),
        "gain": round(float(best["h"]) - start_h, 6),  # type: ignore[arg-type]
        "coarse_step": coarse_step,
        "fine_radius": fine_radius,
    }


# ---------------------------------------------------------------------------
# Portable hash (must match frontend/app.js exactly)
# ---------------------------------------------------------------------------


def fnv1a(text: str) -> int:
    """32-bit FNV-1a over UTF-8 bytes; mirrored by ``fnv1a`` in app.js."""
    h = 0x811C9DC5
    for byte in str(text).encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h
