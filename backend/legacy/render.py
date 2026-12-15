"""Render bindings: ethological morphing, palette and Web Audio instructions.

The same latent state is annotated with client-facing rendering instructions.
The browser is free to ignore them (accessibility, reduced motion, mute), but
the bindings make the intended sensory contract explicit and testable.

Safe state -> warm palette, rounded geometry, perfect-fifth sine drone.
Violation -> cooler warning palette, spiky geometry, tritone triangle tone.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict

from .hso import EthologicalParams

SAFE_ACCENT = "#6ef0bb"
WARNING_ACCENT = "#ff6b81"


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


@dataclass(frozen=True)
class RenderTuning:
    safe_kelvin: int
    warning_kelvin: int
    roundness: float
    spikiness: float
    gain: float
    show_metrics: bool


TUNINGS: Dict[str, RenderTuning] = {
    "toddler": RenderTuning(3800, 6200, 0.96, 0.00, 0.050, False),
    "archetype": RenderTuning(4200, 6800, 0.85, 0.05, 0.065, False),
    "expert": RenderTuning(5000, 7200, 0.62, 0.12, 0.040, True),
}


def render_bindings(
    ethology: EthologicalParams,
    h_risk: float,
    level: str = "archetype",
    source: str = "consensus",
    accent: str = SAFE_ACCENT,
) -> dict:
    """Build one level-specific render contract.

    ``h_risk`` is the margin the UI should communicate.  The pipeline passes
    the consensus margin when consensus converged, otherwise the worst margin
    of the linear compromise.
    """
    tuning = TUNINGS.get(level, TUNINGS["archetype"])
    h_risk = float(h_risk)
    violation = clamp01(-h_risk / 0.40)
    safe = h_risk >= 0.0
    roundness = clamp01(tuning.roundness - 0.65 * violation)
    spikiness = clamp01(tuning.spikiness + 0.60 * violation)
    kelvin = int(
        round(
            tuning.safe_kelvin
            + (tuning.warning_kelvin - tuning.safe_kelvin) * violation
        )
    )
    interval = "perfect_fifth" if safe else "tritone"
    ratio = 1.5 if safe else math.sqrt(2.0)
    waveform = "sine" if safe else "triangle"
    bpm = int(round(max(40.0, min(140.0, 50.0 + 40.0 * ethology.arousal + 35.0 * violation))))
    return {
        "level": level if level in TUNINGS else "archetype",
        "source": source,
        "h_risk": round(h_risk, 6),
        "violation": round(violation, 6),
        "safe": bool(safe),
        "palette": {
            "accent": accent if safe else WARNING_ACCENT,
            "warning": WARNING_ACCENT,
            "safe_kelvin": tuning.safe_kelvin,
            "warning_kelvin": tuning.warning_kelvin,
            "kelvin": kelvin,
        },
        "geometry": {
            "vertices": 8,
            "roundness": round(roundness, 6),
            "spikiness": round(spikiness, 6),
            "liquid_amplitude": round(0.05 + 0.10 * violation, 6),
        },
        "audio": {
            "carrier_hz": round(float(ethology.solfeggio_hz), 3),
            "interval": interval,
            "ratio": round(float(ratio), 6),
            "waveform": waveform,
            "bpm": bpm,
            "gain": round(tuning.gain * (1.0 - 0.25 * violation), 6),
        },
        "content": {
            "show_metrics": tuning.show_metrics,
            "show_equations": tuning.show_metrics,
            "show_causal_flow": level != "toddler",
        },
    }


def render_all(
    ethology: EthologicalParams,
    h_risk: float,
    source: str = "consensus",
) -> Dict[str, Any]:
    return {
        level: render_bindings(ethology, h_risk, level, source)
        for level in ("toddler", "archetype", "expert")
    }
