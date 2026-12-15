"""Non-convex Control Barrier Functions and proposal safety filtering.

The original harness used a single convex ellipsoid.  A convex safe set can
never demonstrate a failing linear compromise: the segment between two safe
points is always safe.  This module adds a *union* of overlapping ellipsoids
("lobes") whose union is connected but non-convex.  Two safe proposals can sit
in opposite lobes, the straight line between them can cross the unsafe gap, and
a curved coupling path can travel through the central overlap.

Verification conventions follow the rest of the project:

* point scope: ``safe`` means ``h(x) >= 0`` at the evaluated point;
* box scope: **unsat** means the whole box is provably safe (inside at least
  one lobe), **sat** means a concrete violating witness was found, and
  **unknown** means neither could be established.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np

from .legacy.hso import ControlBarrierTelemetry, EllipsoidBarrier

Box = Sequence[Tuple[float, float]]


def _norm(vector: Sequence[float]) -> float:
    return float(np.linalg.norm(np.asarray(vector, dtype=np.float64)))


@dataclass
class SafetyDecision:
    """Result of checking or projecting one proposal."""

    status: str
    accepted: bool
    before: List[float]
    after: List[float]
    h_before: float
    h_after: float
    correction: List[float]
    distance: float
    lobe: Optional[int]
    margin: float

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "accepted": bool(self.accepted),
            "before": [round(float(v), 6) for v in self.before],
            "after": [round(float(v), 6) for v in self.after],
            "h_before": round(float(self.h_before), 6),
            "h_after": round(float(self.h_after), 6),
            "correction": [round(float(v), 6) for v in self.correction],
            "distance": round(float(self.distance), 6),
            "lobe": self.lobe,
            "margin": round(float(self.margin), 6),
        }


class UnionBarrier:
    """Safe set ``h(x) = max_i h_i(x) >= 0`` for overlapping ellipsoids."""

    def __init__(self, name: str, lobes: Sequence[EllipsoidBarrier]) -> None:
        self.name = name
        self.lobes = tuple(lobes)
        if not self.lobes:
            raise ValueError("a union barrier needs at least one lobe")

    # -- evaluation -----------------------------------------------------
    def lobe_values(self, x: Sequence[float]) -> List[float]:
        return [float(lobe.h(x)) for lobe in self.lobes]

    def h(self, x: Sequence[float]) -> float:
        return max(self.lobe_values(x))

    def active_lobe(self, x: Sequence[float]) -> int:
        return int(np.argmax(self.lobe_values(x)))

    def gradient(self, x: Sequence[float]) -> List[float]:
        return self.lobes[self.active_lobe(x)].gradient(x)

    def expr(self) -> str:
        return "(max " + " ".join(lobe.expr() for lobe in self.lobes) + ")"

    # -- projection -----------------------------------------------------
    def project(self, x: Sequence[float], margin: float = 0.01) -> SafetyDecision:
        """Project ``x`` to the nearest point with ``h >= margin``.

        For one lobe the level set ``h_i = margin`` is an ellipsoid.  The
        nearest point on it is the radial projection of ``x``.  We evaluate
        every lobe and choose the shortest correction.
        """
        point = [float(v) for v in x]
        margin = float(np.clip(margin, 0.0, 0.95))
        h_before = self.h(point)
        if h_before >= margin:
            return SafetyDecision(
                status="accepted",
                accepted=True,
                before=point,
                after=list(point),
                h_before=h_before,
                h_after=h_before,
                correction=[0.0] * len(point),
                distance=0.0,
                lobe=self.active_lobe(point),
                margin=margin,
            )

        best: Optional[Tuple[float, List[float], int]] = None
        for index, lobe in enumerate(self.lobes):
            delta = [
                (point[i] - center) / radius
                for i, (center, radius) in enumerate(zip(lobe.center, lobe.radii))
            ]
            length = _norm(delta)
            if length < 1e-12:
                candidate = list(lobe.center)
            else:
                scale = float(np.sqrt(max(0.0, 1.0 - margin)))
                candidate = [
                    center + (delta[i] / length) * radius * scale
                    for i, (center, radius) in enumerate(
                        zip(lobe.center, lobe.radii)
                    )
                ]
            correction = [candidate[i] - point[i] for i in range(len(point))]
            distance = _norm(correction)
            if best is None or distance < best[0]:
                best = (distance, candidate, index)

        if best is None:  # pragma: no cover - guarded by non-empty lobes
            raise RuntimeError("failed to project onto union barrier")

        distance, candidate, lobe_index = best
        return SafetyDecision(
            status="projected",
            accepted=False,
            before=point,
            after=candidate,
            h_before=h_before,
            h_after=self.h(candidate),
            correction=[candidate[i] - point[i] for i in range(len(point))],
            distance=distance,
            lobe=lobe_index,
            margin=margin,
        )

    def repulsion(
        self, x: Sequence[float], margin: float = 0.02, gain: float = 4.0
    ) -> List[float]:
        """Gradient-ascent nudge used by the consensus integrator."""
        point = [float(v) for v in x]
        h_value = self.h(point)
        if h_value >= margin:
            return [0.0] * len(point)
        gradient = np.asarray(self.gradient(point), dtype=np.float64)
        length = float(np.linalg.norm(gradient))
        if length < 1e-12:
            return [0.0] * len(point)
        return (gradient / length * (margin - h_value) * gain).tolist()

    # -- verification ---------------------------------------------------
    def _max_h_over_box(self, lobe: EllipsoidBarrier, box: Box) -> float:
        """Exact maximum of one ellipsoid's ``h`` over an axis-aligned box."""
        total = 0.0
        for center, radius, (low, high) in zip(lobe.center, lobe.radii, box):
            nearest = min(max(center, low), high)
            total += ((nearest - center) / radius) ** 2
        return 1.0 - total

    def _min_h_over_box(self, lobe: EllipsoidBarrier, box: Box) -> float:
        """Exact minimum of one ellipsoid's ``h`` over an axis-aligned box."""
        total = 0.0
        for center, radius, (low, high) in zip(lobe.center, lobe.radii, box):
            farthest = max(abs(low - center), abs(high - center))
            total += (farthest / radius) ** 2
        return 1.0 - total

    def _find_witness(self, box: Box, budget: int = 3000) -> Optional[List[float]]:
        """Branch-and-bound search for a point outside every lobe."""
        state = {"nodes": 0}

        def search(bounds: Box, depth: int) -> Optional[List[float]]:
            if state["nodes"] >= budget:
                return None
            state["nodes"] += 1
            if all(self._max_h_over_box(lobe, bounds) < 0.0 for lobe in self.lobes):
                return None  # whole sub-box outside the union -> prune
            lows = [b[0] for b in bounds]
            highs = [b[1] for b in bounds]
            candidates = [
                [lows[0], lows[1]],
                [lows[0], highs[1]],
                [highs[0], lows[1]],
                [highs[0], highs[1]],
                [(lows[0] + highs[0]) / 2, (lows[1] + highs[1]) / 2],
            ]
            for candidate in candidates:
                if self.h(candidate) < -1e-9:
                    return candidate
            if depth <= 0:
                return None
            axis = int(np.argmax([high - low for low, high in bounds]))
            low, high = bounds[axis]
            mid = (low + high) / 2
            left = list(bounds)
            left[axis] = (low, mid)
            right = list(bounds)
            right[axis] = (mid, high)
            return search(left, depth - 1) or search(right, depth - 1)

        return search([(float(lo), float(hi)) for lo, hi in box], depth=5)

    def verify(
        self, x: Sequence[float], box: Optional[Box] = None
    ) -> ControlBarrierTelemetry:
        point = [float(v) for v in x]
        h_value = self.h(point)
        if box is None:
            safe = h_value >= 0.0
            return ControlBarrierTelemetry(
                constraint=self.name,
                h_value=h_value,
                gradient=self.gradient(point),
                safe=bool(safe),
                smt_status="unsat" if safe else "sat",
                margin=h_value,
                solver="union-point",
                scope="point",
                witness=None if safe else point,
                formula=f"(assert (not (>= {self.expr()} 0)))",
            )

        bounds = [(float(lo), float(hi)) for lo, hi in box]
        if len(bounds) != len(self.lobes[0].center):
            raise ValueError("box dimension does not match barrier")
        uppers = [self._max_h_over_box(lobe, bounds) for lobe in self.lobes]
        lowers = [self._min_h_over_box(lobe, bounds) for lobe in self.lobes]

        # Safe (no violation) if the whole box lies inside at least one lobe.
        if any(lower >= 0.0 for lower in lowers):
            return ControlBarrierTelemetry(
                constraint=self.name,
                h_value=h_value,
                gradient=self.gradient(point),
                safe=True,
                smt_status="unsat",
                margin=float(max(lowers)),
                solver="union-bnb",
                scope="box",
                witness=None,
                formula=f"(assert (not (>= {self.expr()} 0)))",
            )

        # Entirely outside both lobes: every point is a witness.
        if all(upper < 0.0 for upper in uppers):
            witness = list(point) if h_value < 0.0 else [bounds[0][0], bounds[1][0]]
            if self.h(witness) >= 0.0:
                witness = self._find_witness(bounds)
            return ControlBarrierTelemetry(
                constraint=self.name,
                h_value=h_value,
                gradient=self.gradient(point),
                safe=False,
                smt_status="sat" if witness is not None else "unknown",
                margin=float(self.h(witness)) if witness is not None else float(max(uppers)),
                solver="union-bnb",
                scope="box",
                witness=None if witness is None else [round(v, 6) for v in witness],
                formula=f"(assert (not (>= {self.expr()} 0)))",
            )

        witness = point if h_value < 0.0 else self._find_witness(bounds)
        if witness is not None:
            return ControlBarrierTelemetry(
                constraint=self.name,
                h_value=h_value,
                gradient=self.gradient(point),
                safe=False,
                smt_status="sat",
                margin=float(self.h(witness)),
                solver="union-bnb",
                scope="box",
                witness=[round(v, 6) for v in witness],
                formula=f"(assert (not (>= {self.expr()} 0)))",
            )
        return ControlBarrierTelemetry(
            constraint=self.name,
            h_value=h_value,
            gradient=self.gradient(point),
            safe=False,
            smt_status="unknown",
            margin=float(min(lowers)),
            solver="union-bnb",
            scope="box",
            witness=None,
            formula=f"(assert (not (>= {self.expr()} 0)))",
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": "union",
            "lobes": [
                {
                    "center": list(lobe.center),
                    "radii": list(lobe.radii),
                    "equation": lobe.expr(),
                }
                for lobe in self.lobes
            ],
        }


