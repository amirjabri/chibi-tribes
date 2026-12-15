"""URP-v2.0-Lexigram Holographic State Object packet builder.

Spec sections 2.2, 2.3, 2.4 and 2.5.  A packet is a sealed, portable JSON
container with four synchronised blocks:

``topological_root``
    Routed basin (node id, name, Dao trigram, binary lines, colour, Solfeggio
    carrier), the eight-way probability distribution and the closed-form state
    vector.
``ethological_primitives``
    Kindchenschema kappa, per-node liquid-gauge values and boundary shapes,
    causal edges with wave amplitude/speed, and the acoustic mapping.
``constrained_reality_smt``
    The ``h(x) >= 0`` certificate: witness, margins, sat/unsat, Mizan
    condition, violated half-planes and an optional 3x3x3 box proof.
``holographic_filter_Hu``
    Active lens, KL divergences and all three observer lenses (0 toddler,
    1 archetype, 2 expert) fully unpacked for every node.

The packet is sealed with SHA-256 over canonical JSON and can be carried as a
base64url token.  ``decode`` re-computes the checksum, so tampering in transit
is detected.

The builder is stdlib-only apart from NumPy array inputs already produced by
``state_engine``; it imports no torch.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .octave_topology import (
    BASINS,
    KIND_COLORS,
    OCTAVE_SIZE,
    OWNER_COLORS,
    Scenario,
    ScenarioNode,
    get_basin,
    get_scenario,
)
from .state_engine import (
    COLLAPSE_SPIKE_VALUE,
    DEFAULT_TAU,
    EXTRACTION_SPIKE_U2,
    MIZAN_U1_MIN,
    MIZAN_U2_MAX,
    MIZAN_U3_MIN,
    StateVector,
    barrier_h,
    clamp,
    clamp100,
    engineering_score,
    ecological_score,
    evaluate_state,
    latent_value,
    node_shape,
    node_value,
    synergy_coupling,
)

PROTOCOL = "URP-v2.0-Lexigram"
VERSION = "2.0"
DEFAULT_BETA_KL = 0.35
LENS_KEYS: Tuple[str, ...] = ("toddler", "archetype", "expert")
LENS_NAMES: Tuple[str, ...] = (
    "Level 0 - Intuitive Icons",
    "Level 1 - Systemic Causal Flows",
    "Level 2 - Exact Equations & Tensors",
)
STOPWORDS = frozenset(
    "the and for with that this from into over under about water land soil "
    "more less than then they them their there here have has been being was "
    "were will would could should can may might must not but our your you we".split()
)

# ---------------------------------------------------------------------------
# Observer lenses (H_u)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LensProfile:
    """One cognitive zoom level of the personal holographic filter."""

    index: int
    key: str
    name: str
    reading_level: str
    numeric_density: str
    base_bias: Tuple[float, ...]
    palette: str

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "key": self.key,
            "name": self.name,
            "reading_level": self.reading_level,
            "numeric_density": self.numeric_density,
            "base_bias": [round(v, 6) for v in self.base_bias],
            "palette": self.palette,
        }


#: Additive log-bias per basin for each lens.  Positive values pull attention.
#: Order is node 1..8.  Toddler warms toward Rahmah/Mizan and away from Ihsan;
#: archetype balances the octave; expert privileges Khalq/Wahy/Nur precision.
LENS_PROFILES: Tuple[LensProfile, ...] = (
    LensProfile(
        0, "toddler", LENS_NAMES[0],
        "pre-verbal, sensory, emoji-first",
        "none (percentages hidden)",
        (0.15, 0.05, 0.00, 0.28, 0.04, 0.55, -0.22, 0.04),
        "#fef3c7",
    ),
    LensProfile(
        1, "archetype", LENS_NAMES[1],
        "systemic, causal, stakeholder-aware",
        "percentages + basin identifiers",
        (0.20, 0.10, 0.20, 0.45, 0.20, 0.10, 0.12, 0.34),
        "#a7f3d0",
    ),
    LensProfile(
        2, "expert", LENS_NAMES[2],
        "tensor, equation, metrology",
        "normalised state values + equations",
        (0.05, 0.40, 0.35, 0.25, 0.50, 0.10, 0.02, 0.20),
        "#bae6fd",
    ),
)

#: Comforting toddler phrase for each routed basin.
TODDLER_PHRASES: Dict[str, str] = {
    "Al-Ghayb": "A quiet pool is waiting to be filled.",
    "Al-Khalq": "The ground is steady under our feet.",
    "Al-Wahy": "Little messages are moving like fireflies.",
    "Al-Mizan": "The scales are balanced and calm.",
    "Al-Nur": "A warm light is showing us the way.",
    "Al-Rahmah": "The garden is being gently fed.",
    "Al-Ihsan": "Something is squeezing too hard. Be careful.",
    "Al-Ma'ad": "What was taken is coming back around.",
}


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def normalise_probs(values: Sequence[float]) -> Tuple[float, ...]:
    """Normalise a non-negative vector to sum to one (epsilon-safe)."""
    cleaned = [max(float(v), 1e-12) for v in values]
    total = sum(cleaned) or 1.0
    return tuple(v / total for v in cleaned)


def kl_divergence(p: Sequence[float], q: Sequence[float]) -> float:
    """``KL(p || q)`` in nats with epsilon guards."""
    total = 0.0
    for pi, qi in zip(p, q):
        pi = max(float(pi), 1e-12)
        qi = max(float(qi), 1e-12)
        total += pi * math.log(pi / qi)
    return max(0.0, total)


def lens_bias(
    lens: int, kappa: float = 1.0, beta_kl: float = DEFAULT_BETA_KL
) -> Tuple[float, ...]:
    """Scale a lens bias table by ``beta_kl`` and the current warmth ``kappa``."""
    profile = LENS_PROFILES[int(lens) % len(LENS_PROFILES)]
    scale = max(0.0, float(beta_kl)) * (0.80 + 0.20 * _clamp01(kappa))
    bias = [scale * v for v in profile.base_bias]
    if profile.index == 0:
        # Healthy systems look warmer to the toddler lens; unsafe ones colder.
        bias[5] += scale * 0.30 * (_clamp01(kappa) - 0.5)
        bias[6] -= scale * 0.25 * (_clamp01(kappa) - 0.5)
    return tuple(bias)


def apply_lens(
    probabilities: Sequence[float],
    lens: int,
    kappa: float = 1.0,
    beta_kl: float = DEFAULT_BETA_KL,
) -> Tuple[float, ...]:
    """Re-weight an octave distribution through a lens, returning probabilities.

    The bias is applied in log-probability space (a KL penalty on attention),
    so a zero bias leaves the distribution untouched.
    """
    p = normalise_probs(probabilities)
    bias = lens_bias(lens, kappa, beta_kl)
    shifted = [math.log(v) + b for v, b in zip(p, bias)]
    peak = max(shifted)
    exps = [math.exp(v - peak) for v in shifted]
    total = sum(exps) or 1.0
    return tuple(v / total for v in exps)


def dominant_of(probabilities: Sequence[float]) -> Tuple[int, str, float]:
    """Return ``(index0, basin_name, probability)`` for the peak basin."""
    p = normalise_probs(probabilities)
    idx = max(range(len(p)), key=lambda i: p[i])
    return idx, BASINS[idx].arabic, p[idx]


# ---------------------------------------------------------------------------
# Live text parsers (mirrored in frontend/app.js)
# ---------------------------------------------------------------------------

_KEYWORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]{4,}")
_PERCENT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def extract_keywords(text: str, min_length: int = 5) -> List[str]:
    """Unique keywords longer than ``min_length`` characters, order preserved."""
    seen: List[str] = []
    lowered = {word.casefold() for word in seen}
    for match in _KEYWORD_RE.findall(str(text or "")):
        word = match.strip("-")
        key = word.casefold()
        if len(word) <= min_length or key in STOPWORDS or key in lowered:
            continue
        seen.append(word)
        lowered.add(key)
    return seen


def extract_percentages(text: str) -> List[float]:
    """All ``\\d+\\s*%`` claims in the text, clamped to 0..100."""
    return [clamp100(float(m)) for m in _PERCENT_RE.findall(str(text or ""))]


# ---------------------------------------------------------------------------
# Canonical JSON + seal
# ---------------------------------------------------------------------------


def canonical_json(payload: Any) -> str:
    """Deterministic JSON: sorted keys, no insignificant whitespace."""
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Holographic State Object (URP-v2.0-Lexigram)
# ---------------------------------------------------------------------------


@dataclass
class HolographicStateObject:
    """Portable, checksum-sealed URP-v2.0-Lexigram packet."""

    protocol: str = PROTOCOL
    version: str = VERSION
    session: str = "urp-v2-local"
    packet_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    previous_hash: str = ""
    chain_index: int = 0
    inputs: Dict[str, Any] = field(default_factory=dict)
    topological_root: Dict[str, Any] = field(default_factory=dict)
    ethological_primitives: Dict[str, Any] = field(default_factory=dict)
    constrained_reality_smt: Dict[str, Any] = field(default_factory=dict)
    holographic_filter_Hu: Dict[str, Any] = field(default_factory=dict)
    interception: Dict[str, Any] = field(default_factory=dict)
    checksum: str = ""

    # -- transport -------------------------------------------------------
    def to_dict(self) -> dict:
        payload = {
            "protocol": self.protocol,
            "version": self.version,
            "session": self.session,
            "packet_id": self.packet_id,
            "created_at": round(float(self.created_at), 6),
            "previous_hash": self.previous_hash,
            "chain_index": int(self.chain_index),
            "inputs": dict(self.inputs),
            "topological_root": dict(self.topological_root),
            "ethological_primitives": dict(self.ethological_primitives),
            "constrained_reality_smt": dict(self.constrained_reality_smt),
            "holographic_filter_Hu": dict(self.holographic_filter_Hu),
            "interception": dict(self.interception),
            "seal": {
                "algorithm": "sha256",
                "canonical": "json-sort-keys-compact",
                "checksum": self.checksum,
            },
        }
        return payload

    def compute_checksum(self) -> str:
        payload = self.to_dict()
        payload.pop("seal", None)
        return _sha256(canonical_json(payload))

    def seal(self) -> "HolographicStateObject":
        """Compute and attach the SHA-256 checksum; idempotent."""
        self.checksum = self.compute_checksum()
        return self

    def encode_bytes(self) -> bytes:
        return canonical_json(self.to_dict()).encode("utf-8")

    def encode(self) -> str:
        """Base64url token (checksum included) for HTTP/QR transport."""
        return base64.urlsafe_b64encode(self.encode_bytes()).decode("ascii").rstrip("=")

    @classmethod
    def from_dict(cls, payload: dict) -> "HolographicStateObject":
        seal = payload.get("seal") or {}
        return cls(
            protocol=str(payload.get("protocol", PROTOCOL)),
            version=str(payload.get("version", VERSION)),
            session=str(payload.get("session", "urp-v2-local")),
            packet_id=str(payload.get("packet_id", uuid.uuid4().hex)),
            created_at=float(payload.get("created_at", time.time())),
            previous_hash=str(payload.get("previous_hash", "")),
            chain_index=int(payload.get("chain_index", 0)),
            inputs=dict(payload.get("inputs", {})),
            topological_root=dict(payload.get("topological_root", {})),
            ethological_primitives=dict(payload.get("ethological_primitives", {})),
            constrained_reality_smt=dict(payload.get("constrained_reality_smt", {})),
            holographic_filter_Hu=dict(payload.get("holographic_filter_Hu", {})),
            interception=dict(payload.get("interception", {})),
            checksum=str(seal.get("checksum", payload.get("checksum", ""))),
        )

    @classmethod
    def decode(cls, token: str, verify: bool = True) -> "HolographicStateObject":
        padding = "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(token + padding)
        payload = json.loads(raw.decode("utf-8"))
        packet = cls.from_dict(payload)
        if verify and packet.checksum != packet.compute_checksum():
            raise ValueError("HSO checksum mismatch: packet was modified in transit")
        return packet

    # -- introspection ---------------------------------------------------
    def summary(self) -> dict:
        """Compact, dashboard-friendly view of the sealed packet."""
        root = self.topological_root or {}
        eth = self.ethological_primitives or {}
        smt = self.constrained_reality_smt or {}
        basin = root.get("basin") or {}
        return {
            "protocol": self.protocol,
            "version": self.version,
            "packet_id": self.packet_id,
            "session": self.session,
            "created_at": round(float(self.created_at), 6),
            "chain_index": int(self.chain_index),
            "previous_hash": self.previous_hash,
            "checksum": self.checksum,
            "scenario": (self.inputs or {}).get("scenario"),
            "routed_node": root.get("node_id"),
            "routed_basin": basin.get("arabic") if isinstance(basin, dict) else None,
            "routed_trigram": basin.get("trigram") if isinstance(basin, dict) else None,
            "carrier_hz": root.get("carrier_hz"),
            "safe": bool(smt.get("safe", False)),
            "h": smt.get("h"),
            "kappa": eth.get("kappa"),
            "nodes": len(eth.get("nodes") or []),
            "edges": len(eth.get("edges") or []),
            "provenance": eth.get("provenance") or {},
            "warnings": eth.get("warnings") or [],
            "latent_nodes": int(
                (self.interception or {}).get(
                    "latent_node_count",
                    len((self.interception or {}).get("latent_nodes") or []),
                )
            ),
            "latent_edges": int((self.interception or {}).get("latent_edge_count", 0)),
            "token_bytes": len(self.encode_bytes()),
        }

    def validate(self) -> List[str]:
        """Return human-readable structural/checksum problems (empty = valid)."""
        issues: List[str] = []
        if self.protocol != PROTOCOL:
            issues.append(f"unexpected protocol {self.protocol!r}")
        if self.version != VERSION:
            issues.append(f"unexpected version {self.version!r}")
        if not self.packet_id:
            issues.append("missing packet_id")
        if not self.checksum:
            issues.append("missing checksum (call seal())")
        elif self.checksum != self.compute_checksum():
            issues.append("checksum mismatch (packet was modified after sealing)")

        root = self.topological_root or {}
        if not root:
            issues.append("missing topological_root block")
        else:
            for key in ("node_id", "basin", "probabilities", "carrier_hz", "state"):
                if key not in root:
                    issues.append(f"topological_root missing {key!r}")
            probs = root.get("probabilities") or []
            if len(probs) != OCTAVE_SIZE:
                issues.append("topological_root probabilities must have eight entries")
            else:
                total = sum(float(p) for p in probs)
                # Probabilities are serialised at six decimal places, so the
                # sum can drift by a few micro-units; 1e-4 is the wire tolerance.
                if abs(total - 1.0) > 1e-4:
                    issues.append(f"probabilities sum to {total:.6f}, expected 1.0")
            node_id = str(root.get("node_id", ""))
            if node_id and not node_id.startswith("node_"):
                issues.append("topological_root node_id must look like node_<n>")

        eth = self.ethological_primitives or {}
        if not eth:
            issues.append("missing ethological_primitives block")
        else:
            nodes = eth.get("nodes") or []
            if len(nodes) < 4:
                issues.append("ethological_primitives needs at least four nodes")
            for key in ("kappa", "shape", "audio", "provenance"):
                if key not in eth:
                    issues.append(f"ethological_primitives missing {key!r}")
            audio = eth.get("audio") or {}
            for key in ("carrier_hz", "ratio", "waveform", "interval"):
                if key not in audio:
                    issues.append(f"audio mapping missing {key!r}")
            known = {str(n.get("id")) for n in nodes if isinstance(n, dict)}
            for edge in eth.get("edges") or []:
                if not isinstance(edge, dict):
                    issues.append("edge entries must be objects")
                    continue
                if edge.get("source") not in known or edge.get("target") not in known:
                    issues.append(f"edge {edge.get('id')!r} has unknown endpoints")
                if edge.get("provenance") not in (None, "canon", "synthetic", "probed", "sae"):
                    issues.append(f"edge {edge.get('id')!r} has invalid provenance")

        smt = self.constrained_reality_smt or {}
        if not smt:
            issues.append("missing constrained_reality_smt block")
        else:
            for key in ("h", "safe", "smt_status", "margins", "witness"):
                if key not in smt:
                    issues.append(f"constrained_reality_smt missing {key!r}")
            if smt.get("smt_status") not in (None, "sat", "unsat"):
                issues.append("smt_status must be 'sat' or 'unsat'")

        filt = self.holographic_filter_Hu or {}
        if not filt:
            issues.append("missing holographic_filter_Hu block")
        else:
            lenses = filt.get("lenses") or {}
            if set(lenses.keys()) != {"0", "1", "2"}:
                issues.append("holographic_filter_Hu must expose lenses 0/1/2")
            if "active" not in filt:
                issues.append("holographic_filter_Hu missing 'active' lens key")
        return issues

    def verify_chain_link(self, previous: "HolographicStateObject") -> bool:
        """True when this packet's ``previous_hash`` matches the prior seal."""
        return bool(previous.checksum) and self.previous_hash == previous.checksum


