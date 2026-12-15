"""URP cyber-harness: residual-stream interception and octave projection.

Spec sections 1 and 2B.  Pipeline:

``x_l`` hidden states ``(batch, seq, hidden)``
  -> global average pooling over the sequence axis
``v`` pooled residual ``(hidden_dim,)``
  -> ``nn.Linear(hidden_dim, 8)`` head initialised on the orthonormal octave
     frame, L2-normalised logits, divided by the softmax aperture tau
``p`` eight-basin probability distribution

Because the head starts as the orthonormal anchor frame,
``project(synthetic_residual(u1, u2, u3))`` reproduces
``state_engine.octave_field`` exactly.  The head remains trainable: fine-tuning
on residual probes only rotates/scales the frame.

Dual backend: ``URPCyberHarness`` is a real ``torch.nn.Module`` when PyTorch is
installed; ``NumpyCyberHarness`` is API-identical without it.  Both expose
``project``, ``telemetry``, ``attach``, ``detach``, ``capture``,
``run_and_capture`` and ``capture_from_output``.
"""

from __future__ import annotations

import importlib.util
import math
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Dict, Iterator, Optional, Sequence, Tuple

import numpy as np

from .octave_topology import BASINS, OCTAVE_SIZE
from .state_engine import DEFAULT_TAU, octave_field, octave_logits

TORCH_AVAILABLE = importlib.util.find_spec("torch") is not None
if TORCH_AVAILABLE:  # pragma: no cover - exercised when torch is installed
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
else:  # pragma: no cover
    torch = None  # type: ignore[assignment]
    nn = object  # type: ignore[assignment]
    F = None  # type: ignore[assignment]

#: Deterministic seed for the orthonormal octave frame.
DEFAULT_ANCHOR_SEED = 0xA17E5
#: Hidden size used by the demo server when no model is attached.
DEFAULT_HIDDEN_DIM = 128


# ---------------------------------------------------------------------------
# Numeric helpers
# ---------------------------------------------------------------------------


def _unit(vector: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vector)) or 1.0
    return np.asarray(vector, dtype=np.float64) / norm


def octave_anchors(dim: int, seed: int = DEFAULT_ANCHOR_SEED) -> np.ndarray:
    """Return an ``(8, dim)`` orthonormal frame, deterministic in ``(dim, seed)``.

    The frame is the Q factor of a seeded Gaussian matrix; rows are the eight
    octave vertices.  ``anchors @ anchors.T == I`` to numerical precision.
    """
    dim = int(dim)
    if dim < OCTAVE_SIZE:
        raise ValueError(f"hidden_dim must be >= {OCTAVE_SIZE}, got {dim}")
    rng = np.random.default_rng(int(seed) & 0xFFFFFFFF)
    raw = rng.standard_normal((OCTAVE_SIZE, dim))
    q, r = np.linalg.qr(raw.T)
    signs = np.sign(np.diag(r))
    signs[signs == 0.0] = 1.0
    frame = (q * signs).T
    for row in range(OCTAVE_SIZE):
        pivot = int(np.argmax(np.abs(frame[row])))
        if frame[row, pivot] < 0.0:
            frame[row] = -frame[row]
    return np.ascontiguousarray(frame, dtype=np.float64)


def softmax_np(values: Sequence[float], tau: float = DEFAULT_TAU) -> np.ndarray:
    """Numerically stable softmax with aperture ``tau``."""
    t = max(1e-4, float(tau))
    shifted = np.asarray(values, dtype=np.float64) / t
    shifted = shifted - float(shifted.max())
    exps = np.exp(shifted)
    total = float(exps.sum()) or 1.0
    return exps / total


