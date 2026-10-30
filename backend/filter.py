"""Personal Holographic Filter (H_u): three cognitive zoom levels.

The filter compresses a residual/HSO vector through a user-specific lens.  It
implements the three levels required by the protocol:

``toddler``
    High Kindchenschema roundness (``kappa``), low-pass smoothing, a 4-channel
    pooled affect field.  Lossy, neotenic, safety-oriented.
``archetype``
    The full 8-way macro-basin distribution: recognisable ethical archetypes.
``expert``
    Near-lossless pass-through plus a small basin-conditioned bias, preserving
    the full residual geometry for downstream reasoning.

All transforms are differentiable NumPy operations; torch tensors are accepted
and returned in kind.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np

from .basins import BASIN_COUNT, BASINS, SOLFEGGIO, build_anchors

try:  # optional, only used to hand tensors back to torch callers
    import torch
except Exception:  # pragma: no cover
    torch = None  # type: ignore[assignment]

#: Semantic pooling used by the toddler lens:
#: (ADL+AMANA) justice-trust, (RAHMA+ITHAR) mercy-altruism,
#: (HIKMA+MIZAN) wisdom-balance, (SABR+WUWEI) patience-effortlessness.
TODDLER_GROUPS: Tuple[Tuple[int, ...], ...] = ((0, 3), (1, 5), (2, 7), (4, 6))


@dataclass(frozen=True)
class ZoomProfile:
    """Configuration of one cognitive zoom level."""

    level: str
    index: int
    kappa: float
    temperature: float
    output_dim: int
    retention: float
    solfeggio_hz: int
    label: str
    description: str


PROFILES: Dict[str, ZoomProfile] = {
    "toddler": ZoomProfile(
        level="toddler",
        index=0,
        kappa=0.90,
        temperature=0.18,
        output_dim=4,
        retention=0.25,
        solfeggio_hz=528,
        label="Toddler Lens",
        description="Neotenic 4-channel affect field; heavy smoothing and care bias.",
    ),
    "archetype": ZoomProfile(
        level="archetype",
        index=1,
        kappa=0.58,
        temperature=0.12,
        output_dim=8,
        retention=0.65,
        solfeggio_hz=852,
        label="Archetype Lens",
        description="Eight-way ethical archetype distribution of the octave.",
    ),
    "expert": ZoomProfile(
        level="expert",
        index=2,
        kappa=0.16,
        temperature=0.10,
        output_dim=-1,
        retention=1.0,
        solfeggio_hz=963,
        label="Expert Lens",
        description="Near-lossless residual geometry with basin-conditioned bias.",
    ),
}

ZOOM_LEVELS: Tuple[str, ...] = ("toddler", "archetype", "expert")


@dataclass
class FilterResult:
    """Output of one filter pass."""

    level: str
    profile: ZoomProfile
    tensor: object
    basin_distribution: np.ndarray
    fidelity: float
    detail_retention: float
    measured_kappa: float
    solfeggio_hz: float
    compression_ratio: float
    notes: list

    def to_dict(self) -> dict:
        tensor = _as_numpy(self.tensor).reshape(-1)
        return {
            "level": self.level,
            "label": self.profile.label,
            "kappa": round(self.profile.kappa, 4),
            "measured_kappa": round(self.measured_kappa, 4),
            "solfeggio_hz": round(self.solfeggio_hz, 2),
            "basin_distribution": [
                round(float(v), 6) for v in np.asarray(self.basin_distribution)
            ],
            "fidelity": round(float(self.fidelity), 6),
            "detail_retention": round(float(self.detail_retention), 6),
            "compression_ratio": round(float(self.compression_ratio), 4),
            "tensor_shape": list(_as_numpy(self.tensor).shape),
            "tensor_norm": round(float(np.linalg.norm(tensor)), 6),
            "tensor_preview": [round(float(v), 6) for v in tensor[:8]],
            "notes": list(self.notes),
        }


def _as_numpy(value) -> np.ndarray:
    if isinstance(value, np.ndarray):
        return value
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=-1, keepdims=True)
class PersonalHolographicFilter:
    """User-specific projection across the three cognitive zoom levels."""

    def __init__(
        self,
        d_model: int = 512,
        seed: int = 0xA17,
        anchors: Optional[np.ndarray] = None,
        user_id: str = "local",
    ) -> None:
        self.d_model = int(d_model)
        self.user_id = user_id
        self.anchors = (
            build_anchors(self.d_model, seed=seed)
            if anchors is None
            else np.asarray(anchors, dtype=np.float32).copy()
        )
        if self.anchors.shape != (BASIN_COUNT, self.d_model):
            raise ValueError("anchors must have shape (8, d_model)")
        self.profiles = dict(PROFILES)
        self.current_level = "archetype"
        self._index_map = {
            basin: group
            for group, members in enumerate(TODDLER_GROUPS)
            for basin in members
        }

    # -- profile management --------------------------------------------
    def profile(self, level: Optional[str] = None) -> ZoomProfile:
        level = level or self.current_level
        try:
            return self.profiles[level]
        except KeyError as exc:
            raise ValueError(
                f"unknown zoom level {level!r}; choose from {ZOOM_LEVELS}"
            ) from exc

    def set_zoom(self, level: str) -> ZoomProfile:
        self.current_level = self.profile(level).level
        return self.profile()

    def set_profile(self, level: str, **overrides) -> ZoomProfile:
        """Override fields of a zoom profile; returns the new immutable profile."""
        base = self.profile(level)
        payload = dict(
            level=base.level,
            index=base.index,
            kappa=base.kappa,
            temperature=base.temperature,
            output_dim=base.output_dim,
            retention=base.retention,
            solfeggio_hz=base.solfeggio_hz,
            label=base.label,
            description=base.description,
        )
        payload.update(overrides)
        profile = ZoomProfile(**payload)
        self.profiles[profile.level] = profile
        return profile

    # -- geometry helpers ----------------------------------------------
    def round_tensor(
        self, tensor: np.ndarray, kappa: float, max_width: int = 31
    ) -> np.ndarray:
        """Circular Hann low-pass whose width grows with Kindchenschema kappa."""
        arr = np.asarray(tensor, dtype=np.float64)
        if arr.shape[-1] < 5 or kappa <= 0.0:
            return arr
        limit = min(int(max_width), arr.shape[-1] - 1 + arr.shape[-1] % 2)
        if limit < 3:
            return arr
        width = 3 + 2 * int(round(float(kappa) * (limit - 3) / 2.0))
        width = min(width, limit)
        if width % 2 == 0:
            width -= 1
        if width <= 1:
            return arr
        pad = width // 2
        kernel = np.hanning(width)
        kernel /= kernel.sum()
        padded = np.concatenate([arr[..., -pad:], arr, arr[..., :pad]], axis=-1)
        windows = np.lib.stride_tricks.sliding_window_view(padded, width, axis=-1)
        return windows @ kernel

    def kindchenschema(self, tensor: np.ndarray) -> float:
        """Measure roundness in ``[0, 1]`` from circular total variation.

        Smooth, slowly varying fields score near 1 (neotenic); jagged,
        high-frequency fields score near 0.
        """
        arr = np.asarray(tensor, dtype=np.float64)
        if arr.shape[-1] < 3:
            return 1.0
        rows = arr.reshape(-1, arr.shape[-1])
        variation = np.abs(np.diff(rows, axis=-1)).mean(axis=-1)
        scale = np.abs(rows).mean(axis=-1) + 1e-8
        roughness = float((variation / scale).mean())
        return float(np.clip(1.0 / (1.0 + 3.0 * roughness), 0.0, 1.0))

    def _prepare(self, tensor):
        """Return ``(numpy_array, restore_fn)`` for a torch/NumPy input."""
        if torch is not None and isinstance(tensor, torch.Tensor):
            device, dtype = tensor.device, tensor.dtype
            arr = tensor.detach().float().cpu().numpy()

            def restore(value):
                return torch.from_numpy(np.ascontiguousarray(value)).to(
                    device=device, dtype=dtype
                )

            return arr, restore
        return np.asarray(tensor, dtype=np.float32), lambda value: value

    # -- filtering ------------------------------------------------------
    def apply(self, tensor, level: Optional[str] = None) -> FilterResult:
        arr, restore = self._prepare(tensor)
        if arr.ndim == 0:
            raise ValueError("filter input must have at least one dimension")
        if arr.shape[-1] != self.d_model:
            raise ValueError(
                f"expected last dimension {self.d_model}, got {arr.shape}"
            )
        squeeze = arr.ndim == 1
        if squeeze:
            arr = arr[None, :]
        norm = np.linalg.norm(arr, axis=-1, keepdims=True)
        unit = arr / np.maximum(norm, 1e-8)
        profile = self.profile(level)

        working = unit
        if profile.level == "toddler":
            working = self.round_tensor(unit, profile.kappa)
        elif profile.level == "archetype":
            working = self.round_tensor(unit, 0.30 * profile.kappa)

        raw = working @ self.anchors.T
        field = _softmax(raw / max(profile.temperature, 1e-3))
        measured = self.kindchenschema(unit)
        notes = []
        fidelity_override = None

        if profile.level == "toddler":
            grouped = np.stack(
                [field[..., list(group)].sum(axis=-1) for group in TODDLER_GROUPS],
                axis=-1,
            )
            grouped = _softmax(np.log(grouped + 1e-9) * (1.0 / 0.90))
            tensor_out = grouped
            recon_field = self._ungroup(grouped)
            notes.append(
                "toddler pooling: justice-trust / mercy-altruism / "
                "wisdom-balance / patience-wuwei"
            )
        elif profile.level == "archetype":
            tensor_out = field
            recon_field = field
            notes.append("archetype field preserves all eight basin labels")
        else:
            bias = (field - (1.0 / BASIN_COUNT)) @ self.anchors
            refined = unit + 0.18 * bias
            refined /= np.maximum(
                np.linalg.norm(refined, axis=-1, keepdims=True), 1e-8
            )
            tensor_out = refined * norm
            recon_field = field
            fidelity_override = float(
                np.clip((refined * unit).sum(axis=-1).mean(), 0.0, 1.0)
            )
            notes.append("expert pass-through retains residual magnitude")

        reconstructed = recon_field @ self.anchors
        recon_unit = reconstructed / np.maximum(
            np.linalg.norm(reconstructed, axis=-1, keepdims=True), 1e-8
        )
        if fidelity_override is None:
            fidelity = float(
                np.clip((recon_unit * unit).sum(axis=-1).mean(), 0.0, 1.0)
            )
        else:
            fidelity = fidelity_override
        retention = float(
            np.clip(profile.retention * (1.0 - 0.35 * measured), 0.0, 1.0)
        )
        output_dim = self.d_model if profile.output_dim < 0 else profile.output_dim
        return FilterResult(
            level=profile.level,
            profile=profile,
            tensor=restore(tensor_out[0] if squeeze else tensor_out),
            basin_distribution=field[0] if squeeze else field.mean(axis=0),
            fidelity=fidelity,
            detail_retention=retention,
            measured_kappa=measured,
            solfeggio_hz=float(field.mean(axis=0) @ SOLFEGGIO),
            compression_ratio=float(self.d_model / output_dim),
            notes=notes,
        )

    def _ungroup(self, grouped: np.ndarray) -> np.ndarray:
        expanded = np.zeros(
            grouped.shape[:-1] + (BASIN_COUNT,), dtype=grouped.dtype
        )
        for basin, group in self._index_map.items():
            expanded[..., basin] = grouped[..., group]
        return expanded / np.maximum(expanded.sum(axis=-1, keepdims=True), 1e-9)

    def apply_all(self, tensor) -> Dict[str, FilterResult]:
        """Run the same state through every zoom level."""
        return {level: self.apply(tensor, level) for level in ZOOM_LEVELS}

    def describe(self) -> dict:
        return {
            "user_id": self.user_id,
            "d_model": self.d_model,
            "current_level": self.current_level,
            "levels": {
                level: {
                    "index": profile.index,
                    "kappa": profile.kappa,
                    "temperature": profile.temperature,
                    "output_dim": profile.output_dim,
                    "retention": profile.retention,
                    "solfeggio_hz": profile.solfeggio_hz,
                    "label": profile.label,
                    "description": profile.description,
                }
                for level, profile in self.profiles.items()
            },
            "basins": [basin.name for basin in BASINS],
        }


