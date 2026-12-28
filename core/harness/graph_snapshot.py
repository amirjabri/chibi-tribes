"""Tier 0 — the ``CyberneticGraphSnapshot`` wire contract (pure stdlib).

One snapshot is one tick of the Hearth graph: bounded node values, the
couplings between them, a posture string, a few named scalars and counters,
and a digest over all of it. The schema is defined *here*, in the stdlib tier,
so the Tier 3 producer (``edu_kipu_reducer``) and the Tier 3B consumer
(``apps/dialectic-lab/jepa_sidecar.py``) agree by construction instead of by
convention.

``snapshot_from_dict`` is strict: unknown keys, missing keys, wrong types and
digest mismatches are all refused, so a snapshot that arrives off a USB stick
or over LoRa is either exactly what was written or an error.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .canonical import canonical_sha256

SNAPSHOT_VERSION = 1
REQUIRED_KEYS = frozenset(
    {"version", "tick", "nodes", "edges", "posture", "scalars", "counters", "digest"}
)
EDGE_KEYS = frozenset({"src", "dst", "weight"})
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class SnapshotError(ValueError):
    """The dict is not a valid :class:`CyberneticGraphSnapshot`."""


@dataclass(frozen=True)
class SnapshotEdge:
    """A directed coupling between two graph nodes, bounded in ``[0, 1]``."""

    src: str
    dst: str
    weight: float

    def to_dict(self) -> dict[str, Any]:
        return {"src": self.src, "dst": self.dst, "weight": self.weight}


@dataclass(frozen=True)
class CyberneticGraphSnapshot:
    """Immutable tick of the cybernetic graph.

    ``nodes``, ``scalars`` and ``counters`` are stored as sorted tuples of
    pairs so the dataclass stays hashable and iteration order is fixed;
    :meth:`to_dict` renders them back to JSON objects for the wire.
    """

    tick: int
    nodes: tuple[tuple[str, float], ...]
    edges: tuple[SnapshotEdge, ...]
    posture: str
    scalars: tuple[tuple[str, float], ...] = ()
    counters: tuple[tuple[str, int], ...] = ()
    version: int = SNAPSHOT_VERSION
    digest: str = ""

    # -- constructors ----------------------------------------------------
    @classmethod
    def build(
        cls,
        *,
        tick: int,
        nodes: Mapping[str, float],
        edges: Sequence[SnapshotEdge],
        posture: str,
        scalars: Mapping[str, float] | None = None,
        counters: Mapping[str, int] | None = None,
    ) -> "CyberneticGraphSnapshot":
        """Create a snapshot and stamp it with its own digest."""
        snapshot = cls(
            tick=int(tick),
            nodes=tuple(sorted((str(k), float(v)) for k, v in nodes.items())),
            edges=tuple(edges),
            posture=str(posture),
            scalars=tuple(sorted((str(k), float(v)) for k, v in (scalars or {}).items())),
            counters=tuple(sorted((str(k), int(v)) for k, v in (counters or {}).items())),
        )
        return snapshot.with_digest()

    def with_digest(self) -> "CyberneticGraphSnapshot":
        """Return a copy carrying the freshly computed digest."""
        return CyberneticGraphSnapshot(
            tick=self.tick,
            nodes=self.nodes,
            edges=self.edges,
            posture=self.posture,
            scalars=self.scalars,
            counters=self.counters,
            version=self.version,
            digest=self.compute_digest(),
        )

    # -- accessors -------------------------------------------------------
    def node(self, name: str) -> float:
        return dict(self.nodes)[name]

    def scalar(self, name: str) -> float:
        return dict(self.scalars)[name]

    def counter(self, name: str) -> int:
        return dict(self.counters)[name]

    @property
    def node_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.nodes)

    # -- wire format -----------------------------------------------------
    def payload(self) -> dict[str, Any]:
        """The part of the snapshot the digest covers (everything but itself)."""
        return {
            "version": self.version,
            "tick": self.tick,
            "nodes": {name: value for name, value in self.nodes},
            "edges": [edge.to_dict() for edge in self.edges],
            "posture": self.posture,
            "scalars": {name: value for name, value in self.scalars},
            "counters": {name: value for name, value in self.counters},
        }

    def compute_digest(self) -> str:
        return canonical_sha256(self.payload())

    def verify_digest(self) -> bool:
        return bool(self.digest) and self.digest == self.compute_digest()

    def to_dict(self) -> dict[str, Any]:
        data = self.payload()
        data["digest"] = self.digest or self.compute_digest()
        return data


def _require_number(value: Any, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SnapshotError("%s must be a number, got %r" % (where, value))
    if value != value or value in (float("inf"), float("-inf")):
        raise SnapshotError("%s must be finite, got %r" % (where, value))
    return float(value)


def _require_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SnapshotError("%s must be an int, got %r" % (where, value))
    return value


def _require_mapping(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise SnapshotError("%s must be a mapping, got %r" % (where, type(value).__name__))
    for key in value:
        if not isinstance(key, str) or not key:
            raise SnapshotError("%s keys must be non-empty strings, got %r" % (where, key))
    return value


def snapshot_from_dict(data: Mapping[str, Any]) -> CyberneticGraphSnapshot:
    """Validate ``data`` and rebuild the snapshot it describes.

    Raises :class:`SnapshotError` on a missing/unknown key, a wrong type, or a
    digest that does not match the payload.
    """
    mapping = _require_mapping(data, "snapshot")
    keys = set(mapping)
    missing = REQUIRED_KEYS - keys
    if missing:
        raise SnapshotError("snapshot is missing keys: %s" % sorted(missing))
    unknown = keys - REQUIRED_KEYS
    if unknown:
        raise SnapshotError("snapshot has unknown keys: %s" % sorted(unknown))

    version = _require_int(mapping["version"], "version")
    if version != SNAPSHOT_VERSION:
        raise SnapshotError("unsupported snapshot version %d" % version)

    tick = _require_int(mapping["tick"], "tick")
    if tick < 0:
        raise SnapshotError("tick must be >= 0, got %d" % tick)

    posture = mapping["posture"]
    if not isinstance(posture, str) or not posture:
        raise SnapshotError("posture must be a non-empty string, got %r" % (posture,))

    raw_nodes = _require_mapping(mapping["nodes"], "nodes")
    if not raw_nodes:
        raise SnapshotError("nodes must not be empty")
    nodes = tuple(
        sorted((str(k), _require_number(v, "nodes[%r]" % k)) for k, v in raw_nodes.items())
    )

    raw_edges = mapping["edges"]
    if not isinstance(raw_edges, (list, tuple)):
        raise SnapshotError("edges must be a sequence, got %r" % (type(raw_edges).__name__,))
    edges = []
    for position, raw_edge in enumerate(raw_edges):
        edge = _require_mapping(raw_edge, "edges[%d]" % position)
        if set(edge) != EDGE_KEYS:
            raise SnapshotError("edges[%d] must have exactly %s" % (position, sorted(EDGE_KEYS)))
        edges.append(
            SnapshotEdge(
                src=str(edge["src"]),
                dst=str(edge["dst"]),
                weight=_require_number(edge["weight"], "edges[%d].weight" % position),
            )
        )

    raw_scalars = _require_mapping(mapping["scalars"], "scalars")
    scalars = tuple(
        sorted((str(k), _require_number(v, "scalars[%r]" % k)) for k, v in raw_scalars.items())
    )
    raw_counters = _require_mapping(mapping["counters"], "counters")
    counters = tuple(
        sorted((str(k), _require_int(v, "counters[%r]" % k)) for k, v in raw_counters.items())
    )

    digest = mapping["digest"]
    if not isinstance(digest, str) or not _HEX64.match(digest):
        raise SnapshotError("digest must be a 64-char lowercase hex string, got %r" % (digest,))

    snapshot = CyberneticGraphSnapshot(
        tick=tick,
        nodes=nodes,
        edges=tuple(edges),
        posture=posture,
        scalars=scalars,
        counters=counters,
        version=version,
        digest=digest,
    )
    if not snapshot.verify_digest():
        raise SnapshotError(
            "digest mismatch: payload hashes to %s, snapshot claims %s"
            % (snapshot.compute_digest(), digest)
        )
    return snapshot
