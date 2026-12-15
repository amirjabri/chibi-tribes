"""Structural metrics for scenario causal graphs and latent hypergraphs.

The v2 stack treats each controversy as a directed, signed causal graph and the
LLM-excavated bridges as extra nodes/edges layered on top.  This module answers
the questions a systems analyst actually asks:

* how dense and reciprocal is the causal fabric?
* which nodes are structurally central (degree, harmonic closeness, betweenness,
  eigenvector centrality, PageRank)?
* which edges are bridges whose removal fragments the system?
* where are the feedback loops, and are they positive (amplifying) or negative
  (stabilising)?
* how much does a latent hypergraph change all of the above?

Everything is deterministic, NumPy-only, and safe for small graphs (the shipped
scenarios have six nodes and eight edges, so brute-force cycle enumeration is
both exact and fast).
"""

from __future__ import annotations

from itertools import combinations
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from .octave_topology import CausalEdge, Scenario, get_scenario

#: Longest simple cycle enumerated exactly (beyond this, counting explodes).
MAX_CYCLE_LENGTH = 4
#: Power-iteration tolerance for eigenvector centrality / PageRank.
POWER_TOL = 1e-12
MAX_POWER_ITERATIONS = 500


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------


def build_graph(
    scenario: Scenario,
    latent_nodes: Sequence[dict] = (),
    latent_edges: Sequence[dict] = (),
) -> Dict[str, object]:
    """Merge a canon scenario with optional latent nodes/edges into one graph."""
    nodes: List[str] = [node.id for node in scenario.nodes]
    labels: Dict[str, str] = {node.id: node.label for node in scenario.nodes}
    owners: Dict[str, str] = {node.id: node.owner for node in scenario.nodes}
    roles: Dict[str, str] = {node.id: node.role for node in scenario.nodes}
    basins: Dict[str, int] = {node.id: int(node.basin_index) for node in scenario.nodes}
    provenance: Dict[str, str] = {node.id: "canon" for node in scenario.nodes}
    edges: List[dict] = []

    for edge in scenario.edges:
        edges.append(
            {
                "id": edge.id,
                "source": edge.source,
                "target": edge.target,
                "polarity": float(edge.polarity),
                "kind": edge.kind,
                "gain": float(edge.gain),
                "transfer": edge.transfer,
                "lag_years": float(edge.lag_years),
                "provenance": "canon",
            }
        )

    for node in latent_nodes:
        node_id = str(node.get("id", ""))
        if not node_id or node_id in labels:
            continue
        nodes.append(node_id)
        labels[node_id] = str(node.get("label", node_id))
        owners[node_id] = str(node.get("owner", "SHARED"))
        roles[node_id] = str(node.get("role", "latent"))
        basins[node_id] = int(node.get("basin_index", 1) or 1)
        provenance[node_id] = str(node.get("provenance", "synthetic"))

    known = set(nodes)
    for edge in latent_edges:
        source = str(edge.get("source", ""))
        target = str(edge.get("target", ""))
        if source not in known or target not in known or source == target:
            continue
        edges.append(
            {
                "id": str(edge.get("id", f"{source}->{target}")),
                "source": source,
                "target": target,
                "polarity": float(edge.get("polarity", 1.0) or 0.0),
                "kind": str(edge.get("kind", "synergy")),
                "gain": float(edge.get("gain", 1.0) or 0.0),
                "transfer": str(edge.get("transfer", "linear")),
                "lag_years": float(edge.get("lag_years", 1.0) or 0.0),
                "provenance": str(edge.get("provenance", "synthetic")),
            }
        )

    adjacency: Dict[str, List[str]] = {node: [] for node in nodes}
    weights: Dict[Tuple[str, str], float] = {}
    for edge in edges:
        adjacency[edge["source"]].append(edge["target"])
        weights[(edge["source"], edge["target"])] = (
            weights.get((edge["source"], edge["target"]), 0.0)
            + edge["polarity"] * edge["gain"]
        )
    for node in adjacency:
        adjacency[node] = sorted(set(adjacency[node]))

    index = {node: i for i, node in enumerate(nodes)}
    matrix = np.zeros((len(nodes), len(nodes)), dtype=np.float64)
    for (source, target), weight in weights.items():
        matrix[index[source], index[target]] += weight

    return {
        "nodes": nodes,
        "labels": labels,
        "owners": owners,
        "roles": roles,
        "basins": basins,
        "provenance": provenance,
        "edges": edges,
        "adjacency": adjacency,
        "weights": weights,
        "matrix": matrix,
        "index": index,
    }


