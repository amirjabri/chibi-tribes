"""OpenRouter transport for the mediating model (server-side only).

Security posture: the API key lives in :mod:`backend.settings` (a re-export of :mod:`glyphlang.config`), read from the
environment or ``.env`` (mode 600, git-ignored).  It is never logged, never
returned in an API response, and never reaches the browser — the dashboard talks
to ``/api/...`` and this module talks to OpenRouter.

Failure handling is explicit rather than silent:

* HTTP 4xx/5xx, timeout, malformed JSON or schema violation all raise
  :class:`LLMError` with a short, safe reason (never the key).
* The caller retries once with the validator message appended, then degrades to
  the local tier and reports ``degraded=True`` with the reason visible in the UI.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import httpx

from ..settings import LLMSettings, settings as default_settings
from .llm_schema import (
    LLMPayload,
    SYSTEM_PROMPT,
    build_user_prompt,
    parse_payload,
    repair_suffix,
)
from .models import Turn

#: Extra attempts after the first failure (one repair round-trip).
MAX_REPAIR_ATTEMPTS = 1


class LLMError(RuntimeError):
    """A safe-to-display transport or validation failure."""


@dataclass
class LLMResult:
    """A validated payload plus the metadata the UI needs to trust it."""

    payload: LLMPayload
    model: str
    latency_ms: float
    attempts: int
    usage: Dict[str, Any] = field(default_factory=dict)
    raw_chars: int = 0

    @property
    def completion_tokens(self) -> Optional[int]:
        value = self.usage.get("completion_tokens")
        return int(value) if isinstance(value, (int, float)) else None


def _headers(cfg: LLMSettings) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "http://localhost:8765",
        "X-Title": "URP Mediation Harness",
    }


def _body(cfg: LLMSettings, messages: List[Dict[str, str]]) -> Dict[str, Any]:
    # ``max_tokens`` is deliberately tight: the contract is bounded (<= 60 claims,
    # <= 6 needs, <= 5 bridges) and a smaller budget measurably cuts wall-clock
    # latency on reasoning-heavy providers, which matters for a chat loop.
    body: Dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 1400,
    }
    if cfg.supports_json_mode:
        body["response_format"] = {"type": "json_object"}
    return body


def _extract_content(envelope: dict) -> str:
    choices = envelope.get("choices") or []
    if not choices:
        raise LLMError("provider returned no choices")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):  # some providers return content parts
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    if not isinstance(content, str) or not content.strip():
        raise LLMError("provider returned an empty completion")
    return content


async def complete_json(
    topic: str,
    turns: Sequence[Turn],
    cfg: Optional[LLMSettings] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> LLMResult:
    """Ask the model for the mediation payload and validate it.

    Raises :class:`LLMError` once the repair attempt is exhausted.
    """
    cfg = cfg or default_settings
    if not cfg.configured:
        raise LLMError("no OPENROUTER_API_KEY configured")

    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_user_prompt(topic, turns)},
    ]
    started = time.perf_counter()
    last_error = ""
    own_client = client is None
    async_client = client or httpx.AsyncClient(timeout=cfg.timeout)

    try:
        for attempt in range(MAX_REPAIR_ATTEMPTS + 1):
            try:
                response = await async_client.post(
                    f"{cfg.base_url}/chat/completions",
                    headers=_headers(cfg),
                    json=_body(cfg, messages),
                )
            except httpx.TimeoutException as exc:
                raise LLMError(f"provider timed out after {cfg.timeout:.0f}s") from exc
            except httpx.HTTPError as exc:
                raise LLMError(f"transport error: {type(exc).__name__}") from exc

            if response.status_code == 401:
                raise LLMError("provider rejected the API key (401)")
            if response.status_code == 402:
                raise LLMError("provider reports insufficient credits (402)")
            if response.status_code == 429:
                raise LLMError("provider rate-limited the request (429)")
            if response.status_code >= 400:
                detail = response.text[:180].replace("\n", " ")
                raise LLMError(f"provider HTTP {response.status_code}: {detail}")

            try:
                envelope = response.json()
            except ValueError as exc:
                raise LLMError("provider returned a non-JSON envelope") from exc

            content = _extract_content(envelope)
            try:
                payload = parse_payload(content)
            except ValueError as exc:
                last_error = str(exc)
                if attempt >= MAX_REPAIR_ATTEMPTS:
                    raise LLMError(f"reply rejected: {last_error}") from exc
                # One repair round-trip with the validator message appended.
                messages = messages + [
                    {"role": "assistant", "content": content[:4000]},
                    {"role": "user", "content": repair_suffix(last_error)},
                ]
                continue

            return LLMResult(
                payload=payload,
                model=cfg.model,
                latency_ms=(time.perf_counter() - started) * 1000.0,
                attempts=attempt + 1,
                usage=envelope.get("usage") or {},
                raw_chars=len(content),
            )
    finally:
        if own_client:
            await async_client.aclose()

    raise LLMError(f"reply rejected: {last_error or 'unknown reason'}")


async def key_status(cfg: Optional[LLMSettings] = None) -> dict:
    """Read-only key/credit probe for ``/api/llm/health`` (never echoes the key)."""
    cfg = cfg or default_settings
    if not cfg.configured:
        return {"configured": False, "ok": False, "reason": "no key configured"}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(f"{cfg.base_url}/key", headers=_headers(cfg))
    except httpx.HTTPError as exc:
        return {"configured": True, "ok": False, "reason": type(exc).__name__}
    if response.status_code != 200:
        return {"configured": True, "ok": False, "reason": f"HTTP {response.status_code}"}
    data = response.json().get("data", {})
    return {
        "configured": True,
        "ok": True,
        "free_tier": bool(data.get("is_free_tier")),
        "usage_usd": data.get("usage"),
        "limit_usd": data.get("limit"),
        "remaining_usd": data.get("limit_remaining"),
    }


__all__ = [
    "LLMError",
    "LLMResult",
    "MAX_REPAIR_ATTEMPTS",
    "complete_json",
    "key_status",
]
