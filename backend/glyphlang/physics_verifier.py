"""Deterministic physics: normalised scores, the Mizan barrier, and conservation.

Three guarantees, each with a test:

1. **Normalised only.**  Every slot maps into ``[0, 1]`` before it is combined, so
   a score is a real percentage and the barrier lives in ``[0, 1]^2``.  Prior
   weights sum to exactly ``1.0``.
2. **Monotone.**  ``dh/dstock > 0`` everywhere: adding stock to a vessel can never
   make the system less safe.  Asserted analytically and by central difference.
3. **Conservative.**  Stock only moves.  ``pinch``/``raw``/``sieve`` preserve
   ``sum(stock)`` exactly; ``form_6`` (catalyst) is the single exception and must
   declare the created amount as ``eta * negative_fraction * rate``.

Two different barrier objects are used on purpose:

``MizanBarrier``
    the box ``h = min((A-theta)/(1-theta), (B-theta)/(1-theta))``.  Exact,
    monotone, and the function the reasoning trace is scored against.
``corridor_certificate``
    a :class:`backend.safety.UnionBarrier` of two overlapping lobes, answering the
    genuinely *union*-shaped question "is there a jointly acceptable corridor
    that tolerates a skewed split?".  Reusing the tested non-convex machinery
    here is what it was built for.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from ..legacy.hso import EllipsoidBarrier
from ..safety import UnionBarrier
from .radical_grammar import (
    GLYPHS,
    RADICALS,
    STOCK_MAX,
    STOCK_MIN,
    STOCK_SPAN,
    Triad,
    WAZN,
    clamp_stock,
    normalise,
    normalise_stock,
)

#: Prior weights over the six normalised slots.  Sum is asserted == 1.0.
WEIGHTS: Dict[str, float] = {
    "stock": 0.40,
    "crown": 0.20,
    "base": 0.12,
    "affect": 0.10,
    "wazn": 0.10,
    "wall": 0.08,
}

#: Joint-acceptability threshold on the 0..1 scale (65%).
THETA = 0.65
#: Catalyst yield: the fraction of negative-valence flow converted to resource.
ETA = 0.35


@dataclass(frozen=True)
class TransferResult:
    """Outcome of applying one conduit operator to a triad's stock levels."""

    stocks: Dict[str, float]
    operator: str
    moved: float
    created: float
    conserved_delta: float
    blocked: bool

    def to_dict(self) -> dict:
        return {
            "stocks": {k: round(v, 6) for k, v in self.stocks.items()},
            "operator": self.operator,
            "moved": round(self.moved, 6),
            "created": round(self.created, 6),
            "conserved_delta": round(self.conserved_delta, 9),
            "blocked": self.blocked,
        }


def slot_vector(holon, wazn: str) -> Dict[str, float]:
    """Every slot of a holon mapped into ``[0, 1]``."""
    operator = WAZN[wazn]
    return {
        "stock": normalise_stock(holon.stock),
        "crown": normalise(GLYPHS[holon.crown].valence),
        "wall": normalise(GLYPHS[holon.wall].valence),
        "affect": normalise(GLYPHS[holon.affect].valence),
        "base": normalise(GLYPHS[holon.base].valence),
        "wazn": normalise(operator.bonus),
    }


def score_holon(holon, wazn: str) -> float:
    """Stakeholder health as a percentage in ``[0, 100]``."""
    vector = slot_vector(holon, wazn)
    total = sum(WEIGHTS[key] * vector[key] for key in WEIGHTS)
    return round(100.0 * total, 6)


def harmony(score_a: float, score_b: float) -> float:
    return round((score_a + score_b) / 2.0, 6)


