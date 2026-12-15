"""Canonical, wordless serialization of glyph states.

The visual language is deliberately blind to prose: two states that differ only
in ``title``, ``color``, ``organs``, ``micro`` or ``provenance`` must produce the
*identical* formula, because the medium is a pictogram and the reader is not
supposed to need English.  That blindness is asserted in the tests, and it is
also why :func:`state_digest` exists separately from
``radical_grammar.triad_digest`` (which hashes the whole model, titles included).

Scope of injectivity
--------------------
The encoding is injective over the **quantised** state space: stock is bucketed
onto the 1% fluid gauge (:func:`quantise_stock`), because a vessel is drawn as a
fluid level, not a float.  Two stocks inside the same percent bucket are the same
*picture*, and that is documented rather than papered over.

Every field is delimited and the free-form ``subject`` is length-prefixed, so the
concatenation stays decodable even though several pictograms are multi-codepoint
emoji sequences.
"""

from __future__ import annotations

import hashlib
from typing import Dict, Optional, Tuple

from .radical_grammar import GLYPHS, WAZN, Holon, Triad, clamp_stock

#: Delivery order for the three vessels, used by every encoder here.
VESSEL_ORDER: Tuple[str, str, str] = ("A", "M", "B")

#: Field separator.  Not present in any pictogram or preset subject.
SEP = "|"


def quantise_stock(stock: float) -> int:
    """Bucket a stock level onto the 1% fluid gauge (an integer, 5..98)."""
    return int(round(clamp_stock(stock) * 100))


def state_tuple(holon: Holon, wazn: str) -> Tuple[str, str, str, int, str, str, str]:
    """The semantic state of one vessel: the tuple the encoding must preserve.

    Order is ``(crown, wall, subject, bucket, affect, base, wazn)``.  Nothing
    textual from ``Holon`` (title, colour, organs) appears here on purpose.
    """
    return (
        holon.crown,
        holon.wall,
        holon.subject,
        quantise_stock(holon.stock),
        holon.affect,
        holon.base,
        wazn,
    )


def encode_vessel(holon: Holon, wazn: str) -> str:
    """Pictographic encoding of one vessel, decodable without ambiguity."""
    crown, wall, subject, bucket, affect, base, _ = state_tuple(holon, wazn)
    return SEP.join(
        (
            GLYPHS[crown].pictogram,
            GLYPHS[wall].pictogram,
            "%d:%s" % (len(subject), subject),
            "%02d" % bucket,
            GLYPHS[affect].pictogram,
            GLYPHS[base].pictogram,
        )
    )


def _operator_key(triad: Triad, wazn: Optional[str]) -> str:
    return wazn or triad.wazn


def state_key(triad: Triad, wazn: Optional[str] = None) -> str:
    """The full canonical key: three vessels plus the conduit operator."""
    operator = _operator_key(triad, wazn)
    parts = [encode_vessel(triad.holons[key], operator) for key in VESSEL_ORDER]
    return SEP.join((parts[0], WAZN[operator].pictogram, parts[2], parts[1]))


def state_digest(triad: Triad, wazn: Optional[str] = None) -> str:
    """sha256 over the canonical tuple form - *not* over the whole model.

    This is the digest of the *picture*, so a retitled or recoloured holon keeps
    its digest while ``triad_digest`` changes.
    """
    operator = _operator_key(triad, wazn)
    payload = "\n".join(
        [
            SEP.join(str(part) for part in state_tuple(triad.holons[key], operator))
            for key in VESSEL_ORDER
        ]
        + ["wazn:" + operator]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def serialize_state(triad: Triad, wazn: Optional[str] = None) -> str:
    """The human-readable pictographic equation for a whole triad."""
    return state_key(triad, wazn)


def _band(bucket: int) -> str:
    if bucket <= 30:
        return "dry"
    if bucket <= 60:
        return "half"
    return "full"


def describe_state(triad: Triad, wazn: Optional[str] = None) -> str:
    """Canonical prose for a triad, including the English titles.

    This is the *target document* of the blind-reconstruction rubric.  It is
    generated from the labelled triad, while the decoder only ever sees
    :func:`serialize_state`, so the cosine similarity between the two measures
    how much meaning survives the wordless round trip.
    """
    operator = _operator_key(triad, wazn)
    form = WAZN[operator]
    lines = ["conduit %s %s %s flow %s" % (operator, form.arabic, form.label, form.pipe_op)]
    for key in VESSEL_ORDER:
        holon = triad.holons[key]
        bucket = quantise_stock(holon.stock)
        lines.append(
            "vessel %s %s crown %s wall %s subject %s affect %s base %s "
            "stock %d level %s"
            % (
                key,
                holon.title,
                GLYPHS[holon.crown].label,
                GLYPHS[holon.wall].label,
                holon.subject,
                GLYPHS[holon.affect].label,
                GLYPHS[holon.base].label,
                bucket,
                _band(bucket),
            )
        )
    return " ".join(lines)


def describe_vessel(holon: Holon, wazn: str, key: str = "A") -> str:
    """Prose for a single vessel - the decoder's only vocabulary."""
    bucket = quantise_stock(holon.stock)
    return (
        "vessel %s crown %s wall %s subject %s affect %s base %s "
        "stock %d level %s conduit %s"
        % (
            key,
            GLYPHS[holon.crown].label,
            GLYPHS[holon.wall].label,
            holon.subject,
            GLYPHS[holon.affect].label,
            GLYPHS[holon.base].label,
            bucket,
            _band(bucket),
            wazn,
        )
    )


def pictogram_map() -> Dict[str, str]:
    """``pictogram -> glyph key`` for the whole alphabet (decoder side)."""
    return dict((glyph.pictogram, glyph.key) for glyph in GLYPHS.values())


__all__ = [
    "SEP",
    "VESSEL_ORDER",
    "describe_state",
    "describe_vessel",
    "encode_vessel",
    "pictogram_map",
    "quantise_stock",
    "serialize_state",
    "state_digest",
    "state_key",
    "state_tuple",
]
