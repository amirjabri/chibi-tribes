"""Standalone pure-stdlib JEPA sidecar for the 3-organism tribal circle.

The sidecar owns a small deterministic predictor: a pooled trunk shared by all
three organisms plus three private predictor heads (one per organism). The
tribal circle talks to it over a tiny loopback JSON HTTP server in one batched
``/step_tribe`` call per tick, commits the verified Glyphlan decree through
``/commit_tribe`` so every private head predicts its next latent, and runs
two-phase wake-sleep training through ``/train_offline``:

* Phase 1 — pooled trunk training with a VICReg-style invariance / variance /
  covariance objective and an EMA shadow trunk.
* Phase 2 — trunk frozen; each private head trains on that organism's isolated
  transitions behind a shadow-CBF rollback gate.

Everything is deterministic pure Python (no NumPy / PyTorch), so the sidecar
runs on the same Intel laptop as the harness and produces byte-stable JSON.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import socket
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping, Sequence

WORLD_DIM = 8
SELF_DIM = 6
HIDDEN_DIM = 8
ACTION_DIM = 9
INPUT_DIM = WORLD_DIM + SELF_DIM + ACTION_DIM
OUTPUT_DIM = SELF_DIM
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8787
DEFAULT_TIMEOUT_S = 0.75
DEFAULT_HORIZON = 5
EMA_DECAY = 0.9
ORGANISMS: tuple[str, ...] = (
    "harbor_keeper",
    "tide_weaver",
    "seat6_trickster",
)
DIMS: tuple[str, ...] = ("speed", "cadence", "wobble", "heat", "reserves")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

REGIME_ORDER: tuple[str, ...] = (
    "CRUISING_FLOW",
    "OVERPEDAL_SPIRAL",
    "WOBBLE_INSTABILITY",
    "STALLED_IDLE",
)
REGIME_PROTOTYPES: dict[str, tuple[float, ...]] = {
    "CRUISING_FLOW": (0.55, 0.50, 0.10, 0.30, 0.75),
    "OVERPEDAL_SPIRAL": (0.90, 0.90, 0.35, 0.72, 0.35),
    "WOBBLE_INSTABILITY": (0.45, 0.50, 0.80, 0.45, 0.55),
    "STALLED_IDLE": (0.08, 0.08, 0.05, 0.20, 0.80),
}
FALLOW_REGIME = "FALLOW_GLIDE"

GLYPH_TO_LEGACY: dict[str, str] = {
    "FLOW_TAILWIND": "TAILWIND",
    "CROSSWIND_GUST": "GUST",
    "TIDE_DROP": "FISH_DROP",
    "SEAT6_DAMP": "TRICKSTER_BUMP",
    "FALLOW_HUSH": "FALLOW_BREEZE",
    "KULA_OFFER": "CHEER",
    "KULA_CIRCULATE": "FISH_DROP",
    "KINTSUGI_MEND": "CHEER",
    "PACE_CHEER": "CHEER",
}
LEGACY_TO_GLYPH: dict[str, str] = {
    "TAILWIND": "FLOW_TAILWIND",
    "GUST": "CROSSWIND_GUST",
    "FISH_DROP": "TIDE_DROP",
    "TRICKSTER_BUMP": "SEAT6_DAMP",
    "FALLOW_BREEZE": "FALLOW_HUSH",
    "CHEER": "PACE_CHEER",
}
LEGACY_ACTIONS: tuple[str, ...] = (
    "CHEER",
    "TAILWIND",
    "GUST",
    "FISH_DROP",
    "TRICKSTER_BUMP",
    "FALLOW_BREEZE",
)
GLYPH_DEFAULT_PARAMS: dict[str, tuple[float, float, float]] = {
    "FLOW_TAILWIND": (0.35, 0.0, 0.6),
    "CROSSWIND_GUST": (-0.15, 0.0, 0.6),
    "TIDE_DROP": (0.10, 0.0, 0.6),
    "SEAT6_DAMP": (-0.65, 0.0, 0.85),
    "FALLOW_HUSH": (0.0, 0.0, 0.3),
    "KULA_OFFER": (0.25, 0.5, 0.6),
    "KULA_CIRCULATE": (0.30, 0.75, 0.6),
    "KINTSUGI_MEND": (0.20, 0.0, 0.6),
    "PACE_CHEER": (0.15, 0.0, 0.6),
}


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp01(value: Any, default: float = 0.0) -> float:
    return _clamp(_safe_float(value, default), 0.0, 1.0)


def _round_vec(vec: Sequence[float], places: int = 6) -> list[float]:
    return [round(_safe_float(value), places) for value in vec]


def _pad(vec: Any, dim: int, default: float = 0.0) -> list[float]:
    if isinstance(vec, Mapping):
        vec = list(vec.values())
    if not isinstance(vec, (list, tuple)):
        return [default] * dim
    values = [_safe_float(value, default) for value in vec[:dim]]
    if len(values) < dim:
        values.extend([default] * (dim - len(values)))
    return values


def loopback_url_ok(url: str) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and (parts.hostname or "") in LOOPBACK_HOSTS


def _is_loopback_host(host: str) -> bool:
    return str(host or "") in LOOPBACK_HOSTS


class _Lcg:
    """Tiny deterministic RNG (pure Python, platform independent)."""

    def __init__(self, seed: int) -> None:
        self.state = int(seed) & 0xFFFFFFFF

    def random(self) -> float:
        self.state = (1664525 * self.state + 1013904223) & 0xFFFFFFFF
        return self.state / 4294967296.0

    def uniform(self, low: float, high: float) -> float:
        return low + (high - low) * self.random()


def _new_matrix(
    rows: int, cols: int, rng: _Lcg, scale: float = 0.35
) -> list[list[float]]:
    return [
        [round(rng.uniform(-scale, scale), 6) for _ in range(cols)]
        for _ in range(rows)
    ]


def _copy_matrix(matrix: Sequence[Sequence[float]]) -> list[list[float]]:
    return [list(row) for row in matrix]


def _copy_vec(vector: Sequence[float]) -> list[float]:
    return list(vector)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    norm_a = math.sqrt(sum(float(x) * float(x) for x in a))
    norm_b = math.sqrt(sum(float(y) * float(y) for y in b))
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def classify_regime(
    vec: Sequence[float], fallow_locked: bool = False
) -> tuple[str, float]:
    if fallow_locked:
        return FALLOW_REGIME, 1.0
    values = list(vec)[: len(DIMS)]
    if len(values) < len(DIMS):
        values.extend([0.0] * (len(DIMS) - len(values)))
    best_label = REGIME_ORDER[0]
    best_similarity = -2.0
    for label in REGIME_ORDER:
        similarity = _cosine(values, REGIME_PROTOTYPES[label])
        if similarity > best_similarity:
            best_label = label
            best_similarity = similarity
    return best_label, round(best_similarity, 4)


def encode_action(
    glyph: str | None = None,
    params: Mapping[str, Any] | None = None,
    legacy_action: str | None = None,
) -> list[float]:
    """Encode a Glyphlan/legacy intervention as a deterministic 9D vector."""
    raw_glyph = str(glyph or "").strip().upper()
    raw_legacy = str(legacy_action or "").strip().upper()
    if raw_glyph not in GLYPH_TO_LEGACY:
        raw_glyph = LEGACY_TO_GLYPH.get(raw_legacy, "PACE_CHEER")
    default_coupling, default_kula, default_intensity = GLYPH_DEFAULT_PARAMS.get(
        raw_glyph, (0.0, 0.0, 0.5)
    )
    raw_params = params if isinstance(params, Mapping) else {}
    coupling = _clamp(
        _safe_float(raw_params.get("coupling", default_coupling), default_coupling),
        -0.75,
        0.75,
    )
    kula_delta = _clamp(
        _safe_float(raw_params.get("kula_delta", default_kula), default_kula),
        0.0,
        1.5,
    )
    intensity = _clamp01(
        raw_params.get("intensity", default_intensity),
        default_intensity,
    )
    legacy = (
        raw_legacy
        if raw_legacy in LEGACY_ACTIONS
        else GLYPH_TO_LEGACY[raw_glyph]
    )
    one_hot = [1.0 if name == legacy else 0.0 for name in LEGACY_ACTIONS]
    return [
        round(coupling / 0.75, 6),
        round(kula_delta / 1.5, 6),
        round(intensity, 6),
    ] + one_hot


def _cbf_utility(next_self: Sequence[float]) -> float:
    heat = _safe_float(next_self[3], 0.5) if len(next_self) > 3 else 0.5
    reserves = _safe_float(next_self[4], 0.5) if len(next_self) > 4 else 0.5
    wobble = _safe_float(next_self[2], 0.0) if len(next_self) > 2 else 0.0
    violation = max(0.0, heat - 0.65) + max(0.0, 0.35 - reserves)
    return round(-violation - 0.25 * wobble - 0.1 * abs(heat - 0.45), 6)


def _cbf_violation(next_self: Sequence[float]) -> int:
    heat = _safe_float(next_self[3], 0.5) if len(next_self) > 3 else 0.5
    reserves = _safe_float(next_self[4], 0.5) if len(next_self) > 4 else 0.5
    return 1 if (heat >= 0.75 or reserves <= 0.30) else 0


DEFAULT_CANDIDATE_GLYPHS: dict[str, tuple[str, ...]] = {
    "harbor_keeper": (
        "FLOW_TAILWIND",
        "CROSSWIND_GUST",
        "PACE_CHEER",
        "FALLOW_HUSH",
    ),
    "tide_weaver": (
        "KULA_CIRCULATE",
        "KULA_OFFER",
        "CROSSWIND_GUST",
        "FALLOW_HUSH",
    ),
    "seat6_trickster": (
        "SEAT6_DAMP",
        "CROSSWIND_GUST",
        "KINTSUGI_MEND",
        "FALLOW_HUSH",
    ),
}
DEFAULT_SELF_VEC: tuple[float, ...] = (0.0, 0.0, 0.0, 0.5, 0.5, 0.25)


class JepaSidecar:
    """Deterministic pooled trunk + three private organism predictor heads."""

    def __init__(
        self,
        *,
        seed: int = 0xC0FFEE,
        hidden_dim: int = HIDDEN_DIM,
        ema_decay: float = EMA_DECAY,
    ) -> None:
        self.seed = int(seed)
        self.hidden_dim = int(hidden_dim)
        self.input_dim = WORLD_DIM + SELF_DIM + ACTION_DIM
        self.ema_decay = _clamp(float(ema_decay), 0.0, 0.999)
        rng = _Lcg(self.seed)
        self.trunk_weights = _new_matrix(self.hidden_dim, self.input_dim, rng)
        self.trunk_bias = [0.0] * self.hidden_dim
        self.ema_trunk_weights = _copy_matrix(self.trunk_weights)
        self.ema_trunk_bias = _copy_vec(self.trunk_bias)
        self.hidden_scale = [1.0] * self.hidden_dim
        self.hidden_offset = [0.0] * self.hidden_dim
        self.head_weights: dict[str, list[list[float]]] = {}
        self.head_bias: dict[str, list[float]] = {}
        self.head_trained: set[str] = set()
        for index, organism in enumerate(ORGANISMS):
            head_rng = _Lcg(self.seed + 1009 * (index + 1))
            self.head_weights[organism] = _new_matrix(
                SELF_DIM, self.hidden_dim, head_rng, scale=0.25
            )
            self.head_bias[organism] = [0.0] * SELF_DIM
        self._sessions: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self.step_count = 0
        self.commit_count = 0
        self.training_count = 0
        self.last_training: dict[str, Any] | None = None

    def _trunk_forward(
        self,
        input_vec: Sequence[float],
        weights: Sequence[Sequence[float]],
        bias: Sequence[float],
    ) -> list[float]:
        hidden: list[float] = []
        for unit, (row, offset) in enumerate(zip(weights, bias)):
            total = float(offset)
            for index, weight in enumerate(row):
                if index < len(input_vec):
                    total += float(weight) * float(input_vec[index])
            value = math.tanh(total)
            hidden.append(
                value * self.hidden_scale[unit]
                + self.hidden_offset[unit]
            )
        return hidden

    @staticmethod
    def _head_forward(
        hidden: Sequence[float],
        weights: Sequence[Sequence[float]],
        bias: Sequence[float],
    ) -> list[float]:
        output: list[float] = []
        for row, offset in zip(weights, bias):
            total = float(offset)
            for index, weight in enumerate(row):
                if index < len(hidden):
                    total += float(weight) * float(hidden[index])
            output.append(total)
        return output

    def _predict(
        self,
        world: Sequence[float],
        self_vec: Sequence[float],
        action_vec: Sequence[float],
        organism: str,
        *,
        trunk_w: Sequence[Sequence[float]] | None = None,
        trunk_b: Sequence[float] | None = None,
        head_w: Sequence[Sequence[float]] | None = None,
        head_b: Sequence[float] | None = None,
    ) -> list[float]:
        input_vec = list(world) + list(self_vec) + list(action_vec)
        hidden = self._trunk_forward(
            input_vec,
            self.trunk_weights if trunk_w is None else trunk_w,
            self.trunk_bias if trunk_b is None else trunk_b,
        )
        return self._head_forward(
            hidden,
            self.head_weights[organism] if head_w is None else head_w,
            self.head_bias[organism] if head_b is None else head_b,
        )

    @staticmethod
    def _remap_head(
        weights: Sequence[Sequence[float]],
        bias: Sequence[float],
        alphas: Sequence[float],
        betas: Sequence[float],
    ) -> tuple[list[list[float]], list[float]]:
        remapped_weights: list[list[float]] = []
        remapped_bias: list[float] = []
        for row, offset in zip(weights, bias):
            remapped_weights.append(
                [
                    float(weight) * float(alphas[index])
                    for index, weight in enumerate(row)
                ]
            )
            remapped_bias.append(
                float(offset)
                + sum(
                    float(weight) * float(betas[index])
                    for index, weight in enumerate(row)
                )
            )
        return remapped_weights, remapped_bias

    def _normalize_hidden_geometry(
        self,
        pooled: Sequence[Mapping[str, Any]],
        target_std: float = 0.25,
    ) -> tuple[list[float], list[float]]:
        """VICReg variance target: standardize each trunk dim to target_std.

        Returns ``(alphas, betas)`` so linear heads can be remapped exactly
        (``h_old = alpha * h_new + beta``) without changing predictions.
        """
        if not pooled:
            return (
                [1.0] * self.hidden_dim,
                [0.0] * self.hidden_dim,
            )
        rows = []
        for sample in pooled:
            input_vec = (
                list(sample["world"])
                + list(sample["self"])
                + list(sample["action"])
            )
            rows.append(
                self._trunk_forward(
                    input_vec, self.trunk_weights, self.trunk_bias
                )
            )
        count = float(len(rows))
        means = [
            sum(row[j] for row in rows) / count
            for j in range(self.hidden_dim)
        ]
        stds = [
            math.sqrt(
                sum((row[j] - means[j]) ** 2 for row in rows) / count
                + 1e-8
            )
            for j in range(self.hidden_dim)
        ]
        old_scale = list(self.hidden_scale)
        old_offset = list(self.hidden_offset)
        new_scale: list[float] = []
        new_offset: list[float] = []
        alphas: list[float] = []
        betas: list[float] = []
        for j in range(self.hidden_dim):
            factor = target_std / max(stds[j], 0.02)
            scale = old_scale[j] * factor
            offset = (old_offset[j] - means[j]) * factor
            new_scale.append(scale)
            new_offset.append(offset)
            alpha = old_scale[j] / scale if scale else 1.0
            beta = old_offset[j] - alpha * offset
            alphas.append(alpha)
            betas.append(beta)
        self.hidden_scale = new_scale
        self.hidden_offset = new_offset
        return alphas, betas

    def _session(self, session_id: Any) -> dict[str, Any]:
        key = str(session_id or "default")
        session = self._sessions.get(key)
        if session is None:
            session = {
                "commit_history": [],
                "pending_context": None,
                "pending_predictions": {},
                "step": 0,
            }
            self._sessions[key] = session
        return session

    @staticmethod
    def _normalize_self_vecs(self_vecs: Any) -> dict[str, list[float]]:
        if isinstance(self_vecs, Mapping):
            return {
                organism: _pad(
                    self_vecs.get(organism),
                    SELF_DIM,
                    DEFAULT_SELF_VEC[index],
                )
                for index, organism in enumerate(ORGANISMS)
            }
        if isinstance(self_vecs, (list, tuple)):
            if (
                len(self_vecs) == len(ORGANISMS)
                and all(isinstance(item, (list, tuple)) for item in self_vecs)
            ):
                return {
                    organism: _pad(
                        self_vecs[index], SELF_DIM, DEFAULT_SELF_VEC[index]
                    )
                    for index, organism in enumerate(ORGANISMS)
                }
            if len(self_vecs) == SELF_DIM:
                base = _pad(self_vecs, SELF_DIM, 0.0)
                return {organism: list(base) for organism in ORGANISMS}
        return {organism: list(DEFAULT_SELF_VEC) for organism in ORGANISMS}

    @staticmethod
    def _candidate_items(
        candidate_glyphs: Any, active_broker: str
    ) -> list[tuple[str, Mapping[str, Any] | None]]:
        items: list[tuple[str, Mapping[str, Any] | None]] = []
        if isinstance(candidate_glyphs, Mapping):
            for glyph, params in candidate_glyphs.items():
                name = str(glyph).upper()
                if name in GLYPH_TO_LEGACY:
                    items.append(
                        (name, params if isinstance(params, Mapping) else None)
                    )
        elif isinstance(candidate_glyphs, (list, tuple)):
            for entry in candidate_glyphs:
                if isinstance(entry, Mapping):
                    name = str(
                        entry.get("glyph") or entry.get("legacy_action") or ""
                    ).upper()
                    if name not in GLYPH_TO_LEGACY:
                        name = LEGACY_TO_GLYPH.get(name, "PACE_CHEER")
                    nested = entry.get("params")
                    params = nested if isinstance(nested, Mapping) else entry
                    items.append((name, params))
                else:
                    raw = str(entry).upper()
                    name = (
                        raw
                        if raw in GLYPH_TO_LEGACY
                        else LEGACY_TO_GLYPH.get(raw, "")
                    )
                    if name:
                        items.append((name, None))
        if not items:
            items = [
                (name, None)
                for name in DEFAULT_CANDIDATE_GLYPHS.get(
                    active_broker, ("PACE_CHEER", "FALLOW_HUSH")
                )
            ]
        seen: set[str] = set()
        ordered: list[tuple[str, Mapping[str, Any] | None]] = []
        for name, params in items:
            if name in seen:
                continue
            seen.add(name)
            ordered.append((name, params))
        return ordered

    def step_tribe(
        self,
        world_state_vec: Any = None,
        self_vecs: Any = None,
        active_broker: str = "harbor_keeper",
        seat6_audit_active: bool = False,
        candidate_glyphs: Any = None,
        horizon: int = DEFAULT_HORIZON,
        *,
        student_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """One batched prediction + MPC scoring step for all three minds."""
        if world_state_vec is None:
            world_state_vec = kwargs.get(
                "world_state_vec", kwargs.get("world_vec", kwargs.get("world"))
            )
        if self_vecs is None:
            self_vecs = kwargs.get(
                "self_vecs",
                kwargs.get(
                    "self_vec",
                    kwargs.get(
                        "self_vectors",
                        kwargs.get("organism_self_vecs", kwargs.get("organisms")),
                    ),
                ),
            )
        if candidate_glyphs is None:
            candidate_glyphs = kwargs.get(
                "candidate_glyphs",
                kwargs.get(
                    "glyphs",
                    kwargs.get("candidates", kwargs.get("glyph_candidates")),
                ),
            )
        if "mpc_horizon" in kwargs and horizon == DEFAULT_HORIZON:
            horizon = kwargs.get("mpc_horizon", horizon)
        if isinstance(world_state_vec, Mapping) and "world_state_vec" in world_state_vec:
            request = world_state_vec
            world_state_vec = request.get("world_state_vec")
            self_vecs = request.get(
                "self_vecs",
                request.get(
                    "self_vec",
                    request.get(
                        "self_vectors", request.get("organism_self_vecs")
                    ),
                ),
            )
            active_broker = str(request.get("active_broker", active_broker))
            seat6_audit_active = bool(
                request.get("seat6_audit_active", seat6_audit_active)
            )
            candidate_glyphs = request.get(
                "candidate_glyphs",
                request.get(
                    "glyphs",
                    request.get("candidates", candidate_glyphs),
                ),
            )
            horizon = request.get(
                "horizon", request.get("mpc_horizon", horizon)
            )
            student_id = request.get(
                "student_id", request.get("session_id", student_id)
            )
        world = _pad(world_state_vec, WORLD_DIM, 0.0)
        vecs = self._normalize_self_vecs(self_vecs)
        active = str(active_broker or ORGANISMS[0])
        if active not in vecs:
            active = ORGANISMS[0]
        horizon_int = max(1, min(12, int(_safe_float(horizon, DEFAULT_HORIZON))))

        with self._lock:
            session = self._session(
                session_id if session_id is not None else student_id
            )
            organisms_out: dict[str, dict[str, Any]] = {}
            neutral_action = encode_action("PACE_CHEER")
            for organism in ORGANISMS:
                current = vecs[organism]
                prior = session["pending_predictions"].get(organism)
                if prior is not None:
                    surprise = math.sqrt(
                        sum(
                            (current[index] - prior[index]) ** 2
                            for index in range(SELF_DIM)
                        )
                    )
                    surprise_l2 = round(surprise, 4)
                    errors = [
                        (DIMS[index], abs(current[index] - prior[index]))
                        for index in range(len(DIMS))
                    ]
                    drifted = sorted(
                        (
                            (name, error)
                            for name, error in errors
                            if error >= 0.08
                        ),
                        key=lambda item: (-item[1], item[0]),
                    )
                    drifted_dims = [name for name, _error in drifted[:2]]
                else:
                    surprise_l2 = 0.0
                    drifted_dims = []
                fallow = bool(current[3] >= 0.75 or current[4] <= 0.30)
                regime, _similarity = classify_regime(current[:5], fallow)
                neutral_pred = self._predict(
                    world, current, neutral_action, organism
                )
                organisms_out[organism] = {
                    "drifted_dims": drifted_dims,
                    "prediction": _round_vec(neutral_pred),
                    "regime": regime,
                    "surprise_l2": surprise_l2,
                }

            glyph_items = self._candidate_items(candidate_glyphs, active)
            mpc_scores: dict[str, float] = {}
            for glyph, params in glyph_items:
                action_vec = encode_action(glyph, params)
                current = list(vecs[active])
                total = 0.0
                for _step in range(horizon_int):
                    next_self = self._predict(
                        world, current, action_vec, active
                    )
                    total += _cbf_utility(next_self)
                    current = next_self
                mpc_scores[glyph] = round(total / horizon_int, 4)

            session["step"] = int(session.get("step", 0)) + 1
            session["pending_context"] = {
                "active_broker": active,
                "seat6_audit_active": bool(seat6_audit_active),
                "self_vecs": {key: list(value) for key, value in vecs.items()},
                "step": session["step"],
                "world_state_vec": list(world),
            }
            self.step_count += 1
            return {
                "active_broker": active,
                "candidate_glyphs": [glyph for glyph, _params in glyph_items],
                "jepa_source": "sidecar",
                "mpc_horizon": horizon_int,
                "mpc_scores": mpc_scores,
                "ok": True,
                "organisms": organisms_out,
                "seat6_audit_active": bool(seat6_audit_active),
                "self_vecs": {
                    organism: _round_vec(values)
                    for organism, values in vecs.items()
                },
                "step": session["step"],
                "world_state_vec": _round_vec(world),
            }

    def commit_tribe(
        self,
        decree: Any = None,
        *,
        world_state_vec: Any = None,
        self_vecs: Any = None,
        active_broker: str | None = None,
        student_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Commit all three private heads' next latent for the verified decree."""
        if decree is None:
            for alias in ("verified_decree", "published_decree", "decree_dict"):
                if isinstance(kwargs.get(alias), Mapping):
                    decree = kwargs[alias]
                    break
        if decree is None:
            decree = {
                key: kwargs[key]
                for key in (
                    "glyph",
                    "issuer",
                    "target",
                    "scope",
                    "params",
                    "legacy_action",
                    "seq",
                    "cbf_proof",
                    "shamanic_role",
                )
                if key in kwargs
            }
        if hasattr(decree, "to_dict"):
            decree = decree.to_dict()
        if isinstance(decree, Mapping) and isinstance(decree.get("decree"), Mapping):
            decree = decree["decree"]
        decree_map = decree if isinstance(decree, Mapping) else {}
        glyph = str(decree_map.get("glyph") or "").strip().upper()
        legacy = str(decree_map.get("legacy_action") or "").strip().upper()
        if glyph not in GLYPH_TO_LEGACY:
            glyph = LEGACY_TO_GLYPH.get(legacy, "PACE_CHEER")
        params = decree_map.get("params")
        action_vec = encode_action(
            glyph,
            params if isinstance(params, Mapping) else None,
            legacy or None,
        )

        with self._lock:
            session = self._session(
                session_id if session_id is not None else student_id
            )
            pending = session.get("pending_context")
            if world_state_vec is None:
                world_state_vec = (
                    pending.get("world_state_vec")
                    if isinstance(pending, Mapping)
                    else None
                )
                if world_state_vec is None:
                    world_state_vec = kwargs.get("world_vec", kwargs.get("world"))
            if self_vecs is None:
                self_vecs = (
                    pending.get("self_vecs")
                    if isinstance(pending, Mapping)
                    else None
                )
                if self_vecs is None:
                    self_vecs = kwargs.get(
                        "self_vec", kwargs.get("self_vectors")
                    )
            if world_state_vec is None or self_vecs is None:
                return {"error": "no_pending_step", "ok": False}
            world = _pad(world_state_vec, WORLD_DIM, 0.0)
            vecs = self._normalize_self_vecs(self_vecs)
            broker = str(
                active_broker
                or (
                    pending.get("active_broker")
                    if isinstance(pending, Mapping)
                    else ORGANISMS[0]
                )
                or ORGANISMS[0]
            )
            predictions: dict[str, list[float]] = {}
            for organism in ORGANISMS:
                predicted = self._predict(
                    world, vecs[organism], action_vec, organism
                )
                rounded = _round_vec(predicted)
                session["pending_predictions"][organism] = rounded
                predictions[organism] = rounded
            params_map = params if isinstance(params, Mapping) else {}
            history = session.setdefault("commit_history", [])
            history.append(
                {
                    "decree_glyph": glyph,
                    "decree_seq": int(_safe_float(decree_map.get("seq"), 0.0)),
                    "issuer": str(decree_map.get("issuer", broker)),
                    "params": {
                        "coupling": round(
                            _safe_float(params_map.get("coupling", 0.0), 0.0), 4
                        ),
                        "intensity": round(
                            _safe_float(params_map.get("intensity", 0.5), 0.5), 4
                        ),
                        "kula_delta": round(
                            _safe_float(params_map.get("kula_delta", 0.0), 0.0),
                            4,
                        ),
                    },
                    "target": str(decree_map.get("target", "player")),
                }
            )
            if len(history) > 64:
                del history[:-64]
            self.commit_count += 1
            return {
                "commit_count": len(history),
                "committed": len(ORGANISMS),
                "decree_glyph": glyph,
                "ok": True,
                "predictions": predictions,
            }

    # -- wake-sleep two-phase training -----------------------------------
    def _phase1_pooled(
        self, pooled: Sequence[Mapping[str, Any]]
    ) -> tuple[dict[str, Any], list[list[float]] | None, list[float] | None]:
        if not pooled:
            return (
                {
                    "covariance_loss": 0.0,
                    "ema_decay": self.ema_decay,
                    "ema_updated": False,
                    "epochs": 0,
                    "invariance_loss": 0.0,
                    "mean_dim_std": 0.0,
                    "min_dim_std": 0.0,
                    "name": "vicreg_ema_pooled_trunk",
                    "samples": 0,
                    "trunk_frozen": False,
                    "variance_loss": 0.0,
                    "vicreg_loss": 0.0,
                },
                None,
                None,
            )
        trunk_w = _copy_matrix(self.trunk_weights)
        trunk_b = _copy_vec(self.trunk_bias)
        ema_w = _copy_matrix(self.ema_trunk_weights)
        ema_b = _copy_vec(self.ema_trunk_bias)
        pool_rng = _Lcg(self.seed + 7919)
        pool_w = _new_matrix(SELF_DIM, self.hidden_dim, pool_rng, scale=0.2)
        pool_b = [0.0] * SELF_DIM

        def evaluate(
            weights: Sequence[Sequence[float]], bias: Sequence[float]
        ) -> tuple[float, float, float, float]:
            hiddens: list[list[float]] = []
            preds: list[list[float]] = []
            targets: list[list[float]] = []
            for sample in pooled:
                input_vec = (
                    list(sample["world"])
                    + list(sample["self"])
                    + list(sample["action"])
                )
                hidden = self._trunk_forward(input_vec, weights, bias)
                pred = self._head_forward(hidden, pool_w, pool_b)
                hiddens.append(hidden)
                preds.append(pred)
                targets.append(list(sample["target"]))
            count = len(pooled)
            invariance = (
                sum(
                    sum(
                        (pred[index] - target[index]) ** 2
                        for index in range(SELF_DIM)
                    )
                    for pred, target in zip(preds, targets)
                )
                / (count * SELF_DIM)
            )
            means = [
                sum(hidden[j] for hidden in hiddens) / count
                for j in range(self.hidden_dim)
            ]
            stds = [
                math.sqrt(
                    sum(
                        (hidden[j] - means[j]) ** 2
                        for hidden in hiddens
                    )
                    / count
                )
                for j in range(self.hidden_dim)
            ]
            variance = (
                sum(max(0.0, 0.5 - std) for std in stds) / self.hidden_dim
            )
            covariances: list[float] = []
            for first in range(self.hidden_dim):
                for second in range(first + 1, self.hidden_dim):
                    covariance = (
                        sum(
                            (hidden[first] - means[first])
                            * (hidden[second] - means[second])
                            for hidden in hiddens
                        )
                        / count
                    )
                    covariances.append(abs(covariance))
            covariance = (
                sum(covariances) / len(covariances) if covariances else 0.0
            )
            total = invariance + 0.5 * variance + 0.05 * covariance
            return total, invariance, variance, covariance

        before, _inv, _var, _cov = evaluate(trunk_w, trunk_b)
        epochs = 6
        learning_rate = 0.05
        for _epoch in range(epochs):
            grad_w = [[0.0] * self.input_dim for _ in range(self.hidden_dim)]
            grad_b = [0.0] * self.hidden_dim
            grad_pw = [[0.0] * self.hidden_dim for _ in range(SELF_DIM)]
            grad_pb = [0.0] * SELF_DIM
            count = float(len(pooled))
            for sample in pooled:
                input_vec = (
                    list(sample["world"])
                    + list(sample["self"])
                    + list(sample["action"])
                )
                hidden = self._trunk_forward(input_vec, trunk_w, trunk_b)
                pred = self._head_forward(hidden, pool_w, pool_b)
                error = [
                    pred[index] - sample["target"][index]
                    for index in range(SELF_DIM)
                ]
                for index in range(SELF_DIM):
                    grad_pb[index] += error[index] / count
                    for j in range(self.hidden_dim):
                        grad_pw[index][j] += error[index] * hidden[j] / count
                hidden_error = [
                    sum(
                        pool_w[index][j] * error[index]
                        for index in range(SELF_DIM)
                    )
                    * (1.0 - hidden[j] * hidden[j])
                    for j in range(self.hidden_dim)
                ]
                for j in range(self.hidden_dim):
                    grad_b[j] += hidden_error[j] / count
                    for index in range(self.input_dim):
                        grad_w[j][index] += (
                            hidden_error[j] * input_vec[index] / count
                        )
            # VICReg variance term: keep hidden dimensions from collapsing.
            batch_hiddens = []
            for sample in pooled:
                sample_input = (
                    list(sample["world"])
                    + list(sample["self"])
                    + list(sample["action"])
                )
                batch_hiddens.append(
                    self._trunk_forward(
                        sample_input, trunk_w, trunk_b
                    )
                )
            batch_count = float(len(pooled))
            dim_means = [
                sum(hidden[j] for hidden in batch_hiddens) / batch_count
                for j in range(self.hidden_dim)
            ]
            dim_stds = [
                math.sqrt(
                    sum(
                        (hidden[j] - dim_means[j]) ** 2
                        for hidden in batch_hiddens
                    )
                    / batch_count
                    + 1e-8
                )
                for j in range(self.hidden_dim)
            ]
            variance_weight = 4.0
            for sample_index, sample in enumerate(pooled):
                sample_input = (
                    list(sample["world"])
                    + list(sample["self"])
                    + list(sample["action"])
                )
                hidden = batch_hiddens[sample_index]
                for j in range(self.hidden_dim):
                    if dim_stds[j] >= 0.5:
                        continue
                    grad_h = (
                        -(1.0 / self.hidden_dim)
                        * (hidden[j] - dim_means[j])
                        / (batch_count * max(dim_stds[j], 1e-6))
                    )
                    dz = (
                        variance_weight
                        * grad_h
                        * (1.0 - hidden[j] * hidden[j])
                    )
                    grad_b[j] += dz
                    for index in range(self.input_dim):
                        grad_w[j][index] += dz * sample_input[index]
            for index in range(SELF_DIM):
                pool_b[index] = _clamp(
                    pool_b[index] - learning_rate * grad_pb[index], -2.0, 2.0
                )
                for j in range(self.hidden_dim):
                    pool_w[index][j] = _clamp(
                        pool_w[index][j] - learning_rate * grad_pw[index][j],
                        -2.0,
                        2.0,
                    )
            for j in range(self.hidden_dim):
                trunk_b[j] = _clamp(
                    trunk_b[j] - learning_rate * grad_b[j], -2.0, 2.0
                )
                for index in range(self.input_dim):
                    trunk_w[j][index] = _clamp(
                        trunk_w[j][index] - learning_rate * grad_w[j][index],
                        -2.0,
                        2.0,
                    )
                ema_b[j] = self.ema_decay * ema_b[j] + (
                    1.0 - self.ema_decay
                ) * trunk_b[j]
                for index in range(self.input_dim):
                    ema_w[j][index] = self.ema_decay * ema_w[j][index] + (
                        1.0 - self.ema_decay
                    ) * trunk_w[j][index]
        self.trunk_weights = _copy_matrix(ema_w)
        self.trunk_bias = _copy_vec(ema_b)
        self.ema_trunk_weights = _copy_matrix(ema_w)
        self.ema_trunk_bias = _copy_vec(ema_b)
        alphas, betas = self._normalize_hidden_geometry(pooled)
        pool_w, pool_b = self._remap_head(
            pool_w, pool_b, alphas, betas
        )
        for organism in ORGANISMS:
            remapped_w, remapped_b = self._remap_head(
                self.head_weights[organism],
                self.head_bias[organism],
                alphas,
                betas,
            )
            self.head_weights[organism] = remapped_w
            self.head_bias[organism] = remapped_b
        after, invariance, variance, covariance = evaluate(
            self.trunk_weights, self.trunk_bias
        )
        hidden_rows = []
        for sample in pooled:
            input_vec = (
                list(sample["world"])
                + list(sample["self"])
                + list(sample["action"])
            )
            hidden_rows.append(
                self._trunk_forward(
                    input_vec, self.trunk_weights, self.trunk_bias
                )
            )
        hidden_count = max(1, len(hidden_rows))
        dim_means = [
            sum(row[j] for row in hidden_rows) / hidden_count
            for j in range(self.hidden_dim)
        ]
        dim_stds = [
            math.sqrt(
                sum(
                    (row[j] - dim_means[j]) ** 2 for row in hidden_rows
                )
                / hidden_count
            )
            for j in range(self.hidden_dim)
        ]
        min_dim_std = round(min(dim_stds), 6) if dim_stds else 0.0
        mean_dim_std = (
            round(sum(dim_stds) / len(dim_stds), 6) if dim_stds else 0.0
        )
        metrics = {
            "covariance_loss": round(covariance, 6),
            "dim_std": _round_vec(dim_stds, 6),
            "ema_decay": self.ema_decay,
            "ema_updated": True,
            "epochs": epochs,
            "invariance_loss": round(invariance, 6),
            "mean_dim_std": mean_dim_std,
            "min_dim_std": min_dim_std,
            "name": "vicreg_ema_pooled_trunk",
            "samples": len(pooled),
            "trunk_frozen": True,
            "variance_loss": round(variance, 6),
            "vicreg_loss": round(after, 6),
            "vicreg_loss_before": round(before, 6),
        }
        return metrics, pool_w, pool_b

    def _phase2_heads(
        self,
        per_org: Mapping[str, Sequence[Mapping[str, Any]]],
        pooled_w: Sequence[Sequence[float]] | None,
        pooled_b: Sequence[float] | None,
    ) -> dict[str, dict[str, Any]]:
        per_head: dict[str, dict[str, Any]] = {}
        for organism in ORGANISMS:
            samples = list(per_org.get(organism) or [])
            if organism in self.head_trained:
                baseline_w = _copy_matrix(self.head_weights[organism])
                baseline_b = _copy_vec(self.head_bias[organism])
            elif pooled_w is not None and pooled_b is not None:
                baseline_w = _copy_matrix(pooled_w)
                baseline_b = _copy_vec(pooled_b)
            else:
                baseline_w = _copy_matrix(self.head_weights[organism])
                baseline_b = _copy_vec(self.head_bias[organism])
            if not samples:
                per_head[organism] = {
                    "baseline_loss": 0.0,
                    "candidate_loss": 0.0,
                    "checked": True,
                    "checked_steps": 0,
                    "head": organism,
                    "loss": 0.0,
                    "organism_id": organism,
                    "promoted": False,
                    "rollback": False,
                    "samples": 0,
                    "shadow_cbf": {
                        "admitted": False,
                        "baseline_violations": 0,
                        "candidate_violations": 0,
                    },
                    "status": "skipped_no_data",
                }
                continue

            def evaluate_head(
                weights: Sequence[Sequence[float]], bias: Sequence[float]
            ) -> tuple[float, int]:
                loss = 0.0
                violations = 0
                for sample in samples:
                    input_vec = (
                        list(sample["world"])
                        + list(sample["self"])
                        + list(sample["action"])
                    )
                    hidden = self._trunk_forward(
                        input_vec, self.trunk_weights, self.trunk_bias
                    )
                    pred = self._head_forward(hidden, weights, bias)
                    loss += sum(
                        (pred[index] - sample["target"][index]) ** 2
                        for index in range(SELF_DIM)
                    )
                    violations += _cbf_violation(pred)
                return round(loss / (len(samples) * SELF_DIM), 6), violations

            baseline_loss, baseline_violations = evaluate_head(
                baseline_w, baseline_b
            )
            candidate_w = _copy_matrix(baseline_w)
            candidate_b = _copy_vec(baseline_b)
            learning_rate = 0.06
            epochs = 8
            count = float(len(samples))
            for _epoch in range(epochs):
                for sample in samples:
                    input_vec = (
                        list(sample["world"])
                        + list(sample["self"])
                        + list(sample["action"])
                    )
                    hidden = self._trunk_forward(
                        input_vec, self.trunk_weights, self.trunk_bias
                    )
                    pred = self._head_forward(hidden, candidate_w, candidate_b)
                    error = [
                        pred[index] - sample["target"][index]
                        for index in range(SELF_DIM)
                    ]
                    for index in range(SELF_DIM):
                        candidate_b[index] = _clamp(
                            candidate_b[index]
                            - learning_rate * error[index] / count,
                            -2.0,
                            2.0,
                        )
                        for j in range(self.hidden_dim):
                            candidate_w[index][j] = _clamp(
                                candidate_w[index][j]
                                - learning_rate * error[index] * hidden[j] / count,
                                -2.0,
                                2.0,
                            )
            candidate_loss, candidate_violations = evaluate_head(
                candidate_w, candidate_b
            )
            admitted = bool(
                candidate_violations <= baseline_violations
                and candidate_loss <= baseline_loss + 0.02
            )
            if admitted:
                self.head_weights[organism] = _copy_matrix(candidate_w)
                self.head_bias[organism] = _copy_vec(candidate_b)
                self.head_trained.add(organism)
                status = "promoted"
                final_loss = candidate_loss
            else:
                status = "rolled_back"
                final_loss = baseline_loss
            per_head[organism] = {
                "baseline_loss": baseline_loss,
                "candidate_loss": candidate_loss,
                "checked": True,
                "checked_steps": len(samples),
                "head": organism,
                "loss": final_loss,
                "organism_id": organism,
                "promoted": bool(admitted),
                "rollback": bool(not admitted),
                "samples": len(samples),
                "shadow_cbf": {
                    "admitted": bool(admitted),
                    "baseline_violations": baseline_violations,
                    "candidate_violations": candidate_violations,
                },
                "status": status,
            }
        return per_head

    def train_offline(
        self,
        transitions: Any = None,
        *,
        student_id: str | None = None,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Two-phase wake-sleep training over isolated organism transitions."""
        if transitions is None:
            transitions = kwargs.get(
                "transitions",
                kwargs.get("data", kwargs.get("per_organism")),
            )
        while isinstance(transitions, Mapping) and len(transitions) == 1:
            key = next(iter(transitions))
            if key in (
                "transitions",
                "per_organism",
                "per_organism_transitions",
                "data",
                "transitions_by_organism",
            ):
                transitions = transitions[key]
            else:
                break
        with self._lock:
            per_org, pooled, raw_total = _normalize_transition_groups(
                transitions
            )
            total = int(raw_total if raw_total else len(pooled))
            if total <= 0:
                report = {
                    "checked": False,
                    "checked_heads": [],
                    "head_metrics": {},
                    "heads": {},
                    "losses": {},
                    "ok": True,
                    "per_head": {},
                    "per_head_metrics": {},
                    "phase1": {},
                    "phase2": {},
                    "promoted": False,
                    "promoted_heads": [],
                    "samples": 0,
                    "shadow_cbf_gate": {
                        "admitted": False,
                        "checked_heads": [],
                        "rejected_heads": [],
                        "rollback": True,
                    },
                    "status": "skipped_insufficient_transitions",
                    "student_id": str(student_id or session_id or "default"),
                    "total_transitions": 0,
                    "transitions": 0,
                }
                self.last_training = report
                return report
            training_per_org = {
                organism: _downsample_transitions(
                    per_org.get(organism, []),
                    MAX_TRANSITIONS_PER_ORGANISM,
                )
                for organism in ORGANISMS
            }
            training_pooled = _downsample_transitions(
                pooled, MAX_POOLED_TRANSITIONS
            )
            phase1, pooled_w, pooled_b = self._phase1_pooled(
                training_pooled
            )
            per_head = self._phase2_heads(
                training_per_org, pooled_w, pooled_b
            )
            promoted_heads = [
                organism
                for organism in ORGANISMS
                if per_head[organism].get("promoted")
            ]
            checked_heads = [
                organism
                for organism in ORGANISMS
                if per_head[organism].get("checked")
            ]
            all_promoted = all(
                bool(per_head[organism].get("promoted"))
                for organism in ORGANISMS
            )
            all_checked = all(
                bool(per_head[organism].get("checked"))
                for organism in ORGANISMS
            )
            rejected_heads = [
                organism
                for organism in ORGANISMS
                if organism not in promoted_heads
            ]
            shadow_gate = {
                "admitted": all_promoted,
                "checked_heads": checked_heads,
                "rejected_heads": rejected_heads,
                "rollback": not all_promoted,
            }
            phase2 = {
                "checked": all_checked,
                "frozen_trunk": True,
                "heads": per_head,
                "name": "frozen_trunk_isolated_heads",
                "per_head": per_head,
                "per_head_metrics": per_head,
                "promoted": all_promoted,
                "rejected_heads": rejected_heads,
                "shadow_cbf_gate": shadow_gate,
            }
            report = {
                "checked": all_checked,
                "checked_heads": checked_heads,
                "head_metrics": per_head,
                "heads": per_head,
                "losses": {
                    organism: per_head[organism].get("loss", 0.0)
                    for organism in ORGANISMS
                },
                "min_dim_std": phase1.get("min_dim_std", 0.0),
                "ok": True,
                "per_head": per_head,
                "per_head_metrics": per_head,
                "phase1": phase1,
                "phase1_loss": phase1.get("vicreg_loss", 0.0),
                "phase2": phase2,
                "pooled_samples": len(training_pooled),
                "promoted": all_promoted,
                "promoted_heads": promoted_heads,
                "samples": total,
                "shadow_cbf_gate": shadow_gate,
                "status": "trained",
                "student_id": str(student_id or session_id or "default"),
                "total_transitions": total,
                "transitions": total,
            }
            self.training_count += 1
            self.last_training = report
            return report

    # -- convenience aliases / health ------------------------------------
    step = step_tribe
    commit = commit_tribe
    train = train_offline

    def health(self) -> dict[str, Any]:
        return {
            "commits": self.commit_count,
            "hidden_dim": self.hidden_dim,
            "ok": True,
            "self_dim": SELF_DIM,
            "sessions": len(self._sessions),
            "status": "ok",
            "steps": self.step_count,
            "trainings": self.training_count,
            "version": "1.0",
            "world_dim": WORLD_DIM,
        }

    def state_snapshot(self) -> dict[str, Any]:
        return {
            "commits": self.commit_count,
            "last_training": self.last_training,
            "sessions": sorted(self._sessions),
            "steps": self.step_count,
            "trainings": self.training_count,
        }

    healthy = health


def _transition_sample(entry: Any) -> dict[str, Any] | None:
    if not isinstance(entry, Mapping):
        return None
    decree = entry.get("decree") if isinstance(entry.get("decree"), Mapping) else {}
    world = entry.get(
        "world_state_vec", entry.get("world_vec", entry.get("world"))
    )
    self_vec = entry.get(
        "self_vec", entry.get("observation", entry.get("state"))
    )
    next_self = entry.get(
        "next_self_vec",
        entry.get(
            "next_state", entry.get("next_self", entry.get("target"))
        ),
    )
    if self_vec is None or next_self is None:
        return None
    glyph = entry.get("glyph") or decree.get("glyph") or ""
    legacy = (
        entry.get("legacy_action")
        or decree.get("legacy_action")
        or entry.get("action")
        or ""
    )
    params = entry.get("params")
    if not isinstance(params, Mapping):
        params = decree.get("params")
    action_vec = encode_action(
        str(glyph or "") or None,
        params if isinstance(params, Mapping) else None,
        str(legacy or "") or None,
    )
    return {
        "action": action_vec,
        "glyph": str(glyph or legacy or "PACE_CHEER"),
        "self": _pad(self_vec, SELF_DIM, 0.0),
        "target": _pad(next_self, SELF_DIM, 0.0),
        "world": _pad(world, WORLD_DIM, 0.0),
    }


MAX_TRANSITIONS_PER_ORGANISM = 64
MAX_POOLED_TRANSITIONS = 192


def _downsample_transitions(
    transitions: Sequence[Mapping[str, Any]], limit: int
) -> list[Mapping[str, Any]]:
    items = list(transitions)
    if limit <= 0 or len(items) <= limit:
        return items
    if limit == 1:
        return [items[-1]]
    last = len(items) - 1
    return [
        items[int(round(index * last / float(limit - 1)))]
        for index in range(limit)
    ]


def _normalize_transition_groups(
    transitions: Any,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]], int]:
    per_org: dict[str, list[dict[str, Any]]] = {
        organism: [] for organism in ORGANISMS
    }
    pooled: list[dict[str, Any]] = []
    raw_total = 0
    if isinstance(transitions, Mapping):
        for key, value in transitions.items():
            if key in (
                "transitions",
                "per_organism",
                "per_organism_transitions",
                "data",
                "transitions_by_organism",
            ) and isinstance(value, (Mapping, list, tuple)):
                return _normalize_transition_groups(value)
            if str(key) in ORGANISMS and isinstance(value, (list, tuple)):
                samples = []
                for item in value:
                    sample = _transition_sample(item)
                    if sample is not None:
                        samples.append(sample)
                per_org[str(key)].extend(samples)
                pooled.extend(samples)
                raw_total += len(samples)
        return per_org, pooled, raw_total
    if isinstance(transitions, (list, tuple)):
        grouped: dict[str, list[dict[str, Any]]] = {
            organism: [] for organism in ORGANISMS
        }
        ungrouped: list[dict[str, Any]] = []
        for item in transitions:
            sample = _transition_sample(item)
            if sample is None:
                continue
            organism = ""
            if isinstance(item, Mapping):
                organism = str(
                    item.get("organism_id") or item.get("head") or ""
                )
            if organism in ORGANISMS:
                grouped[organism].append(sample)
            else:
                ungrouped.append(sample)
        pooled = list(ungrouped)
        for organism in ORGANISMS:
            pooled.extend(grouped[organism])
            per_org[organism] = list(grouped[organism])
        if ungrouped:
            for organism in ORGANISMS:
                per_org[organism].extend(ungrouped)
        raw_total = len(pooled)
    return per_org, pooled, raw_total


class JepaSidecarServer(ThreadingHTTPServer):
    """Loopback-only HTTP server exposing the sidecar engine."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, engine=None):
        self.engine = engine or JepaSidecar()
        super().__init__(server_address, RequestHandlerClass)
        self._thread: threading.Thread | None = None

    @property
    def host(self) -> str:
        return str(self.server_address[0])

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def base_url(self) -> str:
        host = self.host
        if ":" in host and not host.startswith("["):
            host = "[%s]" % host
        return "http://%s:%d" % (host, self.port)

    def start_background(self) -> "JepaSidecarServer":
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self.serve_forever,
                name="jepa-sidecar",
                daemon=True,
            )
            self._thread.start()
        return self

    def stop_background(self) -> None:
        self.shutdown()
        self.server_close()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def __enter__(self) -> "JepaSidecarServer":
        return self.start_background()

    def __exit__(self, *exc_info: Any) -> None:
        self.stop_background()


