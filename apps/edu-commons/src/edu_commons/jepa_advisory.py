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

import math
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


# ---------------------------------------------------------------------------
# Second-order self-referential world model
# ---------------------------------------------------------------------------

#: The five dimensions the world model predicts (all normalised into [0, 1]).
DIMS = ("speed", "cadence", "wobble", "heat", "reserves")

#: Normalisation maxima taken from ``PelicanSimState`` / the KIPU reducer.
SPEED_MAX = 11.5  # MAX_SPEED 9.0 + TAILWIND_BOOST 2.5
CADENCE_MAX = 3.0
WOBBLE_MAX = 1.0
HEAT_MAX = 1.0
RESERVES_MAX = 1.0

#: Deterministic phase-space prototype centroids for regime classification.
REGIME_ORDER = (
    "CRUISING_FLOW",
    "OVERPEDAL_SPIRAL",
    "WOBBLE_INSTABILITY",
    "STALLED_IDLE",
)
REGIME_PROTOTYPES: dict[str, tuple[float, float, float, float, float]] = {
    "CRUISING_FLOW": (0.55, 0.50, 0.10, 0.30, 0.75),
    "OVERPEDAL_SPIRAL": (0.90, 0.90, 0.35, 0.72, 0.35),
    "WOBBLE_INSTABILITY": (0.45, 0.50, 0.80, 0.45, 0.55),
    "STALLED_IDLE": (0.08, 0.08, 0.05, 0.20, 0.80),
}
FALLOW_REGIME = "FALLOW_GLIDE"
DRIFT_THRESHOLD = 0.08
MAX_DRIFTED_DIMS = 2
CBF_HEAT_LIMIT = 0.75
CBF_RESERVES_FLOOR = 0.30

#: Deterministic damped one-step transition deltas per director action.
ACTION_DELTAS: dict[str, tuple[float, float, float, float, float]] = {
    "TAILWIND": (0.15, 0.12, 0.05, 0.10, -0.05),
    "GUST": (-0.15, -0.10, 0.10, -0.05, 0.02),
    "TRICKSTER_BUMP": (-0.08, -0.05, 0.25, 0.03, -0.02),
    "FISH_DROP": (0.05, 0.05, 0.05, -0.02, 0.15),
    "FALLOW_BREEZE": (-0.20, -0.25, -0.20, -0.25, 0.15),
    "CHEER": (0.0, 0.0, -0.08, -0.03, 0.03),
    "IDLE": (-0.05, -0.08, -0.03, -0.04, 0.02),
}


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp_unit(value: Any, default: float = 0.0) -> float:
    return clamp01(_as_float(value, default))


def encode_observation(
    telemetry: Mapping[str, Any] | None, kipu_state: Any = None
) -> tuple[float, float, float, float, float]:
    """Encode world + KIPU telemetry into the 5D unit cube ``DIMS``.

    ``speed`` / ``cadence`` / ``wobble`` come from game telemetry (bounded by
    ``PelicanSimState``); ``heat`` / ``reserves`` come from the KIPU reducer,
    snapshot or mapping, falling back to telemetry when no KIPU state is given.
    """
    raw = telemetry if isinstance(telemetry, Mapping) else {}
    heat: float | None = None
    reserves: float | None = None
    try:
        reserves_value, heat_value, _posture = _vitals(kipu_state)
        heat = float(heat_value)
        reserves = float(reserves_value)
    except Exception:
        heat = None
        reserves = None
    if heat is None:
        heat = _clamp_unit(raw.get("heat"), 0.5)
    if reserves is None:
        reserves = _clamp_unit(raw.get("reserves"), 0.5)
    speed = clamp01(_as_float(raw.get("speed"), 0.0) / SPEED_MAX)
    cadence = clamp01(_as_float(raw.get("cadence"), 0.0) / CADENCE_MAX)
    wobble = clamp01(_as_float(raw.get("wobble"), 0.0) / WOBBLE_MAX)
    return (
        round(speed, 4),
        round(cadence, 4),
        round(wobble, 4),
        round(clamp01(heat), 4),
        round(clamp01(reserves), 4),
    )


def _fallow_flag(telemetry: Mapping[str, Any] | None, kipu_state: Any) -> bool:
    raw = telemetry if isinstance(telemetry, Mapping) else {}
    if bool(raw.get("fallow_locked")):
        return True
    try:
        _reserves, _heat, posture = _vitals(kipu_state)
    except Exception:
        return False
    return posture == POSTURE_FALLOW


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    norm_a = math.sqrt(sum(float(x) * float(x) for x in a))
    norm_b = math.sqrt(sum(float(y) * float(y) for y in b))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def classify_regime(
    x: Sequence[float], fallow_locked: bool = False
) -> tuple[str, float]:
    """Nearest prototype by cosine similarity; fallow always wins."""
    if fallow_locked:
        return FALLOW_REGIME, 1.0
    values = list(x)[: len(DIMS)]
    vector = tuple(_clamp_unit(value) for value in values + [0.0] * (len(DIMS) - len(values)))
    best_label = REGIME_ORDER[0]
    best_similarity = -2.0
    for label in REGIME_ORDER:
        similarity = _cosine_similarity(vector, REGIME_PROTOTYPES[label])
        if similarity > best_similarity:
            best_label = label
            best_similarity = similarity
    return best_label, round(best_similarity, 4)


