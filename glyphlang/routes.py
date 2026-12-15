"""FastAPI routes for the glyph studio (facade over :mod:`glyphlang.api`).

The route implementations live in ``glyphlang/api/`` split by concern:
presets and traces, DAGs, the browser self-test and telemetry.  This module
keeps the mounted ``router`` and the process-wide objects existing callers and
tests read directly.
"""

from __future__ import annotations

from .api import router
from .api.selftest import FRAME_BUDGET_MACRO_MS, FRAME_BUDGET_MS
from .api.telemetry import (
    DEFAULT_CHANNELS,
    TELEMETRY_KEEPALIVE_S,
    _BRIDGE,
    _GOVERNOR,
    _telemetry_events,
)

__all__ = [
    "DEFAULT_CHANNELS",
    "FRAME_BUDGET_MACRO_MS",
    "FRAME_BUDGET_MS",
    "TELEMETRY_KEEPALIVE_S",
    "router",
]
