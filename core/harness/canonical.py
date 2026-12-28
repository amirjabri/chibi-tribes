"""Tier 0 — canonical JSON and digests (pure stdlib).

Every digest in the edu stack is ``sha256`` over a canonical JSON rendering:
keys sorted, no whitespace, ASCII only, ``NaN``/``Infinity`` rejected. Two
processes holding the same state therefore produce the same digest regardless
of ``PYTHONHASHSEED`` or dict insertion order, which is what makes replay and
``canonical_sha256`` comparisons meaningful.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

#: Decimal places used whenever a float enters a canonical payload. Rounding
#: before hashing keeps digests stable across platforms where the last bit of
#: an arithmetic result can differ.
DIGEST_PLACES = 6


def quantize(value: float, places: int = DIGEST_PLACES) -> float:
    """Round ``value`` to ``places`` decimals for canonical payloads."""
    return round(float(value), places)


def canonical_json(obj: Any) -> str:
    """Render ``obj`` as the canonical JSON string used for digesting.

    Raises ``TypeError`` for anything JSON cannot represent and ``ValueError``
    for ``NaN``/``Infinity`` — a digest over a non-finite number would differ
    between platforms, so it is refused rather than silently accepted.
    """
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def canonical_sha256(obj: Any) -> str:
    """Hex ``sha256`` digest of the canonical JSON rendering of ``obj``."""
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()
