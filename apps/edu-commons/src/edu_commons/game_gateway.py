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
import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from core.harness.canonical import canonical_json, canonical_sha256
from core.harness.charter import CharterViolation, require

from .edu_kipu_reducer import POSTURE_FALLOW
from .llm_worker import DEFAULT_TIMEOUT_S, LlmWorker, LlmWorkerError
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

#: Self-referential loop bounds: belief line, mood, expected_delta schema.
MAX_BELIEF_CHARS = 140
MAX_MOOD_CHARS = 32
MAX_DELTA_PAIRS = 3
DELTA_DIMS = frozenset({"speed", "cadence", "wobble", "heat", "reserves"})
DELTA_DIRS = frozenset({"up", "down", "stable"})
DELTA_EPS = 0.04
_DIM_ORDER = ("speed", "cadence", "wobble", "heat", "reserves")
_DELTA_ALIASES = {
    "up": "up",
    "increase": "up",
    "increasing": "up",
    "rise": "up",
    "higher": "up",
    "down": "down",
    "decrease": "down",
    "decreasing": "down",
    "fall": "down",
    "lower": "down",
    "stable": "stable",
    "same": "stable",
    "flat": "stable",
    "steady": "stable",
    "unchanged": "stable",
}
_ACTION_EXPECTED_DEFAULTS: dict[str, dict[str, str]] = {
    "TAILWIND": {"cadence": "up", "heat": "up", "speed": "up"},
    "GUST": {"heat": "down", "speed": "down", "wobble": "up"},
    "TRICKSTER_BUMP": {"speed": "down", "wobble": "up"},
    "FISH_DROP": {"reserves": "up", "speed": "stable"},
    "FALLOW_BREEZE": {"heat": "down", "reserves": "up", "speed": "down"},
    "CHEER": {"reserves": "stable", "wobble": "down"},
}
#: Static system-prefix invariants (kept first for KV-cache reuse).
STATIC_INVARIANTS = (
    "INVARIANTS: reply with exactly one JSON object and nothing else; "
    "choose one allowed ACTION; never write code, never list options; "
    "expected_delta uses at most 3 dims from speed, cadence, wobble, heat, "
    "reserves with direction up, down or stable; "
    "fallow_locked means choose FALLOW_BREEZE with a calm rest line."
)

#: Decode budget handed to the local model for a director turn.
MAX_DIRECTOR_TOKENS = 180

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
    mood: str = ""
    belief_update: str = ""
    expected_delta: Mapping[str, str] = field(default_factory=dict)
    surprise_l2: float = 0.0
    prev_hypothesis_verdict: str = "NONE"
    regime: str = ""

    def to_canonical_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "belief_update": self.belief_update,
            "expected_delta": {
                key: str(value)
                for key, value in sorted(dict(self.expected_delta).items())
            },
            "fallow_locked": bool(self.fallow_locked),
            "gate_action": self.gate_action,
            "line": self.line,
            "model_id": self.model_id,
            "mood": self.mood,
            "prev_hypothesis_verdict": self.prev_hypothesis_verdict,
            "reason": self.reason,
            "regime": self.regime,
            "source": self.source,
            "speaker": self.speaker,
            "surprise_l2": round(float(self.surprise_l2), 4),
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


