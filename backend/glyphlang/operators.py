"""Analytic topological operator matrices on the 40-anchor orthonormal basis.

The design calls the topological functions "verbs": a sieve *projection*, a
catalyst *rotation*, a vortex *contraction*, a reciprocity *coupling*.  For those
words to mean anything the operators have to be real linear maps with provable
properties, not randomly initialised encoders whose search output is noise.

Basis
-----
Five slot blocks (crown, wall, stock, affect, base) of eight basin coordinates
each: ``5 x 8 = 40``.  Each block uses the orthonormal 8-frame from
:func:`backend.glyphlang.octave_frame.octave_anchors`, so the whole 40x40 basis is
orthonormal and the slot subspaces are genuinely orthogonal.  That is what makes
"slot i can be mutated without corrupting slot j" a fact rather than a claim.

Operators, each with the property it is named for
-------------------------------------------------
``sieve_projector()``   ``P^2 = P``, ``P = P^T`` — an orthogonal projector.
``catalyst_rotation()`` ``R^T R = I``, ``R^4 = I`` — 90-degree rotations that move
                        a negative channel's amplitude into its paired positive
                        channel (crown<->affect, base<->wall).
``vortex_contraction()`` symmetric, spectral radius ``alpha < 1`` — a strict
                        contraction toward the absorbing base block.
``reciprocity_coupling()`` ``M = M^T`` — symmetric crown<->base exchange.

No training, no seed, no hidden state: every entry is computed from the slot
layout, so each property above is directly testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np

from .octave_frame import octave_anchors
from .radical_grammar import GLYPHS, Triad

BASIN_DIM = 8
SLOT_BLOCKS: Tuple[str, ...] = ("crown", "wall", "stock", "affect", "base")
BLOCK_INDEX: Dict[str, int] = {name: i for i, name in enumerate(SLOT_BLOCKS)}
DIM = BASIN_DIM * len(SLOT_BLOCKS)

#: Structural opposites: pressure becomes feeling; foundation becomes boundary.
PAIRS: Tuple[Tuple[str, str], ...] = (("crown", "affect"), ("base", "wall"))

#: Vortex damping: it absorbs 6% of every channel into the sponge.
VORTEX_ALPHA = 0.94
VORTEX_LAMBDA = 0.50
#: Reciprocity mixing fraction between crown and base.
RECIPROCITY_KAPPA = 0.35


def _block(rows: int, cols: int, block: int) -> slice:
    return slice(block * BASIN_DIM, (block + 1) * BASIN_DIM)


def _block_projector(name: str) -> np.ndarray:
    """Identity on one slot block, zeros elsewhere — an orthogonal projector.

    Note the ``np.eye``: assigning a scalar into the slice would broadcast an
    all-ones 8x8 block (eigenvalue 8) instead of the identity, which silently
    breaks the spectral radius of anything built from it.
    """
    matrix = np.zeros((DIM, DIM), dtype=np.float64)
    span = _block(0, 0, BLOCK_INDEX[name])
    matrix[span, span] = np.eye(BASIN_DIM)
    return matrix


@lru_cache(maxsize=1)
def basis() -> np.ndarray:
    """The ``(40, 40)`` orthonormal basis, block-diagonal over the slots."""
    frame = octave_anchors(BASIN_DIM)
    matrix = np.zeros((DIM, DIM), dtype=np.float64)
    for name in SLOT_BLOCKS:
        span = _block(0, 0, BLOCK_INDEX[name])
        matrix[span, span] = frame
    return matrix


def embed(holon, wazn: str) -> np.ndarray:
    """Embed one Holon as a 40-vector.

    Each slot contributes ``value * u`` where ``u`` is the first anchor of that
    slot's block (a unit vector).  Blocks are disjoint, so
    ``||embed||^2 = sum(value^2)`` and slot subspaces never bleed into each other.
    """
    vector = np.zeros(DIM, dtype=np.float64)
    values = {
        "crown": (GLYPHS[holon.crown].valence + 1.0) / 2.0,
        "wall": (GLYPHS[holon.wall].valence + 1.0) / 2.0,
        "stock": (holon.stock - 0.05) / 0.93,
        "affect": (GLYPHS[holon.affect].valence + 1.0) / 2.0,
        "base": (GLYPHS[holon.base].valence + 1.0) / 2.0,
    }
    frame = octave_anchors(BASIN_DIM)
    for name in SLOT_BLOCKS:
        span = _block(0, 0, BLOCK_INDEX[name])
        vector[span] = values[name] * frame[0]
    return vector


def project_slots(vector: np.ndarray) -> Dict[str, float]:
    """Per-block norms of a 40-vector, useful for telemetry."""
    return {
        name: round(float(np.linalg.norm(vector[_block(0, 0, BLOCK_INDEX[name])])), 6)
        for name in SLOT_BLOCKS
    }


# ---------------------------------------------------------------------------
# The four operators
# ---------------------------------------------------------------------------


def sieve_projector() -> np.ndarray:
    """``P_sieve``: keep every slot channel (the identity projector).

    The neutral form.  :func:`sieve_projector_for` specialises it to a holon and
    is what the pipeline actually uses; this one exists so the projector
    property can be asserted without a state.
    """
    matrix = np.zeros((DIM, DIM), dtype=np.float64)
    for name in SLOT_BLOCKS:
        span = _block(0, 0, BLOCK_INDEX[name])
        matrix[span, span] = np.eye(BASIN_DIM)
    return matrix


def sieve_projector_for(holon) -> np.ndarray:
    """``P_sieve`` specialised to one holon: positive-valence channels pass.

    The stock channel always passes (stock is a resource, not a valence); a
    channel whose glyph prior is negative is projected out entirely — the
    "red particles bounce, green particles pass" rule as a matrix.
    """
    matrix = np.zeros((DIM, DIM), dtype=np.float64)
    for name in SLOT_BLOCKS:
        keep = name == "stock" or GLYPHS[getattr(holon, name)].valence >= 0.0
        if keep:
            span = _block(0, 0, BLOCK_INDEX[name])
            matrix[span, span] = np.eye(BASIN_DIM)
    return matrix


def catalyst_rotation() -> np.ndarray:
    """``R_cat``: rotate each paired channel's amplitude into its counterpart.

    ``crown -> affect`` and ``base -> wall``, each by +90 degrees in its own
    2-plane, for every basin coordinate.  Orthogonal by construction, ``R^4 = I``.
    """
    matrix = np.eye(DIM, dtype=np.float64)
    for source, target in PAIRS:
        for basin in range(BASIN_DIM):
            i = BLOCK_INDEX[source] * BASIN_DIM + basin
            j = BLOCK_INDEX[target] * BASIN_DIM + basin
            step = np.eye(DIM, dtype=np.float64)
            step[i, i] = 0.0
            step[j, j] = 0.0
            step[i, j] = -1.0
            step[j, i] = 1.0
            matrix = step @ matrix
    return matrix


def vortex_contraction(
    alpha: float = VORTEX_ALPHA, lam: float = VORTEX_LAMBDA
) -> np.ndarray:
    """``V_vortex``: a strict contraction funnelling energy into the base block.

    ``V = alpha * ((1 - lam) I + lam P_base)``.  Symmetric; eigenvalues are
    ``alpha`` on the base block and ``alpha (1 - lam)`` elsewhere, so the
    spectral radius is exactly ``alpha < 1``.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must lie in (0, 1) for a strict contraction")
    if not 0.0 <= lam <= 1.0:
        raise ValueError("lambda must lie in [0, 1]")
    return alpha * ((1.0 - lam) * np.eye(DIM) + lam * _block_projector("base"))


