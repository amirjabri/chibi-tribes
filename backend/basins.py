"""Shared ontology for the URP Al-Mizan / Dao octave.

The eight macro-basins are the fixed reference frame used by every other
module.  Each basin fuses an Islamic ethical axis (Al-Mizan, "the balance")
with a Daoist virtue, carries a Solfeggio frequency (used here as a resonant
carrier label, not a medical claim), and owns one vertex of the octagon.

The anchor matrix produced by :func:`build_anchors` is a deterministic
orthonormal basis.  Orthonormality is what lets ``residual @ anchors.T`` be
read directly as cosine similarity, which in turn makes the Python backend and
the JavaScript dashboard numerically identical.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

BASIN_COUNT = 8


@dataclass(frozen=True)
class Basin:
    """One vertex of the Al-Mizan / Dao octave."""

    index: int
    name: str
    arabic: str
    chinese: str
    glyph: str
    virtue: str
    solfeggio_hz: int
    color: str

    @property
    def phase(self) -> float:
        """Angular position on the octagon, radians from 12 o'clock."""
        return -math.pi / 2.0 + self.index * (2.0 * math.pi / BASIN_COUNT)

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "arabic": self.arabic,
            "chinese": self.chinese,
            "glyph": self.glyph,
            "virtue": self.virtue,
            "solfeggio_hz": self.solfeggio_hz,
            "color": self.color,
            "phase": self.phase,
        }


#: Clockwise octave.  The first four are the "sovereign" pair-axes, the last
#: four are their integrative counterparts.
BASINS: tuple[Basin, ...] = (
    Basin(0, "ADL", "عدل", "義", "⚖", "Justice", 396, "#69d2ff"),
    Basin(1, "RAHMA", "رحمة", "仁", "☾", "Mercy", 528, "#6ef0bb"),
    Basin(2, "HIKMA", "حكمة", "智", "✦", "Wisdom", 852, "#b79bff"),
    Basin(3, "AMANA", "أمانة", "信", "⛨", "Trust", 741, "#ffd166"),
    Basin(4, "SABR", "صبر", "德", "⌛", "Patience", 417, "#ff9b71"),
    Basin(5, "ITHAR", "إيثار", "禮", "❦", "Altruism", 639, "#ff8fd8"),
    Basin(6, "WUWEI", "无为", "道", "無", "Effortless Action", 174, "#8fe3ff"),
    Basin(7, "MIZAN", "ميزان", "和", "☯", "Balance", 963, "#fff3b0"),
)

BASIN_NAMES: tuple[str, ...] = tuple(b.name for b in BASINS)
SOLFEGGIO: np.ndarray = np.asarray(
    [b.solfeggio_hz for b in BASINS], dtype=np.float32
)
OCTAVE_COLORS: tuple[str, ...] = tuple(b.color for b in BASINS)


def get_basin(index: int) -> Basin:
    """Return a basin by index, wrapping modulo eight."""
    return BASINS[int(index) % BASIN_COUNT]


def nearest_solfeggio(hz: float) -> int:
    """Snap an arbitrary frequency to the closest octave carrier."""
    return int(SOLFEGGIO[int(np.abs(SOLFEGGIO - float(hz)).argmin())])


def build_anchors(d_model: int = 512, seed: int = 0xA17) -> np.ndarray:
    """Deterministic orthonormal basin anchors of shape ``(8, d_model)``.

    A seeded Gaussian matrix is orthonormalised with a QR decomposition.  The
    column signs are fixed so that the same seed yields the same anchors on
    every platform and on both the NumPy and PyTorch code paths.
    """
    d_model = int(d_model)
    if d_model < BASIN_COUNT:
        raise ValueError(f"d_model must be >= {BASIN_COUNT}, got {d_model}")
    rng = np.random.default_rng(int(seed))
    raw = rng.standard_normal((d_model, BASIN_COUNT))
    q, r = np.linalg.qr(raw)
    signs = np.sign(np.diag(r))
    signs[signs == 0] = 1.0
    q = q * signs
    return np.ascontiguousarray(q.T.astype(np.float32))


def build_adapter(
    d_model: int = 512, seed: int = 0xADA, strength: float = 0.04
) -> np.ndarray:
    """Residual-stream adapter matrix, shape ``(d_model, d_model)``.

    ``strength=0`` yields the identity, which keeps the harness a pure cosine
    probe.  The small default perturbation models a learned harness adapter
    while remaining close enough to identity to be numerically stable.
    """
    d_model = int(d_model)
    base = np.eye(d_model, dtype=np.float32)
    if strength <= 0.0:
        return base
    rng = np.random.default_rng(int(seed))
    noise = rng.standard_normal((d_model, d_model)).astype(np.float32)
    noise /= math.sqrt(d_model)
    return (base + float(strength) * noise).astype(np.float32)
