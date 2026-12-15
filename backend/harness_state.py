"""Process-wide state shared by the harness routes.

The chain ring buffer and the lazily built v1 pipeline used to live as module
globals in ``backend/server.py``; they live here so the static and legacy
router modules can share them without importing the app assembly.
"""

from __future__ import annotations

import threading
from collections import deque
from typing import Any, Deque, Dict, Optional

from fastapi import HTTPException

from .legacy.octave_topology import get_scenario

#: Ring buffer of recent seals.  Newest entry is at the end.
_CHAIN: Deque[Dict[str, Any]] = deque(maxlen=64)
_CHAIN_LOCK = threading.Lock()
#: The legacy 0-1 pipeline is expensive to build, so it is lazily cached.
_V1_LOCK = threading.Lock()
_V1_PIPELINE: Optional[Any] = None
#: Residual dimension used by the v1 compatibility endpoints.  ``server.run()``
#: sets this from ``--d-model`` before serving.
_V1_D_MODEL = 128


def set_v1_d_model(value: int) -> None:
    global _V1_D_MODEL
    _V1_D_MODEL = int(value)


def _scenario(key: Optional[str]):
    """Resolve a scenario key, turning an unknown key into HTTP 404."""
    try:
        return get_scenario(key)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _v1_pipeline() -> Any:
    global _V1_PIPELINE
    if _V1_PIPELINE is None:
        from .legacy.pipeline import URPPipeline

        _V1_PIPELINE = URPPipeline(d_model=_V1_D_MODEL, session="urp-v1-legacy")
    return _V1_PIPELINE


def _last_seal() -> Optional[Dict[str, Any]]:
    with _CHAIN_LOCK:
        return dict(_CHAIN[-1]) if _CHAIN else None


def _push_seal(entry: Dict[str, Any]) -> None:
    with _CHAIN_LOCK:
        _CHAIN.append(entry)


def _chain_index() -> int:
    with _CHAIN_LOCK:
        return len(_CHAIN)