# ===PACKET4===
# ---------------------------------------------------------------------------
# Packet builder (spec sections 2.2 - 2.5)
# ---------------------------------------------------------------------------

#: Waveform used to draw each transfer family in the dashboard audio/visual layer.
WAVEFORMS: Dict[str, str] = {
    "linear": "sine",
    "logarithmic": "sawtooth",
    "tipping": "square",
}


def node_octave_vector(node: ScenarioNode) -> Tuple[float, ...]:
    """Deterministic eight-vector for a spoken node.

    The node's own basin vertex carries the peak; neighbouring vertices receive
    an exponentially decaying share scaled by the node's baseline capacity.  No
    randomness is involved, so the packet and the standalone canvas agree.
    """
    base = [0.02] * OCTAVE_SIZE
    idx = (int(node.basin_index) - 1) % OCTAVE_SIZE
    base[idx] = 0.55
    cap = _clamp01(float(node.capacity) / 100.0)
    for i in range(OCTAVE_SIZE):
        distance = abs(i - idx)
        distance = min(distance, OCTAVE_SIZE - distance)
        base[i] += 0.45 * cap * math.exp(-0.75 * distance)
    total = sum(base) or 1.0
    return tuple(v / total for v in base)


def _spoken_payload(node: ScenarioNode, u1: float, u2: float, u3: float) -> dict:
    """Ethological payload for one authored macro node."""
    value = node_value(node, u1, u2, u3)
    shape, reason = node_shape(node, value, u2)
    basin = get_basin(node.basin_index)
    return {
        "id": node.id,
        "label": node.label,
        "short": node.short,
        "emoji": node.emoji,
        "owner": node.owner,
        "role": node.role,
        "kind": "spoken",
        "basin_index": int(node.basin_index),
        "basin": basin.arabic,
        "trigram": basin.trigram,
        "capacity": round(float(node.capacity), 3),
        "value": round(float(value), 3),
        "shape": shape,
        "shape_reason": reason,
        "spiky": shape == "spiky12",
        "equation": node.equation,
        "description": node.description,
        "owner_color": OWNER_COLORS.get(node.owner, OWNER_COLORS["SHARED"]),
        "octave_vector": [round(v, 6) for v in node_octave_vector(node)],
        "sub_nodes": [s.to_dict() for s in node.sub_nodes],
        "provenance": "canon",
    }


