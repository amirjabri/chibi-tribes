"""The browser self-test beacon and its server-side frame-budget verdict."""

from __future__ import annotations

import logging
import time
from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter()


# ---------------------------------------------------------------------------
# Browser self-test beacon
# ---------------------------------------------------------------------------

#: Routes to uvicorn's logger so a real browser run is visible in the server log
#: even if the client never renders the response.
logger = logging.getLogger("uvicorn.error")

#: Frame budget the studio asserts.  Held server-side so the verdict is not
#: decided solely by the client that is being tested.
FRAME_BUDGET_MS = 6.0
#: A multi-node graph draws several triads per frame, so macro passes are a
#: different budget class.  Declared separately rather than folded into the
#: single-triad gate; the browser self-test still exercises the 1/4/16 ladder.
FRAME_BUDGET_MACRO_MS = 12.0

_SELFTEST_REPORTS: List[dict] = []
_SELFTEST_KEEP = 20


class SelftestZoom(BaseModel):
    """One muted render pass at a given semantic-zoom level."""

    model_config = ConfigDict(extra="forbid")

    zoom: int = Field(..., ge=1, le=16)
    frames: int = Field(..., ge=1, le=600)
    p50_ms: float = Field(..., ge=0.0)
    p95_ms: float = Field(..., ge=0.0)
    max_ms: float = Field(..., ge=0.0)
    filltext_leaks: int = Field(..., ge=0)
    suppressed: int = Field(..., ge=0)


class SelftestMacro(BaseModel):
    """The graph half of the self-test: three camera scales over the live DAG."""

    model_config = ConfigDict(extra="forbid")

    frames: int = Field(..., ge=1, le=600)
    p50_ms: float = Field(..., ge=0.0)
    p95_ms: float = Field(..., ge=0.0)
    max_ms: float = Field(..., ge=0.0)
    scales: List[float] = Field(default_factory=list, max_length=8)
    budget_ms: float = Field(FRAME_BUDGET_MACRO_MS, ge=0.0)


class SelftestReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_agent: str = Field("", max_length=300)
    muted: bool = True
    zoom_passes: List[SelftestZoom] = Field(min_length=1, max_length=6)
    #: Optional graph pass; a report without an open graph omits it.
    macro: Optional[SelftestMacro] = None
    note: str = Field("", max_length=500)


@router.post("/selftest-report")
def selftest_report(report: SelftestReport) -> dict:
    """Accept a browser render report and judge it against the invariants."""
    leaks = sum(item.filltext_leaks for item in report.zoom_passes)
    suppressed = sum(item.suppressed for item in report.zoom_passes)
    worst_p95 = max(item.p95_ms for item in report.zoom_passes)
    zooms = sorted(item.zoom for item in report.zoom_passes)

    macro_p95 = report.macro.p95_ms if report.macro else None
    checks = {
        "zooms_are_1_4_16": zooms == [1, 4, 16],
        "no_filltext_leaks": leaks == 0,
        "gate_was_exercised": suppressed > 0,
        "p95_within_budget": worst_p95 <= FRAME_BUDGET_MS,
        # The graph budget is checked only when a graph was on screen; a triad
        # report that simply has no DAG open is not a failure.
        "macro_p95_within_budget": macro_p95 is None or macro_p95 <= FRAME_BUDGET_MACRO_MS,
        "muted": report.muted,
    }
    ok = all(checks.values())
    entry = {
        "ok": ok,
        "checks": checks,
        "worst_p95_ms": round(worst_p95, 3),
        "frame_budget_ms": FRAME_BUDGET_MS,
        "frame_budget_macro_ms": FRAME_BUDGET_MACRO_MS,
        "macro_p95_ms": round(macro_p95, 3) if macro_p95 is not None else None,
        "macro_frames": report.macro.frames if report.macro else 0,
        "leaks": leaks,
        "suppressed": suppressed,
        "zooms": zooms,
        "user_agent": report.user_agent,
        "note": report.note,
        "received_at": time.time(),
    }
    _SELFTEST_REPORTS.append(entry)
    del _SELFTEST_REPORTS[:-_SELFTEST_KEEP]

    logger.info(
        "glyph selftest ok=%s leaks=%d suppressed=%d worst_p95=%.2fms zooms=%s ua=%s",
        ok,
        leaks,
        suppressed,
        worst_p95,
        zooms,
        report.user_agent[:80],
    )
    entry["report_id"] = len(_SELFTEST_REPORTS)
    return entry


@router.get("/selftest-report")
def selftest_reports(limit: int = 5) -> dict:
    """Recent reports, so a browser run can be verified from the shell."""
    keep = max(1, min(int(limit), _SELFTEST_KEEP))
    recent = list(reversed(_SELFTEST_REPORTS))[:keep]
    return {
        "ok": True,
        "count": len(_SELFTEST_REPORTS),
        "budget_ms": FRAME_BUDGET_MS,
        "macro_budget_ms": FRAME_BUDGET_MACRO_MS,
        "reports": recent,
    }
