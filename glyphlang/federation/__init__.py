"""Layer 3: federation, tamper-evident frames and anti-contagion islanding.

The kernel (``radical_grammar``, ``operators``, ``dag``) never imports from here;
this package depends on it, not the other way round.
"""

from .envelope import ENVELOPE_VERSION, EnvelopeError, open_frame, seal_frame
from .mesh import (
    DEFAULT_TARGET,
    HTTPTransport,
    InMemoryTransport,
    MeshGateway,
    MeshNode,
    Transport,
)
from .policy import (
    AID_FORM,
    DONOR_FLOOR,
    ISLAND_FLOOR,
    PINCH_FORM,
    RECOVER_FLOOR,
    SAFETY_FLOOR,
    Decision,
    decide,
)

__all__ = [
    "AID_FORM",
    "DEFAULT_TARGET",
    "DONOR_FLOOR",
    "ENVELOPE_VERSION",
    "EnvelopeError",
    "HTTPTransport",
    "ISLAND_FLOOR",
    "InMemoryTransport",
    "MeshGateway",
    "MeshNode",
    "PINCH_FORM",
    "RECOVER_FLOOR",
    "SAFETY_FLOOR",
    "Decision",
    "Transport",
    "decide",
    "open_frame",
    "seal_frame",
]
