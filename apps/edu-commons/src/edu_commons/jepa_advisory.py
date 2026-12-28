"""The JEPA-style advisory: predict the next KIPU tick and warn before fallow.

A tiny latent-drift monitor that sits between the KIPU reducer and the coach:
it extrapolates the next ``(reserves, heat)`` pair from the last samples and
decides whether the *grace valve* should open — i.e. whether the graph is
drifting toward ``FALLOW_LOCK`` while there is still time to soften the next
turn. No torch, no learned model: pure arithmetic, deterministic, stdlib only.

Used by ``server_mount`` (``GET /api/kipu/advisory``) and by the KIPU HUDs, so
Pyxel, UPBGE and the coach all agree on *when* to soften.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from core.harness.canonical import canonical_sha256, quantize
from core.harness.charter import require
from core.harness.numeric import clamp01

from .cognitive_planner import grace_valve_advisory
from .edu_kipu_reducer import POSTURE_FALLOW
from .manifest_schema import EduCartridgeManifest


@dataclass(frozen=True)
class KipuAdvisory:
    """What the drift monitor thinks about the next tick."""

    grace_valve: bool
    drift: float
    predicted_reserves: float
    predicted_heat: float
    ticks_to_fallow: int | None
    note: str
    posture: str

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "drift": quantize(self.drift),
            "grace_valve": bool(self.grace_valve),
            "note": self.note,
            "posture": self.posture,
            "predicted_heat": quantize(self.predicted_heat),
            "predicted_reserves": quantize(self.predicted_reserves),
            "ticks_to_fallow": self.ticks_to_fallow,
        }

    def digest(self) -> str:
        return canonical_sha256(self.to_canonical_dict())


def _extrapolate(samples: Sequence[float], current: float) -> float:
    """One-step damped linear extrapolation, clamped into [0, 1]."""
    values = [clamp01(value) for value in samples]
    if not values:
        return clamp01(current)
    if len(values) == 1:
        return clamp01(values[-1])
    slope = values[-1] - values[-2]
    return clamp01(values[-1] + 0.5 * slope)


def predict_next(reserves: Sequence[float], heat: Sequence[float]) -> tuple[float, float]:
    """Predict the next ``(reserves, heat)`` from recent samples."""
    reserve_tail = list(reserves[-4:])
    heat_tail = list(heat[-4:])
    current_reserve = reserve_tail[-1] if reserve_tail else 0.5
    current_heat = heat_tail[-1] if heat_tail else 0.5
    return (
        round(_extrapolate(reserve_tail, current_reserve), 4),
        round(_extrapolate(heat_tail, current_heat), 4),
    )


def _vitals(kipu_state: Any) -> tuple[float, float, str]:
    """Accept a reducer, a snapshot or a mapping -> ``(reserves, heat, posture)``."""
    if hasattr(kipu_state, "to_cybernetic_graph_snapshot"):
        kipu_state = kipu_state.to_cybernetic_graph_snapshot()
    if isinstance(kipu_state, Mapping):
        reserves = kipu_state.get("reserves", 0.5)
        heat = kipu_state.get("heat", 0.5)
        posture = str(kipu_state.get("posture", "NOMINAL"))
    elif hasattr(kipu_state, "scalar") and hasattr(kipu_state, "posture"):
        reserves = kipu_state.scalar("reserves")
        heat = kipu_state.scalar("heat")
        posture = str(kipu_state.posture)
    else:
        raise ValueError(
            "kipu_state must be a reducer, a snapshot or a mapping, got %s"
            % type(kipu_state).__name__
        )
    return clamp01(reserves, "reserves"), clamp01(heat, "heat"), posture


def advisory_for(
    manifest: EduCartridgeManifest,
    kipu_state: Any,
    reserve_history: Sequence[float] | None = None,
    heat_history: Sequence[float] | None = None,
) -> KipuAdvisory:
    """Decide whether the grace valve should open, and why."""
    reserves, heat, posture = _vitals(kipu_state)
    thresholds = manifest.fallow_thresholds()
    predicted_reserves, predicted_heat = predict_next(
        list(reserve_history or []) + [reserves],
        list(heat_history or []) + [heat],
    )
    grace = grace_valve_advisory(manifest, kipu_state)
    # 1.0 == standing on the enter band, 0.0 == cold and full.
    drift = max(
        heat / max(float(thresholds.enter_heat), 1e-6),
        (1.0 - reserves) / max(1.0 - float(thresholds.enter_reserves), 1e-6),
    )
    drift = round(min(1.0, max(0.0, drift)), 4)
    ticks_to_fallow: int | None = None
    if posture == POSTURE_FALLOW:
        ticks_to_fallow = 0
    elif (
        predicted_heat >= float(thresholds.enter_heat)
        or predicted_reserves <= float(thresholds.enter_reserves)
    ):
        ticks_to_fallow = 1
    if posture == POSTURE_FALLOW:
        note = "FALLOW_LOCK latched — glide mode: coast, breathe, no new milestone"
    elif grace:
        note = "drifting toward fallow (heat %.2f, reserves %.2f) — grace valve open" % (
            heat,
            reserves,
        )
    else:
        note = "steady (heat %.2f, reserves %.2f, drift %.2f)" % (heat, reserves, drift)
    return KipuAdvisory(
        grace_valve=bool(grace),
        drift=drift,
        predicted_reserves=predicted_reserves,
        predicted_heat=predicted_heat,
        ticks_to_fallow=ticks_to_fallow,
        note=note,
        posture=posture,
    )


def advisory_from_records(
    records: Sequence[Mapping[str, Any]], manifest: EduCartridgeManifest
) -> KipuAdvisory:
    """Rebuild the advisory from archived records (``sim_archive.jsonl`` rows)."""
    require(isinstance(records, (list, tuple)), "records must be a sequence")
    reserves: list[float] = []
    heat: list[float] = []
    latest_posture = "NOMINAL"
    for record in records:
        kipu = record.get("kipu") if isinstance(record, Mapping) else None
        if not isinstance(kipu, Mapping):
            continue
        if "reserves" in kipu:
            reserves.append(float(kipu["reserves"]))
        if "heat" in kipu:
            heat.append(float(kipu["heat"]))
        if "posture" in kipu:
            latest_posture = str(kipu["posture"])
    if not reserves and not heat:
        return advisory_for(
            manifest, {"reserves": 0.5, "heat": 0.5, "posture": latest_posture}
        )
    current = {
        "reserves": reserves[-1] if reserves else 0.5,
        "heat": heat[-1] if heat else 0.5,
        "posture": latest_posture,
    }
    return advisory_for(manifest, current, reserves[:-1], heat[:-1])


__all__ = ["KipuAdvisory", "advisory_for", "advisory_from_records", "predict_next"]