def reciprocity_coupling(kappa: float = RECIPROCITY_KAPPA) -> np.ndarray:
    """``M_recip``: symmetric crown<->base exchange.

    ``M = (1 - kappa) I + kappa S`` where ``S`` is the symmetric permutation
    swapping the crown and base blocks.  ``S = S^T`` and ``S^2 = I``, so ``M`` is
    symmetric — the property the design names for Form VI.
    """
    if not 0.0 <= kappa <= 1.0:
        raise ValueError("kappa must lie in [0, 1]")
    swap = np.eye(DIM, dtype=np.float64)
    crown = _block(0, 0, BLOCK_INDEX["crown"])
    base = _block(0, 0, BLOCK_INDEX["base"])
    swap[crown, crown] = 0.0
    swap[base, base] = 0.0
    for offset in range(BASIN_DIM):
        i = crown.start + offset
        j = base.start + offset
        swap[i, j] = 1.0
        swap[j, i] = 1.0
    return (1.0 - kappa) * np.eye(DIM) + kappa * swap


OPERATORS = {
    "sieve": sieve_projector,
    "catalyst": catalyst_rotation,
    "vortex": vortex_contraction,
    "reciprocity": reciprocity_coupling,
}


def apply_chain(vector: np.ndarray, chain: Sequence[str]) -> np.ndarray:
    """Apply a sequence of named operators left-to-right."""
    out = np.asarray(vector, dtype=np.float64)
    for name in chain:
        if name not in OPERATORS:
            raise KeyError(f"unknown operator {name!r}; expected {sorted(OPERATORS)}")
        out = OPERATORS[name]() @ out
    return out