def synthetic_residual(
    u1: float,
    u2: float,
    u3: float,
    hidden_dim: int = DEFAULT_HIDDEN_DIM,
    seed: int = DEFAULT_ANCHOR_SEED,
) -> np.ndarray:
    """Residual vector whose octave projection is the closed-form field.

    ``v = A^T * unit(octave_logits(u1, u2, u3))`` so ``A @ v`` recovers the
    canonical logits.  Exercises the full interception path (pool -> readout ->
    temperature) without attaching a real LLM.
    """
    logits = np.asarray(octave_logits(u1, u2, u3), dtype=np.float64)
    unit = _unit(logits)
    anchors = octave_anchors(hidden_dim, seed)
    return np.ascontiguousarray(anchors.T @ unit, dtype=np.float64)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ResidualCapture:
    """Metadata + pooled tensor from one intercepted forward pass."""

    layer_index: int
    layer_name: str
    shape: Tuple[int, ...]
    sequence_length: int
    batch_size: int
    pooled: np.ndarray
    raw_norm: float
    pooled_norm: float
    captured_at: float

    def to_dict(self, preview: int = 8) -> dict:
        return {
            "layer_index": int(self.layer_index),
            "layer_name": str(self.layer_name),
            "shape": [int(v) for v in self.shape],
            "sequence_length": int(self.sequence_length),
            "batch_size": int(self.batch_size),
            "raw_norm": round(float(self.raw_norm), 6),
            "pooled_norm": round(float(self.pooled_norm), 6),
            "captured_at": round(float(self.captured_at), 6),
            "pooled_preview": [round(float(v), 6) for v in self.pooled[:preview]],
        }


@dataclass
class OctaveProjection:
    """Result of projecting a pooled residual onto the octave frame."""

    logits: np.ndarray
    normalised_logits: np.ndarray
    probabilities: np.ndarray
    temperature: float
    prior: np.ndarray
    coherence: float
    entropy: float
    dominant_index: int
    dominant_node: int
    dominant_basin: str
    resonance_hz: float
    backend: str
    pooled_norm: float = 0.0
    pooled_preview: Tuple[float, ...] = ()

    def to_dict(self) -> dict:
        probs = [round(float(p), 6) for p in self.probabilities]
        dominant = BASINS[self.dominant_index]
        top_k = sorted(
            (
                {
                    "node": i + 1,
                    "basin": BASINS[i].arabic,
                    "probability": probs[i],
                }
                for i in range(OCTAVE_SIZE)
            ),
            key=lambda item: item["probability"],
            reverse=True,
        )[:3]
        return {
            "backend": self.backend,
            "temperature": round(float(self.temperature), 6),
            "prior": [round(float(v), 6) for v in self.prior],
            "logits": [round(float(v), 6) for v in self.logits],
            "normalised_logits": [round(float(v), 6) for v in self.normalised_logits],
            "probabilities": probs,
            "basin_names": [b.arabic for b in BASINS],
            "dominant_index": int(self.dominant_index),
            "dominant_node": int(self.dominant_node),
            "dominant_basin": self.dominant_basin,
            "dominant_trigram": dominant.trigram,
            "dominant_color": dominant.color,
            "coherence": round(float(self.coherence), 6),
            "entropy": round(float(self.entropy), 6),
            "resonance_hz": round(float(self.resonance_hz), 3),
            "pooled_norm": round(float(self.pooled_norm), 6),
            "pooled_preview": [round(float(v), 6) for v in self.pooled_preview],
            "top_k": top_k,
        }