def _latent_payload(node: Dict[str, Any], u1: float, u2: float, u3: float) -> dict:
    """Ethological payload for one excavated latent bridge node."""
    raw = [float(v) for v in (node.get("octave_vector") or [0.125] * OCTAVE_SIZE)]
    if len(raw) != OCTAVE_SIZE:
        raw = [0.125] * OCTAVE_SIZE
    total = sum(raw) or 1.0
    vector = [v / total for v in raw]
    value = clamp(latent_value(vector), 0.0, 100.0)
    uncertainty = _clamp01(float(node.get("uncertainty", 0.35)))
    shape = "spiky12" if uncertainty >= 0.6 else "round"
    basin_index = int(node.get("basin_index", 1) or 1)
    if basin_index < 1 or basin_index > OCTAVE_SIZE:
        basin_index = 1
    basin = get_basin(basin_index)
    owner = str(node.get("owner", "SHARED"))
    provenance = str(node.get("provenance", "synthetic"))
    if provenance not in ("canon", "synthetic", "probed", "sae"):
        provenance = "synthetic"
    return {
        "id": str(node.get("id", "latent_bridge")),
        "label": str(node.get("label", "Latent bridge")),
        "short": str(node.get("short") or node.get("cue") or "quiet hidden thread"),
        "emoji": str(node.get("emoji", "\u2728")),
        "owner": owner,
        "role": str(node.get("role", "latent")),
        "kind": "latent",
        "basin_index": basin_index,
        "basin": basin.arabic,
        "trigram": basin.trigram,
        "capacity": round(float(node.get("capacity", 50.0)), 3),
        "value": round(float(value), 3),
        "shape": shape,
        "shape_reason": "latent_uncertainty",
        "spiky": shape == "spiky12",
        "equation": str(
            node.get("equation", "\u03a8_latent = argmax softmax(w \u00b7 \u03c6)")
        ),
        "description": str(node.get("cue", "LLM-probed bridge concept.")),
        "owner_color": OWNER_COLORS.get(owner, OWNER_COLORS["SHARED"]),
        "octave_vector": [round(v, 6) for v in vector],
        "sub_nodes": [],
        "uncertainty": round(uncertainty, 4),
        "provenance": provenance,
    }


