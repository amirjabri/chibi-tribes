"""Autonomous governor: telemetry breach -> verified repair.

Off by default, and deliberately unable to spend by accident:

``URP_GOVERNOR``
    ``1`` lets the governor run at all.  Off means no task is ever created, so a
    clean clone boots silently and the test suite stays hermetic.
``URP_GOVERNOR_ALLOW_LLM``
    ``1`` lets it *ask* the model, and only when a key is configured; otherwise
    the deterministic plan is used.  A sensor flapping on the fault line can
    therefore never drain an API budget.
``URP_GOVERNOR_APPLY``
    ``1`` feeds the verified steps back through the channel inverse.  The
    default publishes the repair as an advisory event and leaves the sensor
    stream untouched, so observed reality stays ground truth.

Whatever the source of the plan, ``run_trace`` gates it: a model-authored chain
is accepted only if the deterministic engine certifies it.
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Dict, List, Optional

from .cot import run_trace
from .llm_plan import PlanResult, default_settings, propose_plan
from .telemetry import TelemetryBridge, stock_to_channel

#: A packet at or above this barrier needs no repair (same target as the trace).
BREACH_H = 0.05
#: Minimum seconds between two automatic resolutions.
COOLDOWN_S = 5.0
#: Hard cap per process, so an unattended loop cannot run forever.
MAX_RESOLUTIONS = 20

_TRUE = frozenset({"1", "true", "yes", "on"})

#: A proposer is ``propose_plan`` shaped; tests inject their own.
Proposer = Callable[..., Awaitable[PlanResult]]


def flag(name: str) -> bool:
    """Environment booleans, spelled out so ``"0"`` is never truthy."""
    return os.environ.get(name, "").strip().casefold() in _TRUE


@dataclass
class GovernorStatus:
    """Everything an operator needs to see why the governor did or did not act."""

    resolutions: int = 0
    last_breach_at: Optional[float] = None
    last_source: str = ""
    last_verified: bool = False
    last_issues: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "resolutions": self.resolutions,
            "last_breach_at": self.last_breach_at,
            "last_source": self.last_source,
            "last_verified": self.last_verified,
            "last_issues": list(self.last_issues),
        }


class CyberneticGovernor:
    """Watch telemetry, and on a breach publish one certified repair."""

    def __init__(
        self,
        bridge: TelemetryBridge,
        cooldown_s: float = COOLDOWN_S,
        max_resolutions: int = MAX_RESOLUTIONS,
        proposer: Optional[Proposer] = None,
        prompt: str = "live telemetry breach: restore the Mizan barrier",
    ) -> None:
        self.bridge = bridge
        self.cooldown_s = float(cooldown_s)
        self.max_resolutions = int(max_resolutions)
        self.prompt = prompt
        self._propose: Proposer = proposer or propose_plan
        self.state = GovernorStatus()
        self._task: Optional[asyncio.Task] = None
        self._queue: Optional[asyncio.Queue] = None
        self._last_at: Optional[float] = None

    # -- lifecycle ------------------------------------------------------
    def enabled(self) -> bool:
        return flag("URP_GOVERNOR")

    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> bool:
        """Create the monitor task.  Returns False when it cannot run."""
        if self.running():
            return False
        if not self.enabled():
            return False
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No loop means no task could ever run; refuse instead of leaking a
            # coroutine that Python would warn about on exit.
            return False
        self._task = loop.create_task(self._monitor(), name="glyph-governor")
        return True

    def stop(self) -> bool:
        if self._task is None:
            return False
        task, self._task = self._task, None
        task.cancel()
        if self._queue is not None:
            self.bridge.unsubscribe(self._queue)
            self._queue = None
        return True

    def status(self) -> dict:
        payload = self.state.to_dict()
        payload.update(
            {
                "enabled": self.enabled(),
                "running": self.running(),
                "allow_llm": flag("URP_GOVERNOR_ALLOW_LLM"),
                "apply": flag("URP_GOVERNOR_APPLY"),
                "llm_configured": default_settings.configured,
                "breach_h": BREACH_H,
                "cooldown_s": self.cooldown_s,
                "max_resolutions": self.max_resolutions,
            }
        )
        return payload

    # -- monitor --------------------------------------------------------
    async def _monitor(self) -> None:
        queue = self.bridge.subscribe()
        self._queue = queue
        try:
            while True:
                packet = await queue.get()
                if not isinstance(packet, dict) or packet.get("type") != "telemetry":
                    continue
                if float(packet.get("cbf_hx", 0.0)) >= BREACH_H:
                    continue
                await self.trigger(packet)
        finally:
            self.bridge.unsubscribe(queue)
            self._queue = None

    # -- resolution -----------------------------------------------------
    async def trigger(self, packet: Optional[dict] = None) -> Optional[dict]:
        """Resolve one breach, if enabled, breached, and not cooling down."""
        packet = packet if packet is not None else self.bridge.snapshot()
        if float(packet.get("cbf_hx", 0.0)) >= BREACH_H:
            return None
        if not self.enabled():
            return None
        now = time.time()
        if self.state.resolutions >= self.max_resolutions:
            return None
        if self._last_at is not None and (now - self._last_at) < self.cooldown_s:
            return None
        self._last_at = now
        self.state.resolutions += 1
        self.state.last_breach_at = round(now, 6)

        triad = self.bridge.triad
        use_llm = flag("URP_GOVERNOR_ALLOW_LLM") and default_settings.configured
        proposal = await self._propose(self.prompt, triad, use_llm=use_llm)
        trace = run_trace(triad, plans=proposal.plans)

        repair = {
            "type": "repair",
            "at": round(now, 6),
            "preset": self.bridge.preset_key,
            "breach": {
                "cbf_hx": round(float(packet.get("cbf_hx", 0.0)), 6),
                "binding": packet.get("binding"),
            },
            "source": proposal.source,
            "verified": bool(trace.safe),
            "issues": list(proposal.warnings) + list(trace.issues),
            "steps": [
                {
                    "index": step.index,
                    "form": step.form,
                    "name": step.name,
                    "h": round(step.h, 6),
                    "safe": bool(step.safe),
                    "stocks": {key: round(value, 6) for key, value in step.stocks.items()},
                }
                for step in trace.steps
            ],
        }
        self.bridge.publish(repair)
        self.state.last_source = proposal.source
        self.state.last_verified = bool(trace.safe)
        self.state.last_issues = list(repair["issues"])

        if flag("URP_GOVERNOR_APPLY") and trace.safe:
            for step in trace.steps:
                await self.bridge.ingest_frame(self._actuation_frame(step.stocks))
        return repair

    def _actuation_frame(self, stocks: Dict[str, float]) -> Dict[str, float]:
        """Map plan stocks back into sensor units, per bound channel."""
        frame: Dict[str, float] = {}
        for signal, config in self.bridge.channels.items():
            frame[signal] = stock_to_channel(
                stocks.get(config.vessel, 0.5), config.min_val, config.max_val
            )
        return frame


__all__ = [
    "BREACH_H",
    "COOLDOWN_S",
    "CyberneticGovernor",
    "GovernorStatus",
    "MAX_RESOLUTIONS",
    "flag",
]