def spectral_radius(matrix: np.ndarray) -> float:
    values = np.linalg.eigvals(np.asarray(matrix, dtype=np.float64))
    return float(np.max(np.abs(values)))


def describe() -> dict:
    """Shape and the named property of each operator, for the API and the UI."""
    sieve = sieve_projector()
    rotation = catalyst_rotation()
    vortex = vortex_contraction()
    coupling = reciprocity_coupling()
    return {
        "dim": DIM,
        "slot_blocks": list(SLOT_BLOCKS),
        "basis_orthonormal_error": round(
            float(np.linalg.norm(basis() @ basis().T - np.eye(DIM))), 12
        ),
        "sieve": {
            "shape": list(sieve.shape),
            "projector_error": round(float(np.linalg.norm(sieve @ sieve - sieve)), 12),
            "symmetric": bool(np.allclose(sieve, sieve.T)),
            "rank": int(np.linalg.matrix_rank(sieve)),
        },
        "catalyst": {
            "shape": list(rotation.shape),
            "orthonormal_error": round(
                float(np.linalg.norm(rotation.T @ rotation - np.eye(DIM))), 12
            ),
            "fourth_power_error": round(
                float(
                    np.linalg.norm(
                        np.linalg.matrix_power(rotation, 4) - np.eye(DIM)
                    )
                ),
                12,
            ),
            "det": round(float(np.linalg.det(rotation)), 9),
        },
        "vortex": {
            "shape": list(vortex.shape),
            "spectral_radius": round(spectral_radius(vortex), 9),
            "symmetric": bool(np.allclose(vortex, vortex.T)),
            "alpha": VORTEX_ALPHA,
        },
        "reciprocity": {
            "shape": list(coupling.shape),
            "symmetric": bool(np.allclose(coupling, coupling.T)),
            "kappa": RECIPROCITY_KAPPA,
        },
    }


__all__ = [
    "BASIN_DIM",
    "BLOCK_INDEX",
    "DIM",
    "OPERATORS",
    "PAIRS",
    "RECIPROCITY_KAPPA",
    "SLOT_BLOCKS",
    "VORTEX_ALPHA",
    "VORTEX_LAMBDA",
    "apply_chain",
    "basis",
    "catalyst_rotation",
    "describe",
    "embed",
    "project_slots",
    "reciprocity_coupling",
    "sieve_projector",
    "sieve_projector_for",
    "spectral_radius",
    "vortex_contraction",
]
