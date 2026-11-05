"""A mock sub-GHz LoRa radio that satisfies the federation ``Transport`` protocol.

``backend.glyphlang.federation.mesh`` ships two transports — ``InMemoryTransport``
and ``HTTPTransport`` — and neither models a radio, because a radio is a property
of the installation. This one does, without touching ``backend/``:

* it counts **bytes on the air**, which is the number a LoRa deployment actually
  budgets (a 51-byte frame at SF9/125 kHz is ~0.2 s of airtime);
* it can be **unplugged** (:meth:`LoRaTransport.cut`), so a demo can prove the
  local reflex still works with the mesh down;
* it drops frames the way a radio does — silently — because ``MeshGateway.poll``
  uses ``open_frame`` rather than trusting whatever comes out of ``drain``.

``Transport`` is a two-method protocol (``send``/``drain``), so a real
``RFM95``/``SX1276`` driver slots in here unchanged.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class LoRaRadio:
    """Shared airtime accounting for every node on one channel."""

    bytes_on_air: int = 0
    frames_sent: int = 0
    frames_dropped: int = 0
    frames_delivered: int = 0
    #: Frame payloads, for a demo that wants to show what went over the air.
    last_frame: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "bytes_on_air": self.bytes_on_air,
            "frames_sent": self.frames_sent,
            "frames_dropped": self.frames_dropped,
            "frames_delivered": self.frames_delivered,
            "avg_frame_bytes": (
                round(self.bytes_on_air / self.frames_sent, 2)
                if self.frames_sent
                else 0.0
            ),
        }


def frame_bytes(frame: dict) -> int:
    """Size of a frame as it would go on the air (canonical JSON)."""
    return len(json.dumps(frame, separators=(",", ":"), sort_keys=True).encode("utf-8"))


class LoRaTransport:
    """One hop: ``send`` puts a frame on the air, ``drain`` collects it.

    Args:
        radio: shared :class:`LoRaRadio` so a coalition reports one airtime
            total. A private one is created when omitted.
        drop_every: drop every Nth frame, simulating a lossy link. ``0`` means a
            perfect channel.
    """

    def __init__(self, radio: Optional[LoRaRadio] = None, drop_every: int = 0) -> None:
        self.radio = radio or LoRaRadio()
        self.drop_every = max(0, int(drop_every))
        self.link_up = True
        self._queue: List[dict] = []
        self._seen = 0

    # -- Transport protocol ------------------------------------------------
    def send(self, frame: dict) -> None:
        """Put one sealed frame on the air."""
        size = frame_bytes(frame)
        self.radio.bytes_on_air += size
        self.radio.frames_sent += 1
        self.radio.last_frame = frame
        self._seen += 1
        if not self.link_up:
            self.radio.frames_dropped += 1
            return
        if self.drop_every and self._seen % self.drop_every == 0:
            self.radio.frames_dropped += 1
            return
        self._queue.append(frame)
        self.radio.frames_delivered += 1

    def drain(self) -> List[dict]:
        """Collect (and clear) every frame that reached this hop."""
        frames, self._queue = self._queue, []
        return frames

    # -- radio control -----------------------------------------------------
    def cut(self) -> None:
        """Simulate total radio loss: sends are counted, then dropped."""
        self.link_up = False

    def restore(self) -> None:
        """Bring the link back."""
        self.link_up = True

    def pending(self) -> int:
        """Frames waiting to be drained."""
        return len(self._queue)

    def stats(self) -> Dict[str, object]:
        payload = self.radio.to_dict()
        payload["link_up"] = self.link_up
        payload["pending"] = self.pending()
        return payload


__all__ = ["LoRaRadio", "LoRaTransport", "frame_bytes"]