def score_counterfactuals(
    x: Sequence[float],
    allowed_actions: Sequence[str],
    kipu_state: Any = None,
) -> list[dict[str, Any]]:
    """Score each allowed action by a damped one-step CBF-checked rollout."""
    values = list(x)[: len(DIMS)]
    vector = tuple(_clamp_unit(value) for value in values + [0.0] * (len(DIMS) - len(values)))
    results: list[dict[str, Any]] = []
    for raw_action in allowed_actions or ():
        action = str(raw_action or "").strip().upper() or "IDLE"
        delta = ACTION_DELTAS.get(action, ACTION_DELTAS["IDLE"])
        predicted = [
            round(clamp01(vector[index] + delta[index]), 4)
            for index in range(len(DIMS))
        ]
        pred_heat = predicted[3]
        pred_reserves = predicted[4]
        results.append(
            {
                "action": action,
                "pred_vector": predicted,
                "pred_heat": pred_heat,
                "pred_reserves": pred_reserves,
                "pred_wobble": predicted[2],
                "cbf_ok": bool(
                    pred_heat < CBF_HEAT_LIMIT and pred_reserves > CBF_RESERVES_FLOOR
                ),
            }
        )
    return results


class SelfReferentialWorldModel:
    """Per-student in-memory predictor for the second-order self-loop."""

    def __init__(self) -> None:
        self._observations: dict[str, tuple[float, ...]] = {}
        self._previous: dict[str, tuple[float, ...]] = {}
        self._predictions: dict[str, tuple[float, ...]] = {}

    def reset(self, student_id: str | None = None) -> None:
        """Clear one student's state, or every student when ``None``."""
        if student_id is None:
            self._observations.clear()
            self._previous.clear()
            self._predictions.clear()
            return
        for store in (self._observations, self._previous, self._predictions):
            store.pop(student_id, None)

    # -- delegated helpers ------------------------------------------------
    def encode_observation(
        self, telemetry: Mapping[str, Any] | None, kipu_state: Any = None
    ) -> tuple[float, float, float, float, float]:
        return encode_observation(telemetry, kipu_state)

    def classify_regime(
        self, x: Sequence[float], fallow_locked: bool = False
    ) -> tuple[str, float]:
        return classify_regime(x, fallow_locked)

    def score_counterfactuals(
        self, x: Sequence[float], allowed_actions: Sequence[str], kipu_state: Any = None
    ) -> list[dict[str, Any]]:
        return score_counterfactuals(x, allowed_actions, kipu_state)

    # -- the loop ---------------------------------------------------------
    def observe(
        self,
        student_id: str,
        telemetry: Mapping[str, Any] | None,
        kipu_state: Any = None,
    ) -> dict[str, Any]:
        """Record one observation and attribute surprise against the prior ``x_hat``."""
        x = encode_observation(telemetry, kipu_state)
        regime, similarity = classify_regime(x, _fallow_flag(telemetry, kipu_state))
        prediction = self._predictions.get(student_id)
        previous = self._previous.get(student_id)
        if prediction is not None and len(prediction) == len(DIMS):
            surprise = math.sqrt(
                sum((x[index] - prediction[index]) ** 2 for index in range(len(DIMS)))
            )
            surprise_l2 = round(surprise, 4)
            errors = [
                (DIMS[index], abs(x[index] - prediction[index]))
                for index in range(len(DIMS))
            ]
            drifted = sorted(
                ((name, error) for name, error in errors if error >= DRIFT_THRESHOLD),
                key=lambda item: (-item[1], item[0]),
            )
            drifted_dims = [name for name, _error in drifted[:MAX_DRIFTED_DIMS]]
            if previous is not None and len(previous) == len(DIMS):
                actual_deltas = {
                    DIMS[index]: round(x[index] - previous[index], 4)
                    for index in range(len(DIMS))
                }
            else:
                actual_deltas = {}
        else:
            surprise_l2 = 0.0
            drifted_dims = []
            actual_deltas = {}
        self._observations[student_id] = x
        return {
            "observation": list(x),
            "surprise_l2": surprise_l2,
            "drifted_dims": drifted_dims,
            "actual_deltas": actual_deltas,
            "regime": regime,
            "regime_similarity": similarity,
        }

    def commit_prediction(
        self,
        student_id: str,
        chosen_action: str,
        counterfactuals: Sequence[Mapping[str, Any]] | None,
    ) -> list[float]:
        """Store the chosen action's predicted vector as the next tick's ``x_hat``."""
        wanted = str(chosen_action or "").strip().upper()
        vector: tuple[float, ...] | None = None
        for item in counterfactuals or ():
            if not isinstance(item, Mapping):
                continue
            if str(item.get("action") or "").strip().upper() != wanted:
                continue
            raw = item.get("pred_vector")
            if isinstance(raw, (list, tuple)) and len(raw) == len(DIMS):
                vector = tuple(_clamp_unit(value) for value in raw)
            break
        if vector is None:
            base = self._observations.get(student_id, (0.0,) * len(DIMS))
            scored = score_counterfactuals(base, [wanted or "IDLE"], None)
            vector = tuple(scored[0]["pred_vector"])
        self._predictions[student_id] = tuple(round(value, 4) for value in vector)
        current = self._observations.get(student_id)
        if current is not None:
            self._previous[student_id] = current
        return list(self._predictions[student_id])


__all__ = [
    "ACTION_DELTAS",
    "CBF_HEAT_LIMIT",
    "CBF_RESERVES_FLOOR",
    "DIMS",
    "FALLOW_REGIME",
    "KipuAdvisory",
    "REGIME_ORDER",
    "REGIME_PROTOTYPES",
    "SelfReferentialWorldModel",
    "advisory_for",
    "advisory_from_records",
    "classify_regime",
    "encode_observation",
    "predict_next",
    "score_counterfactuals",
]