# ---------------------------------------------------------------------------
# Barriers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MizanBarrier:
    """Box barrier ``h = min((A-theta)/(1-theta), (B-theta)/(1-theta))``.

    Inputs are normalised scores in ``[0, 1]``.  ``h >= 0`` means both parties
    clear the admissibility threshold.  Strictly increasing in each argument,
    which is what makes ``dh/dstock > 0`` hold end to end.
    """

    theta: float = THETA

    @property
    def span(self) -> float:
        return 1.0 - self.theta

    def margins(self, a: float, b: float) -> Tuple[float, float]:
        return ((a - self.theta) / self.span, (b - self.theta) / self.span)

    def h(self, a: float, b: float) -> float:
        ma, mb = self.margins(a, b)
        return min(ma, mb)

    def gradient(self, a: float, b: float) -> Tuple[float, float]:
        """Sub-gradient of the ``min``: 1 on the binding axis, 0 on the other."""
        ma, _ = self.margins(a, b)
        _, mb = self.margins(a, b)
        if ma <= mb:
            return (1.0 / self.span, 0.0)
        return (0.0, 1.0 / self.span)

    def binding(self, a: float, b: float) -> str:
        ma, mb = self.margins(a, b)
        return "A" if ma <= mb else "B"

    def verify(self, a: float, b: float) -> dict:
        """Certificate in the same shape the rest of the project uses."""
        value = self.h(a, b)
        safe = value >= 0.0
        return {
            "constraint": "mizan_box",
            "h": round(value, 6),
            "margins": {
                "A": round(self.margins(a, b)[0], 6),
                "B": round(self.margins(a, b)[1], 6),
            },
            "binding": self.binding(a, b),
            "safe": bool(safe),
            "smt_status": "unsat" if safe else "sat",
            "witness": None if safe else {"A": round(a, 6), "B": round(b, 6)},
            "formula": (
                f"(assert (not (>= (min (/ (- A {self.theta:.4f}) {self.span:.4f})"
                f" (/ (- B {self.theta:.4f}) {self.span:.4f})) 0)))"
            ),
            "solver": "exact-min",
        }


#: The admissibility barrier used by the reasoning trace.
MIZAN = MizanBarrier()


def corridor_barrier() -> UnionBarrier:
    """Comfortable-margin corridor as a union of three lobes.

    Geometry, chosen so the union is contained in the box safe set:

    * symmetric lobe at ``(0.85, 0.85)`` radius ``0.20`` — both parties healthy;
    * skewed lobes at ``(0.95, 0.80)`` and ``(0.80, 0.95)`` radius ``0.15`` — one
      party carries more, the other still clears ``theta``.

    The union is non-convex, which is exactly what :class:`UnionBarrier` exists
    for: a straight interpolation between two safe skewed points can leave the
    corridor, so the coupling path has to bend.
    """
    return UnionBarrier(
        "mizan_corridor",
        [
            EllipsoidBarrier("corridor_symmetric", (0.85, 0.85), (0.20, 0.20)),
            EllipsoidBarrier("corridor_skew_a", (0.95, 0.80), (0.15, 0.15)),
            EllipsoidBarrier("corridor_skew_b", (0.80, 0.95), (0.15, 0.15)),
        ],
    )


def corridor_certificate(score_a: float, score_b: float) -> dict:
    """Union-barrier certificate for the comfortable corridor."""
    barrier = corridor_barrier()
    point = (score_a / 100.0, score_b / 100.0)
    telemetry = barrier.verify(point)
    return {
        "constraint": telemetry.constraint,
        "h": round(float(telemetry.h_value), 6),
        "safe": bool(telemetry.safe),
        "smt_status": telemetry.smt_status,
        "witness": telemetry.witness,
        # Which lobe is closest to containing the point (telemetry does not
        # carry this, so it is derived from the barrier geometry itself).
        "active_lobe": barrier.lobes[barrier.active_lobe(point)].name,
        "lobe_values": {
            lobe.name: round(float(lobe.h(point)), 6) for lobe in barrier.lobes
        },
    }


def dh_dstock(holon, wazn: str) -> float:
    """Analytic ``dh/dstock`` (per unit fraction of full capacity).

    ``h = (score/100 - theta)/(1 - theta)`` and ``score = 100 * (w_s * s_n + ...)``
    with ``s_n = (stock - MIN)/SPAN``, so the derivative is a constant:
    ``(w_stock / SPAN) / (1 - theta)``.  Independent of the binding axis, because
    both axes carry the same weight.
    """
    return (WEIGHTS["stock"] / STOCK_SPAN) / (1.0 - THETA)


# ---------------------------------------------------------------------------
# Conservation
# ---------------------------------------------------------------------------


def synergy_fraction(holon) -> float:
    """Share of a vessel's valence that is already regenerative, in ``[0, 1]``.

    The mean of the four normalised slot valences.  A vessel full of positive
    radicals passes almost everything; a vessel of negative radicals passes
    little and mostly needs converting.
    """
    return holon.valence_sum()


