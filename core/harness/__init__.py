"""``core.harness`` — the pure-stdlib Tier 0-2 layer.

* :mod:`core.harness.charter` — ``CharterViolation``, the shared error type.
* :mod:`core.harness.canonical` — canonical JSON and ``canonical_sha256``.
* :mod:`core.harness.numeric` — clamp/slew helpers shared by Tier 2 and Tier 3.
* :mod:`core.harness.graph_snapshot` — the ``CyberneticGraphSnapshot`` contract.
* :mod:`core.harness.edu_grammar_ext` — the PRIMM state machine.

No third-party imports may appear anywhere under ``core/`` (see
``tools/ast_lint.py``).
"""

from .canonical import canonical_json, canonical_sha256
from .charter import CharterViolation, require
from .edu_grammar_ext import (
    ALLOWED_TRANSITIONS,
    MIN_INTERVIEW_CHOICES,
    FallowThresholds,
    PrimSession,
    PrimState,
    TransitionBlocked,
)
from .graph_snapshot import (
    SNAPSHOT_VERSION,
    CyberneticGraphSnapshot,
    SnapshotEdge,
    SnapshotError,
    snapshot_from_dict,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "CharterViolation",
    "CyberneticGraphSnapshot",
    "FallowThresholds",
    "MIN_INTERVIEW_CHOICES",
    "PrimSession",
    "PrimState",
    "SNAPSHOT_VERSION",
    "SnapshotEdge",
    "SnapshotError",
    "TransitionBlocked",
    "canonical_json",
    "canonical_sha256",
    "require",
    "snapshot_from_dict",
]
