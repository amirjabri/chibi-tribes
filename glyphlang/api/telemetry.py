"""Live telemetry ingest, SSE stream and the opt-in governor controls."""

from __future__ import annotations

import asyncio
import json
from typing import Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..governor import CyberneticGovernor
from ..presets import get_preset
from ..telemetry import ChannelConfig, TelemetryBridge
from .presets import _preset
from .selftest import FRAME_BUDGET_MACRO_MS, FRAME_BUDGET_MS

router = APIRouter()


# ---------------------------------------------------------------------------
# Live telemetry: ingest, stream, and the opt-in governor
# ---------------------------------------------------------------------------

#: SSE keepalive cadence; also the longest a client waits for a frame.
TELEMETRY_KEEPALIVE_S = 15.0

#: Default channel bindings for the shipped watershed scenario.  They are
#: examples an operator replaces through ``POST /telemetry/bind``: the signal
#: names and ranges belong to the installation, not to the engine.
DEFAULT_CHANNELS = (
    ("aquifer_head", "A", 0.0, 100.0),
    ("demand_flow", "M", 10.0, 500.0),
    ("effluent_ppm", "B", 0.0, 50.0),
)


class TelemetryChannel(BaseModel):
    """One sensor stream to bind: a signal name, a vessel, and its range."""

    model_config = ConfigDict(extra="forbid")

    signal: str = Field(min_length=1, max_length=64)
    vessel: str = Field(..., pattern="^[AMB]$")
    min_val: float = 0.0
    max_val: float = 1.0


class TelemetryBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    #: Omitted means: keep the triad the bridge already holds.
    preset: Optional[str] = Field(None, min_length=2, max_length=32)
    channels: List[TelemetryChannel] = Field(default_factory=list, max_length=32)


class GovernorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


def _default_bridge() -> TelemetryBridge:
    """The shipped configuration: the watershed triad and three example feeds."""
    bridge = TelemetryBridge(get_preset("watershed"), preset_key="watershed")
    for signal, vessel, low, high in DEFAULT_CHANNELS:
        bridge.bind_channel(signal, vessel, low, high)
    return bridge


#: Process-wide ingest state.  One bridge, one governor, one SSE fan-out.
_BRIDGE = _default_bridge()
_GOVERNOR = CyberneticGovernor(_BRIDGE)



@router.post("/telemetry/push")
async def push_telemetry(payload: Dict[str, float]) -> dict:
    """Ingest one sensor frame and return the packet it produced.

    Unbound signal names are ignored by the bridge rather than invented into a
    vessel; the response always carries the packet that was broadcast.
    """
    packet = await _BRIDGE.ingest_frame(payload)
    return {"status": "ingested", "telemetry": packet}


@router.post("/telemetry/bind")
def bind_telemetry(request: TelemetryBindRequest) -> dict:
    """Rebind channels (and optionally the base preset) in one atomic step."""
    try:
        triad = _preset(request.preset) if request.preset else _BRIDGE.triad
        channels = [
            ChannelConfig(item.vessel, item.signal, item.min_val, item.max_val)
            for item in request.channels
        ]
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    _BRIDGE.rebind(triad, request.preset or _BRIDGE.preset_key, channels)
    return {"ok": True, "preset": _BRIDGE.preset_key, "channels": _BRIDGE.channel_table()}


@router.get("/telemetry/state")
def telemetry_state() -> dict:
    """The debuggable surface: what is bound, who is listening, what arrived."""
    return {
        "ok": True,
        "preset": _BRIDGE.preset_key,
        "channels": _BRIDGE.channel_table(),
        "subscribers": _BRIDGE.subscriber_count(),
        "seq": _BRIDGE.seq,
        "history_count": len(_BRIDGE.history),
        "history": list(_BRIDGE.history),
        "snapshot": _BRIDGE.snapshot(),
        "last": _BRIDGE.last_packet,
        "governor": _GOVERNOR.status(),
        "frame_budget_ms": FRAME_BUDGET_MS,
        "frame_budget_macro_ms": FRAME_BUDGET_MACRO_MS,
    }


async def _telemetry_events(bridge: TelemetryBridge, request: Request):
    """Yield SSE lines: one JSON frame per event, keepalives in between."""
    queue = bridge.subscribe()
    try:
        yield "retry: 3000\n\n"
        while True:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=TELEMETRY_KEEPALIVE_S)
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
                continue
            yield "data: %s\n\n" % json.dumps(event, separators=(",", ":"))
    finally:
        bridge.unsubscribe(queue)


@router.get("/telemetry/stream")
async def stream_telemetry(request: Request) -> StreamingResponse:
    """Server-Sent Events: live telemetry packets and advisory repairs."""
    # Opt-in: this is a no-op unless URP_GOVERNOR=1.
    _GOVERNOR.start()
    return StreamingResponse(
        _telemetry_events(_BRIDGE, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/telemetry/governor")
async def governor_control(request: GovernorRequest) -> dict:
    """Start or stop the autonomous governor (refused unless URP_GOVERNOR=1)."""
    if request.enabled:
        started = _GOVERNOR.start()
        return {"ok": started, "governor": _GOVERNOR.status()}
    _GOVERNOR.stop()
    return {"ok": True, "governor": _GOVERNOR.status()}