def _edge_payload(edge: Any) -> dict:
    """Ethological payload for one causal edge (works for canon + probed)."""
    get = edge.get if isinstance(edge, dict) else lambda key, default=None: getattr(edge, key, default)
    transfer = str(get("transfer", "linear") or "linear")
    polarity = float(get("polarity", 1.0) or 0.0)
    gain = float(get("gain", 1.0) or 0.0)
    lag = float(get("lag_years", 1.0) or 0.0)
    source = str(get("source", ""))
    target = str(get("target", ""))
    threshold = get("threshold", None)
    return {
        "id": str(get("id", f"{source}->{target}")),
        "source": source,
        "target": target,
        "kind": str(get("kind", "synergy")),
        "polarity": round(polarity, 4),
        "transfer": transfer,
        "lag_years": round(lag, 3),
        "threshold": None if threshold is None else round(float(threshold), 3),
        "gain": round(gain, 4),
        "width": round(float(get("width", 4.0) or 4.0), 3),
        "amplitude": round(clamp(abs(polarity) * gain, 0.0, 2.0), 4),
        "speed_years": round(max(lag, 0.05), 3),
        "waveform": WAVEFORMS.get(transfer, "sine"),
        "provenance": str(get("provenance", "canon")),
    }


def _provenance_ledger(nodes: Sequence[dict], edges: Sequence[dict]) -> Dict[str, int]:
    """Count every node and edge by provenance; the total must equal len(n+e)."""
    counts: Dict[str, int] = {"canon": 0, "synthetic": 0, "probed": 0, "sae": 0}
    for item in list(nodes) + list(edges):
        provenance = str(item.get("provenance", "synthetic"))
        if provenance not in counts:
            provenance = "synthetic"
        counts[provenance] += 1
    return counts


