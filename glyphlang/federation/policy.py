"""The non-sacrifice compact, as a pure deterministic function.

Three thresholds, and they are the ones the barrier already uses:

``DONOR_FLOOR`` (0.12)
    A node may only aid a neighbour when it is comfortably above the barrier.
``ISLAND_FLOOR`` (0.055)
    At or below this, a node closes its valves and goes islanded: it may not
    donate, and it stops receiving, so a neighbour's collapse cannot propagate.
``RECOVER_FLOOR`` (0.08)
    An islanded node stays sealed until it is back above this h, not merely back
    above zero -- hysteresis is what stops a flapping valve.

Aid is clamped by the coupling budget *and* by the donor's own safety margin, so
a donor can never donate itself into breach.  Nothing here decides a verdict:
``run_dag_trace`` still gates every plan this policy suggests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Tuple

from ..dag import COUPLING_BUDGET

#: The reciprocity operator: aid flows without creating stock at the junction.
AID_FORM = "form_6"
#: The pinch operator: a closed valve (``edge_factor == 0.0``).
PINCH_FORM = "form_8"

DONOR_FLOOR = 0.12
ISLAND_FLOOR = 0.055
RECOVER_FLOOR = 0.08
#: No donor may fall below this by donating.
SAFETY_FLOOR = 0.055


@dataclass(frozen=True)
class Decision:
    """What a node should do about one neighbour this tick."""

    action: str  # "aid" | "pinch" | "hold"
    form: str  # "" | "form_6" | "form_8"
    flux: float  # absolute stock authorised this tick
    weight: float  # coupling weight to request (0..1]
    islanded: bool
    reasons: Tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "form": self.form,
            "flux": round(self.flux, 6),
            "weight": round(self.weight, 6),
            "islanded": self.islanded,
            "reasons": list(self.reasons),
        }


def decide(
    local_h: float,
    neighbour_h: float,
    requested: float = COUPLING_BUDGET,
    budget: float = COUPLING_BUDGET,
    islanded: bool = False,
    target: float = 0.05,
) -> Decision:
    """Choose aid, pinch or hold for one neighbour, deterministically."""
    local_h = float(local_h)
    neighbour_h = float(neighbour_h)
    requested = max(0.0, min(float(budget), float(requested)))

    # An islanded node stays sealed until it has genuinely recovered.
    if islanded:
        if local_h >= RECOVER_FLOOR:
            return Decision(
                "hold", "", 0.0, 0.0, False, ("recovered above %.3f" % RECOVER_FLOOR,)
            )
        return Decision(
            "pinch",
            PINCH_FORM,
            0.0,
            1.0,
            True,
            ("islanded until h >= %.3f" % RECOVER_FLOOR,),
        )

    if local_h <= ISLAND_FLOOR:
        return Decision(
            "pinch",
            PINCH_FORM,
            0.0,
            1.0,
            True,
            ("local h %.4f <= %.3f" % (local_h, ISLAND_FLOOR),),
        )

    if neighbour_h < target:
        if local_h < DONOR_FLOOR:
            return Decision(
                "hold",
                "",
                0.0,
                0.0,
                False,
                (
                    "neighbour in breach but local h %.4f < donor floor %.3f"
                    % (local_h, DONOR_FLOOR),
                ),
            )
        authorised = min(requested, budget, local_h - SAFETY_FLOOR)
        if authorised <= 0.0:
            return Decision(
                "hold", "", 0.0, 0.0, False, ("no margin left to donate",)
            )
        return Decision(
            "aid",
            AID_FORM,
            authorised,
            min(1.0, authorised / budget) if budget else 0.0,
            False,
            (
                "neighbour h %.4f < target %.3f" % (neighbour_h, target),
                "clamped to %.4f by budget and safety floor" % authorised,
            ),
        )

    return Decision("hold", "", 0.0, 0.0, False, ("neighbour above target",))


__all__ = [
    "AID_FORM",
    "DONOR_FLOOR",
    "Decision",
    "ISLAND_FLOOR",
    "PINCH_FORM",
    "RECOVER_FLOOR",
    "SAFETY_FLOOR",
    "decide",
]