def _projection_from_parts(
    logits: np.ndarray,
    probabilities: np.ndarray,
    normalised: np.ndarray,
    temperature: float,
    prior: np.ndarray,
    backend: str,
    pooled: np.ndarray,
) -> OctaveProjection:
    probabilities = np.asarray(probabilities, dtype=np.float64)
    dominant_index = int(np.argmax(probabilities))
    entropy = -float(
        sum(float(p) * math.log(float(p) + 1e-12) for p in probabilities if p > 0.0)
    )
    resonance = float(
        sum(float(p) * BASINS[i].solfeggio_hz for i, p in enumerate(probabilities))
    )
    return OctaveProjection(
        logits=np.asarray(logits, dtype=np.float64),
        normalised_logits=np.asarray(normalised, dtype=np.float64),
        probabilities=probabilities,
        temperature=float(temperature),
        prior=np.asarray(prior, dtype=np.float64),
        coherence=float(probabilities[dominant_index]),
        entropy=entropy,
        dominant_index=dominant_index,
        dominant_node=dominant_index + 1,
        dominant_basin=BASINS[dominant_index].arabic,
        resonance_hz=resonance,
        backend=backend,
        pooled_norm=float(np.linalg.norm(pooled)),
        pooled_preview=tuple(float(v) for v in np.asarray(pooled).reshape(-1)[:8]),
    )


# ---------------------------------------------------------------------------
# Layer discovery / pooling
# ---------------------------------------------------------------------------

_LAYER_PATHS: Tuple[str, ...] = (
    "model.layers",
    "model.decoder.layers",
    "model.encoder.layers",
    "model.model.layers",
    "transformer.h",
    "transformer.layers",
    "encoder.layer",
    "encoder.layers",
    "decoder.layers",
    "layers",
    "blocks",
    "h",
)


def _walk_attr(root: Any, dotted: str) -> Optional[Any]:
    node = root
    for part in dotted.split("."):
        if not hasattr(node, part):
            return None
        node = getattr(node, part)
    return node


def _sequence_like(obj: Any) -> bool:
    if obj is None or isinstance(obj, (str, bytes, dict)):
        return False
    try:
        len(obj)  # type: ignore[arg-type]
    except TypeError:
        return False
    return True


def resolve_layer(model: Any, layer_index: int = -1) -> Tuple[Any, str]:
    """Return ``(module, dotted_name)`` for a transformer stack layer.

    Supports HF-style ``model.layers``, ``model.model.layers``, GPT-2
    ``transformer.h`` and generic ``nn.Sequential`` stacks.  ``layer_index``
    may be negative, exactly like Python list indexing.
    """
    for path in _LAYER_PATHS:
        container = _walk_attr(model, path)
        if _sequence_like(container):
            try:
                length = len(container)  # type: ignore[arg-type]
            except TypeError:
                continue
            if length == 0:
                continue
            idx = int(layer_index)
            if idx < 0:
                idx += length
            if 0 <= idx < length:
                try:
                    return container[idx], f"{path}[{idx}]"  # type: ignore[index]
                except (KeyError, IndexError, TypeError):
                    continue
    if _sequence_like(model):
        try:
            length = len(model)
        except TypeError:
            length = 0
        if length:
            idx = int(layer_index)
            if idx < 0:
                idx += length
            if 0 <= idx < length:
                return model[idx], f"[{idx}]"
    raise ValueError(
        "could not find a transformer layer stack on the model; "
        "pass layer_index or attach the hook manually with module.register_forward_hook"
    )


def _extract_tensor(output: Any) -> Any:
    """Dig the hidden-state tensor out of a layer output."""
    if TORCH_AVAILABLE and torch.is_tensor(output):
        return output
    last_hidden = getattr(output, "last_hidden_state", None)
    if last_hidden is not None and TORCH_AVAILABLE and torch.is_tensor(last_hidden):
        return last_hidden
    if isinstance(output, (tuple, list)):
        for item in output:
            if TORCH_AVAILABLE and torch.is_tensor(item):
                return item
            candidate = getattr(item, "last_hidden_state", None)
            if candidate is not None and TORCH_AVAILABLE and torch.is_tensor(candidate):
                return candidate
    hidden = getattr(output, "hidden_states", None)
    if isinstance(hidden, (tuple, list)) and hidden:
        candidate = hidden[-1]
        if TORCH_AVAILABLE and torch.is_tensor(candidate):
            return candidate
    raise TypeError(
        "layer output did not contain a tensor; pass a tensor or a HF ModelOutput"
    )


