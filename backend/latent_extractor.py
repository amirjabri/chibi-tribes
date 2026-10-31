"""Latent hypergraph extractor: deterministic local path + optional OpenRouter.

Two implementations satisfy the same contract, and both return a fully
validated :class:`backend.schemas.HypergraphModel`:

``synthetic``
    Deterministic, offline, seeded by FNV-1a over the scenario key and both
    participant texts.  It always succeeds, so the dashboard never depends on a
    network call.  Provenance is ``synthetic``.
``openrouter``
    Sends one constrained JSON request to an OpenRouter chat model.  The reply
    is parsed and validated against the same schema; any malformed response,
    timeout or API error raises :class:`ExtractionError` and the caller falls
    back to the synthetic path.  Provenance is ``probed``: these are language
    model propositions, *not* measured attention weights or residual features.

Results are cached on disk under ``.urp_cache/hypergraph`` keyed by a SHA-256 of
(scenario, texts, source, model, max_bridges).  No API key is ever written to
disk, and the cache stores only validated hypergraphs.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from .octave_topology import Scenario, get_scenario
from .schemas import (
    CausalLinkModel,
    HypergraphModel,
    LatentNodeModel,
)
from .state_engine import fnv1a

#: Root of the on-disk cache (git-ignored).
ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / ".urp_cache" / "hypergraph"
#: Default OpenRouter model; override with ``URP_OPENROUTER_MODEL``.
DEFAULT_MODEL = "deepseek/deepseek-chat"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
REQUEST_TIMEOUT = 45.0
_SLUG_RE = re.compile(r"[^a-z0-9]+")


class ExtractionError(RuntimeError):
    """Raised when the OpenRouter path cannot produce a valid hypergraph."""


@dataclass
class ExtractionResult:
    """A validated hypergraph plus provenance/latency metadata."""

    hypergraph: HypergraphModel
    source: str
    cached: bool = False
    latency_ms: float = 0.0
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "hypergraph": self.hypergraph.model_dump(),
            "source": self.source,
            "cached": self.cached,
            "latency_ms": round(float(self.latency_ms), 3),
            "warnings": list(self.warnings),
        }


def openrouter_model() -> str:
    return os.environ.get("URP_OPENROUTER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def openrouter_available() -> bool:
    return bool(os.environ.get("OPENROUTER_API_KEY", "").strip())


def cache_key(
    scenario_key: str, text_a: str, text_b: str, source: str, max_bridges: int
) -> str:
    payload = "\u241f".join(
        [
            scenario_key,
            source,
            str(int(max_bridges)),
            openrouter_model() if source in ("auto", "openrouter") else "synthetic",
            text_a or "",
            text_b or "",
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _slug(text: str, fallback: str = "bridge") -> str:
    slug = _SLUG_RE.sub("_", str(text).casefold()).strip("_")
    if not slug:
        slug = fallback
    if not slug[0].isalnum():
        slug = f"x_{slug}"
    return slug[:40]


def _unique(base: str, used: set) -> str:
    candidate = base
    index = 2
    while candidate in used:
        candidate = f"{base}_{index}"
        index += 1
    used.add(candidate)
    return candidate


def _octave_vector(basin_index: int, spread: float, seed: int) -> List[float]:
    """Smooth 8-vector peaked at ``basin_index`` with deterministic leakage."""
    values = [0.02] * 8
    index = (int(basin_index) - 1) % 8
    values[index] = 0.55
    for offset in range(8):
        distance = abs(offset - index)
        distance = min(distance, 8 - distance)
        jitter = 1.0 + 0.25 * (((seed >> (offset % 16)) & 0xFF) / 255.0)
        values[offset] += spread * jitter * (0.45 ** distance)
    total = sum(values) or 1.0
    return [round(v / total, 6) for v in values]


_CUE_STOPWORDS = frozenset(
    "flux limit index rate front shock water holding constant threshold "
    "coefficient target factor depth yield capacity".split()
)


def _cue_tokens(text: str) -> List[str]:
    tokens = re.split(r"[^a-z0-9]+", str(text).casefold())
    return [t for t in tokens if len(t) >= 5 and t not in _CUE_STOPWORDS]


def _spoken_node(node: Any) -> LatentNodeModel:
    capacity = float(node.capacity)
    return LatentNodeModel(
        id=node.id,
        label=node.label,
        owner=node.owner,
        role=node.role,
        basin_index=int(node.basin_index),
        octave_vector=_octave_vector(
            node.basin_index, 0.20 + 0.25 * (capacity / 100.0), fnv1a(node.id)
        ),
        uncertainty=0.05,
        capacity=capacity,
        equation=node.equation,
        cue=node.description,
        provenance="canon",
    )


def _latent_node(
    label: str,
    cue: str,
    basin_index: int,
    uncertainty: float,
    seed: int,
    used: set,
) -> LatentNodeModel:
    node_id = _unique(_slug(label, "latent_bridge"), used)
    return LatentNodeModel(
        id=node_id,
        label=label,
        owner="SHARED",
        role="latent",
        basin_index=int(basin_index),
        octave_vector=_octave_vector(basin_index, 0.30, seed),
        uncertainty=round(float(uncertainty), 4),
        capacity=round(max(10.0, 70.0 - 40.0 * uncertainty), 2),
        equation=cue,
        cue=cue,
        provenance="synthetic",
    )


def _provenance_summary(nodes: Sequence[Any], links: Sequence[Any]) -> Dict[str, int]:
    counts = {"canon": 0, "synthetic": 0, "probed": 0, "sae": 0}
    for item in list(nodes) + list(links):
        provenance = str(getattr(item, "provenance", "synthetic"))
        counts[provenance if provenance in counts else "synthetic"] += 1
    return counts


def _basin_distance(a: int, b: int) -> int:
    distance = abs(int(a) - int(b)) % 8
    return min(distance, 8 - distance)


def synthetic_hypergraph(
    scenario_key: str = "watershed",
    text_a: str = "",
    text_b: str = "",
    max_bridges: int = 6,
) -> HypergraphModel:
    """Deterministic offline hypergraph; always schema-valid."""
    scenario = get_scenario(scenario_key)
    combined = f"{text_a}\n{text_b}".casefold()
    seed = fnv1a("\u241f".join([scenario.key, text_a or "", text_b or ""]))
    used = {node.id for node in scenario.nodes}
    spoken = [_spoken_node(node) for node in scenario.nodes]

    matched: List[Tuple[str, str, int]] = []
    fallback: List[Tuple[str, str, int]] = []
    for label, cue, basin in scenario.latent_lexicon:
        haystack = [label.casefold(), cue.casefold(), *_cue_tokens(label), *_cue_tokens(cue)]
        hit = any(token in combined for token in haystack if token)
        (matched if hit else fallback).append((label, cue, int(basin)))

    ordered = matched + fallback
    limit = max(1, min(int(max_bridges), len(ordered)))
    latent_nodes: List[LatentNodeModel] = []
    for index, (label, cue, basin) in enumerate(ordered[:limit]):
        uncertainty = (0.30 + 0.06 * index) if index < len(matched) else (0.62 + 0.05 * index)
        latent_nodes.append(
            _latent_node(
                label, cue, basin, min(0.95, uncertainty),
                seed ^ ((index + 1) * 0x9E3779B1), used,
            )
        )

    links: List[CausalLinkModel] = []
    for index, latent in enumerate(latent_nodes):
        ranked = sorted(spoken, key=lambda node: _basin_distance(node.basin_index, latent.basin_index))
        for target in ranked[:2]:
            links.append(
                CausalLinkModel(
                    source=target.id,
                    target=latent.id,
                    kind="synergy",
                    polarity=round(min(0.95, 0.45 + 0.05 * index), 3),
                    transfer="logarithmic",
                    lag_years=1.5,
                    gain=1.0,
                    provenance="synthetic",
                )
            )
            links.append(
                CausalLinkModel(
                    source=latent.id,
                    target=target.id,
                    kind="flow",
                    polarity=0.30,
                    transfer="linear",
                    lag_years=2.0,
                    gain=0.8,
                    provenance="synthetic",
                )
            )
    for first, second in zip(latent_nodes, latent_nodes[1:]):
        links.append(
            CausalLinkModel(
                source=first.id,
                target=second.id,
                kind="synergy",
                polarity=0.5,
                transfer="logarithmic",
                lag_years=1.0,
                gain=1.0,
                provenance="synthetic",
            )
        )

    warnings: List[str] = []
    if not matched:
        warnings.append(
            "no latent cue matched the participant text; fallback bridges used"
        )
    nodes = spoken + latent_nodes
    return HypergraphModel(
        scenario=scenario.key,
        title=scenario.title,
        nodes=nodes,
        links=links,
        provenance_summary=_provenance_summary(nodes, links),
        warnings=warnings,
        source="synthetic",
        cache_key="",
        latency_ms=0.0,
        participants={"A": text_a or "", "B": text_b or ""},
    )


_SYSTEM_PROMPT = (
    "You are the latent-bridge extractor of the URP cybernetic harness. "
    "Return ONLY one JSON object with keys: scenario, title, nodes, links, warnings. "
    "nodes must contain the six spoken ids (storm, concrete, bioswale, marsh, roots, city) "
    "with provenance 'canon', plus 1-6 latent bridge nodes with role 'latent' and "
    "provenance 'probed'. Every node needs id (lowercase [a-z0-9_-]), label, owner "
    "(A|B|SHARED), role, basin_index (1..8), octave_vector (exactly 8 non-negative "
    "floats), uncertainty (0..1), capacity (0..100), equation, cue. "
    "links are directed objects {source,target,kind,polarity,lag_years,transfer,"
    "threshold,gain,provenance} whose endpoints are node ids; 'tipping' requires a "
    "threshold. Prefer routing latent bridges to basin 3 (Al-Wahy) or 8 (Al-Ma'ad). "
    "No markdown, no commentary, JSON only."
)


def _build_prompt(scenario: Scenario, text_a: str, text_b: str, max_bridges: int) -> str:
    lines = [
        f"Scenario: {scenario.key} - {scenario.title}",
        f"Participants: A={scenario.participant_a}; B={scenario.participant_b}",
        "Spoken nodes (id | role | owner | basin | equation):",
    ]
    for node in scenario.nodes:
        lines.append(
            f"- {node.id} | {node.role} | {node.owner} | {node.basin_index} | {node.equation}"
        )
    lines.append("Latent lexicon (label | cue | basin):")
    for label, cue, basin in scenario.latent_lexicon:
        lines.append(f"- {label} | {cue} | {basin}")
    lines.append(f"Excavate at most {int(max_bridges)} latent bridge nodes.")
    lines.append("Participant A text:\n" + (text_a or "(empty)")[:4000])
    lines.append("Participant B text:\n" + (text_b or "(empty)")[:4000])
    return "\n".join(lines)


def _parse_json_object(content: str) -> dict:
    text = str(content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _sanitize_llm_hypergraph(
    raw: dict, scenario: Scenario, key: str, latency_ms: float
) -> HypergraphModel:
    """Coerce an LLM reply into the strict schema or raise ExtractionError."""
    warnings: List[str] = []
    nodes: List[LatentNodeModel] = []
    used: set = set()
    spoken_by_id = {node.id: node for node in scenario.nodes}
    for item in list(raw.get("nodes") or []):
        if not isinstance(item, dict):
            continue
        spoken = spoken_by_id.get(str(item.get("id", "")).strip().lower())
        if spoken is not None:
            if spoken.id not in used:
                nodes.append(_spoken_node(spoken))
                used.add(spoken.id)
            continue
        label = str(item.get("label") or item.get("id") or "latent bridge")
        basin = int(item.get("basin_index", 3) or 3)
        basin = 1 if basin < 1 else 8 if basin > 8 else basin
        uncertainty = min(0.95, max(0.05, float(item.get("uncertainty", 0.5) or 0.5)))
        try:
            probed = _latent_node(
                label,
                str(item.get("cue") or item.get("equation") or label),
                basin,
                uncertainty,
                fnv1a(label),
                used,
            )
            nodes.append(probed.model_copy(update={"provenance": "probed"}))
        except Exception as exc:  # noqa: BLE001 - hostile model output
            warnings.append(f"dropped node {label!r}: {exc}")
    for node in scenario.nodes:
        if node.id not in used:
            nodes.append(_spoken_node(node))
            used.add(node.id)

    links: List[CausalLinkModel] = []
    for item in list(raw.get("links") or []):
        if not isinstance(item, dict):
            continue
        source = str(item.get("source", "")).strip()
        target = str(item.get("target", "")).strip()
        if source not in used or target not in used or source == target:
            warnings.append(f"dropped link with unknown endpoint: {source}->{target}")
            continue
        transfer = str(item.get("transfer", "linear"))
        if transfer not in ("linear", "logarithmic", "tipping"):
            transfer = "linear"
        threshold = item.get("threshold")
        if transfer == "tipping" and threshold is None:
            threshold = 55.0
        kind = item.get("kind")
        if kind not in ("synergy", "conflict", "flow"):
            kind = "synergy"
        try:
            links.append(
                CausalLinkModel(
                    source=source,
                    target=target,
                    kind=kind,
                    polarity=max(-1.0, min(1.0, float(item.get("polarity", 0.5) or 0.0))),
                    lag_years=max(0.0, min(25.0, float(item.get("lag_years", 1.0) or 0.0))),
                    transfer=transfer,
                    threshold=None if threshold is None else max(0.0, min(100.0, float(threshold))),
                    gain=max(0.0, min(5.0, float(item.get("gain", 1.0) or 0.0))),
                    width=max(0.25, min(20.0, float(item.get("width", 4.0) or 4.0))),
                    provenance="probed",
                )
            )
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"dropped link {source}->{target}: {exc}")

    if not any(node.role == "latent" for node in nodes):
        warnings.append("model returned no latent node; synthetic bridge appended")
        repair = _latent_node(
            f"{scenario.key} latent bridge",
            "probed bridge (schema repair)",
            3,
            0.6,
            fnv1a(scenario.key),
            used,
        )
        nodes.append(repair.model_copy(update={"provenance": "probed"}))
    try:
        return HypergraphModel(
            scenario=scenario.key,
            title=str(raw.get("title") or scenario.title)[:160],
            nodes=nodes,
            links=links,
            provenance_summary=_provenance_summary(nodes, links),
            warnings=[str(w)[:240] for w in warnings][:12],
            source="openrouter",
            cache_key=key,
            latency_ms=round(float(latency_ms), 3),
            participants={"A": "provided", "B": "provided"},
        )
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError(f"LLM hypergraph failed schema validation: {exc}") from exc


async def openrouter_hypergraph(
    scenario_key: str = "watershed",
    text_a: str = "",
    text_b: str = "",
    max_bridges: int = 6,
    key: str = "",
) -> HypergraphModel:
    """One constrained OpenRouter request, validated against ``HypergraphModel``."""
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise ExtractionError("OPENROUTER_API_KEY is not set")
    scenario = get_scenario(scenario_key)
    payload = {
        "model": openrouter_model(),
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": _build_prompt(scenario, text_a, text_b, max_bridges)},
        ],
        "temperature": 0.2,
        "max_tokens": 1600,
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost/urp-harness",
        "X-Title": "URP Cybernetic Harness",
    }
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
            response = await client.post(OPENROUTER_URL, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise ExtractionError(f"OpenRouter request failed: {exc}") from exc
    latency = (time.perf_counter() - started) * 1000.0
    if response.status_code >= 400:
        raise ExtractionError(
            f"OpenRouter HTTP {response.status_code}: {response.text[:200]}"
        )
    try:
        envelope = response.json()
    except ValueError as exc:
        raise ExtractionError("OpenRouter returned a non-JSON envelope") from exc
    choices = envelope.get("choices") or []
    if not choices:
        raise ExtractionError("OpenRouter returned no choices")
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    try:
        raw = _parse_json_object(content)
    except (ValueError, TypeError) as exc:
        raise ExtractionError(f"model reply was not JSON: {exc}") from exc
    cache_id = key or cache_key(scenario.key, text_a, text_b, "openrouter", max_bridges)
    return _sanitize_llm_hypergraph(raw, scenario, cache_id, latency)


# ---------------------------------------------------------------------------
# Disk cache + entry points
# ---------------------------------------------------------------------------


def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _read_cache(key: str) -> Optional[HypergraphModel]:
    path = _cache_path(key)
    if not path.exists():
        return None
    try:
        return HypergraphModel.model_validate(json.loads(path.read_text("utf-8")))
    except (OSError, ValueError):
        return None


def _write_cache(key: str, hypergraph: HypergraphModel) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path = _cache_path(key)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(hypergraph.model_dump(mode="json"), ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError:
        # A read-only checkout must not break extraction.
        pass


def status() -> dict:
    """Capability probe rendered by ``/api/health`` and the dashboard badge."""
    cached = len(list(CACHE_DIR.glob("*.json"))) if CACHE_DIR.exists() else 0
    return {
        "openrouter": openrouter_available(),
        "model": openrouter_model(),
        "synthetic": True,
        "cache_dir": str(CACHE_DIR),
        "cached_files": cached,
    }


async def extract_hypergraph(
    scenario_key: str = "watershed",
    text_a: str = "",
    text_b: str = "",
    source: str = "auto",
    use_cache: bool = True,
    max_bridges: int = 6,
) -> ExtractionResult:
    """Extract a validated latent hypergraph with graceful degradation.

    ``source`` accepts ``auto`` (OpenRouter when a key exists, else synthetic),
    ``openrouter`` (synthetic fallback on any failure), ``synthetic`` (offline
    only) or ``cache`` (cache or synthetic, never the network).
    """
    scenario = get_scenario(scenario_key)
    requested = str(source or "auto").strip().lower()
    if requested not in ("auto", "openrouter", "synthetic", "cache"):
        requested = "auto"
    warnings: List[str] = []
    resolved = requested
    if requested == "auto":
        resolved = "openrouter" if openrouter_available() else "synthetic"
    if requested == "openrouter" and not openrouter_available():
        warnings.append("OPENROUTER_API_KEY is not set; synthetic extractor used")
        resolved = "synthetic"

    key = cache_key(scenario.key, text_a, text_b, resolved, max_bridges)
    if use_cache and resolved in ("openrouter", "cache"):
        cached = _read_cache(key)
        if cached is not None:
            return ExtractionResult(cached, "cache", True, 0.0, warnings)

    started = time.perf_counter()
    if resolved == "openrouter":
        try:
            graph = await openrouter_hypergraph(
                scenario.key, text_a, text_b, max_bridges, key
            )
        except ExtractionError as exc:
            warnings.append(f"OpenRouter unavailable: {exc}")
            resolved = "synthetic"
            graph = synthetic_hypergraph(
                scenario.key, text_a, text_b, max_bridges
            )
    elif requested == "cache":
        warnings.append("cache miss; synthetic extractor used")
        resolved = "synthetic"
        graph = synthetic_hypergraph(scenario.key, text_a, text_b, max_bridges)
    else:
        graph = synthetic_hypergraph(scenario.key, text_a, text_b, max_bridges)

    elapsed = (time.perf_counter() - started) * 1000.0
    warnings.extend(graph.warnings)
    graph = graph.model_copy(
        update={"latency_ms": round(elapsed, 3), "cache_key": key}
    )
    if use_cache:
        _write_cache(key, graph)
    return ExtractionResult(graph, resolved, False, elapsed, warnings)


def extract_hypergraph_sync(
    scenario_key: str = "watershed",
    text_a: str = "",
    text_b: str = "",
    source: str = "auto",
    use_cache: bool = True,
    max_bridges: int = 6,
) -> ExtractionResult:
    """Blocking wrapper for CLI/tests; FastAPI routes await the async version."""
    try:
        return asyncio.run(
            extract_hypergraph(
                scenario_key, text_a, text_b, source, use_cache, max_bridges
            )
        )
    except RuntimeError as exc:  # nested event loop
        raise ExtractionError(
            "an event loop is already running; await extract_hypergraph() instead"
        ) from exc


__all__ = [
    "CACHE_DIR",
    "DEFAULT_MODEL",
    "ExtractionError",
    "ExtractionResult",
    "OPENROUTER_URL",
    "REQUEST_TIMEOUT",
    "cache_key",
    "extract_hypergraph",
    "extract_hypergraph_sync",
    "openrouter_available",
    "openrouter_hypergraph",
    "openrouter_model",
    "status",
    "synthetic_hypergraph",
]
