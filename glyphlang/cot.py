"""Topological chain-of-thought: four operator steps, gated by the barrier.

The trace is not narration.  Each step is a concrete state mutation (slots + a
stock transfer from the mediator reservoir), the same deterministic engine scores
it, and the whole chain is only accepted when

    h(step1) < h(step2) < h(step3) < h(step4)    and    h(step4) >= 0

If the chain fails that gate, :class:`CotError` is raised with the failing
inequality so a caller (or the LLM repair loop) can retry with the reason
attached.  Two further invariants are checked on every step: total stock is
conserved (only ``form_6`` may create, and it must declare the amount), and no
vessel leaves its bounds.

Step vocabulary, matching the *wazn* operators:

1. ``form_8``  pinch  — blow-up diagnosis, ``h < 0``
2. ``form_5``  sieve  — buffering walls and sponge base stop the leak
3. ``form_10`` sieve  — selective membrane, only regenerative channels pass
4. ``form_6``  reciprocity + catalyst — symmetric exchange, conflict converted

Safety is reached by a *documented top-up policy*: while the barrier is unmet,
0.01 stock is moved from the mediator reservoir to whichever party is currently
binding.  That is why the fourth step can guarantee ``h >= 0`` on all three
presets without hand-tuned constants per scenario.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .physics_verifier import (
    MIZAN,
    THETA,
    drag,
    evaluate_triad_physics,
    margin_report,
    transfer,
)
from .radical_grammar import STOCK_MAX, STOCK_MIN, Triad

#: Safety target for the final step: a small positive margin, not mere equality.
TARGET_H = 0.05
#: Stock increment used by the top-up policy.
TOP_UP_STEP = 0.01
#: Maximum number of top-up moves (0.01 * 200 = 2.0 stock units, far above need).
TOP_UP_LIMIT = 200


class CotError(RuntimeError):
    """The trace failed the monotonicity/safety gate."""


@dataclass(frozen=True)
class StepPlan:
    """One planned operator step."""

    form: str
    name: str
    arabic: str
    action: str
    slots: Dict[str, Dict[str, str]]
    draw: float


@dataclass
class StepResult:
    """One evaluated step of the trace."""

    index: int
    form: str
    name: str
    action: str
    scores: Dict[str, float]
    h: float
    safe: bool
    total_stock: float
    stocks: Dict[str, float]
    operator: Dict[str, object]
    flow: Dict[str, object]
    draw: float
    binding: str
    #: Complete display certificate.  A step is a full telemetry frame so the
    #: canvas can render the barrier per step without ever recomputing a verdict.
    cbf: Dict[str, object]
    imbalance: float
    torque_display_deg: float

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "form": self.form,
            "name": self.name,
            "action": self.action,
            "scores": self.scores,
            "h": self.h,
            "cbf_hx": self.h,
            "safe": self.safe,
            "total_stock": round(self.total_stock, 9),
            "stocks": {k: round(v, 6) for k, v in self.stocks.items()},
            "operator": self.operator,
            "flow": self.flow,
            "draw": round(self.draw, 6),
            "binding": self.binding,
            "cbf": self.cbf,
            "imbalance": round(self.imbalance, 6),
            "torque_display_deg": round(self.torque_display_deg, 2),
        }


@dataclass
class CotTrace:
    """The complete trace plus its verdict."""

    steps: List[StepResult]
    safe: bool
    monotone: bool
    total_stock_start: float
    total_stock_end: float
    issues: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "steps": [step.to_dict() for step in self.steps],
            "safe": self.safe,
            "monotone": self.monotone,
            "total_stock_start": round(self.total_stock_start, 9),
            "total_stock_end": round(self.total_stock_end, 9),
            "issues": list(self.issues),
            "h_series": [step.h for step in self.steps],
        }


# ---------------------------------------------------------------------------
# The four steps
# ---------------------------------------------------------------------------


def plan_steps() -> List[StepPlan]:
    """The canonical four-step plan.

    Slot choices only ever move a glyph *up* its valence ladder, which is what
    makes the score monotone by construction; the stock draw is what supplies
    the margin.
    """
    return [
        StepPlan(
            form="form_8",
            name="Conflict diagnosis",
            arabic="Ifta'ala",
            action="pinch",
            slots={},
            draw=0.0,
        ),
        StepPlan(
            form="form_5",
            name="Self-buffering vortex",
            arabic="Tafa''ala",
            action="sieve",
            slots={
                "A": {"wall": "vortex", "base": "sponge"},
                "M": {"wall": "pulse", "base": "sponge"},
                "B": {"wall": "vortex", "base": "sponge"},
            },
            draw=0.06,
        ),
        StepPlan(
            form="form_10",
            name="Selective sieve",
            arabic="Istaf'ala",
            action="sieve",
            slots={
                "A": {"crown": "hybrid_shield", "affect": "calm"},
                "M": {"wall": "crystal", "affect": "calm"},
                "B": {"crown": "hybrid_shield", "affect": "calm"},
            },
            draw=0.06,
        ),
        StepPlan(
            form="form_6",
            name="Reciprocity and catalyst",
            arabic="Tafa'ala",
            action="reciprocity",
            slots={
                "A": {
                    "crown": "sun_rain",
                    "wall": "smooth",
                    "affect": "thriving",
                    "base": "fulcrum",
                },
                "M": {"wall": "crystal", "affect": "inspired", "base": "fulcrum"},
                "B": {
                    "crown": "iso_lock",
                    "wall": "smooth",
                    "affect": "calm",
                    "base": "fulcrum",
                },
            },
            draw=0.0,  # solved by the top-up policy
        ),
    ]


def _apply_slots(triad: Triad, slots: Dict[str, Dict[str, str]]) -> Triad:
    holons = {}
    for key, holon in triad.holons.items():
        updates = slots.get(key, {})
        holons[key] = holon.model_copy(update=updates) if updates else holon
    return triad.model_copy(update={"holons": holons})


def _draw_from_mediator(triad: Triad, amount: float) -> Tuple[Triad, float]:
    """Move stock from M into the weaker party, then the stronger one."""
    if amount <= 0.0:
        return triad, 0.0
    report = margin_report(triad)
    weaker = "A" if report["scores"]["A"] <= report["scores"]["B"] else "B"
    stronger = "B" if weaker == "A" else "A"
    stocks = triad.stocks()
    applied_total = 0.0
    for key, share in ((weaker, 0.6), (stronger, 0.4)):
        stocks, applied, _ = drag(stocks, key, amount * share)
        applied_total += applied
    return triad.with_stocks(stocks), applied_total


def _top_up(triad: Triad, target: float) -> Tuple[Triad, float]:
    """Top up the binding party until ``h >= target`` or the reservoir is dry.

    This is the only place a *quantity* is chosen rather than a glyph, and it is
    chosen by a loop with an explicit rule — not a per-scenario constant.
    """
    applied_total = 0.0
    for _ in range(TOP_UP_LIMIT):
        report = margin_report(triad)
        if report["cbf_hx"] >= target:
            break
        stocks = triad.stocks()
        if stocks["M"] <= STOCK_MIN + 1e-9:
            break
        stocks, applied, _ = drag(stocks, report["binding"], TOP_UP_STEP)
        if applied <= 1e-12:
            break
        triad = triad.with_stocks(stocks)
        applied_total += applied
    return triad, applied_total


def run_trace(
    triad: Triad,
    target: float = TARGET_H,
    plans: Optional[Sequence[StepPlan]] = None,
) -> CotTrace:
    """Execute the four steps, evaluate each, and gate the result.

    ``plans`` may be supplied by a caller (an LLM proposal, a replay, a test).
    Whatever the source, the *same* deterministic engine evaluates and gates it —
    that is what keeps a model-authored chain honest.
    """
    # A shallow copy is sufficient: every mutation goes through
    # ``_apply_slots``/``with_stocks``/``model_copy``, each of which rebuilds the
    # mapping instead of touching a Holon in place.  ``deep=True`` here cloned
    # the entire 39-holon lattice per trace and accounted for over half the
    # runtime.
    working = triad.model_copy()
    steps: List[StepResult] = []
    start_stock = sum(working.stocks().values())
    plans = list(plans) if plans is not None else plan_steps()
    # Raw (unrounded) catalyst creation, accumulated for the conservation check.
    created_total = 0.0

    for index, plan in enumerate(plans, start=1):
        working = _apply_slots(working, plan.slots)
        working = working.model_copy(update={"wazn": plan.form})

        drawn = 0.0
        if plan.draw:
            working, drawn = _draw_from_mediator(working, plan.draw)
        if index == len(plans):
            # Final step: guarantee the margin rather than hope for it.
            working, drawn = _top_up(working, target)

        flow = transfer(working, rate=0.05)
        created_total += flow.created
        working = working.with_stocks(flow.stocks)

        report = evaluate_triad_physics(working)
        steps.append(
            StepResult(
                index=index,
                form=plan.form,
                name=plan.name,
                action=plan.action,
                scores=report["scores"],
                h=report["cbf_hx"],
                safe=report["safe"],
                total_stock=report["total_stock"],
                stocks=working.stocks(),
                operator=report["operator"],
                flow=flow.to_dict(),
                draw=drawn,
                binding=report["binding"],
                cbf=report["cbf"],
                imbalance=report["imbalance"],
                torque_display_deg=report["torque_display_deg"],
            )
        )

    end_stock = sum(working.stocks().values())
    delta = end_stock - start_stock
    issues: List[str] = []
    # Compare against the *raw* creation: the display dict rounds to 6dp, which
    # would otherwise show a spurious few-hundred-nanounit discrepancy.
    if abs(delta - created_total) > 1e-9:
        issues.append(
            f"stock changed by {delta:+.9f} but the catalyst declared {created_total:+.9f}"
        )
    if any(
        not (STOCK_MIN - 1e-9 <= value <= STOCK_MAX + 1e-9)
        for step in steps
        for value in step.stocks.values()
    ):
        issues.append("a vessel left its [0.05, 0.98] bounds")

    h_series = [step.h for step in steps]
    monotone = all(later > earlier for earlier, later in zip(h_series, h_series[1:]))
    if not monotone:
        issues.append(f"h is not strictly increasing: {h_series}")
    if h_series[-1] < 0.0:
        issues.append(f"final h {h_series[-1]:+.6f} does not clear the barrier")
    if h_series[-1] < target - 1e-9:
        issues.append(
            f"target h {target:.3f} not reached (final h {h_series[-1]:+.6f}); "
            "the mediator reservoir may be exhausted"
        )
    final_cert = MIZAN.verify(
        steps[-1].scores["A"] / 100.0, steps[-1].scores["B"] / 100.0
    )
    if not final_cert["safe"]:
        issues.append("final state is not certified safe by the Mizan barrier")

    return CotTrace(
        steps=steps,
        safe=bool(h_series[-1] >= 0.0 and not issues),
        monotone=monotone,
        total_stock_start=start_stock,
        total_stock_end=end_stock,
        issues=issues,
    )


def compile_trace(triad: Triad, target: float = TARGET_H) -> CotTrace:
    """Run the trace and raise :class:`CotError` if the gate rejects it."""
    trace = run_trace(triad, target)
    if trace.issues:
        raise CotError("; ".join(trace.issues))
    return trace


__all__ = [
    "CotError",
    "CotTrace",
    "StepPlan",
    "StepResult",
    "TARGET_H",
    "TOP_UP_LIMIT",
    "TOP_UP_STEP",
    "compile_trace",
    "plan_steps",
    "run_trace",
]
