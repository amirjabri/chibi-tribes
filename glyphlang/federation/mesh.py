"""Mesh nodes and gateways: the region gate, valves and islanding.

Each node owns exactly one Triad, which is why per-node bridges live here rather
than in the compiler.  Frames are sealed on the way out and verified on the way
in, so a corrupted relay cannot inject a stock into a neighbour's barrier.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Protocol
from urllib import request as _urllib_request

from ..physics_verifier import margin_report
from ..radical_grammar import Triad
from .envelope import EnvelopeError, open_frame, seal_frame
from .policy import ISLAND_FLOOR, Decision, decide

#: The regional gate: the same target the trace uses.
DEFAULT_TARGET = 0.05


class Transport(Protocol):
    """A bidirectional relay.  Hardware adapters implement the same two calls."""

    def send(self, frame: dict) -> None:  # pragma: no cover - protocol
        ...

    def drain(self) -> List[dict]:  # pragma: no cover - protocol
        ...


class InMemoryTransport:
    """A shared relay for tests and single-process coalitions."""

    def __init__(self) -> None:
        self.frames: List[dict] = []

    def send(self, frame: dict) -> None:
        self.frames.append(frame)

    def drain(self) -> List[dict]:
        frames, self.frames = self.frames, []
        return frames


class HTTPTransport:
    """POST frames to a peer appliance; stdlib only, so the extra stays empty.

    A serial/LoRa adapter implements the same ``send``/``drain`` pair; this class
    is the reference wire format for anyone writing one.
    """

    def __init__(self, url: str, timeout: float = 5.0) -> None:
        self.url = url
        self.timeout = float(timeout)
        self.inbox: List[dict] = []

    def send(self, frame: dict) -> None:
        body = json.dumps(frame).encode("utf-8")
        request = _urllib_request.Request(
            self.url, data=body, headers={"Content-Type": "application/json"}
        )
        with _urllib_request.urlopen(request, timeout=self.timeout) as response:
            payload = json.loads(response.read().decode("utf-8") or "{}")
        for incoming in payload.get("frames") or []:
            self.inbox.append(incoming)

    def drain(self) -> List[dict]:
        frames, self.inbox = self.inbox, []
        return frames


@dataclass
class MeshNode:
    """One settlement: a triad, a relay, and a valve per neighbour."""

    node_id: str
    triad: Triad
    transport: Optional[Transport] = None
    islanded: bool = False
    valves: Dict[str, bool] = field(default_factory=dict)
    last_decision: Optional[Decision] = None

    def h(self) -> float:
        return float(margin_report(self.triad)["cbf_hx"])

    def stocks(self) -> Dict[str, float]:
        return {key: round(value, 6) for key, value in self.triad.stocks().items()}

    def set_stocks(self, stocks: Dict[str, float]) -> None:
        self.triad = self.triad.with_stocks(stocks)

    def broadcast(self) -> dict:
        frame = seal_frame(
            {"node": self.node_id, "h": round(self.h(), 6), "stocks": self.stocks()},
            sender=self.node_id,
        )
        if self.transport is not None:
            self.transport.send(frame)
        return frame

    def receive(self, frame: dict, target: float = DEFAULT_TARGET) -> Decision:
        payload = open_frame(frame)
        neighbour = str(payload.get("node") or "")
        neighbour_h = float(payload.get("h", 0.0))
        decision = decide(self.h(), neighbour_h, islanded=self.islanded, target=target)
        self.last_decision = decision
        if decision.action == "pinch":
            self.islanded = True
            self.valves[neighbour] = False
        elif decision.action == "aid":
            self.valves[neighbour] = True
        return decision

    def isolate(self) -> None:
        self.islanded = True
        for neighbour in list(self.valves):
            self.valves[neighbour] = False

    def reopen(self) -> None:
        self.islanded = False
        for neighbour in list(self.valves):
            self.valves[neighbour] = True


class MeshGateway:
    """Holds the coalition, relays frames, and answers the regional gate."""

    def __init__(
        self,
        nodes: Iterable[MeshNode],
        transport: Optional[Transport] = None,
        target: float = DEFAULT_TARGET,
    ) -> None:
        self.nodes: Dict[str, MeshNode] = {node.node_id: node for node in nodes}
        if not self.nodes:
            raise ValueError("a mesh needs at least one node")
        self.transport = transport
        self.target = float(target)
        for node in self.nodes.values():
            if node.transport is None:
                node.transport = transport

    def region_h(self) -> float:
        return min(node.h() for node in self.nodes.values())

    def safe(self) -> bool:
        return self.region_h() >= self.target

    def broadcast(self) -> List[dict]:
        return [node.broadcast() for node in self.nodes.values()]

    def poll(self) -> List[dict]:
        """Deliver every queued frame to every node except its sender."""
        if self.transport is None:
            return []
        delivered: List[dict] = []
        for frame in self.transport.drain():
            try:
                payload = open_frame(frame)
            except EnvelopeError:
                continue
            sender = str(payload.get("node") or "")
            for node in self.nodes.values():
                if node.node_id == sender:
                    continue
                decision = node.receive(frame, target=self.target)
                delivered.append(
                    {
                        "node": node.node_id,
                        "from": sender,
                        "decision": decision.to_dict(),
                    }
                )
        return delivered

    def isolate_breached(self) -> List[str]:
        """Close the valves of any node at or below the island floor."""
        isolated = []
        for node in self.nodes.values():
            if node.h() <= ISLAND_FLOOR:
                node.isolate()
                isolated.append(node.node_id)
        return isolated

    def state(self) -> dict:
        return {
            "region_h": round(self.region_h(), 6),
            "safe": self.safe(),
            "nodes": {
                node_id: {
                    "h": round(node.h(), 6),
                    "islanded": node.islanded,
                    "valves": dict(node.valves),
                    "stocks": node.stocks(),
                }
                for node_id, node in self.nodes.items()
            },
        }


__all__ = [
    "DEFAULT_TARGET",
    "HTTPTransport",
    "InMemoryTransport",
    "MeshGateway",
    "MeshNode",
    "Transport",
]