def _topological_root(state: StateVector, scenario: Scenario) -> dict:
    """Block 1: routed basin, octave distribution and closed-form state."""
    basin = get_basin(state.routed_node)
    idx, name, probability = dominant_of(state.probabilities)
    return {
        "node_id": f"node_{state.routed_node}",
        "basin": basin.to_dict(),
        "dominant": {
            "index": idx + 1,
            "basin": name,
            "probability": round(probability, 6),
        },
        "probabilities": [round(p, 6) for p in state.probabilities],
        "coherence": round(max(state.probabilities), 6),
        "entropy": round(state.entropy, 6),
        "carrier_hz": round(state.carrier_hz, 3),
        "routing_reason": state.routing_reason,
        "scenario": scenario.key,
        "state": state.to_dict(),
    }


def _ethological_block(
    state: StateVector,
    scenario: Scenario,
    u1: float,
    u2: float,
    u3: float,
    latent_nodes: Sequence[dict] = (),
    latent_edges: Sequence[dict] = (),
    warnings: Sequence[str] = (),
) -> dict:
    """Block 2: liquid gauges, boundary shapes, causal edges and acoustics."""
    nodes = [_spoken_payload(node, u1, u2, u3) for node in scenario.nodes]
    nodes.extend(_latent_payload(node, u1, u2, u3) for node in latent_nodes)
    known = {str(node.get("id")) for node in nodes}
    edges = [_edge_payload(edge) for edge in scenario.edges]
    for edge in latent_edges:
        payload = _edge_payload(edge)
        if payload["source"] in known and payload["target"] in known:
            edges.append(payload)
        else:
            warnings = list(warnings) + [
                f"dropped edge with unknown endpoint: {payload['id']}"
            ]
    ledger = _provenance_ledger(nodes, edges)
    if state.safe:
        ratio, waveform, interval = 1.5, "triangle", "perfect_fifth"
    else:
        ratio, waveform, interval = 1.41421356, "sawtooth", "tritone"
    kappa = float(state.kappa)
    if kappa >= 0.75:
        neoteny = "high"
    elif kappa >= 0.45:
        neoteny = "moderate"
    else:
        neoteny = "low"
    return {
        "kappa": round(kappa, 6),
        "neoteny_class": neoteny,
        "valence": round(clamp((state.y_eco - 50.0) / 50.0, -1.0, 1.0), 6),
        "arousal": round(clamp(u2 / 100.0, 0.0, 1.0), 6),
        "caretaking_index": round(clamp(kappa * state.y_eco / 100.0, 0.0, 1.0), 6),
        "rapport_index": round(
            clamp(kappa * (1.0 - abs(u1 - u3) / 100.0), 0.0, 1.0), 6
        ),
        "shape": "round" if state.safe else "spiky12",
        "palette": "warm" if state.safe else "alert",
        "nodes": nodes,
        "edges": edges,
        "provenance": ledger,
        "warnings": list(warnings),
        "audio": {
            "carrier_hz": round(float(state.carrier_hz), 3),
            "ratio": ratio,
            "waveform": waveform,
            "interval": interval,
        },
    }