# ---------------------------------------------------------------------------
# Basic topology
# ---------------------------------------------------------------------------


def degree_stats(graph: Dict[str, object]) -> dict:
    """In/out degree per node, density and hub ranking."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    out_degree = {node: len(adjacency[node]) for node in nodes}
    in_degree = {node: 0 for node in nodes}
    for node in nodes:
        for target in adjacency[node]:
            in_degree[target] += 1
    total = sum(out_degree.values())
    count = len(nodes)
    hubs = sorted(nodes, key=lambda n: out_degree[n] + in_degree[n], reverse=True)[:5]
    return {
        "out": out_degree,
        "in": in_degree,
        "total_edges": total,
        "average_out_degree": round(total / count, 4) if count else 0.0,
        "max_out_degree": max(out_degree.values()) if nodes else 0,
        "hubs": hubs,
        "density": round(total / (count * (count - 1)), 6) if count > 1 else 0.0,
    }


def reciprocal_pairs(graph: Dict[str, object]) -> List[List[str]]:
    """Pairs of nodes connected in both directions."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    seen: Set[Tuple[str, str]] = set()
    pairs: List[List[str]] = []
    for source, targets in adjacency.items():
        for target in targets:
            key = (min(source, target), max(source, target))
            if key in seen:
                continue
            if source in adjacency.get(target, []) and source != target:
                seen.add(key)
                pairs.append([key[0], key[1]])
    return pairs


def find_cycles(
    graph: Dict[str, object], max_length: int = MAX_CYCLE_LENGTH
) -> List[List[str]]:
    """All simple directed cycles up to ``max_length`` (start node canonical)."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    cycles: List[List[str]] = []
    for start in nodes:
        stack: List[Tuple[str, List[str]]] = [(start, [start])]
        while stack:
            node, path = stack.pop()
            for nxt in adjacency.get(node, []):
                if nxt == start and len(path) >= 2:
                    cycles.append(path[:])
                elif (
                    nxt not in path
                    and len(path) < max_length
                    and nxt > start  # canonical rotation: start is the minimum id
                ):
                    stack.append((nxt, path + [nxt]))
    return cycles


def feedback_loops(
    graph: Dict[str, object], cycles: Sequence[Sequence[str]]
) -> List[dict]:
    """Classify each cycle as positive (amplifying) or negative (damping)."""
    polarity: Dict[Tuple[str, str], float] = {}
    for edge in graph["edges"]:  # type: ignore[union-attr]
        polarity[(edge["source"], edge["target"])] = float(edge["polarity"])
    loops: List[dict] = []
    for cycle in cycles:
        product = 1.0
        chain: List[str] = []
        for i, node in enumerate(cycle):
            nxt = cycle[(i + 1) % len(cycle)]
            product *= polarity.get((node, nxt), 0.0)
            chain.append(f"{node}->{nxt}")
        loops.append(
            {
                "path": list(cycle),
                "length": len(cycle),
                "edges": chain,
                "polarity_product": round(product, 6),
                "sign": (
                    "positive"
                    if product > 0
                    else "negative"
                    if product < 0
                    else "neutral"
                ),
            }
        )
    return loops


def strongly_connected_components(graph: Dict[str, object]) -> List[List[str]]:
    """Kosaraju SCCs on the directed adjacency."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    reverse: Dict[str, List[str]] = {node: [] for node in nodes}
    for source, targets in adjacency.items():
        for target in targets:
            reverse.setdefault(target, []).append(source)

    visited: Set[str] = set()
    order: List[str] = []

    def dfs(node: str) -> None:
        stack: List[Tuple[str, bool]] = [(node, False)]
        while stack:
            current, processed = stack.pop()
            if processed:
                order.append(current)
                continue
            if current in visited:
                continue
            visited.add(current)
            stack.append((current, True))
            for nxt in adjacency.get(current, []):
                if nxt not in visited:
                    stack.append((nxt, False))

    for node in nodes:
        if node not in visited:
            dfs(node)

    assigned: Set[str] = set()
    components: List[List[str]] = []

    def collect(node: str, bucket: List[str]) -> None:
        stack = [node]
        while stack:
            current = stack.pop()
            if current in assigned:
                continue
            assigned.add(current)
            bucket.append(current)
            for nxt in reverse.get(current, []):
                if nxt not in assigned:
                    stack.append(nxt)

    for node in reversed(order):
        if node not in assigned:
            bucket: List[str] = []
            collect(node, bucket)
            components.append(sorted(bucket))
    return components