def _pool_tensor(
    tensor: Any, attention_mask: Optional[Any] = None
) -> Tuple[Any, int, int, float]:
    """Global average pool a hidden-state tensor to one vector.

    * ``(seq, hidden)``        -> mean over seq
    * ``(batch, seq, hidden)`` -> masked mean over seq, then mean over batch
    * ``(hidden,)``            -> itself

    Returns ``(pooled, sequence_length, batch_size, raw_norm)``.
    """
    if not TORCH_AVAILABLE:  # pragma: no cover
        raise RuntimeError("torch is not installed")
    x = tensor.float()
    raw_norm = float(torch.linalg.vector_norm(x).item())
    if x.dim() == 1:
        return x, 1, 1, raw_norm
    if x.dim() == 2:
        return x.mean(dim=0), int(x.shape[0]), 1, raw_norm
    if x.dim() == 3:
        batch, seq, _ = x.shape
        if attention_mask is not None:
            mask = attention_mask.to(device=x.device, dtype=x.dtype)
            if tuple(mask.shape) != (batch, seq):
                raise ValueError(
                    f"attention_mask must be ({batch}, {seq}), got {tuple(mask.shape)}"
                )
            denom = mask.sum(dim=1).clamp_min(1e-6).unsqueeze(-1)
            pooled = (x * mask.unsqueeze(-1)).sum(dim=1) / denom
        else:
            pooled = x.mean(dim=1)
        return pooled.mean(dim=0), int(seq), int(batch), raw_norm
    raise ValueError(
        f"expected 1D, 2D or 3D hidden states, got shape {tuple(x.shape)}"
    )


# ---------------------------------------------------------------------------
# PyTorch module
# ---------------------------------------------------------------------------