def _flow(cap_a: float, room_b: float, want: float) -> float:
    """Largest flow that neither empties ``A`` nor overfills ``B``."""
    return max(0.0, min(float(want), cap_a - STOCK_MIN, STOCK_MAX - room_b))


def transfer(triad: Triad, rate: float = 0.10, eta: float = ETA) -> TransferResult:
    """Apply the triad's conduit operator to its stock levels.

    ``rate`` is the nominal flow per step in stock units.  The returned
    ``conserved_delta`` is ``sum(after) - sum(before)``: exactly ``0.0`` for
    ``pinch``/``raw``/``sieve``, and exactly the created amount for ``form_6``.
    """
    operator = triad.operator
    stocks = dict(triad.stocks())
    before = sum(stocks.values())
    a, m, b = stocks["A"], stocks["M"], stocks["B"]
    moved = 0.0
    created = 0.0
    blocked = False

    if operator.pipe_op == "pinch":
        blocked = True
    elif operator.pipe_op in ("raw", "sieve"):
        synergy = synergy_fraction(triad.holons["A"])
        nominal = rate if operator.pipe_op == "raw" else rate * synergy
        # A -> M, then M -> B.  Each leg is capped so nothing is destroyed or
        # overfilled; chaining them keeps the total exact.
        leg1 = _flow(a, m, nominal)
        stocks["A"] = a - leg1
        m_after = m + leg1
        leg2 = _flow(m_after, b, nominal)
        stocks["M"] = m_after - leg2
        stocks["B"] = b + leg2
        moved = leg2
        blocked = leg1 <= 1e-12
    elif operator.pipe_op == "reciprocity":
        synergy = synergy_fraction(triad.holons["A"])
        # Counter-flowing exchange: both vessels give and receive.
        ab = _flow(a, b, rate * 0.5)
        ba = _flow(b, a, rate * 0.5)
        stocks["A"] = a - ab + ba
        stocks["B"] = b - ba + ab
        # The catalyst is the only non-conserving operator: it converts the
        # negative-valence residue into stored resource at the mediator.
        wanted = eta * (1.0 - synergy) * rate
        created = max(0.0, min(wanted, STOCK_MAX - stocks["M"]))
        stocks["M"] = stocks["M"] + created
        moved = ab + ba
    else:  # pragma: no cover - guards a future operator without semantics
        raise ValueError(f"no transfer semantics for pipe_op {operator.pipe_op!r}")

    after = sum(stocks.values())
    return TransferResult(
        stocks={k: round(v, 9) for k, v in stocks.items()},
        operator=triad.wazn,
        moved=moved,
        created=created,
        conserved_delta=after - before,
        blocked=blocked,
    )


def drag(
    stocks: Dict[str, float], key: str, delta: float
) -> Tuple[Dict[str, float], float, float]:
    """Interactive edit that obeys the same invariant as the operators.

    Dragging a party vessel by ``+d`` pulls ``-d`` from the mediator reservoir
    ``M``; dragging ``M`` itself changes only ``M``.  Nothing is created and
    nothing is destroyed — the leftover that could not be applied (because a
    vessel hit ``STOCK_MIN``/``STOCK_MAX``) is returned as ``unapplied``.
    """
    if key not in ("A", "M", "B"):
        raise KeyError(f"unknown holon {key!r}")
    current = {k: clamp_stock(v) for k, v in stocks.items()}
    if key == "M":
        # Dragging the mediator must also conserve: it draws from (or returns
        # to) both parties in equal share, topping up from whichever has room.
        updated = dict(current)
        if delta >= 0:
            want = min(float(delta), STOCK_MAX - current["M"])
            take_a = min(want / 2.0, current["A"] - STOCK_MIN)
            take_b = min(want - take_a, current["B"] - STOCK_MIN)
            take_a = min(want - take_b, current["A"] - STOCK_MIN)
            applied = take_a + take_b
            updated["A"] = current["A"] - take_a
            updated["B"] = current["B"] - take_b
            updated["M"] = current["M"] + applied
        else:
            want = min(-float(delta), current["M"] - STOCK_MIN)
            give_a = min(want / 2.0, STOCK_MAX - current["A"])
            give_b = min(want - give_a, STOCK_MAX - current["B"])
            give_a = min(want - give_b, STOCK_MAX - current["A"])
            applied = -(give_a + give_b)
            updated["A"] = current["A"] + give_a
            updated["B"] = current["B"] + give_b
            updated["M"] = current["M"] + applied
        return updated, applied, float(delta) - applied

    target = current[key]
    mediator = current["M"]
    if delta >= 0:
        applied = min(float(delta), STOCK_MAX - target, mediator - STOCK_MIN)
    else:
        applied = max(float(delta), STOCK_MIN - target, -(STOCK_MAX - mediator))
    updated = dict(current)
    updated[key] = target + applied
    updated["M"] = mediator - applied
    return updated, applied, float(delta) - applied