def weakly_connected_components(graph: Dict[str, object]) -> List[List[str]]:
    """Connected components of the undirected projection.

    A directed acyclic graph has one SCC per node, which is easy to misread as
    "the system is fragmented".  Weak components are the honest coupling count.
    """
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    neighbours: Dict[str, Set[str]] = {node: set() for node in nodes}
    for source, targets in adjacency.items():
        for target in targets:
            neighbours.setdefault(source, set()).add(target)
            neighbours.setdefault(target, set()).add(source)
    seen: Set[str] = set()
    components: List[List[str]] = []
    for node in nodes:
        if node in seen:
            continue
        stack = [node]
        bucket: List[str] = []
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            bucket.append(current)
            stack.extend(sorted(neighbours.get(current, set()) - seen))
        components.append(sorted(bucket))
    return components


def bridges(graph: Dict[str, object]) -> List[dict]:
    """Edges whose removal disconnects their weak component."""
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    weak: Dict[str, Set[str]] = {node: set() for node in nodes}
    for source, targets in adjacency.items():
        for target in targets:
            weak.setdefault(source, set()).add(target)
            weak.setdefault(target, set()).add(source)
    found: List[dict] = []
    for edge in graph["edges"]:  # type: ignore[union-attr]
        source, target = edge["source"], edge["target"]
        queue = [source]
        seen = {source}
        reached = False
        while queue:
            current = queue.pop(0)
            for nxt in weak.get(current, set()):
                if current == source and nxt == target:
                    continue
                if current == target and nxt == source:
                    continue
                if nxt in seen:
                    continue
                seen.add(nxt)
                if nxt == target:
                    reached = True
                    break
                queue.append(nxt)
            if reached:
                break
        if not reached:
            found.append(
                {
                    "id": edge["id"],
                    "source": source,
                    "target": target,
                    "kind": edge["kind"],
                    "provenance": edge["provenance"],
                }
            )
    return found


# ---------------------------------------------------------------------------
# Centrality
# ---------------------------------------------------------------------------


def betweenness(graph: Dict[str, object]) -> Dict[str, float]:
    """Brandes betweenness centrality on the unweighted directed graph."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    scores = {node: 0.0 for node in nodes}
    for source in nodes:
        stack: List[str] = []
        predecessors: Dict[str, List[str]] = {node: [] for node in nodes}
        sigma = {node: 0.0 for node in nodes}
        sigma[source] = 1.0
        distance = {node: -1 for node in nodes}
        distance[source] = 0
        queue = [source]
        while queue:
            current = queue.pop(0)
            stack.append(current)
            for nxt in adjacency.get(current, []):
                if distance[nxt] < 0:
                    queue.append(nxt)
                    distance[nxt] = distance[current] + 1
                if distance[nxt] == distance[current] + 1:
                    sigma[nxt] += sigma[current]
                    predecessors[nxt].append(current)
        delta = {node: 0.0 for node in nodes}
        while stack:
            current = stack.pop()
            for previous in predecessors[current]:
                if sigma[current] > 0:
                    delta[previous] += (sigma[previous] / sigma[current]) * (
                        1.0 + delta[current]
                    )
            if current != source:
                scores[current] += delta[current]
    scale = 1.0 / ((len(nodes) - 1) * (len(nodes) - 2)) if len(nodes) > 2 else 1.0
    return {node: round(scores[node] * scale, 6) for node in nodes}


def harmonic_closeness(graph: Dict[str, object]) -> Dict[str, float]:
    """Harmonic closeness (robust to unreachable nodes)."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    scores: Dict[str, float] = {}
    for source in nodes:
        distance = {source: 0}
        queue = [source]
        while queue:
            current = queue.pop(0)
            for nxt in adjacency.get(current, []):
                if nxt not in distance:
                    distance[nxt] = distance[current] + 1
                    queue.append(nxt)
        total = sum(1.0 / d for node, d in distance.items() if d > 0)
        denominator = max(1, len(nodes) - 1)
        scores[source] = round(total / denominator, 6)
    return scores