if TORCH_AVAILABLE:

    class URPCyberHarness(nn.Module):
        """Residual-stream interceptor + octave projection head.

        Parameters
        ----------
        hidden_dim:
            Hidden size of the transformer layer being intercepted.
        temperature:
            Softmax aperture ``tau`` (default ``state_engine.DEFAULT_TAU``).
        prior:
            Optional additive log-bias of length 8 (stored as a buffer).
        seed:
            Seed for the deterministic orthonormal anchor frame.
        normalize_input:
            L2-normalise the pooled residual before the readout.  Keep this on
            unless the upstream model already emits unit-norm states.
        """

        def __init__(
            self,
            hidden_dim: int = DEFAULT_HIDDEN_DIM,
            temperature: float = DEFAULT_TAU,
            prior: Optional[Sequence[float]] = None,
            seed: int = DEFAULT_ANCHOR_SEED,
            normalize_input: bool = True,
            device: Optional[Any] = None,
            dtype: Optional[Any] = None,
        ) -> None:
            super().__init__()
            self.hidden_dim = int(hidden_dim)
            self.temperature = max(1e-4, float(temperature))
            self.normalize_input = bool(normalize_input)
            frame = torch.tensor(
                octave_anchors(self.hidden_dim, seed),
                dtype=dtype or torch.float32,
                device=device,
            )
            self.register_buffer("anchors", frame)
            bias = np.zeros(OCTAVE_SIZE, dtype=np.float64)
            if prior is not None:
                values = np.asarray(prior, dtype=np.float64).reshape(-1)
                if values.size != OCTAVE_SIZE:
                    raise ValueError("prior must contain exactly eight values")
                bias = values
            self.register_buffer(
                "prior",
                torch.tensor(bias, dtype=frame.dtype, device=frame.device),
            )
            self.readout = nn.Linear(self.hidden_dim, OCTAVE_SIZE, bias=False)
            with torch.no_grad():
                self.readout.weight.copy_(frame)

            self._handle: Optional[Any] = None
            self._layer_index: int = -1
            self._layer_name: str = ""
            self._capture: Optional[ResidualCapture] = None
            self._pending_mask: Optional[Any] = None

        # -- projection --------------------------------------------------
        def _project_tensor(
            self, pooled: Any, tau: Optional[float] = None
        ) -> Tuple[Any, Any, Any, float]:
            t = self.temperature if tau is None else max(1e-4, float(tau))
            if torch.is_tensor(pooled):
                x = pooled
            else:
                x = torch.as_tensor(
                    pooled, dtype=self.anchors.dtype, device=self.anchors.device
                )
            x = x.to(dtype=self.anchors.dtype, device=self.anchors.device)
            if x.shape[-1] != self.hidden_dim:
                raise ValueError(
                    f"expected last dimension {self.hidden_dim}, got {tuple(x.shape)}"
                )
            if self.normalize_input:
                x = F.normalize(x, dim=-1)
            logits = self.readout(x)
            scale = logits.norm(dim=-1, keepdim=True).clamp_min(1e-6)
            normalised = logits / scale
            probs = torch.softmax(normalised / t + self.prior, dim=-1)
            return probs, logits, normalised, t

        def forward(self, pooled: Any) -> Any:
            """Return the eight-basin probability tensor for pooled states.

            Accepts ``(hidden,)`` or ``(..., hidden)``; the octave dimension is
            always the last axis so the module is batch/train friendly.
            """
            probs, _, _, _ = self._project_tensor(pooled)
            return probs

        def project(self, pooled: Any, tau: Optional[float] = None) -> OctaveProjection:
            """Project a pooled residual and return full telemetry."""
            with torch.no_grad():
                probs, logits, normalised, t = self._project_tensor(pooled, tau)
            x = pooled if torch.is_tensor(pooled) else torch.as_tensor(pooled)
            pooled_np = x.detach().float().cpu().numpy().reshape(-1)
            return _projection_from_parts(
                logits.detach().cpu().numpy().reshape(-1),
                probs.detach().cpu().numpy().reshape(-1),
                normalised.detach().cpu().numpy().reshape(-1),
                t,
                self.prior.detach().cpu().numpy(),
                "torch",
                pooled_np,
            )


        # -- hooks -------------------------------------------------------
        def residual_hook(self, module: Any, inputs: Any, output: Any) -> None:
            """Forward hook installed on the intercepted transformer layer."""
            tensor = _extract_tensor(output)
            pooled, seq, batch, raw_norm = _pool_tensor(tensor, self._pending_mask)
            self._capture = ResidualCapture(
                layer_index=self._layer_index,
                layer_name=self._layer_name,
                shape=tuple(int(v) for v in tensor.shape),
                sequence_length=seq,
                batch_size=batch,
                pooled=pooled.detach().float().cpu().numpy().reshape(-1),
                raw_norm=raw_norm,
                pooled_norm=float(torch.linalg.vector_norm(pooled).item()),
                captured_at=time.time(),
            )
            self.last_residual = tensor.detach()

        def attach(self, model: Any, layer_index: int = -1) -> Any:
            """Register ``residual_hook`` on ``model``'s layer stack."""
            module, name = resolve_layer(model, layer_index)
            self.detach()
            self._layer_index = int(layer_index)
            self._layer_name = name
            self._handle = module.register_forward_hook(self.residual_hook)
            return self._handle

        def detach(self) -> bool:
            """Remove a previously registered hook.  Returns ``True`` if removed."""
            handle, self._handle = self._handle, None
            if handle is None:
                return False
            handle.remove()
            return True

        @property
        def attached(self) -> bool:
            return self._handle is not None

        @property
        def last_capture(self) -> Optional[ResidualCapture]:
            return self._capture

        def clear_capture(self) -> None:
            self._capture = None


        def capture_from_output(
            self,
            output: Any,
            layer_index: int = -1,
            layer_name: str = "manual",
            attention_mask: Optional[Any] = None,
        ) -> ResidualCapture:
            """Pool an already-obtained layer output without a hook."""
            tensor = _extract_tensor(output)
            pooled, seq, batch, raw_norm = _pool_tensor(tensor, attention_mask)
            self._layer_index = int(layer_index)
            self._layer_name = str(layer_name)
            self._capture = ResidualCapture(
                layer_index=self._layer_index,
                layer_name=self._layer_name,
                shape=tuple(int(v) for v in tensor.shape),
                sequence_length=seq,
                batch_size=batch,
                pooled=pooled.detach().float().cpu().numpy().reshape(-1),
                raw_norm=raw_norm,
                pooled_norm=float(torch.linalg.vector_norm(pooled).item()),
                captured_at=time.time(),
            )
            return self._capture

        @contextmanager
        def capture(
            self, model: Any, layer_index: int = -1, attention_mask: Optional[Any] = None
        ) -> Iterator["URPCyberHarness"]:
            """Context manager that attaches, yields, then always detaches."""
            self.clear_capture()
            self._pending_mask = attention_mask
            self.attach(model, layer_index)
            try:
                yield self
            finally:
                self._pending_mask = None
                self.detach()

        def run_and_capture(
            self,
            model: Any,
            *args: Any,
            layer_index: int = -1,
            attention_mask: Optional[Any] = None,
            **kwargs: Any,
        ) -> Optional[ResidualCapture]:
            """Run ``model(*args, **kwargs)`` once and return the capture."""
            with self.capture(model, layer_index, attention_mask=attention_mask):
                model(*args, **kwargs)
            return self._capture

        # -- telemetry ---------------------------------------------------
        def set_prior(self, prior: Optional[Sequence[float]]) -> None:
            values = np.zeros(OCTAVE_SIZE, dtype=np.float64)
            if prior is not None:
                candidate = np.asarray(prior, dtype=np.float64).reshape(-1)
                if candidate.size != OCTAVE_SIZE:
                    raise ValueError("prior must contain exactly eight values")
                values = candidate
            with torch.no_grad():
                self.prior.copy_(torch.tensor(values, dtype=self.prior.dtype))

        def telemetry(self, pooled: Optional[Any] = None) -> dict:
            eye = torch.eye(
                OCTAVE_SIZE, dtype=self.anchors.dtype, device=self.anchors.device
            )
            ortho_error = float(
                torch.linalg.matrix_norm(self.anchors @ self.anchors.T - eye).item()
            )
            payload: Dict[str, Any] = {
                "backend": "torch",
                "torch_version": getattr(torch, "__version__", "unknown"),
                "hidden_dim": self.hidden_dim,
                "temperature": round(float(self.temperature), 6),
                "normalize_input": bool(self.normalize_input),
                "anchors_shape": list(self.anchors.shape),
                "anchors_orthonormal_error": round(ortho_error, 9),
                "trainable_parameters": int(sum(p.numel() for p in self.parameters())),
                "attached": bool(self.attached),
                "layer_name": self._layer_name,
                "capture": self._capture.to_dict() if self._capture else None,
            }
            if pooled is not None:
                payload["projection"] = self.project(pooled).to_dict()
            return payload