# ---------------------------------------------------------------------------
# Triad evaluation
# ---------------------------------------------------------------------------


def expressive_dissonance(holon, wazn: str) -> Optional[str]:
    """Flag a face that contradicts the vessel's own state.

    A thriving face on a 28% vessel is a lie the pictogram tells.  The language
    should refuse to render it silently, so this is surfaced rather than fixed.
    """
    score = score_holon(holon, wazn)
    face = GLYPHS[holon.affect].valence
    if face > 0 and score < 50.0:
        return f"positive affect on a strained vessel (score {score:.1f})"
    if face < 0 and score > 75.0:
        return f"negative affect on a healthy vessel (score {score:.1f})"
    return None


def margin_report(triad: Triad) -> dict:
    """Cheap subset of :func:`evaluate_triad_physics` for control loops.

    Returns only the A/B scores, ``h`` and the binding axis.  The corridor
    certificate, dissonance and slot vectors are reporting artefacts; building
    them inside the top-up loop made ``run_trace`` roughly four times slower
    than the physics it actually consumed.
    """
    wazn = triad.wazn
    score_a = score_holon(triad.holons["A"], wazn)
    score_b = score_holon(triad.holons["B"], wazn)
    certificate = MizanBarrier().verify(score_a / 100.0, score_b / 100.0)
    return {
        "scores": {"A": score_a, "B": score_b},
        "cbf_hx": certificate["h"],
        "safe": certificate["safe"],
        "binding": certificate["binding"],
        "imbalance": round(score_b - score_a, 6),
    }


def evaluate_triad_physics(triad: Triad, theta: float = THETA) -> dict:
    """Score both parties, certify safety, and report the display torque."""
    wazn = triad.wazn
    score_a = score_holon(triad.holons["A"], wazn)
    score_b = score_holon(triad.holons["B"], wazn)
    score_m = score_holon(triad.holons["M"], wazn)
    barrier = MizanBarrier(theta=theta)
    certificate = barrier.verify(score_a / 100.0, score_b / 100.0)
    corridor = corridor_certificate(score_a, score_b)
    dissonance = {
        key: expressive_dissonance(triad.holons[key], wazn) for key in ("A", "M", "B")
    }
    return {
        "scores": {"A": score_a, "M": score_m, "B": score_b},
        "harmony": harmony(score_a, score_b),
        "cbf": certificate,
        "cbf_hx": certificate["h"],
        "safe": certificate["safe"],
        "corridor": corridor,
        "imbalance": round(score_b - score_a, 6),
        # Display-only mapping: the beam tilt is a *picture* of the imbalance,
        # not a physical angle.  Labelled so it cannot be mistaken for physics.
        "torque_display_deg": round(
            max(-18.0, min(18.0, (score_b - score_a) * 0.28)), 2
        ),
        "operator": {
            "key": triad.wazn,
            "form": triad.operator.form,
            "arabic": triad.operator.arabic,
            "pipe_op": triad.operator.pipe_op,
            "conserves": triad.operator.conserves,
        },
        "total_stock": round(sum(triad.stocks().values()), 9),
        "dissonance": {k: v for k, v in dissonance.items() if v},
        "binding": certificate["binding"],
        "slot_vectors": {
            key: {
                k: round(v, 6)
                for k, v in slot_vector(triad.holons[key], wazn).items()
            }
            for key in ("A", "M", "B")
        },
    }


__all__ = [
    "ETA",
    "MIZAN",
    "MizanBarrier",
    "THETA",
    "TransferResult",
    "WEIGHTS",
    "corridor_barrier",
    "corridor_certificate",
    "dh_dstock",
    "drag",
    "evaluate_triad_physics",
    "expressive_dissonance",
    "harmony",
    "margin_report",
    "score_holon",
    "slot_vector",
    "synergy_fraction",
    "transfer",
]
