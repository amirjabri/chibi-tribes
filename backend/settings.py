"""Compatibility re-export of :mod:`backend.glyphlang.config`.

The kernel owns ``LLMSettings`` so a library user can configure the planner
without importing the harness package; existing imports keep working.
"""

from __future__ import annotations

from .glyphlang.config import (
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT,
    ENV_PATH,
    JSON_MODE_MODELS,
    ROOT,
    THINKING_EFFORTS,
    LLMSettings,
    load_settings,
    refresh,
    settings,
)

__all__ = [
    "DEFAULT_EFFORT",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT",
    "ENV_PATH",
    "JSON_MODE_MODELS",
    "LLMSettings",
    "ROOT",
    "THINKING_EFFORTS",
    "load_settings",
    "refresh",
    "settings",
]