else:  # pragma: no cover - exercised only without torch

    class URPCyberHarness:  # type: ignore[no-redef]
        """Placeholder that raises a helpful error when torch is absent."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise ImportError(
                "URPCyberHarness requires PyTorch. Install torch or use "
                "NumpyCyberHarness / build_harness() for the NumPy fallback."
            )


# ---------------------------------------------------------------------------
# NumPy fallback
# ---------------------------------------------------------------------------


class NumpyCyberHarness:
    """API-identical fallback: projection only, no residual hooks."""

    backend = "numpy"

    def __init__(
        self,
        hidden_dim: int = DEFAULT_HIDDEN_DIM,
        temperature: float = DEFAULT_TAU,
        prior: Optional[Sequence[float]] = None,
        seed: int = DEFAULT_ANCHOR_SEED,
        normalize_input: bool = True,
    ) -> None:
        self.hidden_dim = int(hidden_dim)
        self.temperature = max(1e-4, float(temperature))
        self.normalize_input = bool(normalize_input)
        self.anchors = octave_anchors(self.hidden_dim, seed)
        bias = np.zeros(OCTAVE_SIZE, dtype=np.float64)
        if prior is not None:
            candidate = np.asarray(prior, dtype=np.float64).reshape(-1)
            if candidate.size != OCTAVE_SIZE:
                raise ValueError("prior must contain exactly eight values")
            bias = candidate
        self.prior = bias
        self._capture: Optional[ResidualCapture] = None
        self.last_residual: Optional[np.ndarray] = None

    # -- projection ------------------------------------------------------
    def _project_array(
        self, pooled: Sequence[float], tau: Optional[float] = None
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
        t = self.temperature if tau is None else max(1e-4, float(tau))
        vector = np.asarray(pooled, dtype=np.float64).reshape(-1)
        if vector.size != self.hidden_dim:
            raise ValueError(
                f"expected pooled vector of length {self.hidden_dim}, got {vector.size}"
            )
        if self.normalize_input:
            vector = _unit(vector)
        logits = self.anchors @ vector
        scale = float(np.linalg.norm(logits)) or 1.0
        normalised = logits / scale
        probs = softmax_np(normalised / t + self.prior, 1.0)
        return probs, logits, normalised, t

    def forward(self, pooled: Sequence[float]) -> np.ndarray:
        probs, _, _, _ = self._project_array(pooled)
        return probs

    def project(
        self, pooled: Sequence[float], tau: Optional[float] = None
    ) -> OctaveProjection:
        probs, logits, normalised, t = self._project_array(pooled, tau)
        vector = np.asarray(pooled, dtype=np.float64).reshape(-1)
        return _projection_from_parts(
            logits, probs, normalised, t, self.prior, "numpy", vector
        )

    # -- hook surface ----------------------------------------------------
    def attach(self, model: Any, layer_index: int = -1) -> Any:
        raise RuntimeError(
            "residual hooks require PyTorch; install torch or call project() on a "
            "pooled vector with NumpyCyberHarness"
        )

    def detach(self) -> bool:
        return False

    @property
    def attached(self) -> bool:
        return False

    @property
    def last_capture(self) -> Optional[ResidualCapture]:
        return self._capture

    def clear_capture(self) -> None:
        self._capture = None

    def capture_from_output(self, *args: Any, **kwargs: Any) -> ResidualCapture:
        raise RuntimeError("capture_from_output requires PyTorch")

    @contextmanager
    def capture(self, *args: Any, **kwargs: Any) -> Iterator["NumpyCyberHarness"]:
        raise RuntimeError("capture() requires PyTorch")

    def run_and_capture(self, *args: Any, **kwargs: Any) -> Optional[ResidualCapture]:
        raise RuntimeError("run_and_capture() requires PyTorch")

    def set_prior(self, prior: Optional[Sequence[float]]) -> None:
        values = np.zeros(OCTAVE_SIZE, dtype=np.float64)
        if prior is not None:
            candidate = np.asarray(prior, dtype=np.float64).reshape(-1)
            if candidate.size != OCTAVE_SIZE:
                raise ValueError("prior must contain exactly eight values")
            values = candidate
        self.prior = values

    def telemetry(self, pooled: Optional[Sequence[float]] = None) -> dict:
        ortho_error = float(
            np.linalg.norm(self.anchors @ self.anchors.T - np.eye(OCTAVE_SIZE))
        )
        payload: Dict[str, Any] = {
            "backend": "numpy",
            "torch_version": None,
            "hidden_dim": self.hidden_dim,
            "temperature": round(float(self.temperature), 6),
            "normalize_input": bool(self.normalize_input),
            "anchors_shape": list(self.anchors.shape),
            "anchors_orthonormal_error": round(ortho_error, 9),
            "trainable_parameters": 0,
            "attached": False,
            "layer_name": "",
            "capture": None,
        }
        if pooled is not None:
            payload["projection"] = self.project(pooled).to_dict()
        return payload


# ---------------------------------------------------------------------------
# Factory + demos
# ---------------------------------------------------------------------------


def cyber_backend() -> str:
    """Return ``"torch"`` when the nn.Module path is available, else ``"numpy"``."""
    return "torch" if TORCH_AVAILABLE else "numpy"


def build_harness(
    hidden_dim: int = DEFAULT_HIDDEN_DIM,
    temperature: float = DEFAULT_TAU,
    prior: Optional[Sequence[float]] = None,
    seed: int = DEFAULT_ANCHOR_SEED,
    normalize_input: bool = True,
) -> Any:
    """Return a torch module when available, else the NumPy fallback."""
    if TORCH_AVAILABLE:
        return URPCyberHarness(
            hidden_dim=hidden_dim,
            temperature=temperature,
            prior=prior,
            seed=seed,
            normalize_input=normalize_input,
        )
    return NumpyCyberHarness(
        hidden_dim=hidden_dim,
        temperature=temperature,
        prior=prior,
        seed=seed,
        normalize_input=normalize_input,
    )


def demo_hook_roundtrip(
    u1: float = 62.0,
    u2: float = 55.0,
    u3: float = 48.0,
    hidden_dim: int = DEFAULT_HIDDEN_DIM,
    tau: Optional[float] = None,
) -> dict:
    """Prove the forward hook works end-to-end without an external LLM.

    Builds an identity-initialised two-layer ``nn.Sequential`` stack, attaches
    the harness to the final layer, feeds the synthetic residual and returns the
    captured pooled tensor plus its octave projection.  Because the stack is the
    identity, the projection must equal ``octave_field(u1, u2, u3)``.
    """
    if not TORCH_AVAILABLE:
        raise RuntimeError("demo_hook_roundtrip requires PyTorch")
    hidden_dim = int(hidden_dim)
    harness = build_harness(hidden_dim=hidden_dim)
    identity = torch.eye(hidden_dim, dtype=torch.float32)
    stack = nn.Sequential(
        nn.Linear(hidden_dim, hidden_dim, bias=False),
        nn.Linear(hidden_dim, hidden_dim, bias=False),
    )
    with torch.no_grad():
        stack[0].weight.copy_(identity)
        stack[1].weight.copy_(identity)
    vector = torch.as_tensor(
        synthetic_residual(u1, u2, u3, hidden_dim), dtype=torch.float32
    ).unsqueeze(0)
    capture = harness.run_and_capture(stack, vector)
    assert capture is not None
    projection = harness.project(capture.pooled, tau=tau)
    expected = octave_field(u1, u2, u3, tau or DEFAULT_TAU)
    return {
        "backend": "torch",
        "hidden_dim": hidden_dim,
        "capture": capture.to_dict(),
        "projection": projection.to_dict(),
        "closed_form_probabilities": [round(float(p), 6) for p in expected],
        "max_abs_error": round(
            float(np.max(np.abs(projection.probabilities - np.asarray(expected)))), 9
        ),
        "torch_version": getattr(torch, "__version__", "unknown"),
    }


__all__ = [
    "DEFAULT_ANCHOR_SEED",
    "DEFAULT_HIDDEN_DIM",
    "NumpyCyberHarness",
    "OctaveProjection",
    "ResidualCapture",
    "TORCH_AVAILABLE",
    "URPCyberHarness",
    "build_harness",
    "cyber_backend",
    "demo_hook_roundtrip",
    "octave_anchors",
    "resolve_layer",
    "softmax_np",
    "synthetic_residual",
]
