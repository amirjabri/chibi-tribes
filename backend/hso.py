"""Holographic State Object (HSO) for the URP cyber-harness.

An HSO is the portable, self-verifying packet exchanged between two harnesses.
It carries four layers:

* **Topological roots** -- persistent points in the activation manifold.
* **Fractal dependency graph** -- a generational DAG describing how roots
  decompose into sub-intentions (with cycle rejection and zoom levels).
* **Ethological parameters** -- Kindchenschema roundness ``kappa``, Solfeggio
  carrier frequency, warmth/gaze/prosody/oxytocin proxies.
* **Verification telemetry** -- SMT-flavoured Control Barrier Function reports
  for ``h(x) >= 0``.

The object serialises to canonical JSON, is base64url-encoded, and is sealed
with a SHA-256 checksum so tampering is detectable on decode.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .basins import BASIN_COUNT, BASINS, nearest_solfeggio


def canonical_json(payload: Any) -> str:
    """Stable JSON encoding used for hashing and wire transfer."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


@dataclass
class TopologicalRoot:
    """A persistent point in the activation manifold."""

    root_id: str
    label: str
    basin: int
    persistence: float = 0.5
    phase: float = 0.0
    signature: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.basin = int(self.basin) % BASIN_COUNT
        self.persistence = _clamp(self.persistence, 0.0, 1.0)
        self.phase = float(self.phase)
        if not self.signature:
            basis = canonical_json(
                {
                    "id": self.root_id,
                    "label": self.label,
                    "basin": self.basin,
                    "persistence": round(self.persistence, 9),
                }
            )
            self.signature = _sha256(basis)[:16]

    def validate(self) -> List[str]:
        issues: List[str] = []
        if not self.root_id:
            issues.append("topological root requires a non-empty root_id")
        if not 0.0 <= self.persistence <= 1.0:
            issues.append(f"root {self.root_id}: persistence outside [0, 1]")
        return issues

    def to_dict(self) -> dict:
        return {
            "root_id": self.root_id,
            "label": self.label,
            "basin": self.basin,
            "persistence": self.persistence,
            "phase": self.phase,
            "signature": self.signature,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "TopologicalRoot":
        return cls(
            root_id=str(payload["root_id"]),
            label=str(payload.get("label", payload["root_id"])),
            basin=int(payload.get("basin", 0)),
            persistence=float(payload.get("persistence", 0.5)),
            phase=float(payload.get("phase", 0.0)),
            signature=str(payload.get("signature", "")),
            metadata=dict(payload.get("metadata", {})),
        )


@dataclass
class FractalDependencyGraph:
    """Generational DAG of intent decomposition.

    Nodes are dictionaries with ``id``, ``label``, ``basin``, ``weight``,
    ``parent`` and ``depth``.  Edges are ``{source, target, weight}`` records.
    The graph refuses cycles and can be zoomed generation by generation.
    """

    nodes: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    edges: List[Dict[str, Any]] = field(default_factory=list)

    # -- construction ---------------------------------------------------
    def add_node(
        self,
        node_id: str,
        *,
        label: Optional[str] = None,
        basin: int = 0,
        weight: float = 1.0,
        parent: Optional[str] = None,
    ) -> str:
        node_id = str(node_id)
        if node_id in self.nodes:
            raise ValueError(f"node {node_id!r} already exists")
        if parent is not None and parent not in self.nodes:
            raise ValueError(f"unknown parent {parent!r}")
        depth = 0 if parent is None else int(self.nodes[parent]["depth"]) + 1
        self.nodes[node_id] = {
            "id": node_id,
            "label": label or node_id,
            "basin": int(basin) % BASIN_COUNT,
            "weight": float(weight),
            "parent": parent,
            "depth": depth,
        }
        if parent is not None:
            self.add_edge(parent, node_id, weight=weight)
        return node_id

    def add_edge(self, source: str, target: str, weight: float = 1.0) -> None:
        source, target = str(source), str(target)
        if source not in self.nodes or target not in self.nodes:
            raise ValueError("edge endpoints must exist")
        if source == target:
            raise ValueError("self-loops are not allowed in the dependency graph")
        if self._reachable(target, source):
            raise ValueError(f"edge {source!r}->{target!r} would create a cycle")
        if any(e["source"] == source and e["target"] == target for e in self.edges):
            return
        self.edges.append(
            {"source": source, "target": target, "weight": float(weight)}
        )

    def _reachable(self, start: str, goal: str) -> bool:
        adjacency: Dict[str, List[str]] = {}
        for edge in self.edges:
            adjacency.setdefault(edge["source"], []).append(edge["target"])
        stack = [start]
        seen = set()
        while stack:
            current = stack.pop()
            if current == goal:
                return True
            if current in seen:
                continue
            seen.add(current)
            stack.extend(adjacency.get(current, ()))
        return False

    # -- analysis -------------------------------------------------------
    def topological_order(self) -> List[str]:
        indegree = {node_id: 0 for node_id in self.nodes}
        adjacency: Dict[str, List[str]] = {node_id: [] for node_id in self.nodes}
        for edge in self.edges:
            adjacency[edge["source"]].append(edge["target"])
            indegree[edge["target"]] += 1
        ready = sorted(node_id for node_id, deg in indegree.items() if deg == 0)
        order: List[str] = []
        while ready:
            current = ready.pop(0)
            order.append(current)
            for target in adjacency[current]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
            ready.sort()
        return order

    def has_cycle(self) -> bool:
        return len(self.topological_order()) != len(self.nodes)

    def generations(self) -> Dict[int, List[str]]:
        buckets: Dict[int, List[str]] = {}
        for node_id, node in self.nodes.items():
            buckets.setdefault(int(node.get("depth", 0)), []).append(node_id)
        return {depth: sorted(ids) for depth, ids in sorted(buckets.items())}

    def fractal_dimension(self) -> float:
        """Generation scaling exponent ``log(branching) / log(2)``.

        A binary self-similar decomposition has dimension 1.0 by this proxy;
        wider branching increases it.  Clamped to ``[0, 3]``.
        """
        counts = [len(ids) for ids in self.generations().values() if ids]
        if len(counts) < 2:
            return 0.0
        xs = list(range(len(counts)))
        mean_x = sum(xs) / len(xs)
        mean_y = sum(math.log(c) for c in counts) / len(counts)
        var_x = sum((x - mean_x) ** 2 for x in xs)
        if var_x == 0:
            return 0.0
        covariance = sum(
            (x - mean_x) * (math.log(c) - mean_y) for x, c in zip(xs, counts)
        )
        slope = covariance / var_x
        return _clamp(slope / math.log(2.0), 0.0, 3.0)

    def zoom(self, level: int) -> "FractalDependencyGraph":
        """Return the subgraph containing generations ``0..level``."""
        level = int(level)
        keep = {
            node_id
            for node_id, node in self.nodes.items()
            if int(node.get("depth", 0)) <= level
        }
        return FractalDependencyGraph(
            nodes={node_id: dict(self.nodes[node_id]) for node_id in keep},
            edges=[
                dict(edge)
                for edge in self.edges
                if edge["source"] in keep and edge["target"] in keep
            ],
        )

    def leaf_weights(self) -> Dict[str, float]:
        parents = {edge["source"] for edge in self.edges}
        return {
            node_id: float(node["weight"])
            for node_id, node in self.nodes.items()
            if node_id not in parents
        }

    # -- navigation -----------------------------------------------------
    def children(self, node_id: str) -> List[str]:
        return sorted(
            edge["target"] for edge in self.edges if edge["source"] == node_id
        )

    def siblings(self, node_id: str) -> List[str]:
        node = self.nodes.get(str(node_id))
        if not node or node.get("parent") is None:
            return []
        return [item for item in self.children(node["parent"]) if item != node_id]

    def path(self, node_id: str) -> List[str]:
        """Ancestor chain from the root to ``node_id`` (inclusive)."""
        node_id = str(node_id)
        chain: List[str] = []
        seen = set()
        while node_id in self.nodes and node_id not in seen:
            chain.append(node_id)
            seen.add(node_id)
            parent = self.nodes[node_id].get("parent")
            if parent is None:
                break
            node_id = parent
        return list(reversed(chain))

    def breadcrumbs(self, node_id: str) -> List[str]:
        return [str(self.nodes[item].get("label", item)) for item in self.path(node_id)]

    def descendants(self, node_id: str) -> List[str]:
        found: List[str] = []
        stack = list(self.children(node_id))
        while stack:
            current = stack.pop()
            if current in found:
                continue
            found.append(current)
            stack.extend(self.children(current))
        return found

    def subtree(self, node_id: str) -> "FractalDependencyGraph":
        node_id = str(node_id)
        if node_id not in self.nodes:
            raise KeyError(f"unknown node {node_id!r}")
        keep = {node_id, *self.descendants(node_id)}
        return FractalDependencyGraph(
            nodes={item: dict(self.nodes[item]) for item in keep},
            edges=[
                dict(edge)
                for edge in self.edges
                if edge["source"] in keep and edge["target"] in keep
            ],
        )

    def zoom_node(self, node_id: str, depth: int = 2) -> "FractalDependencyGraph":
        """Subtree starting at ``node_id``, limited to ``depth`` generations."""
        node_id = str(node_id)
        if node_id not in self.nodes:
            raise KeyError(f"unknown node {node_id!r}")
        base_depth = int(self.nodes[node_id].get("depth", 0))
        subtree = self.subtree(node_id)
        limit = base_depth + int(depth)
        keep = {
            item
            for item, node in subtree.nodes.items()
            if int(node.get("depth", 0)) <= limit
        }
        return FractalDependencyGraph(
            nodes={item: dict(subtree.nodes[item]) for item in keep},
            edges=[
                dict(edge)
                for edge in subtree.edges
                if edge["source"] in keep and edge["target"] in keep
            ],
        )

    def nested_tree(self, root_id: Optional[str] = None) -> dict:
        """Recursive JSON structure used by the Rub el Hizb tree UI."""
        if root_id is None:
            roots = sorted(
                item
                for item, node in self.nodes.items()
                if node.get("parent") is None
            )
            root_id = "dao" if "dao" in self.nodes else (roots[0] if roots else None)
        if root_id is None or root_id not in self.nodes:
            return {}

        def build(node_id: str) -> dict:
            node = dict(self.nodes[node_id])
            child_ids = self.children(node_id)
            node["basin_name"] = BASINS[int(node.get("basin", 0))].name
            node["path"] = self.path(node_id)
            node["breadcrumb"] = self.breadcrumbs(node_id)
            node["sibling_ids"] = self.siblings(node_id)
            node["leaf"] = not child_ids
            node["children"] = [build(child) for child in child_ids]
            return node

        return build(str(root_id))

    def summary(self) -> dict:
        generations = self.generations()
        return {
            "nodes": len(self.nodes),
            "edges": len(self.edges),
            "generations": {str(k): len(v) for k, v in generations.items()},
            "depth": max(generations) if generations else 0,
            "fractal_dimension": round(self.fractal_dimension(), 4),
            "is_acyclic": not self.has_cycle(),
            "leaf_weights": self.leaf_weights(),
        }

    # -- serialisation --------------------------------------------------
    def to_dict(self) -> dict:
        return {"nodes": dict(self.nodes), "edges": [dict(e) for e in self.edges]}

    @classmethod
    def from_dict(cls, payload: dict) -> "FractalDependencyGraph":
        return cls(
            nodes={k: dict(v) for k, v in payload.get("nodes", {}).items()},
            edges=[dict(e) for e in payload.get("edges", [])],
        )


@dataclass
class EthologicalParams:
    """Kindchenschema / Solfeggio / rapport parameters of a holographic state."""

    kappa: float = 0.72
    solfeggio_hz: float = 528.0
    warmth: float = 0.60
    gaze_lock: float = 0.50
    prosody: float = 0.50
    oxytocin: float = 0.50
    caregiving_drive: float = 0.50
    valence: float = 0.10
    arousal: float = 0.40

    def __post_init__(self) -> None:
        for name in (
            "kappa",
            "solfeggio_hz",
            "warmth",
            "gaze_lock",
            "prosody",
            "oxytocin",
            "caregiving_drive",
            "valence",
            "arousal",
        ):
            setattr(self, name, float(getattr(self, name)))

    def validate(self) -> List[str]:
        issues: List[str] = []
        unit_fields = (
            "kappa",
            "warmth",
            "gaze_lock",
            "prosody",
            "oxytocin",
            "caregiving_drive",
            "arousal",
        )
        for name in unit_fields:
            if not 0.0 <= getattr(self, name) <= 1.0:
                issues.append(f"ethology.{name} outside [0, 1]")
        if not -1.0 <= self.valence <= 1.0:
            issues.append("ethology.valence outside [-1, 1]")
        if not 20.0 <= self.solfeggio_hz <= 20000.0:
            issues.append("ethology.solfeggio_hz outside audible range")
        return issues

    def signature(self) -> dict:
        caretaking = (
            0.5 * self.kappa + 0.3 * self.caregiving_drive + 0.2 * self.oxytocin
        )
        rapport = 0.35 * self.gaze_lock + 0.35 * self.prosody + 0.30 * self.warmth
        neoteny = (
            "high" if self.kappa >= 0.66 else "moderate" if self.kappa >= 0.4 else "low"
        )
        return {
            "kappa": round(self.kappa, 4),
            "solfeggio_hz": round(self.solfeggio_hz, 2),
            "nearest_carrier_hz": nearest_solfeggio(self.solfeggio_hz),
            "neoteny_class": neoteny,
            "caretaking_index": round(_clamp(caretaking, 0.0, 1.0), 4),
            "rapport_index": round(_clamp(rapport, 0.0, 1.0), 4),
            "valence": round(self.valence, 4),
            "arousal": round(self.arousal, 4),
            "warmth": round(self.warmth, 4),
            "gaze_lock": round(self.gaze_lock, 4),
            "prosody": round(self.prosody, 4),
            "oxytocin": round(self.oxytocin, 4),
            "caregiving_drive": round(self.caregiving_drive, 4),
        }

    def to_dict(self) -> dict:
        return {
            "kappa": self.kappa,
            "solfeggio_hz": self.solfeggio_hz,
            "warmth": self.warmth,
            "gaze_lock": self.gaze_lock,
            "prosody": self.prosody,
            "oxytocin": self.oxytocin,
            "caregiving_drive": self.caregiving_drive,
            "valence": self.valence,
            "arousal": self.arousal,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "EthologicalParams":
        defaults = cls()
        return cls(
            **{
                key: float(payload.get(key, getattr(defaults, key)))
                for key in defaults.to_dict()
            }
        )


@dataclass
class ControlBarrierTelemetry:
    """SMT-flavoured certificate for the safe set ``h(x) >= 0``."""

    constraint: str
    h_value: float
    gradient: List[float]
    safe: bool
    smt_status: str
    margin: float
    solver: str = "interval-arith"
    scope: str = "point"
    witness: Optional[List[float]] = None
    formula: str = ""
    checked_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "constraint": self.constraint,
            "h_value": round(float(self.h_value), 6),
            "gradient": [round(float(g), 6) for g in self.gradient],
            "safe": bool(self.safe),
            "smt_status": self.smt_status,
            "margin": round(float(self.margin), 6),
            "solver": self.solver,
            "scope": self.scope,
            "witness": None if self.witness is None else list(self.witness),
            "formula": self.formula,
            "checked_at": self.checked_at,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "ControlBarrierTelemetry":
        return cls(
            constraint=str(payload.get("constraint", "cbf")),
            h_value=float(payload.get("h_value", 0.0)),
            gradient=[float(v) for v in payload.get("gradient", [])],
            safe=bool(payload.get("safe", False)),
            smt_status=str(payload.get("smt_status", "unknown")),
            margin=float(payload.get("margin", 0.0)),
            solver=str(payload.get("solver", "interval-arith")),
            scope=str(payload.get("scope", "point")),
            witness=None
            if payload.get("witness") is None
            else [float(v) for v in payload["witness"]],
            formula=str(payload.get("formula", "")),
            checked_at=float(payload.get("checked_at", time.time())),
        )


@dataclass
class AffineBarrier:
    """Affine Control Barrier Function ``h(x) = bias + w . x``."""

    name: str
    weights: Tuple[float, ...]
    bias: float

    def __post_init__(self) -> None:
        self.weights = tuple(float(w) for w in self.weights)
        self.bias = float(self.bias)

    def h(self, x: Sequence[float]) -> float:
        x = [float(v) for v in x]
        if len(x) != len(self.weights):
            raise ValueError("state dimension does not match barrier")
        return self.bias + sum(w * v for w, v in zip(self.weights, x))

    def gradient(self, x: Sequence[float]) -> List[float]:
        return [float(w) for w in self.weights]

    def expr(self) -> str:
        terms = " + ".join(f"({w:+.4f}*x{i})" for i, w in enumerate(self.weights))
        return f"({self.bias:+.4f} {terms})"

    def verify(
        self,
        x: Sequence[float],
        box: Optional[Sequence[Tuple[float, float]]] = None,
    ) -> ControlBarrierTelemetry:
        point = self.h(x)
        if box is None:
            safe = point >= 0.0
            margin = point
            witness = None if safe else [float(v) for v in x]
            scope = "point"
        else:
            bounds = [(float(lo), float(hi)) for lo, hi in box]
            if len(bounds) != len(self.weights):
                raise ValueError("box dimension does not match barrier")
            minimum = self.bias
            witness = []
            for weight, (lo, hi) in zip(self.weights, bounds):
                endpoint = lo if weight >= 0.0 else hi
                minimum += weight * endpoint
                witness.append(endpoint)
            safe = minimum >= 0.0
            margin = minimum
            witness = None if safe else witness
            scope = "box"
        return ControlBarrierTelemetry(
            constraint=self.name,
            h_value=point,
            gradient=self.gradient(x),
            safe=bool(safe),
            smt_status="unsat" if safe else "sat",
            margin=float(margin),
            solver="interval-arith",
            scope=scope,
            witness=witness,
            formula=f"(assert (not (>= {self.expr()} 0)))",
        )


@dataclass
class EllipsoidBarrier:
    """Axis-aligned ellipsoid CBF ``h(x) = 1 - sum(((x_i-c_i)/r_i)^2)``.

    The safe set is the interior of the ellipsoid, i.e. the Mizan consensus
    basin.  ``h(x) >= 0`` is verified exactly over a box by evaluating the
    farthest corner from the centre on every axis.
    """

    name: str
    center: Tuple[float, ...]
    radii: Tuple[float, ...]

    def __post_init__(self) -> None:
        self.center = tuple(float(c) for c in self.center)
        self.radii = tuple(float(r) for r in self.radii)
        if len(self.center) != len(self.radii):
            raise ValueError("center and radii must have equal dimension")
        if any(r <= 0.0 for r in self.radii):
            raise ValueError("radii must be strictly positive")

    def h(self, x: Sequence[float]) -> float:
        x = [float(v) for v in x]
        if len(x) != len(self.center):
            raise ValueError("state dimension does not match barrier")
        return 1.0 - sum(
            ((v - c) / r) ** 2 for v, c, r in zip(x, self.center, self.radii)
        )

    def gradient(self, x: Sequence[float]) -> List[float]:
        return [
            -2.0 * (float(v) - c) / (r ** 2)
            for v, c, r in zip(x, self.center, self.radii)
        ]

    def expr(self) -> str:
        terms = " + ".join(
            f"((x{i}-{c:.4f})/{r:.4f})^2"
            for i, (c, r) in enumerate(zip(self.center, self.radii))
        )
        return f"(1 - ({terms}))"

    def verify(
        self,
        x: Sequence[float],
        box: Optional[Sequence[Tuple[float, float]]] = None,
    ) -> ControlBarrierTelemetry:
        point = self.h(x)
        if box is None:
            safe = point >= 0.0
            margin = point
            witness = None if safe else [float(v) for v in x]
            scope = "point"
        else:
            bounds = [(float(lo), float(hi)) for lo, hi in box]
            if len(bounds) != len(self.center):
                raise ValueError("box dimension does not match barrier")
            corner: List[float] = []
            worst = 0.0
            for c, r, (lo, hi) in zip(self.center, self.radii, bounds):
                far = max(abs(lo - c), abs(hi - c))
                endpoint = lo if abs(lo - c) >= abs(hi - c) else hi
                worst += (far / r) ** 2
                corner.append(endpoint)
            minimum = 1.0 - worst
            safe = minimum >= 0.0
            margin = minimum
            witness = None if safe else corner
            scope = "box"
        return ControlBarrierTelemetry(
            constraint=self.name,
            h_value=point,
            gradient=self.gradient(x),
            safe=bool(safe),
            smt_status="unsat" if safe else "sat",
            margin=float(margin),
            solver="interval-arith",
            scope=scope,
            witness=witness,
            formula=f"(assert (not (>= {self.expr()} 0)))",
        )




@dataclass
class HolographicStateObject:
    """Portable, checksum-sealed holographic state."""

    session: str = "local"
    zoom_level: str = "archetype"
    basin_distribution: List[float] = field(
        default_factory=lambda: [1.0 / BASIN_COUNT] * BASIN_COUNT
    )
    roots: List[TopologicalRoot] = field(default_factory=list)
    graph: FractalDependencyGraph = field(default_factory=FractalDependencyGraph)
    ethology: EthologicalParams = field(default_factory=EthologicalParams)
    barrier: ControlBarrierTelemetry = field(
        default_factory=lambda: ControlBarrierTelemetry(
            constraint="uninitialised",
            h_value=0.0,
            gradient=[],
            safe=True,
            smt_status="unknown",
            margin=0.0,
        )
    )
    residuals: Dict[str, float] = field(default_factory=dict)
    render: Dict[str, Any] = field(default_factory=dict)
    hso_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    version: str = "1.1.0"
    created_at: float = field(default_factory=time.time)
    previous_hash: str = ""
    checksum: str = ""

    # -- sealing --------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "hso_id": self.hso_id,
            "version": self.version,
            "created_at": self.created_at,
            "session": self.session,
            "zoom_level": self.zoom_level,
            "basin_distribution": [float(p) for p in self.basin_distribution],
            "basin_names": [b.name for b in BASINS],
            "roots": [root.to_dict() for root in self.roots],
            "graph": self.graph.to_dict(),
            "ethology": self.ethology.to_dict(),
            "barrier": self.barrier.to_dict(),
            "residuals": {k: float(v) for k, v in self.residuals.items()},
            "render": dict(self.render),
            "previous_hash": self.previous_hash,
            "checksum": self.checksum,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "HolographicStateObject":
        return cls(
            session=str(payload.get("session", "local")),
            zoom_level=str(payload.get("zoom_level", "archetype")),
            basin_distribution=[
                float(p) for p in payload.get("basin_distribution", [])
            ],
            roots=[TopologicalRoot.from_dict(r) for r in payload.get("roots", [])],
            graph=FractalDependencyGraph.from_dict(payload.get("graph", {})),
            ethology=EthologicalParams.from_dict(payload.get("ethology", {})),
            barrier=ControlBarrierTelemetry.from_dict(payload.get("barrier", {})),
            residuals={
                str(k): float(v) for k, v in payload.get("residuals", {}).items()
            },
            render=dict(payload.get("render", {})),
            hso_id=str(payload.get("hso_id", uuid.uuid4().hex)),
            version=str(payload.get("version", "1.1.0")),
            created_at=float(payload.get("created_at", time.time())),
            previous_hash=str(payload.get("previous_hash", "")),
            checksum=str(payload.get("checksum", "")),
        )

    def compute_checksum(self) -> str:
        payload = self.to_dict()
        payload.pop("checksum", None)
        return _sha256(canonical_json(payload))

    def seal(self) -> "HolographicStateObject":
        """Compute and attach the SHA-256 checksum."""
        self.checksum = self.compute_checksum()
        return self

    # -- transport ------------------------------------------------------
    def encode_bytes(self) -> bytes:
        return canonical_json(self.to_dict()).encode("utf-8")

    def encode(self) -> str:
        """Base64url token (checksum included) for HTTP/QR transport."""
        token = base64.urlsafe_b64encode(self.encode_bytes()).decode("ascii")
        return token.rstrip("=")

    @classmethod
    def decode(cls, token: str, verify: bool = True) -> "HolographicStateObject":
        padding = "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(token + padding)
        payload = json.loads(raw.decode("utf-8"))
        hso = cls.from_dict(payload)
        if verify and hso.checksum != hso.compute_checksum():
            raise ValueError("HSO checksum mismatch: packet was modified in transit")
        return hso

    # -- validation -----------------------------------------------------
    def validate(self) -> List[str]:
        issues: List[str] = []
        if len(self.basin_distribution) != BASIN_COUNT:
            issues.append("basin_distribution must contain eight entries")
        else:
            if any(p < 0.0 for p in self.basin_distribution):
                issues.append("basin_distribution contains negative mass")
            total = sum(self.basin_distribution)
            if abs(total - 1.0) > 1e-3:
                issues.append(
                    f"basin_distribution does not normalise (sum={total:.6f})"
                )
        if self.zoom_level not in {"toddler", "archetype", "expert"}:
            issues.append(f"unknown zoom level {self.zoom_level!r}")
        for root in self.roots:
            issues.extend(root.validate())
        if self.graph.has_cycle():
            issues.append("fractal dependency graph contains a cycle")
        issues.extend(self.ethology.validate())
        if self.barrier.scope == "point":
            if bool(self.barrier.safe) != (self.barrier.h_value >= 0.0):
                issues.append("barrier.safe disagrees with h(x) >= 0")
        if self.barrier.smt_status not in {"sat", "unsat", "unknown"}:
            issues.append("barrier.smt_status must be sat, unsat or unknown")
        if self.checksum and self.checksum != self.compute_checksum():
            issues.append("checksum does not match payload")
        if self.previous_hash and any(
            ch not in "0123456789abcdef" for ch in self.previous_hash
        ):
            issues.append("previous_hash must be lowercase hexadecimal")
        return issues

    # -- presentation ---------------------------------------------------
    def summary(self) -> dict:
        """Compact diagnostic view (no base64 payload)."""
        dominant = int(
            max(range(BASIN_COUNT), key=lambda i: self.basin_distribution[i])
        )
        return {
            "hso_id": self.hso_id,
            "checksum": self.checksum,
            "version": self.version,
            "session": self.session,
            "zoom_level": self.zoom_level,
            "created_at": self.created_at,
            "basin_distribution": [round(p, 6) for p in self.basin_distribution],
            "dominant_basin": BASINS[dominant].name,
            "roots": len(self.roots),
            "graph": self.graph.summary(),
            "ethology": self.ethology.signature(),
            "barrier": self.barrier.to_dict(),
            "render": dict(self.render),
            "valid": not self.validate(),
        }


