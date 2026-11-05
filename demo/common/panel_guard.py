"""The 100 A panel guard: CT clamp amps -> vessel A -> J1772, with an exact limit.

Why this module lives in ``demo/`` and not in ``backend/``
---------------------------------------------------------
``glyphlang`` speaks in vessels normalised to ``[0.05, 0.98]``. A CT clamp speaks
in amps. Something has to translate, and the translation belongs to the
installation, not to the engine — ``ChannelConfig`` even refuses an inverted
range, which is exactly what a headroom map is.

The map is inverted on purpose: **a full vessel means an idle panel.** More
current means less headroom, so vessel ``A`` falls as ``I`` rises:

    A = clamp(0.98 - I / 256.0, 0.05, 0.98)

    20 A    -> 0.901875
    80 A    -> 0.667500
   116.75 A -> 0.523945

Two independent checks come out of this one reading, and they are deliberately
not merged:

* :func:`check_panel` is **exact** — it compares amps to amps. This is the
  guarantee an electrician cares about, and it holds to the last digit.
* ``margin_report`` gives the engine's own ``h`` for the same triad. ``h`` is a
  weighted slot-vector margin, *not* ``(A - theta) / (1 - theta)``, so its zero
  crossing is not at 80 A. It is reported as a secondary index and never used to
  derive amps.

The inverse map is likewise exact, which is what makes the guard hard to talk
around: a plan is judged on the amps *recovered from its own realised vessel*,
not on the amps it promised.

Run ``python demo/smart_grid/scenarios/guard_100a_panel.py`` for the demo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from backend.glyphlang.radical_grammar import STOCK_MAX, clamp_stock

#: 80 % continuous load on a 100 A breaker (OESC continuous-load practice).
PANEL_LIMIT_AMPS = 80.0
#: The breaker rating the limit is derived from; reported, never trusted.
PANEL_BREAKER_AMPS = 100.0
#: The affine half-span: 256 A sweeps the whole ``[0.98, 0.05]`` vessel range.
CT_SPAN_AMPS = 256.0

#: SAE J1772: 1 % of PWM duty authorises 0.6 A of AC current.
J1772_AMPS_PER_DUTY_PERCENT = 0.6
J1772_MIN_DUTY = 10.0
J1772_MAX_DUTY = 85.0
#: Below this the standard mandates a 10 % duty rather than a smaller one.
J1772_MIN_AMPS = J1772_MIN_DUTY * J1772_AMPS_PER_DUTY_PERCENT

#: The winter dinner peak that motivates the whole demo.
DINNER_PEAK_A = {
    "stove": 28.0,
    "dryer": 24.0,
    "heat_pump": 14.0,
    "water_heater": 18.75,
    "ev_charger": 32.0,
}


def headroom_to_vessel(amps: float) -> float:
    """Map CT amps onto vessel ``A`` (panel headroom), clamped to legal stock.

    Args:
        amps: total panel current in amps; may be negative or absurd.

    Returns:
        Vessel stock in ``[0.05, 0.98]``. 80.0 A maps to 0.6675 exactly.
    """
    return clamp_stock(STOCK_MAX - float(amps) / CT_SPAN_AMPS)


def vessel_to_headroom(vessel: float) -> float:
    """Recover amps from vessel ``A``: the inverse of :func:`headroom_to_vessel`."""
    return round((STOCK_MAX - float(vessel)) * CT_SPAN_AMPS, 6)


def amps_to_duty(amps: float) -> float:
    """Convert an authorised AC current into a J1772 duty-cycle percentage.

    Args:
        amps: current the charge point is allowed to draw.

    Returns:
        Duty in percent, rounded to 2 dp and clamped to ``[10, 85]`` — the range
        J1772 defines for AC charging.
    """
    duty = max(0.0, float(amps)) / J1772_AMPS_PER_DUTY_PERCENT
    return round(max(J1772_MIN_DUTY, min(J1772_MAX_DUTY, duty)), 2)


def duty_to_amps(duty: float) -> float:
    """Inverse of :func:`amps_to_duty`, rounded to 2 dp."""
    return round(float(duty) * J1772_AMPS_PER_DUTY_PERCENT, 2)


@dataclass(frozen=True)
class PanelVerdict:
    """One measured judgement about the panel, with the reason spelled out."""

    amps: float
    limit: float
    vessel: float
    ok: bool
    headroom_amps: float
    reason: str = ""

    def to_dict(self) -> dict:
        return {
            "panel_amps": round(self.amps, 6),
            "panel_limit_amps": self.limit,
            "headroom_amps": round(self.headroom_amps, 6),
            "vessel_a": round(self.vessel, 6),
            "ok": self.ok,
            "reason": self.reason,
        }


def check_panel(amps: float, limit: float = PANEL_LIMIT_AMPS) -> PanelVerdict:
    """Compare total panel current against the continuous limit, exactly.

    Args:
        amps: total current the panel would carry under this plan.
        limit: continuous limit in amps. Defaults to 80.0 — 80 % of 100 A.

    Returns:
        A :class:`PanelVerdict`. ``ok`` is true when ``amps <= limit``; the
        boundary is inclusive, so a plan sitting exactly on 80.0 A is legal.
    """
    amps = float(amps)
    limit = float(limit)
    headroom = limit - amps
    if amps <= limit:
        return PanelVerdict(amps, limit, headroom_to_vessel(amps), True, headroom)
    return PanelVerdict(
        amps,
        limit,
        headroom_to_vessel(amps),
        False,
        headroom,
        "panel %.2f A exceeds the %.1f A continuous limit by %.2f A"
        % (amps, limit, amps - limit),
    )


@dataclass(frozen=True)
class PanelReading:
    """A parsed Home Assistant payload: components in, totals out."""

    components: Dict[str, float] = field(default_factory=dict)
    line_l1_amps: Optional[float] = None
    line_l2_amps: Optional[float] = None

    @property
    def total_amps(self) -> float:
        """Itemised total, which is what the guard judges."""
        return round(sum(self.components.values()), 6)

    @property
    def measured_amps(self) -> Optional[float]:
        """``L1 + L2`` when Home Assistant sent both; ``None`` otherwise."""
        if self.line_l1_amps is None or self.line_l2_amps is None:
            return None
        return round(self.line_l1_amps + self.line_l2_amps, 6)

    def to_dict(self) -> dict:
        return {
            "components": {key: round(value, 6) for key, value in self.components.items()},
            "total_amps": self.total_amps,
            "line_l1_amps": self.line_l1_amps,
            "line_l2_amps": self.line_l2_amps,
            "measured_amps": self.measured_amps,
        }


#: Payload key -> component name, so one contract serves Home Assistant and the
#: scenario scripts.
COMPONENT_KEYS = {
    "stove_amps": "stove",
    "dryer_amps": "dryer",
    "heat_pump_amps": "heat_pump",
    "water_heater_amps": "water_heater",
    "ev_amps": "ev_charger",
}


def parse_panel_payload(payload: Optional[Dict[str, Any]]) -> PanelReading:
    """Read a Home Assistant sensor payload into a :class:`PanelReading`.

    Unknown keys are ignored, so an operator can add sensors without breaking the
    bridge. A missing appliance is treated as zero draw, which is what an absent
    appliance actually contributes.

    Args:
        payload: the JSON body Home Assistant POSTs.

    Returns:
        A :class:`PanelReading`. A ``water_heater`` state of ``"off"``/``false``
        contributes zero even when ``water_heater_amps`` is present, so HA can
        report the contactor state rather than the element's rating.
    """
    payload = payload or {}
    components: Dict[str, float] = {}
    for key, name in COMPONENT_KEYS.items():
        try:
            components[name] = max(0.0, float(payload.get(key, 0.0) or 0.0))
        except (TypeError, ValueError):
            components[name] = 0.0

    state = payload.get("water_heater")
    if isinstance(state, str) and state.strip().casefold() in {"off", "closed", "idle"}:
        components["water_heater"] = 0.0
    elif state is False or state == 0:
        components["water_heater"] = 0.0

    def _maybe_float(key: str) -> Optional[float]:
        try:
            value = payload.get(key)
            return None if value is None else float(value)
        except (TypeError, ValueError):
            return None

    return PanelReading(
        components=components,
        line_l1_amps=_maybe_float("panel_l1_amps"),
        line_l2_amps=_maybe_float("panel_l2_amps"),
    )


def shed(components: Dict[str, float], *names: str) -> Dict[str, float]:
    """Return the component map with ``names`` driven to zero (a shed plan)."""
    out = dict(components)
    for name in names:
        if name in out:
            out[name] = 0.0
    return out


__all__ = [
    "COMPONENT_KEYS",
    "CT_SPAN_AMPS",
    "DINNER_PEAK_A",
    "J1772_AMPS_PER_DUTY_PERCENT",
    "J1772_MAX_DUTY",
    "J1772_MIN_AMPS",
    "J1772_MIN_DUTY",
    "PANEL_BREAKER_AMPS",
    "PANEL_LIMIT_AMPS",
    "PanelReading",
    "PanelVerdict",
    "amps_to_duty",
    "check_panel",
    "duty_to_amps",
    "headroom_to_vessel",
    "parse_panel_payload",
    "shed",
    "vessel_to_headroom",
]