def _smt_block(state: StateVector, u1: float, u2: float, u3: float) -> dict:
    """Block 3: the ``h(x) >= 0`` certificate with witness and corner proof."""
    h = float(state.cbf_hx)
    safe = bool(state.safe)
    violated: List[str] = []
    if state.margin_x < 0.0:
        violated.append("X_eng")
    if state.margin_y < 0.0:
        violated.append("Y_eco")
    mizan = (
        u1 >= MIZAN_U1_MIN and u3 >= MIZAN_U3_MIN and u2 <= MIZAN_U2_MAX
    )
    x, y = float(state.x_eng), float(state.y_eco)
    corners = []
    for dx in (-2.0, 2.0):
        for dy in (-2.0, 2.0):
            cx, cy = x + dx, y + dy
            corners.append(
                {
                    "x": round(cx, 4),
                    "y": round(cy, 4),
                    "h": round(barrier_h(cx, cy), 6),
                }
            )
    corner_min = min(corner["h"] for corner in corners)
    return {
        "h": round(h, 6),
        "margins": {
            "x": round(float(state.margin_x), 6),
            "y": round(float(state.margin_y), 6),
        },
        "margin_x": round(float(state.margin_x), 6),
        "margin_y": round(float(state.margin_y), 6),
        "safe": safe,
        "smt_status": "sat" if safe else "unsat",
        "witness": (
            {"x_eng": round(x, 4), "y_eco": round(y, 4), "h": round(h, 6)}
            if safe
            else None
        ),
        "counterexample": (
            None
            if safe
            else {"x_eng": round(x, 4), "y_eco": round(y, 4), "h": round(h, 6)}
        ),
        "violated": violated,
        "certificate": "h(x) >= 0" if safe else "h(x) < 0",
        "constraints": [
            "(X_eng - 78) / 22 >= 0",
            "(Y_eco - 75) / 25 >= 0",
            "h(x) = min(margin_x, margin_y)",
        ],
        "mizan": {
            "satisfied": bool(mizan),
            "u1_min": MIZAN_U1_MIN,
            "u3_min": MIZAN_U3_MIN,
            "u2_max": MIZAN_U2_MAX,
            "values": {
                "u1": round(float(u1), 3),
                "u2": round(float(u2), 3),
                "u3": round(float(u3), 3),
            },
        },
        "box": {
            "centre": [round(x, 4), round(y, 4)],
            "half_width": 2.0,
            "corners": corners,
            "corner_min_h": round(corner_min, 6),
        },
    }


def _lens_nodes(
    scenario: Scenario,
    lens: int,
    u1: float,
    u2: float,
    u3: float,
    latent_nodes: Sequence[dict] = (),
) -> List[dict]:
    """Render every node through one observer lens."""
    rows: List[dict] = []
    for node in scenario.nodes:
        value = node_value(node, u1, u2, u3)
        shape, _ = node_shape(node, value, u2)
        basin = get_basin(node.basin_index)
        if lens == 0:
            rows.append(
                {
                    "id": node.id,
                    "emoji": node.emoji,
                    "phrase": node.short,
                    "shape": shape,
                    "band": "low" if value < 40 else "mid" if value < 70 else "high",
                }
            )
        elif lens == 1:
            rows.append(
                {
                    "id": node.id,
                    "label": node.label,
                    "owner": node.owner,
                    "role": node.role,
                    "basin": basin.arabic,
                    "capacity": round(float(value), 1),
                    "shape": shape,
                }
            )
        else:
            rows.append(
                {
                    "id": node.id,
                    "label": node.label,
                    "equation": node.equation,
                    "basin_index": int(node.basin_index),
                    "octave_vector": [round(v, 4) for v in node_octave_vector(node)],
                    "value": round(float(value), 2),
                    "role": node.role,
                    "capacity": round(float(node.capacity), 2),
                }
            )
    for node in latent_nodes:
        raw = [float(v) for v in (node.get("octave_vector") or [0.125] * OCTAVE_SIZE)]
        if len(raw) != OCTAVE_SIZE:
            raw = [0.125] * OCTAVE_SIZE
        total = sum(raw) or 1.0
        vector = [v / total for v in raw]
        value = float(latent_value(vector))
        uncertainty = _clamp01(float(node.get("uncertainty", 0.35)))
        basin_index = int(node.get("basin_index", 1) or 1)
        if basin_index < 1 or basin_index > OCTAVE_SIZE:
            basin_index = 1
        basin = get_basin(basin_index)
        if lens == 0:
            rows.append(
                {
                    "id": str(node.get("id")),
                    "emoji": str(node.get("emoji", "\u2728")),
                    "phrase": str(node.get("short") or node.get("cue") or "a hidden thread"),
                    "shape": "spiky12" if uncertainty >= 0.6 else "round",
                    "band": "low" if value < 40 else "mid" if value < 70 else "high",
                }
            )
        elif lens == 1:
            rows.append(
                {
                    "id": str(node.get("id")),
                    "label": str(node.get("label")),
                    "owner": str(node.get("owner", "SHARED")),
                    "role": str(node.get("role", "latent")),
                    "basin": basin.arabic,
                    "capacity": round(value, 1),
                    "shape": "spiky12" if uncertainty >= 0.6 else "round",
                    "uncertainty": round(uncertainty, 2),
                    "provenance": str(node.get("provenance", "synthetic")),
                }
            )
        else:
            rows.append(
                {
                    "id": str(node.get("id")),
                    "label": str(node.get("label")),
                    "equation": str(node.get("equation", "")),
                    "basin_index": basin_index,
                    "octave_vector": [round(v, 4) for v in vector],
                    "value": round(value, 2),
                    "uncertainty": round(uncertainty, 3),
                    "provenance": str(node.get("provenance", "synthetic")),
                }
            )
    return rows


