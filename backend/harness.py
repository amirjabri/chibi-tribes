"""URP Cyber-Harness: residual stream -> Al-Mizan / Dao macro-basins.

The harness is the interface between a transformer's residual stream
``x_l in R^d_model`` and the eight macro-basins of the octave.  It performs
four steps:

1. **Stabilise** the residual (optional L2 normalisation).
2. **Adapt** it with a learned linear harness ``W_h``.
3. **Resonate** it against eight orthonormal basin anchors ``A in R^{8 x d}``
   using cosine similarity.
4. **Softmax** the temperature-scaled similarities into a probability field,
   and derive coherence, entropy and a Solfeggio-weighted resonance frequency.

When PyTorch is installed :class:`URPHarness` is a genuine ``nn.Module`` with
buffers and a trainable adapter.  When it is not, an API-identical NumPy
implementation is used so the rest of the application remains fully
functional.

Shapes: inputs may be ``(d_model,)`` or ``(..., d_model)``; every field of
:class:`BasinProjection` carries the leading batch dimensions.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import numpy as np

from .basins import (
    BASINS,
    BASIN_COUNT,
    SOLFEGGIO,
    build_adapter,
    build_anchors,
)

try:  # torch is an optional acceleration / training dependency
    if os.environ.get("URP_DISABLE_TORCH") == "1":
        raise ImportError("torch disabled by URP_DISABLE_TORCH")
    import torch
    from torch import nn
    from torch.nn import functional as F

    TORCH_AVAILABLE = True
except Exception:  # pragma: no cover - exercised on NumPy-only installs
    torch = None  # type: ignore[assignment]
    nn = None  # type: ignore[assignment]
    F = None  # type: ignore[assignment]
    TORCH_AVAILABLE = False


def _to_numpy(value: Any) -> np.ndarray:
    """Convert a NumPy array or a detached torch tensor to NumPy."""
    if isinstance(value, np.ndarray):
        return value
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - logits.max(axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / exp.sum(axis=-1, keepdims=True)


@dataclass
class BasinProjection:
    """Output of a harness projection.

    Attributes are arrays/tensors of shape ``(..., 8)`` except ``harnessed``
    which has shape ``(..., d_model)``.
    """

    logits: Any
    probabilities: Any
    similarities: Any
    harnessed: Any
    entropy: Any
    dominant: Any
    resonance_hz: Any

    def to_numpy(self) -> "BasinProjection":
        """Return a fully NumPy copy (safe across torch/no-torch call sites)."""
        return BasinProjection(
            logits=_to_numpy(self.logits),
            probabilities=_to_numpy(self.probabilities),
            similarities=_to_numpy(self.similarities),
            harnessed=_to_numpy(self.harnessed),
            entropy=_to_numpy(self.entropy),
            dominant=_to_numpy(self.dominant),
            resonance_hz=_to_numpy(self.resonance_hz),
        )

    def dominant_basin(self) -> dict:
        probabilities = _to_numpy(self.probabilities).reshape(-1, BASIN_COUNT)
        index = int(probabilities.mean(axis=0).argmax())
        payload = BASINS[index].to_dict()
        payload["activation"] = float(probabilities[:, index].mean())
        return payload

    def summary(self) -> dict:
        """Aggregate a (possibly batched) projection into JSON telemetry."""
        probabilities = _to_numpy(self.probabilities).reshape(-1, BASIN_COUNT)
        mean = probabilities.mean(axis=0)
        coherence = float(mean.max())
        entropy = float(_to_numpy(self.entropy).mean())
        dominant = int(mean.argmax())
        return {
            "basin_probabilities": [float(v) for v in mean],
            "basin_names": [b.name for b in BASINS],
            "dominant_basin": BASINS[dominant].name,
            "dominant_index": dominant,
            "coherence": coherence,
            "entropy": entropy,
            "entropy_normalised": float(entropy / np.log(BASIN_COUNT)),
            "resonance_hz": float(mean @ SOLFEGGIO),
            "solfeggio_vector": [float(v) for v in SOLFEGGIO],
            "samples": int(probabilities.shape[0]),
        }


if TORCH_AVAILABLE:

    class URPHarness(nn.Module):
        """PyTorch harness module (used when torch is importable)."""

        def __init__(
            self,
            d_model: int = 512,
            temperature: float = 0.40,
            adapter_strength: float = 0.04,
            seed: int = 0xA17,
        ) -> None:
            super().__init__()
            if not 0.0 < float(temperature):
                raise ValueError("temperature must be positive")
            self.d_model = int(d_model)
            self.temperature = float(temperature)
            anchors = build_anchors(self.d_model, seed=seed)
            adapter = build_adapter(
                self.d_model, seed=seed ^ 0xADA, strength=adapter_strength
            )
            self.register_buffer("anchors", torch.from_numpy(anchors))
            self.register_buffer("solfeggio", torch.from_numpy(SOLFEGGIO))
            self.register_buffer("prior", torch.zeros(BASIN_COUNT))
            self.adapter = nn.Linear(self.d_model, self.d_model, bias=False)
            with torch.no_grad():
                self.adapter.weight.copy_(torch.from_numpy(adapter))

        @property
        def anchor_matrix(self) -> np.ndarray:
            """Read-only NumPy view of the basin anchors."""
            return self.anchors.detach().cpu().numpy().copy()

        def set_prior(self, prior) -> None:
            """Install a log-prior over the eight basins."""
            values = torch.as_tensor(prior, dtype=self.prior.dtype)
            if values.shape != (BASIN_COUNT,):
                raise ValueError("prior must have eight entries")
            with torch.no_grad():
                self.prior.copy_(values)

        def forward(self, residual, normalize_input: bool = True) -> BasinProjection:
            """Project ``residual`` of shape ``(..., d_model)`` onto the octave."""
            if not isinstance(residual, torch.Tensor):
                residual = torch.as_tensor(
                    residual, dtype=self.anchors.dtype, device=self.anchors.device
                )
            residual = residual.to(self.anchors.device)
            if residual.ndim == 0 or residual.shape[-1] != self.d_model:
                raise ValueError(
                    f"expected last dimension {self.d_model}, got {tuple(residual.shape)}"
                )
            x = residual.float()
            if normalize_input:
                x = F.normalize(x, dim=-1)
            harnessed = F.normalize(self.adapter(x), dim=-1)
            similarities = F.cosine_similarity(
                harnessed.unsqueeze(-2), self.anchors, dim=-1
            )
            logits = similarities / self.temperature + self.prior
            probabilities = torch.softmax(logits, dim=-1)
            entropy = -(probabilities * torch.log(probabilities + 1e-9)).sum(-1)
            resonance = probabilities @ self.solfeggio
            dominant = probabilities.argmax(dim=-1)
            return BasinProjection(
                logits=logits,
                probabilities=probabilities,
                similarities=similarities,
                harnessed=harnessed,
                entropy=entropy,
                dominant=dominant,
                resonance_hz=resonance,
            )

        def telemetry(self, residual, normalize_input: bool = True) -> dict:
            """Convenience wrapper returning JSON-safe projection telemetry."""
            with torch.no_grad():
                projection = self.forward(residual, normalize_input=normalize_input)
            summary = projection.summary()
            summary["backend"] = "torch"
            summary["torch_version"] = torch.__version__
            summary["d_model"] = self.d_model
            summary["temperature"] = self.temperature
            return summary

    HARNESS_BACKEND = "torch"

else:

    class URPHarness:
        """NumPy harness with the same public API as the torch module."""

        def __init__(
            self,
            d_model: int = 512,
            temperature: float = 0.40,
            adapter_strength: float = 0.04,
            seed: int = 0xA17,
        ) -> None:
            if not 0.0 < float(temperature):
                raise ValueError("temperature must be positive")
            self.d_model = int(d_model)
            self.temperature = float(temperature)
            self.anchors = build_anchors(self.d_model, seed=seed)
            self.adapter = build_adapter(
                self.d_model, seed=seed ^ 0xADA, strength=adapter_strength
            )
            self.solfeggio = SOLFEGGIO.copy()
            self.prior = np.zeros(BASIN_COUNT, dtype=np.float32)

        @property
        def anchor_matrix(self) -> np.ndarray:
            return self.anchors.copy()

        def set_prior(self, prior) -> None:
            values = np.asarray(prior, dtype=np.float32)
            if values.shape != (BASIN_COUNT,):
                raise ValueError("prior must have eight entries")
            self.prior = values.copy()

        def state_dict(self) -> dict:
            return {
                "anchors": self.anchors.copy(),
                "adapter": self.adapter.copy(),
                "prior": self.prior.copy(),
            }

        def load_state_dict(self, state: dict) -> None:
            self.anchors = np.asarray(state["anchors"], dtype=np.float32).copy()
            self.adapter = np.asarray(state["adapter"], dtype=np.float32).copy()
            self.prior = np.asarray(state["prior"], dtype=np.float32).copy()
            if self.anchors.shape != (BASIN_COUNT, self.d_model):
                raise ValueError("anchor shape mismatch")
            if self.adapter.shape != (self.d_model, self.d_model):
                raise ValueError("adapter shape mismatch")

        def forward(self, residual, normalize_input: bool = True) -> BasinProjection:
            x = np.asarray(residual, dtype=np.float32)
            if x.ndim == 0 or x.shape[-1] != self.d_model:
                raise ValueError(
                    f"expected last dimension {self.d_model}, got {x.shape}"
                )
            if normalize_input:
                norm = np.linalg.norm(x, axis=-1, keepdims=True)
                x = x / np.maximum(norm, 1e-8)
            harnessed = x @ self.adapter.T
            norm = np.linalg.norm(harnessed, axis=-1, keepdims=True)
            harnessed = harnessed / np.maximum(norm, 1e-8)
            similarities = harnessed @ self.anchors.T
            logits = similarities / self.temperature + self.prior
            probabilities = _softmax(logits)
            entropy = -(probabilities * np.log(probabilities + 1e-9)).sum(-1)
            resonance = probabilities @ self.solfeggio
            dominant = probabilities.argmax(-1)
            return BasinProjection(
                logits=logits,
                probabilities=probabilities,
                similarities=similarities,
                harnessed=harnessed,
                entropy=entropy,
                dominant=dominant,
                resonance_hz=resonance,
            )

        __call__ = forward

        def telemetry(self, residual, normalize_input: bool = True) -> dict:
            summary = self.forward(
                residual, normalize_input=normalize_input
            ).summary()
            summary["backend"] = "numpy"
            summary["d_model"] = self.d_model
            summary["temperature"] = self.temperature
            return summary

    HARNESS_BACKEND = "numpy"


def harness_backend() -> str:
    """Return ``"torch"`` or ``"numpy"`` for the active harness."""
    return HARNESS_BACKEND
