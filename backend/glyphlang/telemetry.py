"""Real-time telemetry ingestion and mapping into Triad state space.

Sensors speak their own units (aquifer head in metres, demand in litres per
second, effluent in ppm).  The barrier and the canvas speak one language: a
vessel stock in ``[STOCK_MIN, STOCK_MAX]``.  This module is the only place the
two meet, and the mapping is affine and explicit so an operator can audit it.

Nothing here decides a verdict.  Every packet carries the same
``evaluate_triad_physics`` report the rest of the project produces, so a live
canvas cannot drift from the verified engine; an unbound signal is ignored
rather than invented into a vessel.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, Iterable, List, Optional, Set

from .dag import node_block_norms
from .physics_verifier import evaluate_triad_physics
from .radical_grammar import STOCK_MAX, STOCK_MIN, Triad, clamp_stock

#: The three vessel keys, in display order.
VESSELS = ("A", "M", "B")
#: Default per-subscriber buffer.  A slow consumer is dropped, never awaited.
QUEUE_SIZE = 32
#: How many normalized frames the bridge keeps for audit.
HISTORY_LIMIT = 100


def map_to_stock(value: float, min_val: float, max_val: float) -> float:
    """Linearly map an arbitrary sensor range onto the safe stock interval.

    ``max_val <= min_val`` carries no information, so the vessel is parked at
    mid-stock instead of at an arbitrary edge; a non-finite reading does the
    same rather than poisoning the barrier with ``nan``.
    """
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.50
    if not math.isfinite(value):
        return 0.50
    min_val = float(min_val)
    max_val = float(max_val)
    if max_val <= min_val:
        return 0.50
    normalized = max(0.0, min(1.0, (value - min_val) / (max_val - min_val)))
    return round(clamp_stock(STOCK_MIN + normalized * (STOCK_MAX - STOCK_MIN)), 6)


def stock_to_channel(stock: float, min_val: float, max_val: float) -> float:
    """Inverse of :func:`map_to_stock`.

    Used only when actuator feedback is explicitly enabled
    (``URP_GOVERNOR_APPLY=1``); the default path never rewrites sensor units.
    """
    span = STOCK_MAX - STOCK_MIN
    fraction = (float(stock) - STOCK_MIN) / span if span else 0.0
    clamped = max(0.0, min(1.0, fraction))
    return round(float(min_val) + clamped * (float(max_val) - float(min_val)), 6)


@dataclass(frozen=True)
class ChannelConfig:
    """One sensor stream bound to one vessel, with its own physical range."""

    vessel: str
    signal_key: str
    min_val: float
    max_val: float

    def __post_init__(self) -> None:
        if self.vessel not in VESSELS:
            raise ValueError("vessel %r must be one of A, M or B" % (self.vessel,))
        if not str(self.signal_key or "").strip():
            raise ValueError("signal_key is required")
        if not (
            math.isfinite(float(self.min_val)) and math.isfinite(float(self.max_val))
        ):
            raise ValueError("channel %r: bounds must be finite" % (self.signal_key,))
        if float(self.max_val) <= float(self.min_val):
            raise ValueError(
                "channel %r: max_val must exceed min_val" % (self.signal_key,)
            )

    def to_stock(self, value: float) -> float:
        return map_to_stock(value, self.min_val, self.max_val)

    def to_dict(self) -> dict:
        return {
            "signal": self.signal_key,
            "vessel": self.vessel,
            "min_val": float(self.min_val),
            "max_val": float(self.max_val),
        }


class TelemetryBridge:
    """Ingest sensor frames, keep one Triad in sync, and fan packets out.

    One lock guards the triad so two concurrent pushes cannot interleave a
    read-modify-write; subscribers are fed with ``put_nowait`` so a stalled
    consumer can never block ingestion.
    """

    def __init__(
        self,
        base_triad: Triad,
        preset_key: str = "",
        queue_size: int = QUEUE_SIZE,
        history_limit: int = HISTORY_LIMIT,
    ) -> None:
        self.triad: Triad = base_triad
        self.preset_key: str = preset_key
        self.channels: Dict[str, ChannelConfig] = {}
        self.subscribers: Set[asyncio.Queue] = set()
        #: The last N normalized frames, for audit and for /state.
        self.history: Deque[Dict[str, float]] = deque(maxlen=max(1, int(history_limit)))
        self._lock = asyncio.Lock()
        self._queue_size = max(1, int(queue_size))
        self.seq = 0
        self.last_packet: Optional[dict] = None

    # -- bindings --------------------------------------------------------
    def bind_channel(
        self,
        signal_key: str,
        vessel: str,
        min_val: float = 0.0,
        max_val: float = 1.0,
    ) -> ChannelConfig:
        # A target may be a bare vessel ("A") or node-qualified
        # ("microgrid.A"); the bridge owns one triad, so the node prefix is
        # carried for the federation layer rather than used here.
        target = str(vessel).rsplit(".", 1)[-1].strip()
        config = ChannelConfig(target, str(signal_key), min_val, max_val)
        self.channels[config.signal_key] = config
        return config

    def bind_channels(self, channels: Iterable[ChannelConfig]) -> None:
        for config in channels:
            self.channels[config.signal_key] = config

    def clear_channels(self) -> None:
        self.channels.clear()

    def rebind(
        self,
        base_triad: Triad,
        preset_key: str = "",
        channels: Iterable[ChannelConfig] = (),
    ) -> None:
        """Replace the whole configuration at once (the ``/bind`` route)."""
        self.triad = base_triad
        self.preset_key = preset_key
        self.channels = {}
        self.bind_channels(channels)
        self.history.clear()
        self.seq = 0
        self.last_packet = None

    def channel_table(self) -> List[dict]:
        return [config.to_dict() for _, config in sorted(self.channels.items())]

    # -- fan-out ---------------------------------------------------------
    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=self._queue_size)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: Optional[asyncio.Queue]) -> None:
        if queue is not None:
            self.subscribers.discard(queue)

    def subscriber_count(self) -> int:
        return len(self.subscribers)

    def publish(self, event: dict) -> int:
        """Deliver an event to every subscriber; drop the ones that stall."""
        delivered = 0
        stale: List[asyncio.Queue] = []
        for queue in list(self.subscribers):
            try:
                queue.put_nowait(event)
                delivered += 1
            except asyncio.QueueFull:
                stale.append(queue)
        for queue in stale:
            self.subscribers.discard(queue)
        return delivered

    # -- ingest ----------------------------------------------------------
    def packet(
        self,
        stocks: Optional[Dict[str, float]] = None,
        seq: Optional[int] = None,
    ) -> dict:
        """The frame shape: engine physics plus the stocks it is scored on."""
        stocks = dict(self.triad.stocks()) if stocks is None else dict(stocks)
        packet = {
            "type": "telemetry",
            "seq": self.seq if seq is None else seq,
            "at": round(time.time(), 6),
            "preset": self.preset_key,
            "stocks": {key: round(value, 6) for key, value in stocks.items()},
            "block_norms": {
                key: round(value, 4) for key, value in node_block_norms(self.triad).items()
            },
            "channels": sorted(self.channels),
        }
        packet.update(evaluate_triad_physics(self.triad))
        return packet

    def snapshot(self) -> dict:
        """Current state without ingesting anything (does not bump ``seq``)."""
        return self.packet()

    def get_state(self) -> dict:
        """Operator view: bindings, latest stocks, and the audit ring."""
        return {
            "preset": self.preset_key,
            "bindings": {
                signal: config.vessel
                for signal, config in sorted(self.channels.items())
            },
            "latest": {
                key: round(value, 6) for key, value in self.triad.stocks().items()
            },
            "history_count": len(self.history),
            "history": list(self.history),
            "seq": self.seq,
            "subscribers": self.subscriber_count(),
        }

    async def ingest_frame(self, raw: Optional[Dict[str, Any]] = None) -> dict:
        """Map a sensor frame into stocks, rescore, and broadcast one packet."""
        async with self._lock:
            stocks = dict(self.triad.stocks())
            normalized: Dict[str, float] = {}
            for signal, value in (raw or {}).items():
                config = self.channels.get(str(signal))
                if config is None:
                    continue
                normalized[config.signal_key] = config.to_stock(value)
                stocks[config.vessel] = normalized[config.signal_key]
            if normalized:
                self.history.append(dict(normalized))
            self.triad = self.triad.with_stocks(stocks)
            self.seq += 1
            packet = self.packet(stocks)
            self.last_packet = packet
            self.publish(packet)
            return packet


__all__ = [
    "ChannelConfig",
    "HISTORY_LIMIT",
    "QUEUE_SIZE",
    "TelemetryBridge",
    "VESSELS",
    "map_to_stock",
    "stock_to_channel",
]
