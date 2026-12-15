"""FastAPI transport for the URP cybernetic harness (spec section 3.5).

Run with::

    uvicorn backend.server:app --reload --port 8765
    # or: python -m backend --serve

Routes
------
``GET  /``                  dual-canvas dashboard (``frontend/index.html``)
``GET  /style.css``         dashboard stylesheet
``GET  /app.js``            dashboard renderer / local math mirror
``GET  /selftest.html``     in-browser math self-test
``GET  /legacy``            v1 single-file dashboard (``frontend/legacy/index_v1.html``)
``GET  /preview.png``       reference screenshot

``GET  /api/health``        capability report (torch/openrouter/cache)
``GET  /api/octave``        eight basins + lens profiles
``GET  /api/scenarios``     scenario summaries
``GET  /api/scenarios/{k}`` one full scenario
``GET  /api/telemetry``     v2 packet (0-100 controls) or v1 payload (0-1)
``POST /api/encode-hso``    build + seal a URP-v2.0-Lexigram packet
``POST /api/verify``        verify a v2 packet token or a v1 HSO token
``POST /api/auto-find``     deterministic Mizan consensus search
``POST /api/intercept``     residual projection / forward-hook round-trip
``GET  /api/chain``         recent seals (latest first)
``GET  /api/jacobian``      Jacobian, eigen-analysis, bifurcation scan
``GET  /api/graph``         structural graph metrics
``POST /api/simulate``      coupled-ODE trajectories + ghost branches

``GET  /api/v1/{telemetry,hso,consensus,tree}`` and ``POST /api/v1/verify``
keep the original 0-1 dashboard/API contract working unchanged.

Everything is synchronous except latent extraction, which awaits the
OpenRouter/synthetic extractor.  CORS is open so the dashboard also works when
opened directly from disk.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response

from . import __version__
from .legacy.cyber_harness import (
    build_harness,
    cyber_backend,
    demo_hook_roundtrip,
    synthetic_residual,
)
from .legacy.dynamics import simulate as simulate_dynamics
from .legacy.graph_metrics import latent_contribution, scenario_metrics
from .legacy.hso_packet import (
    PROTOCOL,
    LENS_PROFILES,
    HolographicStateObject,
    build_packet,
    verify_chain,
)
from .legacy.jacobian import bifurcation_scan, input_jacobian, stability_report
from .legacy.latent_extractor import extract_hypergraph, status as extractor_status
from .legacy.octave_topology import (
    BASINS,
    KIND_COLORS,
    OCTAVE_SIZE,
    OWNER_COLORS,
    SCENARIO_KEYS,
    SCENARIOS,
    get_scenario,
    validate_all,
)
from .legacy.schemas import (
    ChainVerifyRequest,
    Controls,
    EncodeRequest,
    ExtractRequest,
    HealthResponse,
    InterceptRequest,
    JacobianRequest,
    SimulateRequest,
    VerifyRequest,
)
from .legacy.state_engine import DEFAULT_TAU, evaluate_state, search_mizan

from .glyphlang.routes import router as glyph_router
from .mediation.routes import router as mediation_router

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
HTTP_REFERER = "http://localhost:8765"

app = FastAPI(
    title="URP Cybernetic Harness",
    version=__version__,
    description="Universal Resonance Protocol v2.0 - Lexigram harness API",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)
#: Conversation-first mediation API.
app.include_router(mediation_router)
#: Visual radical-algebra compiler: grammar, operators, trace, drag.
app.include_router(glyph_router)

#: Ring buffer of recent seals.  Newest entry is at the end.
_CHAIN: Deque[Dict[str, Any]] = deque(maxlen=64)
_CHAIN_LOCK = threading.Lock()
#: The legacy 0-1 pipeline is expensive to build, so it is lazily cached.
_V1_LOCK = threading.Lock()
_V1_PIPELINE: Optional[Any] = None


def _scenario(key: Optional[str]):
    """Resolve a scenario key, turning an unknown key into HTTP 404."""
    try:
        return get_scenario(key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _frontend(name: str, media_type: str) -> FileResponse:
    path = FRONTEND / name
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"missing frontend/{name}")
    return FileResponse(
        path, media_type=media_type, headers={"Cache-Control": "no-store"}
    )


#: Residual dimension used by the v1 compatibility endpoints.  ``run()`` sets
#: this from ``--d-model`` before serving; it has no effect on the mediation or
#: glyph APIs, which carry their own fixed geometry.
_V1_D_MODEL = 128


def _v1_pipeline() -> Any:
    global _V1_PIPELINE
    if _V1_PIPELINE is None:
        from .legacy.pipeline import URPPipeline

        _V1_PIPELINE = URPPipeline(d_model=_V1_D_MODEL, session="urp-v1-legacy")
    return _V1_PIPELINE


def _last_seal() -> Optional[Dict[str, Any]]:
    with _CHAIN_LOCK:
        return dict(_CHAIN[-1]) if _CHAIN else None


def _push_seal(entry: Dict[str, Any]) -> None:
    with _CHAIN_LOCK:
        _CHAIN.append(entry)


def _chain_index() -> int:
    with _CHAIN_LOCK:
        return len(_CHAIN)


# ---------------------------------------------------------------------------
# Static dashboard
# ---------------------------------------------------------------------------


@app.get("/", include_in_schema=False)
@app.get("/index.html", include_in_schema=False)
def studio() -> FileResponse:
    """The radical-algebra studio is the front door."""
    return _frontend("studio/index.html", "text/html")


@app.get("/chat", include_in_schema=False)
@app.get("/scenario", include_in_schema=False)
def chat_dashboard() -> FileResponse:
    """The conversation/telemetry dashboard, moved off the root path."""
    return _frontend("index.html", "text/html")


@app.get("/studio.css", include_in_schema=False)
def studio_css() -> FileResponse:
    return _frontend("studio/studio.css", "text/css")


@app.get("/engine.js", include_in_schema=False)
def studio_engine() -> FileResponse:
    return _frontend("studio/engine.js", "application/javascript")


@app.get("/studio.js", include_in_schema=False)
def studio_ui() -> FileResponse:
    return _frontend("studio/studio.js", "application/javascript")


@app.get("/style.css", include_in_schema=False)
def stylesheet() -> FileResponse:
    return _frontend("style.css", "text/css")


@app.get("/app.js", include_in_schema=False)
def application_js() -> FileResponse:
    return _frontend("app.js", "application/javascript")


@app.get("/selftest.html", include_in_schema=False)
def selftest_page() -> FileResponse:
    return _frontend("selftest.html", "text/html")


@app.get("/selftest.js", include_in_schema=False)
def selftest_script() -> FileResponse:
    return _frontend("selftest.js", "application/javascript")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    # A tiny inline SVG keeps the console free of 404 noise.
    return Response(
        content=(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
            '<rect width="32" height="32" rx="7" fill="#060a14"/>'
            '<text x="16" y="23" font-size="19" text-anchor="middle" fill="#2dd4bf">'
            "\u262f</text></svg>"
        ),
        media_type="image/svg+xml",
    )


@app.get("/legacy", include_in_schema=False)
def legacy_dashboard() -> FileResponse:
    return _frontend("legacy/index_v1.html", "text/html")


@app.get("/preview.png", include_in_schema=False)
def preview_image() -> FileResponse:
    return _frontend("preview.png", "image/png")


# ---------------------------------------------------------------------------
# Capability + ontology routes
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    extraction = extractor_status()
    capabilities = {
        "fastapi": True,
        "pydantic": True,
        "numpy": True,
        "torch": cyber_backend() == "torch",
        "openrouter": bool(extraction.get("openrouter")),
        "synthetic_extractor": True,
        "hso_packet": True,
        "dynamics": True,
        "jacobian": True,
        "graph_metrics": True,
        "sae": False,
        "local_llm": False,
    }
    return {
        "ok": True,
        "version": __version__,
        "protocol": PROTOCOL,
        "service": "urp-cyber-harness",
        "backend": cyber_backend(),
        "torch_available": capabilities["torch"],
        "capabilities": capabilities,
        "scenarios": list(SCENARIO_KEYS),
        "octave_size": OCTAVE_SIZE,
        "routes": sorted(
            {
                route.path
                for route in app.routes
                if getattr(route, "path", "").startswith("/api")
            }
        ),
        "chain_length": _chain_index(),
        "extractor": extraction,
        "validation": validate_all(),
    }


@app.get("/api/octave")
def octave() -> dict:
    return {
        "ok": True,
        "octave_size": OCTAVE_SIZE,
        "basins": [basin.to_dict() for basin in BASINS],
        "solfeggio_hz": [basin.solfeggio_hz for basin in BASINS],
        "owner_colors": dict(OWNER_COLORS),
        "kind_colors": dict(KIND_COLORS),
        "lenses": [profile.to_dict() for profile in LENS_PROFILES],
        "validation": validate_all(),
    }


@app.get("/api/scenarios")
def scenarios() -> dict:
    rows: List[dict] = []
    for scenario in SCENARIOS.values():
        rows.append(
            {
                "key": scenario.key,
                "title": scenario.title,
                "subtitle": scenario.subtitle,
                "participants": {
                    "A": scenario.participant_a,
                    "B": scenario.participant_b,
                },
                "controls": {
                    "u1": scenario.u1_label,
                    "u2": scenario.u2_label,
                    "u3": scenario.u3_label,
                },
                "nodes": len(scenario.nodes),
                "edges": len(scenario.edges),
                "latent_lexicon": len(scenario.latent_lexicon),
            }
        )
    return {"ok": True, "count": len(rows), "scenarios": rows}


@app.get("/api/scenarios/{key}")
def scenario_detail(key: str) -> dict:
    try:
        scenario = _scenario(key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True, "scenario": scenario.to_dict()}


# ---------------------------------------------------------------------------
# Telemetry (v2 primary, v1 compatible on the 0-1 scale)
# ---------------------------------------------------------------------------

_LENS_NAMES = {0: "toddler", 1: "archetype", 2: "expert"}


def _looks_like_v1(u1: float, u2: float, u3: float) -> bool:
    return max(abs(u1), abs(u2), abs(u3)) <= 1.0


@app.get("/api/telemetry")
def telemetry(
    u1: float = 62.0,
    u2: float = 55.0,
    u3: float = 48.0,
    scenario: str = "watershed",
    tau: float = DEFAULT_TAU,
    beta_kl: float = 0.35,
    lens: int = 1,
    scale: Optional[str] = None,
    token: bool = False,
) -> dict:
    """Return the live v2 packet, or the legacy v1 payload for 0-1 controls.

    ``scale=100`` forces v2, ``scale=1`` forces v1; otherwise any control above
    1.0 selects v2 so both dashboards work without configuration.
    """
    mode = (scale or "").strip().lower()
    use_v1 = mode in ("1", "0-1", "v1") or (
        not mode and _looks_like_v1(u1, u2, u3)
    )
    if use_v1:
        level = _LENS_NAMES.get(int(lens) % 3, "archetype")
        with _V1_LOCK:
            payload = _v1_pipeline().evaluate(
                u1, u2, u3, include_token=bool(token), level=level
            )
        return {"ok": True, "scale": "v1", **payload}

    scenario_obj = _scenario(scenario)
    state = evaluate_state(u1, u2, u3, max(0.001, tau))
    packet = build_packet(
        scenario_key=scenario_obj.key,
        u1=u1,
        u2=u2,
        u3=u3,
        tau=tau,
        lens=int(lens),
        beta_kl=beta_kl,
        include_hypergraph=False,
    )
    payload = {
        "ok": True,
        "scale": "v2",
        "packet": packet.to_dict(),
        "summary": packet.summary(),
        "state": state.to_dict(),
    }
    if token:
        payload["token"] = packet.encode()
    return payload


# ---------------------------------------------------------------------------
# Encode / verify / chain
# ---------------------------------------------------------------------------


@app.post("/api/encode-hso")
async def encode_hso(request: EncodeRequest) -> dict:
    """Extract latent bridges, build the four blocks and seal the packet."""
    controls: Controls = request.controls
    extraction = None
    hypergraph = None
    if request.include_hypergraph:
        extraction = await extract_hypergraph(
            scenario_key=request.scenario,
            text_a=request.text_a,
            text_b=request.text_b,
            source=request.source,
            use_cache=True,
            max_bridges=6,
        )
        hypergraph = extraction.hypergraph
    previous = request.previous_hash or (_last_seal() or {}).get("checksum", "")
    index = int(request.chain_index)
    if index <= 0:
        index = _chain_index()
    packet = build_packet(
        scenario_key=request.scenario,
        u1=controls.u1,
        u2=controls.u2,
        u3=controls.u3,
        tau=controls.tau,
        lens=int(controls.lens),
        beta_kl=controls.beta_kl,
        session=request.session,
        previous_hash=previous,
        chain_index=index,
        text_a=request.text_a,
        text_b=request.text_b,
        hypergraph=hypergraph,
        include_hypergraph=request.include_hypergraph,
    )
    issues = packet.validate()
    if issues:
        raise HTTPException(status_code=500, detail=f"generated packet invalid: {issues}")
    token = packet.encode()
    summary = packet.summary()
    entry = {
        "packet_id": packet.packet_id,
        "checksum": packet.checksum,
        "previous_hash": packet.previous_hash,
        "chain_index": int(packet.chain_index),
        "scenario": request.scenario,
        "safe": summary.get("safe"),
        "h": summary.get("h"),
        "routed_basin": summary.get("routed_basin"),
        "created_at": packet.created_at,
        "source": (extraction.source if extraction is not None else "none"),
        "token": token,
    }
    _push_seal(entry)
    return {
        "ok": True,
        "packet": packet.to_dict(),
        "summary": summary,
        "token": token,
        "extractor": (
            {
                "source": extraction.source,
                "cached": extraction.cached,
                "latency_ms": round(extraction.latency_ms, 3),
                "warnings": extraction.warnings,
                "nodes": len(extraction.hypergraph.nodes),
                "links": len(extraction.hypergraph.links),
                "provenance": extraction.hypergraph.provenance_summary,
            }
            if extraction is not None
            else {"source": "none", "warnings": []}
        ),
        "hypergraph": hypergraph.model_dump() if hypergraph is not None else None,
    }


@app.post("/api/verify")
def verify(request: VerifyRequest) -> dict:
    """Verify a v2 sealed packet token or a legacy v1 HSO token."""
    try:
        packet = HolographicStateObject.decode(
            request.token, verify=request.verify_checksum
        )
        issues = packet.validate()
        return {
            "ok": not issues,
            "kind": "v2",
            "issues": issues,
            "packet": packet.summary(),
        }
    except Exception as v2_error:  # noqa: BLE001 - try the legacy decoder next
        try:
            from .legacy.hso import HolographicStateObject as LegacyHso

            legacy = LegacyHso.decode(request.token, verify=request.verify_checksum)
        except Exception as v1_error:  # noqa: BLE001 - wire boundary
            raise HTTPException(
                status_code=422,
                detail=f"invalid token: v2={v2_error}; v1={v1_error}",
            ) from v1_error
        issues = legacy.validate()
        return {
            "ok": not issues,
            "kind": "v1",
            "issues": issues,
            "hso": legacy.summary(),
        }


@app.get("/api/chain")
def chain(limit: int = Query(20, ge=1, le=64), with_tokens: bool = False) -> dict:
    """Recent seals, newest first; tokens only when explicitly requested."""
    with _CHAIN_LOCK:
        entries = list(_CHAIN)[-limit:]
    rows: List[dict] = []
    for entry in reversed(entries):
        row = {key: value for key, value in entry.items() if key != "token"}
        if with_tokens:
            row["token"] = entry.get("token")
        rows.append(row)
    return {
        "ok": True,
        "count": len(rows),
        "total": _chain_index(),
        "entries": rows,
    }


@app.post("/api/verify-chain")
def verify_chain_endpoint(request: ChainVerifyRequest) -> dict:
    """Verify an ordered chain of sealed packets (hash links + structure)."""
    return verify_chain(request.tokens)


@app.get("/api/v1/health")
def v1_health() -> dict:
    return health()


# ---------------------------------------------------------------------------
# Search / interception
# ---------------------------------------------------------------------------


@app.post("/api/auto-find")
def auto_find(controls: Optional[Controls] = None) -> dict:
    """Deterministic coarse-to-fine search for a comfortable Mizan point."""
    current = controls or Controls()
    result = search_mizan(current.u1, current.u2, current.u3)
    state = evaluate_state(result["u1"], result["u2"], result["u3"], current.tau)
    return {
        "ok": True,
        "result": result,
        "state": state.to_dict(),
        "moved": {
            "du1": round(result["u1"] - current.u1, 3),
            "du2": round(result["u2"] - current.u2, 3),
            "du3": round(result["u3"] - current.u3, 3),
        },
    }


@app.post("/api/intercept")
def intercept(request: InterceptRequest) -> dict:
    """Project a residual through the harness and report the octave field."""
    controls = request.controls
    hidden_dim = int(request.hidden_dim)
    if request.mode == "hook":
        if cyber_backend() != "torch":
            raise HTTPException(
                status_code=400,
                detail="the forward-hook demo requires PyTorch",
            )
        payload = demo_hook_roundtrip(
            controls.u1, controls.u2, controls.u3, hidden_dim, controls.tau
        )
        payload["ok"] = True
        payload["mode"] = "hook"
        return payload

    try:
        if request.mode == "vector":
            if not request.vector:
                raise HTTPException(
                    status_code=422, detail="vector mode requires a pooled vector"
                )
            vector = [float(v) for v in request.vector]
            harness = build_harness(
                hidden_dim=len(vector), temperature=controls.tau
            )
        else:
            harness = build_harness(
                hidden_dim=hidden_dim, temperature=controls.tau
            )
            vector = synthetic_residual(
                controls.u1, controls.u2, controls.u3, hidden_dim
            )
        projection = harness.project(vector, tau=controls.tau)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    state = evaluate_state(controls.u1, controls.u2, controls.u3, controls.tau)
    argmax_index = max(range(len(state.probabilities)), key=lambda i: state.probabilities[i])
    return {
        "ok": True,
        "mode": request.mode,
        "projection": projection.to_dict(),
        "harness": harness.telemetry(vector),
        "closed_form": [round(float(p), 6) for p in state.probabilities],
        # ``routed_basin`` follows the spec's precedence (a violated barrier
        # routes to Al-Ihsan even when another basin has the higher
        # probability), so it is reported separately from the argmax peak.
        "closed_form_argmax": BASINS[argmax_index].arabic,
        "closed_form_argmax_index": argmax_index + 1,
        "routed_basin": state.routed_basin,
        "routing_reason": state.routing_reason,
    }


# ---------------------------------------------------------------------------
# Analysis routes (Jacobian / graph / dynamics / extraction)
# ---------------------------------------------------------------------------


@app.get("/api/jacobian")
def jacobian_route(
    scenario: str = "watershed",
    u1: float = 62.0,
    u2: float = 55.0,
    u3: float = 48.0,
    epsilon: float = 1e-4,
    scan: bool = False,
) -> dict:
    """State-space Jacobian, eigen-analysis and per-node input sensitivity."""
    scenario_obj = _scenario(scenario)
    report = stability_report(scenario_obj, u1, u2, u3, epsilon=epsilon)
    payload: Dict[str, Any] = {
        "ok": True,
        "stability": report,
        "input_sensitivity": input_jacobian(scenario_obj, u1, u2, u3),
    }
    if scan:
        payload["bifurcation"] = bifurcation_scan(scenario_obj, u1, u3)
    return payload


@app.get("/api/graph")
def graph_route(scenario: str = "watershed", compare: Optional[str] = None) -> dict:
    """Structural metrics for one scenario and an optional comparison."""
    scenario_obj = _scenario(scenario)
    payload: Dict[str, Any] = {
        "ok": True,
        "metrics": scenario_metrics(scenario_obj),
    }
    if compare:
        payload["comparison"] = scenario_metrics(_scenario(compare))
        payload["delta"] = {
            "a": scenario_obj.key,
            "b": compare,
            "density_a": payload["metrics"]["density"],
            "density_b": payload["comparison"]["density"],
            "spectral_a": payload["metrics"]["spectrum"]["spectral_radius"],
            "spectral_b": payload["comparison"]["spectrum"]["spectral_radius"],
        }
    return payload


@app.post("/api/simulate")
def simulate_route(request: SimulateRequest) -> dict:
    """Coupled-ODE trajectories with tipping events and ghost branches."""
    scenario_obj = _scenario(request.scenario)
    controls = request.controls
    result = simulate_dynamics(
        scenario_obj,
        controls.u1,
        controls.u2,
        controls.u3,
        years=request.years,
        dt=request.dt,
        ghosts=request.ghosts,
        ghost_years=request.ghost_years,
    )
    return {"ok": True, "simulation": result}


@app.post("/api/extract")
async def extract_route(request: ExtractRequest) -> dict:
    """Run the latent extractor and report its structural contribution."""
    extraction = await extract_hypergraph(
        scenario_key=request.scenario,
        text_a=request.text_a,
        text_b=request.text_b,
        source=request.source,
        use_cache=request.use_cache,
        max_bridges=request.max_bridges,
    )
    scenario_obj = _scenario(request.scenario)
    hypergraph = extraction.hypergraph
    latent_nodes = [n.model_dump() for n in hypergraph.nodes if n.role == "latent"]
    latent_edges = [e.model_dump() for e in hypergraph.links]
    return {
        "ok": True,
        "extraction": extraction.to_dict(),
        "contribution": latent_contribution(scenario_obj, latent_nodes, latent_edges),
    }


# ---------------------------------------------------------------------------
# v1 compatibility surface (0-1 controls, unchanged payload shapes)
# ---------------------------------------------------------------------------


def _v1_evaluate(
    u1: float, u2: float, u3: float, include_token: bool, lens: Optional[str]
) -> dict:
    with _V1_LOCK:
        return _v1_pipeline().evaluate(
            u1, u2, u3, include_token=include_token, level=lens or "archetype"
        )


@app.get("/api/v1/telemetry")
def v1_telemetry(
    u1: float = 0.62,
    u2: float = 0.55,
    u3: float = 0.48,
    lens: Optional[str] = None,
    token: bool = False,
) -> dict:
    payload = _v1_evaluate(u1, u2, u3, bool(token), lens)
    return {"ok": True, "scale": "v1", **payload}


@app.get("/api/v1/hso")
def v1_hso(
    u1: float = 0.62,
    u2: float = 0.55,
    u3: float = 0.48,
    lens: Optional[str] = None,
) -> dict:
    payload = _v1_evaluate(u1, u2, u3, True, lens)
    return {"ok": True, "scale": "v1", **payload}


@app.get("/api/v1/consensus")
def v1_consensus(
    u1: float = 0.62,
    u2: float = 0.55,
    u3: float = 0.48,
    lens: Optional[str] = None,
) -> dict:
    payload = _v1_evaluate(u1, u2, u3, False, lens)
    return {
        "ok": True,
        "scale": "v1",
        "inputs": payload["inputs"],
        "phase": payload["phase"],
        "consensus": payload["consensus"],
        "safety": payload["safety"],
        "barrier": payload["barrier"],
        "render": payload["render"],
    }


@app.get("/api/v1/tree")
def v1_tree(
    u1: float = 0.62,
    u2: float = 0.55,
    u3: float = 0.48,
    lens: Optional[str] = None,
) -> dict:
    payload = _v1_evaluate(u1, u2, u3, False, lens)
    return {
        "ok": True,
        "scale": "v1",
        "inputs": payload["inputs"],
        "tree": payload["tree"],
        "graph": payload["graph"],
    }


@app.get("/api/v1/health")
def v1_health() -> dict:
    return {
        "ok": True,
        "service": "urp-cyber-harness",
        "version": __version__,
        "backend": cyber_backend(),
        "torch_available": cyber_backend() == "torch",
        "scale": "v1",
    }


@app.post("/api/v1/verify")
def v1_verify(request: VerifyRequest) -> dict:
    """Legacy verifier: decode a v1 HSO token only."""
    from .legacy.hso import HolographicStateObject as LegacyHso

    try:
        legacy = LegacyHso.decode(request.token, verify=request.verify_checksum)
    except Exception as exc:  # noqa: BLE001 - wire boundary
        raise HTTPException(status_code=422, detail=f"invalid HSO: {exc}") from exc
    issues = legacy.validate()
    return {"ok": not issues, "issues": issues, "hso": legacy.summary()}


# ---------------------------------------------------------------------------
# Entry point for ``python -m backend --serve``
# ---------------------------------------------------------------------------


def run(host: str = "127.0.0.1", port: int = 8765, d_model: int = 128) -> None:
    """Serve the app with uvicorn (blocking).

    ``d_model`` configures the v1 compatibility endpoints only; it is accepted
    here so ``python -m backend --serve --d-model N`` works as documented.
    """
    import uvicorn

    global _V1_D_MODEL
    _V1_D_MODEL = int(d_model)

    base = f"http://{host}:{port}"
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] URP cyber-harness v{__version__} on {base}")
    print(f"  studio    : {base}/        (radical-algebra interface)")
    print(f"  chat      : {base}/chat    (conversation dashboard)")
    print(f"  glyph api : {base}/api/glyph/presets")
    print(f"  mediation : {base}/api/mediation/llm/health")
    print(f"  legacy    : {base}/legacy  ·  docs : {base}/docs")
    uvicorn.run(app, host=host, port=int(port), log_level="info")