def _clamp_text(value: Any, limit: int) -> str:
    """One-line text clamped to ``limit`` characters (ellipsis when cut)."""
    text = " ".join(str(value or "").replace("`", " ").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def grade_expected_delta(
    prev_expected: Mapping[str, Any] | None,
    actual_deltas: Mapping[str, Any] | None,
    eps: float = DELTA_EPS,
) -> tuple[str, str]:
    """Grade the previous turn's expected_delta against the observed deltas.

    Each actual delta maps to ``up`` (> eps), ``down`` (< -eps) or ``stable``.
    A contradictory directional prediction (``up`` vs ``down``) or a predicted
    ``stable`` when the actual move exceeds ``2 * eps`` is ``FALSIFIED``;
    otherwise the hypothesis is ``CONFIRMED``. Missing inputs -> ``NONE``.
    """
    if not isinstance(prev_expected, Mapping) or not prev_expected:
        return "NONE", "no prior hypothesis"
    if not isinstance(actual_deltas, Mapping) or not actual_deltas:
        return "NONE", "no prior hypothesis"
    checked = 0
    for dim in sorted(prev_expected, key=str):
        dim_name = str(dim).strip().lower()
        if dim_name not in DELTA_DIMS or dim_name not in actual_deltas:
            continue
        predicted = _DELTA_ALIASES.get(
            str(prev_expected.get(dim, "")).strip().lower(), ""
        )
        if predicted not in DELTA_DIRS:
            continue
        try:
            delta = float(actual_deltas[dim_name])
        except (TypeError, ValueError):
            continue
        actual_dir = "up" if delta > eps else ("down" if delta < -eps else "stable")
        checked += 1
        if predicted == "stable":
            if abs(delta) > 2 * eps:
                return (
                    "FALSIFIED",
                    "%s predicted stable but moved %+.2f" % (dim_name, delta),
                )
        elif actual_dir in ("up", "down") and actual_dir != predicted:
            return (
                "FALSIFIED",
                "%s predicted %s but moved %+.2f" % (dim_name, predicted, delta),
            )
    if checked == 0:
        return "NONE", "no comparable dimensions"
    return "CONFIRMED", "all %d hypotheses held" % checked


def sanitize_belief_update(
    value: Any, *, action: str = "", regime: str = "", fallback: str = ""
) -> str:
    """Strip fences/newlines and clamp a belief_update line to 140 chars."""
    if isinstance(value, str) and value.strip():
        return _clamp_text(value, MAX_BELIEF_CHARS)
    if fallback:
        return _clamp_text(fallback, MAX_BELIEF_CHARS)
    return _clamp_text(
        "%s: holding course in %s" % (action or "ACTION", regime or "UNKNOWN"),
        MAX_BELIEF_CHARS,
    )


def default_expected_delta(
    action: str,
    *,
    counterfactual: Mapping[str, Any] | None = None,
    observation: Sequence[float] | None = None,
) -> dict[str, str]:
    """Derive a deterministic expected_delta from a counterfactual/action."""
    action_name = str(action or "").strip().upper()
    if (
        isinstance(counterfactual, Mapping)
        and isinstance(observation, (list, tuple))
        and len(observation) == len(_DIM_ORDER)
    ):
        predicted = counterfactual.get("pred_vector")
        if isinstance(predicted, (list, tuple)) and len(predicted) == len(_DIM_ORDER):
            diffs: list[tuple[float, str, str]] = []
            for index, dim in enumerate(_DIM_ORDER):
                try:
                    delta = float(predicted[index]) - float(observation[index])
                except (TypeError, ValueError):
                    continue
                direction = (
                    "up"
                    if delta > DELTA_EPS
                    else ("down" if delta < -DELTA_EPS else "stable")
                )
                diffs.append((abs(delta), dim, direction))
            diffs.sort(key=lambda item: (-item[0], item[1]))
            chosen = {
                dim: direction for _err, dim, direction in diffs[:MAX_DELTA_PAIRS]
            }
            if chosen:
                return {key: chosen[key] for key in sorted(chosen)}
    defaults = _ACTION_EXPECTED_DEFAULTS.get(
        action_name, {"reserves": "stable", "speed": "stable"}
    )
    keys = sorted(defaults)[:MAX_DELTA_PAIRS]
    return {key: defaults[key] for key in keys}


def sanitize_expected_delta(
    value: Any,
    *,
    action: str = "",
    counterfactual: Mapping[str, Any] | None = None,
    observation: Sequence[float] | None = None,
) -> dict[str, str]:
    """Keep <= 3 valid ``(dim, dir)`` pairs; otherwise use the default."""
    clean: dict[str, str] = {}
    if isinstance(value, Mapping):
        for raw_dim, raw_dir in sorted(value.items(), key=lambda item: str(item[0])):
            dim = str(raw_dim).strip().lower()
            direction = _DELTA_ALIASES.get(str(raw_dir).strip().lower(), "")
            if dim in DELTA_DIMS and dim not in clean and direction in DELTA_DIRS:
                clean[dim] = direction
                if len(clean) >= MAX_DELTA_PAIRS:
                    break
    if clean:
        return {key: clean[key] for key in sorted(clean)}
    return default_expected_delta(
        action, counterfactual=counterfactual, observation=observation
    )


def _sanitize_self_node_for_prompt(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    clean: dict[str, Any] = {}
    for key in sorted(value, key=str):
        if len(clean) >= 10:
            break
        name = str(key)
        item = value[key]
        if name == "expected_delta" and isinstance(item, Mapping):
            delta = {
                str(dim)[:32]: str(direction)[:16]
                for dim, direction in list(
                    sorted(item.items(), key=lambda kv: str(kv[0]))
                )[:3]
            }
            if delta:
                clean[name] = delta
        elif isinstance(item, bool) or isinstance(item, (int, float)):
            clean[name] = item
        elif isinstance(item, str):
            clean[name] = item[:120]
    return clean


def _sanitize_counterfactual(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, Mapping):
        return None
    action = str(item.get("action") or "").strip().upper()
    if action not in DIRECTOR_ACTIONS:
        return None
    result: dict[str, Any] = {"action": action, "cbf_ok": bool(item.get("cbf_ok"))}
    raw_pred = item.get("pred_vector")
    if isinstance(raw_pred, (list, tuple)) and len(raw_pred) == len(_DIM_ORDER):
        try:
            pred = [round(float(value), 4) for value in raw_pred]
        except (TypeError, ValueError):
            pred = None
        if pred is not None:
            result["pred_vector"] = pred
            result["pred_heat"] = pred[3]
            result["pred_reserves"] = pred[4]
            result["pred_wobble"] = pred[2]
            return result
    for key in ("pred_heat", "pred_reserves", "pred_wobble"):
        if key in item:
            try:
                result[key] = round(float(item[key]), 4)
            except (TypeError, ValueError):
                pass
    return result


def _sanitize_jepa_observation(value: Any) -> dict[str, Any]:
    obs = value if isinstance(value, Mapping) else {}
    try:
        surprise = round(max(0.0, float(obs.get("surprise_l2", 0.0))), 4)
    except (TypeError, ValueError):
        surprise = 0.0
    drifted: list[str] = []
    raw_drifted = obs.get("drifted_dims")
    if isinstance(raw_drifted, (list, tuple)):
        for item in raw_drifted:
            if isinstance(item, str) and item not in drifted:
                drifted.append(item[:32])
            if len(drifted) >= 2:
                break
    counterfactuals: list[dict[str, Any]] = []
    raw_cfs = obs.get("counterfactuals")
    if isinstance(raw_cfs, (list, tuple)):
        for item in raw_cfs[:8]:
            clean = _sanitize_counterfactual(item)
            if clean is not None:
                counterfactuals.append(clean)
    observation: list[float] | None = None
    raw_obs = obs.get("observation")
    if isinstance(raw_obs, (list, tuple)) and len(raw_obs) == len(_DIM_ORDER):
        try:
            observation = [round(float(value), 4) for value in raw_obs]
        except (TypeError, ValueError):
            observation = None
    return {
        "counterfactuals": counterfactuals,
        "drifted_dims": drifted,
        "observation": observation,
        "regime": str(obs.get("regime") or "")[:48],
        "surprise_l2": surprise,
    }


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


def _sanitize_tribal_context(value: Any) -> dict[str, Any]:
    """Bound the shared tribal brief (R, audit flag, kula, peer decree, persona)."""
    if not isinstance(value, Mapping):
        return {}
    clean: dict[str, Any] = {}
    for key in sorted(value, key=str):
        if len(clean) >= 12:
            break
        name = str(key)[:40]
        item = value[key]
        if isinstance(item, bool) or isinstance(item, (int, float)):
            clean[name] = item
        elif isinstance(item, str):
            clean[name] = item[:140]
        elif name in (
            "kula_balances",
            "mpc_scores",
            "peer_reputation",
        ) and isinstance(item, Mapping):
            clean[name] = {
                str(actor)[:32]: round(float(amount), 4)
                for actor, amount in sorted(
                    item.items(), key=lambda entry: str(entry[0])
                )[:8]
                if isinstance(amount, (int, float))
                and not isinstance(amount, bool)
            }
        elif name in ("last_peer_decree", "peer_decree") and isinstance(item, Mapping):
            clean[name] = {
                "glyph": str(item.get("glyph", ""))[:40],
                "issuer": str(item.get("issuer", ""))[:40],
                "legacy_action": str(item.get("legacy_action", ""))[:40],
                "seq": int(item.get("seq", 0) or 0),
                "target": str(item.get("target", ""))[:40],
            }
    return clean


def _sanitize_priors(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    priors: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        text = _clamp_text(item, 120)
        if text and text not in priors:
            priors.append(text)
        if len(priors) >= 3:
            break
    return priors


def _serialize_counterfactuals(
    counterfactuals: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for item in counterfactuals:
        if not isinstance(item, Mapping) or not item.get("action"):
            continue
        serialized.append(
            {
                "action": item.get("action"),
                "cbf_ok": bool(item.get("cbf_ok")),
                "pred_heat": item.get("pred_heat"),
                "pred_reserves": item.get("pred_reserves"),
                "pred_wobble": item.get("pred_wobble"),
            }
        )
    return serialized


def build_director_messages(
    context: Mapping[str, Any],
    *,
    speaker: str,
    player_action: str,
    allowed: Sequence[str],
    fallow_locked: bool,
    self_node: Mapping[str, Any] | None = None,
    jepa_observation: Mapping[str, Any] | None = None,
    prev_hypothesis: Mapping[str, Any] | None = None,
    learned_priors: Sequence[str] | None = None,
    tribal_context: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    """The two-message prompt for a bounded, self-referential director turn."""
    priors = _sanitize_priors(learned_priors)
    prefix = STATIC_INVARIANTS + "\n"
    if priors:
        prefix += "LEARNED PRIORS:\n" + "\n".join(
            "- %s" % prior for prior in priors
        ) + "\n"
    rules = (
        prefix
        + "You are %s in a HD-2D pelican-on-a-bicycle game.\n"
        'Reply with EXACTLY one JSON object: {"action": <ACTION>, '
        '"mood": <2-3 words>, "belief_update": <one sentence, <= %d chars>, '
        '"expected_delta": {<dim>: up|down|stable}, '
        '"line": <one calm sentence, <= %d chars>}.\n'
        "ACTION must be one of: %s.\n"
        "expected_delta dims: %s (at most %d pairs).\n"
        "Never write code, never list options, never exceed %d characters.\n"
    ) % (
        speaker,
        MAX_BELIEF_CHARS,
        MAX_LINE_CHARS,
        ", ".join(allowed),
        ", ".join(_DIM_ORDER),
        MAX_DELTA_PAIRS,
        MAX_LINE_CHARS,
    )
    if fallow_locked:
        rules += "fallow_locked is true: choose FALLOW_BREEZE and a calm rest line.\n"
    brief: dict[str, Any] = {}
    self_brief = _sanitize_self_node_for_prompt(self_node)
    if self_brief:
        brief["self_node"] = self_brief
    observation = jepa_observation if isinstance(jepa_observation, Mapping) else {}
    if observation:
        brief["regime"] = str(observation.get("regime") or "")
        brief["surprise_l2"] = observation.get("surprise_l2", 0.0)
        brief["drifted_dims"] = list(observation.get("drifted_dims") or [])
        brief["counterfactuals"] = _serialize_counterfactuals(
            observation.get("counterfactuals") or []
        )
    if isinstance(prev_hypothesis, Mapping) and prev_hypothesis:
        brief["prev_hypothesis"] = {
            "prev_belief": str(prev_hypothesis.get("prev_belief") or "")[:140],
            "reason": str(prev_hypothesis.get("reason") or "")[:140],
            "verdict": str(prev_hypothesis.get("verdict") or "NONE")[:32],
        }
    tribal = _sanitize_tribal_context(tribal_context)
    if tribal:
        brief["tribal_context"] = tribal
    user_parts = [
        "player_action: %s" % (player_action or "(none)"),
        "context: %s" % canonical_json(dict(context)),
    ]
    if brief:
        user_parts.append("self_referential_brief: %s" % canonical_json(brief))
    return [
        {"role": "system", "content": rules},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def _extract_json_object(content: Any) -> dict[str, Any] | None:
    raw = str(content or "").strip()
    if not raw:
        return None
    candidates: list[str] = []
    if "```" in raw:
        unfenced = "\n".join(
            line for line in raw.splitlines() if not line.strip().startswith("```")
        ).strip()
        if unfenced:
            candidates.append(unfenced)
    candidates.append(raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start : end + 1])
    for candidate in candidates:
        try:
            decoded = json.loads(candidate)
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
        if isinstance(decoded, dict):
            return decoded
    return None


def _counterfactual_for(
    action: str, counterfactuals: Sequence[Mapping[str, Any]] | None
) -> dict[str, Any] | None:
    wanted = str(action or "").strip().upper()
    for item in counterfactuals or ():
        if (
            isinstance(item, Mapping)
            and str(item.get("action") or "").strip().upper() == wanted
        ):
            return dict(item)
    return None


def parse_director_decision(
    content: str,
    allowed: Sequence[str],
    *,
    counterfactuals: Sequence[Mapping[str, Any]] | None = None,
    observation: Sequence[float] | None = None,
    regime: str = "",
) -> dict[str, Any] | None:
    """Coerce a model reply (JSON or legacy ``ACTION | line``) into a decision."""
    parsed = _extract_json_object(content)
    action: str | None = None
    line = ""
    mood_raw: Any = None
    belief_raw: Any = None
    delta_raw: Any = None
    if parsed is not None:
        raw_action = str(parsed.get("action") or "").strip().upper()
        if raw_action in allowed:
            action = raw_action
        else:
            legacy_action, legacy_line = parse_director_reply(content, allowed)
            if legacy_action is not None:
                action, line = legacy_action, legacy_line
        if action is not None:
            raw_line = parsed.get("line")
            if isinstance(raw_line, str) and raw_line.strip():
                line = str(raw_line)
            mood_raw = parsed.get("mood")
            belief_raw = parsed.get("belief_update")
            delta_raw = parsed.get("expected_delta")
    if action is None:
        legacy_action, legacy_line = parse_director_reply(content, allowed)
        if legacy_action is not None:
            action, line = legacy_action, legacy_line
    if action is None:
        return None
    chosen = _counterfactual_for(action, counterfactuals)
    return {
        "action": action,
        "line": clamp_line(line or canned_line(action)),
        "mood": _clamp_text(mood_raw, MAX_MOOD_CHARS) or "steady",
        "belief_update": sanitize_belief_update(
            belief_raw, action=action, regime=regime
        ),
        "expected_delta": sanitize_expected_delta(
            delta_raw,
            action=action,
            counterfactual=chosen,
            observation=observation,
        ),
    }


def _director_timeout_s() -> float:
    raw = os.environ.get("URP_LLM_TIMEOUT", "").strip()
    if not raw:
        return DEFAULT_TIMEOUT_S
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_S
    return value if value > 0 else DEFAULT_TIMEOUT_S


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

    self_node = _sanitize_self_node_for_prompt(payload.get("self_node"))
    jepa_observation = _sanitize_jepa_observation(payload.get("jepa_observation"))
    raw_prev = payload.get("prev_hypothesis")
    prev_hypothesis = (
        {
            "verdict": str(raw_prev.get("verdict") or "NONE")[:32],
            "reason": str(raw_prev.get("reason") or "")[:140],
            "prev_belief": str(raw_prev.get("prev_belief") or "")[:140],
        }
        if isinstance(raw_prev, Mapping)
        else {}
    )
    prev_verdict = prev_hypothesis.get("verdict", "NONE")
    regime = jepa_observation.get("regime", "")
    surprise_l2 = float(jepa_observation.get("surprise_l2", 0.0) or 0.0)
    observation = jepa_observation.get("observation")
    counterfactuals = jepa_observation.get("counterfactuals") or []
    learned_priors = _sanitize_priors(payload.get("learned_priors"))
    tribal_context = _sanitize_tribal_context(payload.get("tribal_context"))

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
            mood="calm",
            belief_update="glide and breathe; ease off the pedals",
            expected_delta={"heat": "down", "reserves": "up", "speed": "down"},
            surprise_l2=round(surprise_l2, 4),
            prev_hypothesis_verdict=prev_verdict,
            regime=regime or "FALLOW_GLIDE",
        )

    messages = build_director_messages(
        context,
        speaker=speaker,
        player_action=player_action,
        allowed=allowed,
        fallow_locked=fallow,
        self_node=self_node,
        jepa_observation=jepa_observation,
        prev_hypothesis=prev_hypothesis,
        learned_priors=learned_priors,
        tribal_context=tribal_context,
    )

    def fallback_decision(
        action: str, gate: str, reason: str, model_id: str
    ) -> DirectorDecision:
        chosen = _counterfactual_for(action, counterfactuals)
        belief = sanitize_belief_update(
            None,
            action=action,
            regime=regime,
            fallback="%s: choosing %s in %s (%s)"
            % (
                "offline fallback" if gate == "OFFLINE_FALLBACK" else "reply unreadable",
                action,
                regime or "UNKNOWN",
                prev_verdict or "NONE",
            ),
        )
        return DirectorDecision(
            action=action,
            line=canned_line(action),
            source="offline",
            speaker=speaker,
            model_id=model_id,
            gate_action=gate,
            reason=reason,
            fallow_locked=fallow,
            mood="calm" if fallow else "steady",
            belief_update=belief,
            expected_delta=sanitize_expected_delta(
                None, action=action, counterfactual=chosen, observation=observation
            ),
            surprise_l2=round(surprise_l2, 4),
            prev_hypothesis_verdict=prev_verdict,
            regime=regime,
        )

    if worker is None:
        worker = LlmWorker(
            manifest,
            transport=transport,
            timeout_s=_director_timeout_s(),
        )
    try:
        content, model_id = worker.complete(messages, max_tokens=MAX_DIRECTOR_TOKENS)
    except LlmWorkerError as exc:
        action = offline_director_action(context, allowed)
        return fallback_decision(
            action, "OFFLINE_FALLBACK", type(exc).__name__, "offline-director"
        )

    parsed = parse_director_decision(
        content,
        allowed,
        counterfactuals=counterfactuals,
        observation=observation,
        regime=regime,
    )
    if parsed is None:
        fallback = offline_director_action(context, allowed)
        return fallback_decision(
            fallback,
            "UNPARSEABLE_REPLY",
            "model reply held no allowed action token",
            model_id,
        )
    return DirectorDecision(
        action=parsed["action"],
        line=parsed["line"] or canned_line(parsed["action"]),
        source="llm",
        speaker=speaker,
        model_id=model_id,
        gate_action="PASS",
        reason="",
        fallow_locked=fallow,
        mood=parsed["mood"],
        belief_update=parsed["belief_update"],
        expected_delta=parsed["expected_delta"],
        surprise_l2=round(surprise_l2, 4),
        prev_hypothesis_verdict=prev_verdict,
        regime=regime,
    )


__all__ = [
    "CANNED_LINES",
    "DELTA_DIMS",
    "DELTA_DIRS",
    "DIRECTOR_ACTIONS",
    "DirectorDecision",
    "FALLOW_ACTION",
    "KIPU_EVENT_MAP",
    "MAX_BELIEF_CHARS",
    "MAX_DELTA_PAIRS",
    "MAX_DIRECTOR_TOKENS",
    "MAX_LINE_CHARS",
    "STATIC_INVARIANTS",
    "TELEMETRY_KINDS",
    "build_director_messages",
    "canned_line",
    "clamp_line",
    "default_expected_delta",
    "grade_expected_delta",
    "handle_npc_turn",
    "kipu_event_for",
    "normalize_telemetry",
    "offline_director_action",
    "parse_director_decision",
    "parse_director_reply",
    "sanitize_belief_update",
    "sanitize_expected_delta",
]