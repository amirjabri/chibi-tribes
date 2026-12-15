"""The orthonormal 8-vertex octave frame used by the 40x40 operator basis.

Extracted from the v1 residual harness so the kernel does not import it.
"""

from __future__ import annotations

import numpy as np

#: Number of octave vertices in the frame.
OCTAVE_SIZE = 8
#: Deterministic seed for the orthonormal octave frame.
DEFAULT_ANCHOR_SEED = 0xA17E5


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


__all__ = ["DEFAULT_ANCHOR_SEED", "OCTAVE_SIZE", "octave_anchors"]
