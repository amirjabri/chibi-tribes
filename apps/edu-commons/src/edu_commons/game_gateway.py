"""The game director gateway: telemetry in, one bounded action out.

Two jobs, both deterministic and stdlib-only:

* **Telemetry → KIPU.** ``game.overpedal`` / ``game.jump`` raise heat,
  ``game.rest`` / ``game.fallow_breeze`` cool it, ``game.fish`` returns a little
  reserve; routine ``game.telemetry`` is context only and never moves the graph.
  Mapping goes through :class:`edu_commons.edu_kipu_reducer.EduEvent`, so the
  slew clamp and the fallow hysteresis are the same ones the coach uses.
* **Director turn.** A 4B model chooses exactly one token from a fixed enum
  (``CHEER``, ``TAILWIND``, ``GUST``, ``FISH_DROP``, ``TRICKSTER_BUMP``,
  ``FALLOW_BREEZE``) plus one line of at most 140 characters. Anything the
  model fails to say cleanly is replaced by a deterministic offline decision;
  when the graph is fallow-locked, ``FALLOW_BREEZE`` is chosen without asking
  the model at all.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from core.harness.canonical import canonical_json, canonical_sha256
from core.harness.charter import CharterViolation, require

from .edu_kipu_reducer import POSTURE_FALLOW
from .llm_worker import LlmWorker, LlmWorkerError
from .manifest_schema import EduCartridgeManifest

#: The only actions a director turn may return.
DIRECTOR_ACTIONS = (
    "CHEER",
    "TAILWIND",
    "GUST",
    "FISH_DROP",
    "TRICKSTER_BUMP",
    "FALLOW_BREEZE",
)

#: The action that *is* the cooldown.
FALLOW_ACTION = "FALLOW_BREEZE"

#: One director reply is one line, never more than this.
MAX_LINE_CHARS = 140

#: Decode budget handed to the local model for a director turn.
MAX_DIRECTOR_TOKENS = 100

#: Game telemetry kinds the harness understands.
TELEMETRY_KINDS = (
    "game.telemetry",
    "game.overpedal",
    "game.jump",
    "game.rest",
    "game.fish",
    "game.fallow_breeze",
)

#: Telemetry kind -> KIPU reducer event kind (``None`` = context only).
KIPU_EVENT_MAP: dict[str, str | None] = {
    "game.telemetry": None,
    "game.overpedal": "tinker_step",
    "game.jump": "tinker_step",
    "game.rest": "idle",
    "game.fallow_breeze": "idle",
    "game.fish": "recall",
}

#: Numeric telemetry fields and their legal ranges (clamped, never trusted).
NUMERIC_FIELDS = {
    "speed": (0.0, 30.0),
    "cadence": (0.0, 3.0),
    "wobble": (0.0, 1.0),
    "overpedal_streak": (0.0, 20.0),
    "distance_m": (0.0, 100000.0),
    "fish_collected": (0, 500),
    "heat": (0.0, 1.0),
    "reserves": (0.0, 1.0),
}

#: Canned, deterministic lines used whenever the model cannot answer.
CANNED_LINES = {
    "CHEER": "Nice riding — keep the wheels steady and your eyes ahead.",
    "TAILWIND": "A tailwind is at your back: feel how much less pedalling costs?",
    "GUST": "A gust rolls in from the sea — lean into it and ease off the pedals.",
    "FISH_DROP": "A fish skips across the pier ahead — can you grab it without wobbling?",
    "TRICKSTER_BUMP": "The trickster nudges your front wheel: which way will you correct?",
    "FALLOW_BREEZE": "Sea-breeze glide: coast, breathe, and let the tide carry you for a moment.",
}


@dataclass(frozen=True)
class DirectorDecision:
    """One bounded director turn: the action, the line, and how it was chosen."""

    action: str
    line: str
    source: str
    speaker: str
    model_id: str
    gate_action: str
    reason: str
    fallow_locked: bool

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "fallow_locked": bool(self.fallow_locked),
            "gate_action": self.gate_action,
            "line": self.line,
            "model_id": self.model_id,
            "reason": self.reason,
            "source": self.source,
            "speaker": self.speaker,
        }

    def digest(self) -> str:
        return canonical_sha256(self.to_canonical_dict())


def clamp_line(text: str) -> str:
    """Trim a director line to :data:`MAX_LINE_CHARS` characters."""
    line = " ".join(str(text or "").split())
    if len(line) <= MAX_LINE_CHARS:
        return line
    return line[: MAX_LINE_CHARS - 1].rstrip() + "…"


def normalize_telemetry(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    """Coerce one telemetry payload into the canonical numeric context."""
    raw = payload if isinstance(payload, Mapping) else {}
    context: dict[str, Any] = {}
    for field, (low, high) in NUMERIC_FIELDS.items():
        value = raw.get(field, 0.0)
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = 0.0
        number = min(float(high), max(float(low), number))
        context[field] = int(number) if isinstance(low, int) and isinstance(high, int) else round(number, 4)
    context["fallow_locked"] = bool(raw.get("fallow_locked", False))
    return context


def kipu_event_for(telemetry: Mapping[str, Any]) -> dict[str, Any] | None:
    """Map one game telemetry record to the KIPU event it implies (or ``None``)."""
    kind = str(telemetry.get("kind", ""))
    require(
        kind in KIPU_EVENT_MAP,
        "unknown game telemetry kind %r (known: %s)" % (kind, list(TELEMETRY_KINDS)),
    )
    mapped = KIPU_EVENT_MAP[kind]
    if mapped is None:
        return None
    if kind == "game.overpedal":
        streak = float(telemetry.get("overpedal_streak", 1.0) or 1.0)
        magnitude = min(1.0, max(0.2, streak / 6.0))
    elif kind == "game.jump":
        magnitude = 0.6
    elif kind == "game.fish":
        magnitude = 0.8
    else:
        magnitude = 1.0
    return {
        "kind": mapped,
        "magnitude": round(magnitude, 4),
        "concept_tag": kind.replace("game.", ""),
    }


def _posture(kipu_state: Any) -> str:
    """Best-effort posture read from a reducer, snapshot or mapping."""
    if kipu_state is None:
        return "NOMINAL"
    if hasattr(kipu_state, "to_cybernetic_graph_snapshot"):
        kipu_state = kipu_state.to_cybernetic_graph_snapshot()
    if isinstance(kipu_state, Mapping):
        return str(kipu_state.get("posture", "NOMINAL"))
    return str(getattr(kipu_state, "posture", "NOMINAL"))


def offline_director_action(
    context: Mapping[str, Any], allowed: Sequence[str]
) -> str:
    """Deterministic fallback choice over ``allowed`` (no model needed)."""
    heat = float(context.get("heat", 0.5))
    speed = float(context.get("speed", 0.0))
    wobble = float(context.get("wobble", 0.0))
    fish = int(context.get("fish_collected", 0))
    fallow = bool(context.get("fallow_locked", False))

    def score(action: str) -> tuple[int, int]:
        if action == FALLOW_ACTION:
            return (10, 0) if (fallow or heat >= 0.70) else (0, 1)
        if action == "GUST":
            return (3, 0) if heat >= 0.55 else (1, 0)
        if action == "TAILWIND":
            return (3, 0) if speed < 3.0 else (1, 0)
        if action == "FISH_DROP":
            return (3, 0) if fish == 0 else (1, 0)
        if action == "TRICKSTER_BUMP":
            return (3, 0) if (wobble < 0.2 and speed >= 4.0) else (1, 0)
        if action == "CHEER":
            return (2, 0)
        return (0, 0)

    order = [a for a in DIRECTOR_ACTIONS if a in set(allowed)] or list(allowed)
    best = order[0]
    best_key = (-1, -1)
    for position, action in enumerate(order):
        key = (score(action)[0], -position)
        if key > best_key:
            best_key, best = key, action
    return best


def canned_line(action: str, context: Mapping[str, Any] | None = None) -> str:
    """The deterministic line for ``action`` (fallow gets its own calm line)."""
    if action == FALLOW_ACTION or (context or {}).get("fallow_locked"):
        return CANNED_LINES[FALLOW_ACTION]
    return CANNED_LINES.get(action, CANNED_LINES["CHEER"])


def build_director_messages(
    context: Mapping[str, Any],
    *,
    speaker: str,
    player_action: str,
    allowed: Sequence[str],
    fallow_locked: bool,
) -> list[dict[str, str]]:
    """The two-message prompt for a bounded director turn."""
    rules = (
        "You are %s in a HD-2D pelican-on-a-bicycle game.\n"
        "Reply with EXACTLY one line: <ACTION> | <one calm sentence, <= %d characters>.\n"
        "ACTION must be one of: %s.\n"
        "Never write code, never list options, never exceed %d characters.\n"
    ) % (speaker, MAX_LINE_CHARS, ", ".join(allowed), MAX_LINE_CHARS)
    if fallow_locked:
        rules += "fallow_locked is true: choose FALLOW_BREEZE and a calm rest line.\n"
    system = rules
    user = "player_action: %s\ncontext: %s" % (
        player_action or "(none)",
        canonical_json(dict(context)),
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def parse_director_reply(content: str, allowed: Sequence[str]) -> tuple[str | None, str]:
    """Pull ``(action, line)`` out of a model reply, or ``(None, "")``."""
    text = (content or "").strip()
    if not text:
        return None, ""
    best: tuple[int, str] | None = None
    for name in allowed:
        match = re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name), text)
        if match is not None and (best is None or match.start() < best[0]):
            best = (match.start(), name)
    if best is None:
        return None, ""
    position, action = best
    tail = text[position + len(action):].strip()
    if tail.startswith("|"):
        tail = tail[1:].strip()
    line = ""
    for candidate in tail.splitlines():
        if candidate.strip():
            line = candidate.strip()
            break
    return action, clamp_line(line)


def handle_npc_turn(
    payload: Mapping[str, Any],
    *,
    manifest: EduCartridgeManifest,
    worker: LlmWorker | None = None,
    transport: Any = None,
    kipu_state: Any = None,
) -> DirectorDecision:
    """Answer one director request with a bounded action and one short line."""
    require(isinstance(payload, Mapping), "director payload must be a mapping")
    speaker = str(payload.get("speaker") or "harbor_director")
    raw_allowed = payload.get("allowed_actions")
    if raw_allowed is None:
        raw_allowed = list(DIRECTOR_ACTIONS)
    require(
        isinstance(raw_allowed, (list, tuple)),
        "allowed_actions must be a list, got %r" % (type(raw_allowed).__name__,),
    )
    allowed_upper = [str(name).upper() for name in raw_allowed]
    unknown = [name for name in allowed_upper if name not in DIRECTOR_ACTIONS]
    require(
        not unknown,
        "unknown director action(s) %s (known: %s)" % (unknown, list(DIRECTOR_ACTIONS)),
    )
    allowed = [name for name in DIRECTOR_ACTIONS if name in set(allowed_upper)]
    require(allowed, "allowed_actions must not be empty")

    context = normalize_telemetry(payload.get("context"))
    fallow = bool(context.get("fallow_locked")) or _posture(kipu_state) == POSTURE_FALLOW
    context["fallow_locked"] = fallow
    player_action = str(payload.get("player_action") or "")

    if fallow and FALLOW_ACTION in allowed:
        return DirectorDecision(
            action=FALLOW_ACTION,
            line=canned_line(FALLOW_ACTION, context),
            source="fallow",
            speaker=speaker,
            model_id="fallow-gate",
            gate_action="PASS",
            reason="fallow_locked",
            fallow_locked=True,
        )

    messages = build_director_messages(
        context,
        speaker=speaker,
        player_action=player_action,
        allowed=allowed,
        fallow_locked=fallow,
    )
    if worker is None:
        worker = LlmWorker(manifest, transport=transport)
    try:
        content, model_id = worker.complete(messages, max_tokens=MAX_DIRECTOR_TOKENS)
    except LlmWorkerError as exc:
        action = offline_director_action(context, allowed)
        return DirectorDecision(
            action=action,
            line=canned_line(action),
            source="offline",
            speaker=speaker,
            model_id="offline-director",
            gate_action="OFFLINE_FALLBACK",
            reason=type(exc).__name__,
            fallow_locked=fallow,
        )

    action, line = parse_director_reply(content, allowed)
    if action is None:
        fallback = offline_director_action(context, allowed)
        return DirectorDecision(
            action=fallback,
            line=canned_line(fallback),
            source="offline",
            speaker=speaker,
            model_id=model_id,
            gate_action="UNPARSEABLE_REPLY",
            reason="model reply held no allowed action token",
            fallow_locked=fallow,
        )
    return DirectorDecision(
        action=action,
        line=line or canned_line(action),
        source="llm",
        speaker=speaker,
        model_id=model_id,
        gate_action="PASS",
        reason="",
        fallow_locked=fallow,
    )


__all__ = [
    "CANNED_LINES",
    "DIRECTOR_ACTIONS",
    "DirectorDecision",
    "FALLOW_ACTION",
    "KIPU_EVENT_MAP",
    "MAX_DIRECTOR_TOKENS",
    "MAX_LINE_CHARS",
    "TELEMETRY_KINDS",
    "build_director_messages",
    "canned_line",
    "clamp_line",
    "handle_npc_turn",
    "kipu_event_for",
    "normalize_telemetry",
    "offline_director_action",
    "parse_director_reply",
]