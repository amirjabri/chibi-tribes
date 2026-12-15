"""Static dashboards and assets served by the harness app."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"

router = APIRouter()


def _frontend(name: str, media_type: str) -> FileResponse:
    path = FRONTEND / name
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"missing frontend/{name}")
    return FileResponse(
        path, media_type=media_type, headers={"Cache-Control": "no-store"}
    )


# ---------------------------------------------------------------------------
# Static dashboard
# ---------------------------------------------------------------------------


@router.get("/", include_in_schema=False)
@router.get("/index.html", include_in_schema=False)
def studio() -> FileResponse:
    """The radical-algebra studio is the front door."""
    return _frontend("studio/index.html", "text/html")


@router.get("/chat", include_in_schema=False)
@router.get("/scenario", include_in_schema=False)
def chat_dashboard() -> FileResponse:
    """The conversation/telemetry dashboard, moved off the root path."""
    return _frontend("index.html", "text/html")


@router.get("/studio.css", include_in_schema=False)
def studio_css() -> FileResponse:
    return _frontend("studio/studio.css", "text/css")


@router.get("/engine.js", include_in_schema=False)
def studio_engine() -> FileResponse:
    return _frontend("studio/engine.js", "application/javascript")


@router.get("/studio.js", include_in_schema=False)
def studio_ui() -> FileResponse:
    return _frontend("studio/studio.js", "application/javascript")


@router.get("/style.css", include_in_schema=False)
def stylesheet() -> FileResponse:
    return _frontend("style.css", "text/css")


@router.get("/app.js", include_in_schema=False)
def application_js() -> FileResponse:
    return _frontend("app.js", "application/javascript")


@router.get("/selftest.html", include_in_schema=False)
def selftest_page() -> FileResponse:
    return _frontend("selftest.html", "text/html")


@router.get("/selftest.js", include_in_schema=False)
def selftest_script() -> FileResponse:
    return _frontend("selftest.js", "application/javascript")


@router.get("/favicon.ico", include_in_schema=False)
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


@router.get("/legacy", include_in_schema=False)
def legacy_dashboard() -> FileResponse:
    return _frontend("legacy/index_v1.html", "text/html")


@router.get("/preview.png", include_in_schema=False)
def preview_image() -> FileResponse:
    return _frontend("preview.png", "image/png")
