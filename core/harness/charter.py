"""Tier 1 — the charter error type shared by every tier.

``CharterViolation`` is the one exception the whole stack raises when a rule
is broken rather than merely missing: an override that weakens a viability
floor, an inverted hysteresis band, a blocked PRIMM transition. Keeping it in
Tier 1 means Tier 2 (``edu_grammar_ext``) and Tier 3 (``manifest_schema``)
raise the *same* type without either importing the other.
"""

from __future__ import annotations


class CharterViolation(ValueError):
    """A rule that may not be bent was bent.

    Subclasses ``ValueError`` so callers that only care about "bad value" keep
    working, while governance code can catch ``CharterViolation`` precisely.
    """


def require(condition: object, message: str) -> None:
    """Raise :class:`CharterViolation` unless ``condition`` is truthy."""
    if not condition:
        raise CharterViolation(message)