class _SidecarHandler(BaseHTTPRequestHandler):
    server_version = "JepaSidecar/1.0"
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _send_json(self, status: int, payload: Mapping[str, Any]) -> None:
        raw = json.dumps(
            payload, sort_keys=True, allow_nan=False
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        decoded = json.loads(raw.decode("utf-8", "replace"))
        if not isinstance(decoded, dict):
            raise ValueError("request body must be a JSON object")
        return decoded

    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path.rstrip("/") or "/"
        engine = self.server.engine
        if path in ("/", "/health", "/jepa/health", "/v1/health"):
            self._send_json(200, engine.health())
        elif path in ("/state", "/jepa/state", "/v1/state"):
            self._send_json(200, {"ok": True, **engine.state_snapshot()})
        else:
            self._send_json(404, {"error": "not_found", "ok": False})

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlsplit(self.path).path.rstrip("/") or "/"
        engine = self.server.engine
        try:
            body = self._read_json()
        except Exception as exc:
            self._send_json(400, {"error": str(exc), "ok": False})
            return
        try:
            if path in ("/health", "/jepa/health", "/v1/health"):
                result = engine.health()
            elif path in (
                "/step_tribe",
                "/jepa/step_tribe",
                "/v1/step_tribe",
                "/step",
            ):
                result = engine.step_tribe(**body)
            elif path in (
                "/commit_tribe",
                "/jepa/commit_tribe",
                "/v1/commit_tribe",
                "/commit",
            ):
                result = engine.commit_tribe(**body)
            elif path in (
                "/train_offline",
                "/jepa/train_offline",
                "/v1/train_offline",
                "/train",
            ):
                result = engine.train_offline(**body)
            elif path in ("/state", "/jepa/state", "/v1/state"):
                result = {"ok": True, **engine.state_snapshot()}
            else:
                self._send_json(404, {"error": "not_found", "ok": False})
                return
        except Exception as exc:  # pragma: no cover - defensive boundary
            self._send_json(400, {"error": str(exc), "ok": False})
            return
        self._send_json(200, result)

    def do_PUT(self) -> None:  # noqa: N802
        self._send_json(405, {"error": "method_not_allowed", "ok": False})

    def do_DELETE(self) -> None:  # noqa: N802
        self._send_json(405, {"error": "method_not_allowed", "ok": False})


class JepaSidecarClient:
    """Pure-stdlib loopback client for the JEPA sidecar (never raises on down)."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8787",
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        transport: Callable[..., Mapping[str, Any]] | None = None,
        keepalive: bool = False,
    ) -> None:
        url = str(base_url or "").rstrip("/")
        if not loopback_url_ok(url):
            raise ValueError(
                "airgap_enforced: sidecar URL must be loopback, got %r" % (base_url,)
            )
        self.base_url = url
        self.timeout_s = float(timeout_s)
        self.transport = transport
        self.keepalive = bool(keepalive)
        self._http_connection: http.client.HTTPConnection | None = None
        parts = urllib.parse.urlsplit(url)
        self._scheme = parts.scheme
        self._host = parts.hostname or "127.0.0.1"
        self._port = parts.port or (443 if parts.scheme == "https" else 80)
        self._base_path = parts.path.rstrip("/")

    def _close_connection(self) -> None:
        if self._http_connection is not None:
            try:
                self._http_connection.close()
            except Exception:
                pass
            self._http_connection = None

    def _request(
        self,
        path: str,
        payload: Mapping[str, Any] | None = None,
        *,
        method: str = "POST",
    ) -> dict[str, Any] | None:
        url = self.base_url + path
        body = dict(payload or {})
        try:
            if self.transport is not None:
                reply = self.transport(url, body, self.timeout_s)
            else:
                encoded = json.dumps(
                    body, sort_keys=True, allow_nan=False
                ).encode("utf-8")
                full_path = (self._base_path or "") + path
                if self.keepalive and self._scheme == "http":
                    if self._http_connection is None:
                        self._http_connection = http.client.HTTPConnection(
                            self._host,
                            self._port,
                            timeout=self.timeout_s,
                        )
                    connection = self._http_connection
                    try:
                        if connection.sock is None:
                            connection.connect()
                            connection.sock.setsockopt(
                                socket.IPPROTO_TCP, socket.TCP_NODELAY, 1
                            )
                        connection.request(
                            method,
                            full_path,
                            body=(
                                encoded if method == "POST" else None
                            ),
                            headers={
                                "Accept": "application/json",
                                "Connection": "keep-alive",
                                "Content-Type": "application/json",
                            },
                        )
                        response = connection.getresponse()
                        raw = response.read()
                        status = int(response.status)
                        if response.will_close:
                            self._close_connection()
                    except Exception:
                        self._close_connection()
                        return None
                    if status >= 400:
                        self._close_connection()
                        return None
                else:
                    connection_class = (
                        http.client.HTTPSConnection
                        if self._scheme == "https"
                        else http.client.HTTPConnection
                    )
                    connection = connection_class(
                        self._host, self._port, timeout=self.timeout_s
                    )
                    try:
                        connection.request(
                            method,
                            full_path,
                            body=(
                                encoded if method == "POST" else None
                            ),
                            headers={
                                "Accept": "application/json",
                                "Connection": "close",
                                "Content-Type": "application/json",
                            },
                        )
                        response = connection.getresponse()
                        raw = response.read()
                        status = int(response.status)
                    finally:
                        connection.close()
                    if status >= 400:
                        return None
                reply = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            self._close_connection()
            return None
        if isinstance(reply, Mapping):
            if reply.get("ok") is False:
                return None
            return dict(reply)
        return None

    def health_status(self) -> dict[str, Any] | None:
        return self._request("/health", {}, method="GET")

    def health(self) -> bool:
        return self.health_status() is not None

    is_healthy = health

    def step_tribe(
        self,
        world_state_vec: Any = None,
        self_vecs: Any = None,
        active_broker: str = "harbor_keeper",
        seat6_audit_active: bool = False,
        candidate_glyphs: Any = None,
        horizon: int = DEFAULT_HORIZON,
        *,
        student_id: str = "demo",
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        if isinstance(world_state_vec, Mapping) and "world_state_vec" in world_state_vec:
            payload = dict(world_state_vec)
        else:
            if world_state_vec is None:
                world_state_vec = kwargs.get("world_vec", kwargs.get("world"))
            if self_vecs is None:
                self_vecs = kwargs.get(
                    "self_vec",
                    kwargs.get("self_vectors", kwargs.get("organisms")),
                )
            if candidate_glyphs is None:
                candidate_glyphs = kwargs.get("glyphs", kwargs.get("candidates"))
            payload = {
                "active_broker": str(active_broker),
                "candidate_glyphs": candidate_glyphs,
                "horizon": int(horizon),
                "seat6_audit_active": bool(seat6_audit_active),
                "self_vecs": self_vecs,
                "student_id": str(student_id),
                "world_state_vec": world_state_vec,
            }
            if session_id is not None:
                payload["session_id"] = str(session_id)
        return self._request("/step_tribe", payload)

    step = step_tribe

    def commit_tribe(
        self,
        decree: Any = None,
        *,
        world_state_vec: Any = None,
        self_vecs: Any = None,
        active_broker: str | None = None,
        student_id: str = "demo",
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        if hasattr(decree, "to_dict"):
            decree = decree.to_dict()
        payload: dict[str, Any] = {
            "decree": decree if decree is not None else kwargs,
            "student_id": str(student_id),
        }
        if world_state_vec is not None:
            payload["world_state_vec"] = world_state_vec
        if self_vecs is not None:
            payload["self_vecs"] = self_vecs
        if active_broker is not None:
            payload["active_broker"] = str(active_broker)
        if session_id is not None:
            payload["session_id"] = str(session_id)
        return self._request("/commit_tribe", payload)

    commit = commit_tribe

    def train_offline(
        self,
        transitions: Any = None,
        *,
        student_id: str = "demo",
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        if transitions is None:
            transitions = kwargs.get(
                "transitions",
                kwargs.get("data", kwargs.get("per_organism")),
            )
        payload: dict[str, Any] = {
            "student_id": str(student_id),
            "transitions": transitions,
        }
        if session_id is not None:
            payload["session_id"] = str(session_id)
        return self._request("/train_offline", payload)

    train = train_offline

    def close(self) -> None:
        self._close_connection()

    def __enter__(self) -> "JepaSidecarClient":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()


def create_sidecar_server(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    *,
    engine: JepaSidecar | None = None,
) -> JepaSidecarServer:
    if not _is_loopback_host(host):
        raise ValueError(
            "airgap_enforced: sidecar must bind loopback, got %r" % (host,)
        )
    return JepaSidecarServer(
        (host, int(port)), _SidecarHandler, engine=engine
    )


def start_sidecar(
    host: str = DEFAULT_HOST,
    port: int = 0,
    *,
    engine: JepaSidecar | None = None,
) -> JepaSidecarServer:
    return create_sidecar_server(host, port, engine=engine).start_background()


make_sidecar_server = create_sidecar_server
make_server = create_sidecar_server
create_server = create_sidecar_server
start_sidecar_server = start_sidecar
JepaSidecarEngine = JepaSidecar
SidecarServer = JepaSidecarServer


def sidecar_client_from_env(
    env: Mapping[str, str] | None = None, *, timeout_s: float | None = None
) -> JepaSidecarClient | None:
    """Build a healthy loopback client when ``EDU_JEPA_ENABLED`` is active."""
    environ = os.environ if env is None else env

    def first(*names: str) -> str | None:
        for name in names:
            value = environ.get(name)
            if value not in (None, ""):
                return str(value)
        return None

    enabled_raw = first("EDU_JEPA_ENABLED", "JEPA_SIDECAR_ENABLED")
    url = first(
        "EDU_JEPA_SIDECAR_URL",
        "EDU_JEPA_URL",
        "JEPA_SIDECAR_URL",
        "EDU_SIDECAR_URL",
    )
    host_port_env = any(
        environ.get(name)
        for name in (
            "EDU_JEPA_HOST",
            "EDU_JEPA_PORT",
            "JEPA_SIDECAR_HOST",
            "JEPA_SIDECAR_PORT",
        )
    )
    if not url:
        if host_port_env:
            host = first("EDU_JEPA_HOST", "JEPA_SIDECAR_HOST") or DEFAULT_HOST
            port = first("EDU_JEPA_PORT", "JEPA_SIDECAR_PORT") or str(DEFAULT_PORT)
            url = "http://%s:%s" % (host, port)
        else:
            url = "http://127.0.0.1:8787"
    if enabled_raw is not None:
        enabled = enabled_raw.strip().lower() in ("1", "true", "yes", "on")
    else:
        enabled = any(
            environ.get(name)
            for name in (
                "EDU_JEPA_SIDECAR_URL",
                "EDU_JEPA_URL",
                "JEPA_SIDECAR_URL",
                "EDU_SIDECAR_URL",
                "EDU_JEPA_HOST",
                "EDU_JEPA_PORT",
                "JEPA_SIDECAR_HOST",
                "JEPA_SIDECAR_PORT",
            )
        )
    if not enabled:
        return None
    timeout = (
        timeout_s
        if timeout_s is not None
        else _safe_float(
            first("EDU_JEPA_TIMEOUT_S", "JEPA_SIDECAR_TIMEOUT_S"),
            DEFAULT_TIMEOUT_S,
        )
    )
    if timeout <= 0.0:
        timeout = DEFAULT_TIMEOUT_S
    try:
        client = JepaSidecarClient(url, timeout_s=timeout)
    except ValueError:
        return None
    if client.health():
        return client
    return None


make_client = sidecar_client_from_env


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m edu_commons.jepa_sidecar`` — loopback HTTP sidecar only."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Run the standalone pure-stdlib JEPA sidecar (loopback only)."
    )
    parser.add_argument("--host", default=os.environ.get("EDU_JEPA_HOST", DEFAULT_HOST))
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("EDU_JEPA_PORT", DEFAULT_PORT)),
    )
    args = parser.parse_args(argv)
    if not _is_loopback_host(args.host):
        raise ValueError(
            "airgap_enforced: refusing to bind %r (loopback only)" % (args.host,)
        )
    server = create_sidecar_server(args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "ACTION_DIM",
    "DEFAULT_CANDIDATE_GLYPHS",
    "DEFAULT_HOST",
    "DEFAULT_PORT",
    "DEFAULT_TIMEOUT_S",
    "EMA_DECAY",
    "GLYPH_DEFAULT_PARAMS",
    "GLYPH_TO_LEGACY",
    "HIDDEN_DIM",
    "INPUT_DIM",
    "JepaSidecar",
    "JepaSidecarClient",
    "JepaSidecarEngine",
    "JepaSidecarServer",
    "LEGACY_ACTIONS",
    "LEGACY_TO_GLYPH",
    "ORGANISMS",
    "OUTPUT_DIM",
    "SELF_DIM",
    "SidecarServer",
    "WORLD_DIM",
    "classify_regime",
    "create_server",
    "create_sidecar_server",
    "encode_action",
    "loopback_url_ok",
    "main",
    "make_client",
    "make_server",
    "make_sidecar_server",
    "sidecar_client_from_env",
    "start_sidecar",
    "start_sidecar_server",
]
