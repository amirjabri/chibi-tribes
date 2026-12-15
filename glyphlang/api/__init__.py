"""The glyph studio API, split by concern under one ``/api/glyph`` router.

``glyphlang.routes`` re-exports this router for the mount point and for the
handful of names the tests and the selftest read directly.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import dags, presets, selftest, telemetry

router = APIRouter(prefix="/api/glyph", tags=["glyph"])
router.include_router(presets.router)
router.include_router(selftest.router)
router.include_router(dags.router)
router.include_router(telemetry.router)

__all__ = ["router"]
