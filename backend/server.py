"""FastAPI app assembly for the URP cyber-harness.

Run with::

    uvicorn backend.server:app --reload --port 8765
    # or: python -m backend --serve

Surface map (each router lives in its own module):

``glyphlang.routes``   ``/api/glyph/*``      studio, presets, DAGs, telemetry, selftest
``backend.mediation``  ``/api/mediation/*``  conversation dashboard API
``backend.static_routes``  ``/``, ``/chat``, ``/legacy``, JS/CSS, ``/preview.png``
``backend.legacy_routes``  ``/api/*`` and ``/api/v1/*``  the older URP API

The studio is the front door. CORS is open so the older dashboard also works
when opened directly from disk.
"""

from __future__ import annotations

import time

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from glyphlang.routes import router as glyph_router

from . import __version__, harness_state
from .legacy_routes import router as legacy_router
from .mediation.routes import router as mediation_router
from .static_routes import router as static_router

app = FastAPI(
    title="URP cyber-harness",
    version=__version__,
    description="glyphlang studio, mediation API and the legacy URP surface",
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
#: Static dashboards and assets.
app.include_router(static_router)
#: The legacy v1/v2 API surface.
app.include_router(legacy_router)


def run(host: str = "127.0.0.1", port: int = 8765, d_model: int = 128) -> None:
    """Serve the app with uvicorn (blocking).

    ``d_model`` configures the v1 compatibility endpoints only; it is accepted
    here so ``python -m backend --serve --d-model N`` works as documented.
    """
    import uvicorn

    harness_state.set_v1_d_model(d_model)

    base = f"http://{host}:{port}"
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] URP cyber-harness v{__version__} on {base}")
    print(f"  studio    : {base}/        (radical-algebra interface)")
    print(f"  chat      : {base}/chat    (conversation dashboard)")
    print(f"  glyph api : {base}/api/glyph/presets")
    print(f"  mediation : {base}/api/mediation/llm/health")
    print(f"  legacy    : {base}/legacy  ·  docs : {base}/docs")
    uvicorn.run(app, host=host, port=int(port), log_level="info")
