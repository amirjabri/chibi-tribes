"""End-to-end URP pipeline.

This module is deliberately dependency-free (NumPy only) and is the single
source of truth used by both the CLI demo and the HTTP server.  It mirrors the
mathematics embedded in ``frontend/index.html`` so the standalone dashboard and
the Python backend agree to numerical precision.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional

import numpy as np

from .basins import BASINS, BASIN_COUNT, SOLFEGGIO
from .consensus import (
    CONSENSUS_TARGET,
    build_barrier,
    proposal_points,
    solve as solve_consensus,
)
from .filter import PersonalHolographicFilter, ZOOM_LEVELS
from .harness import URPHarness, harness_backend
from .hso import (
    EthologicalParams,
    FractalDependencyGraph,
    HolographicStateObject,
    TopologicalRoot,
)
from .render import render_all, render_bindings
from ..safety import UnionBarrier

#: Softmax temperature shared with the dashboard.
TEMPERATURE = 0.09


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def priority_weights(u1: float, u2: float, u3: float) -> np.ndarray:
    """Map the three control parameters onto the eight basin logits.

    ``u1`` is Person A's autonomy/justice priority, ``u2`` Person B's
    harmony/mercy priority, and ``u3`` the coupling/trust level between them.
    """
    u1, u2, u3 = clamp01(u1), clamp01(u2), clamp01(u3)
    gap = abs(u1 - u2)
    return np.asarray(
        [
            0.35 + 1.30 * u1,
            0.35 + 1.30 * u2,
            0.30 + 0.70 * u3 + 0.55 * (1.0 - gap),
            0.30 + 1.10 * u3,
            0.55 + 0.60 * (1.0 - u3),
            0.40 + 0.70 * u2 + 0.25 * (1.0 - u1),
            0.35 + 0.65 * (1.0 - gap),
            0.45 + 1.10 * (1.0 - gap) + 0.45 * u3,
        ],
        dtype=np.float32,
    )


def basin_distribution(u1: float, u2: float, u3: float) -> np.ndarray:
    """Closed-form basin probability field (identity-adapter harness parity)."""
    weights = priority_weights(u1, u2, u3).astype(np.float64)
    norm = float(np.linalg.norm(weights)) or 1.0
    logits = (weights / norm) / TEMPERATURE
    logits -= logits.max()
    exp = np.exp(logits)
    return (exp / exp.sum()).astype(np.float32)


def phase_state(u1: float, u2: float, u3: float) -> dict:
    """Joint state, proposals, non-convex consensus geometry and CBF margin."""
    u1, u2, u3 = clamp01(u1), clamp01(u2), clamp01(u3)
    barrier = build_barrier(u3)
    proposal_a, proposal_b = proposal_points(u1, u2, u3)
    h_value = float(barrier.h((u1, u2)))
    linear_midpoint = (
        (proposal_a[0] + proposal_b[0]) / 2.0,
        (proposal_a[1] + proposal_b[1]) / 2.0,
    )
    target_safe = bool(barrier.h(CONSENSUS_TARGET) >= 0.0)
    return {
        "person_a_priority": u1,
        "person_b_priority": u2,
        "coupling": u3,
        "point": [u1, u2],
        "h_value": h_value,
        "margin": h_value,
        "safe": bool(h_value >= 0.0),
        "smt_status": "unsat" if h_value >= 0.0 else "sat",
        "convergence": float(1.0 - abs(u1 - u2)),
        "divergence": float(abs(u1 - u2)),
        "midpoint": [float((u1 + u2) / 2.0), float((u1 + u2) / 2.0)],
        "proposals": {
            "A": [round(float(v), 6) for v in proposal_a],
            "B": [round(float(v), 6) for v in proposal_b],
            "h_A": round(float(barrier.h(proposal_a)), 6),
            "h_B": round(float(barrier.h(proposal_b)), 6),
        },
        "consensus_target": [float(v) for v in CONSENSUS_TARGET],
        "linear_midpoint": [round(float(v), 6) for v in linear_midpoint],
        "h_linear_midpoint": round(float(barrier.h(linear_midpoint)), 6),
        "target_safe": target_safe,
        "lobes": [
            {
                "center": [float(v) for v in lobe.center],
                "radii": [float(v) for v in lobe.radii],
            }
            for lobe in barrier.lobes
        ],
    }


class URPPipeline:
    """Ties the harness, personal filter, HSO and CBF verifier together."""

    def __init__(
        self,
        d_model: int = 128,
        session: str = "urp-local",
        adapter_strength: float = 0.0,
        seed: int = 0xA17,
    ) -> None:
        self.d_model = int(d_model)
        self.session = session
        self.seed = int(seed)
        self.harness = URPHarness(
            d_model=self.d_model,
            temperature=TEMPERATURE,
            adapter_strength=adapter_strength,
            seed=self.seed,
        )
        self.anchors = self.harness.anchor_matrix
        self.filter = PersonalHolographicFilter(
            d_model=self.d_model,
            anchors=self.anchors,
            seed=self.seed,
            user_id=session,
        )
        self.previous_checksum = ""

    # -- construction ---------------------------------------------------
    def residual(self, u1: float, u2: float, u3: float) -> np.ndarray:
        """Embed the priority vector into the residual space of the harness."""
        return priority_weights(u1, u2, u3) @ self.anchors

    def barrier(self, u3: float) -> UnionBarrier:
        u3 = clamp01(u3)
        return build_barrier(u3)

    def _build_graph(self, probabilities: np.ndarray) -> FractalDependencyGraph:
        graph = FractalDependencyGraph()
        graph.add_node("dao", label="DÀO / MĪZĀN", basin=7, weight=1.0)
        for index, activation in enumerate(probabilities):
            if activation < 0.02:
                continue
            node_id = f"basin:{index}"
            graph.add_node(
                node_id,
                label=BASINS[index].name,
                basin=index,
                weight=float(activation),
                parent="dao",
            )
            for suffix2, share2 in (("formal", 0.6), ("affective", 0.4)):
                node2 = f"{node_id}:{suffix2}"
                graph.add_node(
                    node2,
                    label=f"{BASINS[index].name} · {suffix2}",
                    basin=index,
                    weight=float(activation * share2),
                    parent=node_id,
                )
                for suffix3, share3 in (("signal", 0.6), ("constraint", 0.4)):
                    node3 = f"{node2}:{suffix3}"
                    graph.add_node(
                        node3,
                        label=f"{BASINS[index].name} · {suffix2} · {suffix3}",
                        basin=index,
                        weight=float(activation * share2 * share3),
                        parent=node2,
                    )
                    graph.add_node(
                        f"{node3}:tensor",
                        label=f"{BASINS[index].name} · {suffix2} · {suffix3} · tensor",
                        basin=index,
                        weight=float(activation * share2 * share3),
                        parent=node3,
                    )
        return graph

    def _build_roots(
        self, probabilities: np.ndarray, u1: float, u2: float, u3: float
    ) -> List[TopologicalRoot]:
        roots: List[TopologicalRoot] = []
        for index, activation in enumerate(probabilities):
            if activation < 0.02:
                continue
            basin = BASINS[index]
            roots.append(
                TopologicalRoot(
                    root_id=f"root:{index}",
                    label=basin.name,
                    basin=index,
                    persistence=float(activation),
                    phase=basin.phase + 0.35 * math.sin(u1 + u2 + u3),
                    metadata={
                        "virtue": basin.virtue,
                        "chinese": basin.chinese,
                        "solfeggio_hz": basin.solfeggio_hz,
                    },
                )
            )
        return roots

    def _decorate_tree(
        self,
        node: dict,
        probabilities: np.ndarray,
        summary: dict,
        ethology: EthologicalParams,
        barrier_telemetry,
        residual_norm: float,
    ) -> dict:
        """Attach display/metrology fields to a recursive tree node."""
        if not node:
            return {}
        basin_index = int(node.get("basin", 0)) % BASIN_COUNT
        node["probability"] = round(float(probabilities[basin_index]), 6)
        node["carrier_hz"] = BASINS[basin_index].solfeggio_hz
        node["color"] = BASINS[basin_index].color
        if node.get("leaf"):
            node["metrics"] = {
                "residual_norm": round(float(residual_norm), 4),
                "entropy": round(float(summary["entropy"]), 4),
                "coherence": round(float(summary["coherence"]), 4),
                "carrier_hz": round(float(summary["resonance_hz"]), 2),
                "kappa": round(float(ethology.kappa), 4),
                "barrier_margin": round(float(barrier_telemetry.h_value), 4),
                "weight": round(float(node.get("weight", 0.0)), 6),
            }
        else:
            node["metrics"] = None
        node["children"] = [
            self._decorate_tree(
                child,
                probabilities,
                summary,
                ethology,
                barrier_telemetry,
                residual_norm,
            )
            for child in node.get("children", [])
        ]
        return node

    # -- evaluation -----------------------------------------------------
    def evaluate(
        self,
        u1: float,
        u2: float,
        u3: float,
        include_token: bool = False,
        level: Optional[str] = None,
    ) -> dict:
        """Run the full stack for a triple of control parameters."""
        u1, u2, u3 = clamp01(u1), clamp01(u2), clamp01(u3)
        residual = self.residual(u1, u2, u3)
        projection = self.harness.forward(residual)
        probabilities = np.asarray(
            projection.to_numpy().probabilities, dtype=np.float32
        ).reshape(BASIN_COUNT)
        summary = projection.summary()
        phase = phase_state(u1, u2, u3)
        consensus = solve_consensus(u1, u2, u3).to_dict()
        barrier = self.barrier(u3)
        point_telemetry = barrier.verify((u1, u2))
        box_telemetry = barrier.verify((u1, u2), box=[(0.0, 1.0), (0.0, 1.0)])
        safety = {
            "A": barrier.project(consensus["proposals"]["A"]).to_dict(),
            "B": barrier.project(consensus["proposals"]["B"]).to_dict(),
            "linear_midpoint": barrier.project(
                phase["linear_midpoint"], margin=0.0
            ).to_dict(),
        }
        kappa = clamp01(0.35 + 0.40 * u3 + 0.25 * phase["convergence"])
        resonance_hz = float(probabilities @ SOLFEGGIO)
        ethology = EthologicalParams(
            kappa=kappa,
            solfeggio_hz=resonance_hz,
            warmth=clamp01(0.35 + 0.55 * u3),
            gaze_lock=clamp01(0.30 + 0.60 * phase["convergence"]),
            prosody=clamp01(0.30 + 0.55 * u3 + 0.10 * u2),
            oxytocin=clamp01(0.25 + 0.70 * u3),
            caregiving_drive=clamp01(0.30 + 0.50 * u2 + 0.15 * u3),
            valence=float(np.clip(1.20 * (u2 - 0.5), -1.0, 1.0)),
            arousal=float(np.clip(0.20 + 0.75 * abs(u1 - u2) + 0.20 * u1, 0.0, 1.0)),
        )
        filtered = self.filter.apply_all(residual)
        graph = self._build_graph(probabilities)
        roots = self._build_roots(probabilities, u1, u2, u3)
        requested_level = (
            level if level in ZOOM_LEVELS else self.filter.current_level
        )
        consensus_ok = bool(
            consensus["converged"] and consensus["target_safe"]
        )
        risk_h = (
            consensus["consensus_h"]
            if consensus_ok
            else consensus["linear"]["min_h"]
        )
        render_source = (
            "consensus" if consensus_ok else "linear_compromise"
        )
        accent = BASINS[int(probabilities.argmax())].color
        render = render_bindings(
            ethology, risk_h, requested_level, render_source, accent
        )
        render_levels = render_all(ethology, risk_h, render_source)
        tree = self._decorate_tree(
            graph.nested_tree("dao"),
            probabilities,
            summary,
            ethology,
            point_telemetry,
            float(np.linalg.norm(residual)),
        )
        hso = HolographicStateObject(
            session=self.session,
            zoom_level=requested_level,
            basin_distribution=[float(p) for p in probabilities],
            roots=roots,
            graph=graph,
            ethology=ethology,
            barrier=point_telemetry,
            residuals={
                "residual_norm": float(np.linalg.norm(residual)),
                "coherence": float(summary["coherence"]),
                "entropy": float(summary["entropy"]),
                "u1": u1,
                "u2": u2,
                "u3": u3,
            },
            render=render,
            previous_hash=self.previous_checksum,
        ).seal()
        issues = hso.validate()
        if issues:
            raise RuntimeError(f"generated HSO failed validation: {issues}")
        self.previous_checksum = hso.checksum

        result = {
            "session": self.session,
            "backend": harness_backend(),
            "d_model": self.d_model,
            "inputs": {"u1": u1, "u2": u2, "u3": u3},
            "phase": phase,
            "projection": summary,
            "filter": {level: filtered[level].to_dict() for level in ZOOM_LEVELS},
            "ethology": ethology.signature(),
            "barrier": {
                "point": point_telemetry.to_dict(),
                "box": box_telemetry.to_dict(),
                "union": barrier.to_dict(),
                "lobes": phase["lobes"],
                "target": phase["consensus_target"],
            },
            "consensus": consensus,
            "safety": safety,
            "render": render,
            "render_all": render_levels,
            "tree": tree,
            "graph": graph.summary(),
            "hso": hso.summary(),
            "hso_token_length": None,
        }
        if include_token:
            token = hso.encode()
            result["hso_token"] = token
            result["hso_token_length"] = len(token)
        return result

    def encode_state(self, u1: float, u2: float, u3: float) -> str:
        """Return only the base64url HSO token for the given parameters."""
        return self.evaluate(u1, u2, u3, include_token=True)["hso_token"]


