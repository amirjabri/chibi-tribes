"""Compatibility surface for the shared barrier primitives.

The implementations live in :mod:`backend.glyphlang.barriers` (kernel layer).
This module re-exports the same objects for the legacy modules, the package
``__init__`` and existing callers.
"""

from __future__ import annotations

from .glyphlang.barriers import (
    ControlBarrierTelemetry,
    EllipsoidBarrier,
    SafetyDecision,
    UnionBarrier,
)

__all__ = [
    "ControlBarrierTelemetry",
    "EllipsoidBarrier",
    "SafetyDecision",
    "UnionBarrier",
]
