"""Tier 3B sidecar: the graph snapshot boundary for the dialectic lab.

This module is *Tier 3B* — it stays in ``apps/dialectic-lab`` and is never
imported by ``core/`` (Tier 0-2 is pure stdlib; ``tools/ast_lint.py`` enforces
it). It does not redefine the snapshot schema: the wire contract lives once,
in ``core.harness.graph_snapshot``, and is re-exported here so the sidecar and
the reducer cannot drift apart.

``encode_snapshot`` is the sidecar's own job: a deterministic, stdlib-only
feature vector over a snapshot. A JEPA encoder (torch, ``.venv-ouro``) can
replace it without touching the contract or the reducer.
"""

from __future__ import annotations

from typing import Any, Mapping

from core.harness.graph_snapshot import (
    SNAPSHOT_VERSION,
    CyberneticGraphSnapshot,
    SnapshotEdge,
    SnapshotError,
    snapshot_from_dict,
)

#: Digest-stable posture codes; anything unknown encodes as 0.
POSTURE_CODES = {"NOMINAL": 1.0, "FALLOW_LOCK": -1.0}
FEATURE_DIM = 8


def decode(payload: Mapping[str, Any]) -> CyberneticGraphSnapshot:
    """Validate a snapshot dict arriving from the reducer (or off a USB stick)."""
    return snapshot_from_dict(payload)


def encode_snapshot(
    snapshot: CyberneticGraphSnapshot, dim: int = FEATURE_DIM
) -> tuple[float, ...]:
    """Deterministic feature vector: node values, vitals, posture, edge mass.

    Pure stdlib and order-stable: the same snapshot always yields the same
    vector, padded or truncated to ``dim``.
    """
    node_values = [value for _, value in snapshot.nodes]
    scalars = dict(snapshot.scalars)
    edge_mass = sum(edge.weight for edge in snapshot.edges)
    features = [
        sum(node_values) / len(node_values) if node_values else 0.0,
        max(node_values) if node_values else 0.0,
        min(node_values) if node_values else 0.0,
        scalars.get("reserves", 0.0),
        scalars.get("heat", 0.0),
        scalars.get("banked_credit", 0.0),
        POSTURE_CODES.get(snapshot.posture, 0.0),
        edge_mass,
    ]
    if dim <= len(features):
        return tuple(round(value, 6) for value in features[:dim])
    padded = features + [0.0] * (dim - len(features))
    return tuple(round(value, 6) for value in padded)


__all__ = [
    "CyberneticGraphSnapshot",
    "FEATURE_DIM",
    "POSTURE_CODES",
    "SNAPSHOT_VERSION",
    "SnapshotEdge",
    "SnapshotError",
    "decode",
    "encode_snapshot",
    "snapshot_from_dict",
]
