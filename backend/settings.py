"""Runtime settings, loaded from the environment or a local ``.env`` file.

The OpenRouter key is read once, kept in memory, and exposed only through
:meth:`LLMSettings.masked` / :attr:`LLMSettings.configured`.  No route, log line
or exception message may echo the key itself: operator UIs only ever need to
know *whether* a key is configured and which model is selected.

``.env`` is git-ignored and created with mode 600.  Nothing here writes it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"

#: Models known to honour ``response_format={"type": "json_object"}``.
JSON_MODE_MODELS = (
    "deepseek/deepseek-chat",
    "deepseek/deepseek-chat-v3",
    "deepseek-flash",
    "deepseek-v4-pro",
    "openai/gpt-4o-mini",
    "anthropic/claude-3.5-haiku",
)

#: Reasoning efforts the DeepSeek thinking mode accepts.
THINKING_EFFORTS = ("low", "high", "max")
DEFAULT_EFFORT = "high"

DEFAULT_MODEL = "deepseek/deepseek-chat"
DEFAULT_TIMEOUT = 90.0

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


def _flag(value: str) -> bool:
    """Environment booleans, spelled out so ``"0"`` is not mistaken for truthy."""
    return value.strip().casefold() in _TRUE_VALUES


def _read_dotenv(path: Path) -> Dict[str, str]:
    """Minimal ``KEY=VALUE`` parser; ignores comments and blank lines."""
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    try:
        for raw in path.read_text("utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                values[key] = value
    except OSError:
        return {}
    return values


def _mask(secret: str) -> str:
    """``sk-or-v1-…abcd`` -> never more than the last four characters."""
    if not secret:
        return ""
    return f"…{secret[-4:]}" if len(secret) > 4 else "…"


@dataclass(frozen=True)
class LLMSettings:
    """Immutable view of the LLM configuration."""

    api_key: str = ""
    model: str = DEFAULT_MODEL
    timeout: float = DEFAULT_TIMEOUT
    base_url: str = "https://openrouter.ai/api/v1"
    #: Opt-in: ask the provider for its reasoning channel (DeepSeek thinking mode).
    thinking: bool = False
    reasoning_effort: str = DEFAULT_EFFORT

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    @property
    def masked(self) -> str:
        return _mask(self.api_key)

    @property
    def supports_json_mode(self) -> bool:
        return self.model in JSON_MODE_MODELS

    def public_dict(self) -> dict:
        """Safe projection for ``/api/llm/health`` — contains no secret."""
        return {
            "configured": self.configured,
            "key_masked": self.masked,
            "model": self.model,
            "timeout_s": self.timeout,
            "base_url": self.base_url,
            "json_mode": self.supports_json_mode,
            "thinking": self.thinking,
            "reasoning_effort": self.reasoning_effort,
        }


def load_settings(env_path: Optional[Path] = None) -> LLMSettings:
    """Merge ``.env`` then real environment variables (env wins)."""
    file_values = _read_dotenv(env_path or ENV_PATH)

    def pick(name: str, default: str = "") -> str:
        return (os.environ.get(name) or file_values.get(name) or default).strip()

    try:
        timeout = float(pick("URP_LLM_TIMEOUT", str(DEFAULT_TIMEOUT)))
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    if timeout <= 0 or timeout > 600:
        timeout = DEFAULT_TIMEOUT

    effort = pick("URP_LLM_EFFORT", DEFAULT_EFFORT).casefold()
    if effort not in THINKING_EFFORTS:
        effort = DEFAULT_EFFORT

    return LLMSettings(
        # ``URP_LLM_API_KEY`` lets the provider be swapped (DeepSeek direct)
        # without renaming the OpenRouter variable the existing .env already has.
        api_key=pick("URP_LLM_API_KEY") or pick("OPENROUTER_API_KEY"),
        model=pick("URP_LLM_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL,
        timeout=timeout,
        base_url=pick("URP_LLM_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
        thinking=_flag(pick("URP_LLM_THINKING")),
        reasoning_effort=effort,
    )


#: Process-wide settings.  Re-read by tests via ``load_settings()``.
settings = load_settings()


def refresh() -> LLMSettings:
    """Re-read the environment (used after an operator edits ``.env``)."""
    global settings
    settings = load_settings()
    return settings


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