def pagerank(
    graph: Dict[str, object],
    damping: float = 0.85,
    iterations: int = MAX_POWER_ITERATIONS,
) -> Dict[str, float]:
    """Power-iteration PageRank on the directed adjacency."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    count = len(nodes)
    if count == 0:
        return {}
    rank = {node: 1.0 / count for node in nodes}
    for _ in range(iterations):
        new = {node: (1.0 - damping) / count for node in nodes}
        dangling = sum(rank[node] for node in nodes if not adjacency.get(node))
        for node in nodes:
            targets = adjacency.get(node, [])
            if targets:
                share = damping * rank[node] / len(targets)
                for target in targets:
                    new[target] += share
        if dangling:
            share = damping * dangling / count
            for node in nodes:
                new[node] += share
        difference = sum(abs(new[node] - rank[node]) for node in nodes)
        rank = new
        if difference < POWER_TOL:
            break
    total = sum(rank.values()) or 1.0
    return {node: round(value / total, 6) for node, value in rank.items()}


def eigenvector_centrality(graph: Dict[str, object]) -> Dict[str, float]:
    """Power iteration on the absolute adjacency matrix."""
    matrix = np.abs(np.asarray(graph["matrix"], dtype=np.float64))  # type: ignore[arg-type]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    count = len(nodes)
    if count == 0:
        return {}
    vector = np.ones(count, dtype=np.float64) / np.sqrt(count)
    for _ in range(MAX_POWER_ITERATIONS):
        updated = matrix.T @ vector
        norm = float(np.linalg.norm(updated))
        if norm < 1e-15:
            vector = np.ones(count, dtype=np.float64) / np.sqrt(count)
            break
        updated = updated / norm
        if float(np.linalg.norm(updated - vector)) < POWER_TOL:
            vector = updated
            break
        vector = updated
    total = float(np.sum(np.abs(vector))) or 1.0
    return {
        node: round(float(abs(vector[i])) / total, 6)
        for i, node in enumerate(nodes)
    }


def centrality_report(graph: Dict[str, object]) -> dict:
    """All centrality measures plus a combined ranking."""
    degree = degree_stats(graph)
    measures = {
        "degree": {
            node: degree["in"][node] + degree["out"][node] for node in degree["out"]
        },
        "betweenness": betweenness(graph),
        "harmonic_closeness": harmonic_closeness(graph),
        "pagerank": pagerank(graph),
        "eigenvector": eigenvector_centrality(graph),
    }
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    combined: Dict[str, float] = {node: 0.0 for node in nodes}
    for scores in measures.values():
        peak = max(scores.values()) if scores else 0.0
        for node in nodes:
            combined[node] += (scores.get(node, 0.0) / peak) if peak > 0 else 0.0
    combined = {
        node: round(value / len(measures), 6) for node, value in combined.items()
    }
    ranking = sorted(nodes, key=lambda n: combined[n], reverse=True)
    return {
        "measures": measures,
        "combined": combined,
        "ranking": ranking,
        "top_node": ranking[0] if ranking else None,
    }


# ---------------------------------------------------------------------------
# Clustering and spectra
# ---------------------------------------------------------------------------


def clustering(graph: Dict[str, object]) -> dict:
    """Undirected-projection clustering coefficient per node and globally."""
    adjacency: Dict[str, List[str]] = graph["adjacency"]  # type: ignore[assignment]
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    neighbours: Dict[str, Set[str]] = {node: set() for node in nodes}
    for source, targets in adjacency.items():
        for target in targets:
            if source == target:
                continue
            neighbours[source].add(target)
            neighbours[target].add(source)
    per_node: Dict[str, float] = {}
    for node in nodes:
        ring = neighbours[node]
        degree = len(ring)
        if degree < 2:
            per_node[node] = 0.0
            continue
        links = 0
        for a, b in combinations(sorted(ring), 2):
            if b in neighbours.get(a, set()):
                links += 1
        per_node[node] = round(2.0 * links / (degree * (degree - 1)), 6)
    average = sum(per_node.values()) / len(per_node) if per_node else 0.0
    return {
        "per_node": per_node,
        "average": round(average, 6),
        "transitivity_edges": sum(
            1
            for edge in graph["edges"]  # type: ignore[union-attr]
            if edge["source"] in neighbours.get(edge["target"], set())
        ),
    }


def spectral_metrics(graph: Dict[str, object]) -> dict:
    """Eigen-spectrum of the signed adjacency and symmetrised Laplacian."""
    matrix = np.asarray(graph["matrix"], dtype=np.float64)  # type: ignore[arg-type]
    if matrix.size == 0:
        return {
            "spectral_radius": 0.0,
            "algebraic_connectivity": None,
            "positive_modes": 0,
            "negative_modes": 0,
            "zero_modes": 0,
            "dominant_eigenvalue": None,
        }
    values = np.linalg.eigvals(matrix)
    magnitudes = np.abs(values)
    index = int(np.argmax(magnitudes))
    symmetric = (matrix + matrix.T) / 2.0
    degrees = np.sum(np.abs(symmetric), axis=1)
    laplacian = np.diag(degrees) - symmetric
    laplacian_values = np.sort(np.linalg.eigvalsh(laplacian))
    algebraic = (
        float(laplacian_values[1])
        if laplacian_values.size > 1 and laplacian_values[1] > 1e-9
        else None
    )
    sorted_magnitudes = sorted(magnitudes)
    return {
        "spectral_radius": round(float(magnitudes[index]), 6),
        "spectral_gap": (
            round(float(sorted_magnitudes[-1] - sorted_magnitudes[-2]), 6)
            if magnitudes.size > 1
            else None
        ),
        "algebraic_connectivity": None if algebraic is None else round(algebraic, 6),
        "positive_modes": int(np.sum(values.real > 1e-9)),
        "negative_modes": int(np.sum(values.real < -1e-9)),
        "zero_modes": int(np.sum(np.abs(values.real) <= 1e-9)),
        "dominant_eigenvalue": {
            "real": round(float(values[index].real), 6),
            "imag": round(float(values[index].imag), 6),
        },
    }


# ---------------------------------------------------------------------------
# Scenario-level aggregation
# ---------------------------------------------------------------------------


def scenario_metrics(
    scenario: Scenario,
    latent_nodes: Sequence[dict] = (),
    latent_edges: Sequence[dict] = (),
) -> dict:
    """Complete structural report for one scenario (optionally + latent layer)."""
    graph = build_graph(scenario, latent_nodes, latent_edges)
    degree = degree_stats(graph)
    centrality = centrality_report(graph)
    clusters = clustering(graph)
    spectrum = spectral_metrics(graph)
    cycles = find_cycles(graph)
    loops = feedback_loops(graph, cycles)
    components = strongly_connected_components(graph)
    weak = weakly_connected_components(graph)
    bridge_list = bridges(graph)
    reciprocal = reciprocal_pairs(graph)
    nodes: List[str] = graph["nodes"]  # type: ignore[assignment]
    edges: List[dict] = graph["edges"]  # type: ignore[assignment]
    provenance: Dict[str, str] = graph["provenance"]  # type: ignore[assignment]
    latent_count = sum(1 for node in nodes if provenance.get(node) != "canon")
    return {
        "scenario": scenario.key,
        "title": scenario.title,
        "nodes": len(nodes),
        "edges": len(edges),
        "latent_nodes": latent_count,
        "degree": degree,
        "density": degree["density"],
        "reciprocity": round(len(reciprocal) / len(edges), 6) if edges else 0.0,
        "reciprocal_pairs": reciprocal,
        "centrality": centrality,
        "clustering": clusters,
        "spectrum": spectrum,
        "cycles": loops,
        "cycle_count": len(loops),
        "positive_loops": sum(1 for loop in loops if loop["sign"] == "positive"),
        "negative_loops": sum(1 for loop in loops if loop["sign"] == "negative"),
        "sccs": components,
        "scc_count": len(components),
        "is_acyclic": len(components) == len(nodes),
        "weak_components": weak,
        "weak_component_count": len(weak),
        "largest_weak_component": max((len(c) for c in weak), default=0),
        "bridges": bridge_list,
        "bridge_count": len(bridge_list),
        "hubs": degree["hubs"],
        "top_central_node": centrality["top_node"],
        "provenance": {
            "canon": sum(1 for value in provenance.values() if value == "canon"),
            "latent": latent_count,
        },
    }


def compare_scenarios(
    scenario_a: Scenario,
    scenario_b: Scenario,
    latent_nodes_a: Sequence[dict] = (),
    latent_edges_a: Sequence[dict] = (),
) -> dict:
    """Structural delta between two scenarios, matched by node id.

    This is an honest *id-matched* comparison, not a graph isomorphism (which is
    NP-hard and unstable on labelled graphs): shared ids are compared directly
    and unmatched ids are reported as edit cost.
    """
    report_a = scenario_metrics(scenario_a, latent_nodes_a, latent_edges_a)
    report_b = scenario_metrics(scenario_b)
    graph_a = build_graph(scenario_a, latent_nodes_a, latent_edges_a)
    graph_b = build_graph(scenario_b)
    edges_a = {(e["source"], e["target"]) for e in graph_a["edges"]}  # type: ignore[union-attr]
    edges_b = {(e["source"], e["target"]) for e in graph_b["edges"]}  # type: ignore[union-attr]
    nodes_a = set(graph_a["nodes"])  # type: ignore[arg-type]
    nodes_b = set(graph_b["nodes"])  # type: ignore[arg-type]
    shared_edges = edges_a & edges_b
    union_edges = edges_a | edges_b
    return {
        "a": scenario_a.key,
        "b": scenario_b.key,
        "nodes": {
            "a": len(nodes_a),
            "b": len(nodes_b),
            "shared": len(nodes_a & nodes_b),
            "unmatched": sorted(nodes_a ^ nodes_b),
        },
        "edges": {
            "a": len(edges_a),
            "b": len(edges_b),
            "shared": len(shared_edges),
            "jaccard": round(len(shared_edges) / len(union_edges), 6)
            if union_edges
            else 0.0,
            "edit_cost": len(edges_a ^ edges_b),
        },
        "density": {
            "a": report_a["density"],
            "b": report_b["density"],
            "delta": round(report_a["density"] - report_b["density"], 6),
        },
        "spectral_radius": {
            "a": report_a["spectrum"]["spectral_radius"],
            "b": report_b["spectrum"]["spectral_radius"],
            "delta": round(
                report_a["spectrum"]["spectral_radius"]
                - report_b["spectrum"]["spectral_radius"],
                6,
            ),
        },
        "cycle_count": {
            "a": report_a["cycle_count"],
            "b": report_b["cycle_count"],
            "delta": report_a["cycle_count"] - report_b["cycle_count"],
        },
        "bridge_count": {
            "a": report_a["bridge_count"],
            "b": report_b["bridge_count"],
            "delta": report_a["bridge_count"] - report_b["bridge_count"],
        },
        "top_central_node": {
            "a": report_a["top_central_node"],
            "b": report_b["top_central_node"],
        },
    }


def latent_contribution(
    scenario: Scenario,
    latent_nodes: Sequence[dict] = (),
    latent_edges: Sequence[dict] = (),
) -> dict:
    """How much does the excavated latent layer change the structure?"""
    base = scenario_metrics(scenario)
    augmented = scenario_metrics(scenario, latent_nodes, latent_edges)
    base_combined = base["centrality"]["combined"]
    return {
        "scenario": scenario.key,
        "latent_nodes": augmented["latent_nodes"],
        "nodes_added": augmented["nodes"] - base["nodes"],
        "edges_added": augmented["edges"] - base["edges"],
        "density_delta": round(augmented["density"] - base["density"], 6),
        "cycle_delta": augmented["cycle_count"] - base["cycle_count"],
        "bridge_delta": augmented["bridge_count"] - base["bridge_count"],
        "spectral_radius_delta": round(
            augmented["spectrum"]["spectral_radius"]
            - base["spectrum"]["spectral_radius"],
            6,
        ),
        "base_top_node": base["top_central_node"],
        "new_top_node": augmented["top_central_node"],
        "latent_centrality": {
            node: value
            for node, value in augmented["centrality"]["combined"].items()
            if node not in base_combined
        },
    }


def demo() -> dict:
    """Self-test used by ``python -m backend.graph_metrics``."""
    scenario = get_scenario("watershed")
    report = scenario_metrics(scenario)
    return {
        "scenario": report["scenario"],
        "nodes": report["nodes"],
        "edges": report["edges"],
        "density": report["density"],
        "cycle_count": report["cycle_count"],
        "positive_loops": report["positive_loops"],
        "negative_loops": report["negative_loops"],
        "bridge_count": report["bridge_count"],
        "spectral_radius": report["spectrum"]["spectral_radius"],
        "top_central_node": report["top_central_node"],
    }


__all__ = [
    "MAX_CYCLE_LENGTH",
    "betweenness",
    "bridges",
    "build_graph",
    "centrality_report",
    "clustering",
    "compare_scenarios",
    "degree_stats",
    "demo",
    "eigenvector_centrality",
    "feedback_loops",
    "find_cycles",
    "harmonic_closeness",
    "latent_contribution",
    "pagerank",
    "reciprocal_pairs",
    "scenario_metrics",
    "spectral_metrics",
    "strongly_connected_components",
    "weakly_connected_components",
]


if __name__ == "__main__":
    import json

    print(json.dumps(demo(), indent=2))
