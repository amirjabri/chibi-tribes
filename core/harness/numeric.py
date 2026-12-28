"""Tier 0 — bounded numeric helpers shared by Tier 2 and Tier 3.

Both the PRIMM machine and the Kipu reducer clamp vitals into ``[0.0, 1.0]``
and rate-limit every change to ``max_slew_per_event``. Doing that in one place
keeps the two engines from drifting apart.
"""

from __future__ import annotations

from .charter import CharterViolation


def clamp01(value: float, name: str = "value") -> float:
    """Clamp ``value`` into ``[0.0, 1.0]``; reject non-finite input."""
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise CharterViolation("%s must be finite, got %r" % (name, value))
    return min(1.0, max(0.0, number))


def slew_limit(delta: float, max_slew: float) -> float:
    """Clamp a *delta* to ``[-max_slew, +max_slew]``."""
    limit = abs(float(max_slew))
    if limit <= 0.0:
        raise CharterViolation("max_slew must be positive, got %r" % (max_slew,))
    return min(limit, max(-limit, float(delta)))


def slew_step(current: float, target: float, max_slew: float) -> float:
    """Move ``current`` towards ``target`` by at most ``max_slew``."""
    return clamp01(float(current) + slew_limit(float(target) - float(current), max_slew))