def _filter_block(
    state: StateVector,
    scenario: Scenario,
    u1: float,
    u2: float,
    u3: float,
    tau: float,
    beta_kl: float,
    lens: int,
    latent_nodes: Sequence[dict] = (),
) -> dict:
    """Block 4: all three observer lenses plus measured KL divergences."""
    base = [float(p) for p in state.probabilities]
    lenses: Dict[str, Any] = {}
    divergences: Dict[str, float] = {}
    for profile in LENS_PROFILES:
        probs = apply_lens(base, profile.index, state.kappa, beta_kl)
        divergence = kl_divergence(base, probs)
        key = str(profile.index)
        divergences[key] = round(float(divergence), 6)
        lenses[key] = {
            "index": int(profile.index),
            "key": profile.key,
            "name": profile.name,
            "reading_level": profile.reading_level,
            "numeric_density": profile.numeric_density,
            "palette": profile.palette,
            "bias": [round(v, 6) for v in lens_bias(profile.index, state.kappa, beta_kl)],
            "probabilities": [round(p, 6) for p in probs],
            "dominant": dominant_of(probs)[1],
            "kl": round(float(divergence), 6),
            "nodes": _lens_nodes(scenario, profile.index, u1, u2, u3, latent_nodes),
        }
    active = LENS_PROFILES[int(lens) % len(LENS_PROFILES)]
    total = sum(divergences.values())
    budget = max(float(beta_kl), 0.0)
    return {
        "active": active.key,
        "active_index": int(active.index),
        "active_name": active.name,
        "tau": round(float(tau), 6),
        "beta_kl": round(budget, 6),
        "measured_kl": divergences,
        "kl_total": round(total, 6),
        "kl_budget_ratio": round(total / (budget or 1.0), 6),
        "budget_exceeded": bool(budget > 0.0 and total > budget),
        "lenses": lenses,
    }


def _interception_block(
    scenario: Scenario,
    text_a: str,
    text_b: str,
    hypergraph: Optional[dict] = None,
) -> dict:
    """Interception ledger: parsed claims plus excavated latent bridges."""
    combined = f"{text_a}\n{text_b}"
    keywords: List[str] = []
    seen: set = set()
    for word in extract_keywords(text_a) + extract_keywords(text_b):
        key = word.casefold()
        if key in seen:
            continue
        seen.add(key)
        keywords.append(word)
    percentages = extract_percentages(text_a) + extract_percentages(text_b)
    haystack = combined.casefold()
    lexicon: List[dict] = []
    for label, cue, basin_index in scenario.latent_lexicon:
        if label.casefold() in haystack or cue.casefold() in haystack:
            lexicon.append(
                {
                    "label": label,
                    "cue": cue,
                    "basin_index": int(basin_index),
                    "basin": get_basin(basin_index).arabic,
                    "provenance": "canon",
                }
            )
    latent_nodes: List[dict] = []
    latent_edges: List[dict] = []
    warnings: List[str] = []
    source = "none"
    if hypergraph:
        source = str(hypergraph.get("source", "synthetic"))
        # Only *excavated* nodes may enter the latent layer.  The canon node ids
        # are excluded explicitly: ``storm`` carries role "threshold", so a
        # role-only filter would duplicate it as if it were a bridge.
        spoken_ids = set(scenario.node_ids())
        for node in hypergraph.get("nodes", []):
            if not isinstance(node, dict):
                continue
            node_id = str(node.get("id", ""))
            if not node_id or node_id in spoken_ids:
                continue
            role = str(node.get("role", "latent"))
            provenance = str(node.get("provenance", "synthetic"))
            if role == "latent" or provenance in ("probed", "synthetic", "sae"):
                latent_nodes.append(dict(node))
        latent_edges = [
            dict(link)
            for link in hypergraph.get("links", [])
            if isinstance(link, dict)
        ]
        warnings = [str(w) for w in hypergraph.get("warnings", [])]
    return {
        "keywords": keywords[:24],
        "percentages": [round(float(p), 3) for p in percentages[:24]],
        "lexicon_matches": lexicon,
        "latent_nodes": latent_nodes,
        "latent_edges": latent_edges,
        "warnings": warnings,
        "source": source,
        "provenance": "probed" if latent_nodes else "none",
        "text_lengths": {"A": len(text_a or ""), "B": len(text_b or "")},
        "scenario_latent_lexicon_size": len(scenario.latent_lexicon),
    }


