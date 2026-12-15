"""Tamper-evident frames for inter-node state broadcasts.

A relay that can rewrite a neighbour's stocks can poison its barrier, so a
frame carries a digest over its canonical JSON and is verified before anything
in it is
allowed to touch a Triad.  This is deliberately *not* a signature scheme: it
detects corruption and naive tampering, and it names the seam where a real key
or the existing ``hso_packet`` token chain can be plugged in.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict


#: Bumped whenever the frame layout changes; old frames are refused, not guessed.
ENVELOPE_VERSION = 1


class EnvelopeError(ValueError):
    """A frame was malformed, truncated, or modified in transit."""


def canonical_json(payload: Any) -> str:
    """Deterministic JSON: sorted keys, no insignificant whitespace."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _digest(body: Dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def seal_frame(payload: Dict[str, Any], sender: str = "") -> dict:
    """Wrap a payload in a versioned envelope with a digest over its content."""
    if not isinstance(payload, dict):
        raise EnvelopeError("a payload must be an object")
    body = {"v": ENVELOPE_VERSION, "sender": str(sender), "payload": payload}
    return dict(body, digest=_digest(body))


def open_frame(frame: Dict[str, Any]) -> Dict[str, Any]:
    """Verify an envelope and return its payload, or raise ``EnvelopeError``."""
    if not isinstance(frame, dict):
        raise EnvelopeError("a frame must be an object")
    if frame.get("v") != ENVELOPE_VERSION:
        raise EnvelopeError(
            "unsupported envelope version %r (expected %d)"
            % (frame.get("v"), ENVELOPE_VERSION)
        )
    payload = frame.get("payload")
    if not isinstance(payload, dict):
        raise EnvelopeError("payload must be an object")
    body = {"v": frame["v"], "sender": frame.get("sender", ""), "payload": payload}
    expected = _digest(body)
    if frame.get("digest") != expected:
        raise EnvelopeError("frame digest mismatch: the payload was modified in transit")
    return payload


__all__ = ["ENVELOPE_VERSION", "EnvelopeError", "open_frame", "seal_frame"]