def build_packet(
    scenario_key: str = "watershed",
    u1: float = 62.0,
    u2: float = 55.0,
    u3: float = 48.0,
    tau: float = DEFAULT_TAU,
    lens: int = 1,
    beta_kl: float = DEFAULT_BETA_KL,
    session: str = "urp-v2-local",
    previous_hash: str = "",
    chain_index: int = 0,
    text_a: str = "",
    text_b: str = "",
    hypergraph: Optional[Any] = None,
    include_hypergraph: bool = True,
) -> HolographicStateObject:
    """Assemble and seal a complete URP-v2.0-Lexigram packet.

    ``hypergraph`` may be a ``HypergraphModel``, a plain dict, or ``None``.  When
    present its latent/probed bridge nodes join the ethological block and its
    provenance counts flow into the packet ledger.
    """
    scenario = get_scenario(scenario_key)
    u1c, u2c, u3c = clamp100(u1), clamp100(u2), clamp100(u3)
    tau_c = max(0.001, float(tau))
    state = evaluate_state(u1c, u2c, u3c, tau_c)
    graph = hypergraph
    if hasattr(graph, "model_dump"):
        graph = graph.model_dump()  # pydantic v2
    if not include_hypergraph:
        graph = None
    interception = _interception_block(scenario, text_a, text_b, graph)
    latent_nodes = interception["latent_nodes"]
    latent_edges = interception["latent_edges"]
    packet = HolographicStateObject(
        session=str(session or "urp-v2-local"),
        previous_hash=str(previous_hash or ""),
        chain_index=int(chain_index),
        inputs={
            "scenario": scenario.key,
            "scenario_title": scenario.title,
            "u1": round(u1c, 3),
            "u2": round(u2c, 3),
            "u3": round(u3c, 3),
            "tau": round(tau_c, 6),
            "beta_kl": round(float(beta_kl), 6),
            "lens": int(lens) % len(LENS_PROFILES),
            "controls": {
                "u1": scenario.u1_label,
                "u2": scenario.u2_label,
                "u3": scenario.u3_label,
            },
            "text_hashes": {
                "A": _sha256(text_a or ""),
                "B": _sha256(text_b or ""),
            },
            "extractor": interception.get("source", "none"),
        },
        topological_root=_topological_root(state, scenario),
        ethological_primitives=_ethological_block(
            state, scenario, u1c, u2c, u3c, latent_nodes, latent_edges,
            interception["warnings"],
        ),
        constrained_reality_smt=_smt_block(state, u1c, u2c, u3c),
        holographic_filter_Hu=_filter_block(
            state, scenario, u1c, u2c, u3c, tau_c, float(beta_kl), int(lens),
            latent_nodes,
        ),
        interception={
            **{
                key: value
                for key, value in interception.items()
                if key not in ("latent_nodes", "latent_edges")
            },
            # The full node/edge bodies already live in ethological_primitives;
            # the ledger keeps ids and counts so the summary can report them.
            "latent_node_count": len(latent_nodes),
            "latent_edge_count": len(latent_edges),
            "latent_node_ids": [str(n.get("id")) for n in latent_nodes],
        },
    )
    return packet.seal()


def verify_chain(tokens: Sequence[str]) -> dict:
    """Decode, validate and link-check an ordered chain of v2 packets."""
    packets: List[HolographicStateObject] = []
    issues: List[str] = []
    for index, token in enumerate(tokens):
        try:
            packet = HolographicStateObject.decode(token, verify=True)
        except Exception as exc:  # noqa: BLE001 - wire boundary
            issues.append(f"token[{index}]: {exc}")
            continue
        packets.append(packet)
        issues.extend(f"{packet.packet_id}: {msg}" for msg in packet.validate())
    links: List[dict] = []
    for previous, current in zip(packets, packets[1:]):
        ok = current.verify_chain_link(previous)
        links.append(
            {
                "from": previous.packet_id,
                "to": current.packet_id,
                "from_index": int(previous.chain_index),
                "to_index": int(current.chain_index),
                "ok": bool(ok),
            }
        )
        if not ok:
            issues.append(
                f"chain break between {previous.packet_id} and {current.packet_id}"
            )
    return {
        "ok": not issues,
        "count": len(packets),
        "packets": [packet.summary() for packet in packets],
        "links": links,
        "issues": issues,
    }


__all__ = [
    "DEFAULT_BETA_KL",
    "HolographicStateObject",
    "LENS_KEYS",
    "LENS_NAMES",
    "LENS_PROFILES",
    "LensProfile",
    "PROTOCOL",
    "VERSION",
    "WAVEFORMS",
    "apply_lens",
    "build_packet",
    "canonical_json",
    "dominant_of",
    "extract_keywords",
    "extract_percentages",
    "kl_divergence",
    "lens_bias",
    "node_octave_vector",
    "normalise_probs",
    "verify_chain",
]
