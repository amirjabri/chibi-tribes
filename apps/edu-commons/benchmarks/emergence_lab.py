"""Headless 500-tick tribal emergence laboratory.

Pits closed-loop simulated riders (``steady_flow``, ``hoarding_sprinter``,
``chaos_boundary`` or the default 50-tick ``rotating_cohort``) against the
three cybernetic organisms in :class:`edu_commons.tribal_circle.TribalCircle`
and quantifies whether the collective stays at the edge of chaos or collapses.

The runner is **100% pure Python stdlib** on top of ``edu_commons`` and only
imports the JEPA sidecar lazily when ``mode="sidecar"`` or ``"compare"``
spawns an ephemeral loopback server. It makes zero external LLM/network calls
and writes no wall-clock timestamps, so identical seeds produce byte-identical
JSON/Markdown reports across hash seeds.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.game_gateway import DIRECTOR_ACTIONS  # noqa: E402
from edu_commons.glyph_bus import GLYPH_TO_LEGACY_ACTION  # noqa: E402
from edu_commons.jepa_advisory import (  # noqa: E402
    CBF_HEAT_LIMIT,
    CBF_RESERVES_FLOOR,
    DIMS,
    advisory_for,
    classify_regime,
    score_counterfactuals,
)
from edu_commons.manifest_schema import (  # noqa: E402
    EduCartridgeManifest,
    load_manifest,
)
from edu_commons.tribal_circle import (  # noqa: E402
    BROKER_ROTATION,
    ORGANISM_ROSTER,
    TOTAL_KULA,
    TribalCircle,
    consolidate_tribe,
)

SCHEMA_VERSION = "1.0"
STUDENT_ID = "emergence_lab"
REPORT_JSON_FILENAME = "emergence_report.json"
REPORT_MD_FILENAME = "EMERGENCE_REPORT.md"
ARCHETYPES = (
    "steady_flow",
    "hoarding_sprinter",
    "chaos_boundary",
    "rotating_cohort",
)
COHORT_CYCLE = ("steady_flow", "hoarding_sprinter", "chaos_boundary")
MODES = ("analytic", "sidecar", "compare")
ACTIVE_KULA_ACTORS = ("player",) + tuple(ORGANISM_ROSTER)
EDGE_OF_CHAOS_LOW = 0.45
EDGE_OF_CHAOS_HIGH = 0.82
HIVE_LOCK_R = 0.88
FALLOW_LOCK_POSTURE = "FALLOW_LOCK"
ROLE_PREFERENCES: dict[str, tuple[str, ...]] = {
    "harbor_keeper": ("TAILWIND", "CHEER", "GUST", "FALLOW_BREEZE"),
    "tide_weaver": ("FISH_DROP", "CHEER", "GUST", "FALLOW_BREEZE"),
    "seat6_trickster": ("TRICKSTER_BUMP", "GUST", "CHEER", "FALLOW_BREEZE"),
}
ACTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "TAILWIND": ("tailwind", "flow", "speed", "cadence", "momentum"),
    "GUST": ("gust", "wobble", "overpedal", "heat", "cool"),
    "FISH_DROP": ("fish", "reserve", "kula", "tide", "circulate"),
    "TRICKSTER_BUMP": ("trickster", "bump", "sync", "lock", "audit", "seat6"),
    "CHEER": ("cheer", "steady", "cruise", "balance", "recovery"),
    "FALLOW_BREEZE": ("fallow", "breeze", "rest", "hush", "coast"),
}
#: Six-state probe grid used to measure per-epoch predictor divergence.
PROBE_GRID: tuple[dict[str, Any], ...] = (
    {
        "name": "calm_cruise",
        "speed": 5.2,
        "cadence": 1.3,
        "wobble": 0.10,
        "heat": 0.30,
        "reserves": 0.72,
        "mode": "ACTIVE",
        "overpedal_streak": 0.0,
        "order_param_R": 0.60,
        "hoard_share": 0.25,
    },
    {
        "name": "overpedal",
        "speed": 10.8,
        "cadence": 2.85,
        "wobble": 0.55,
        "heat": 0.58,
        "reserves": 0.42,
        "mode": "OVERPEDAL",
        "overpedal_streak": 8.0,
        "order_param_R": 0.78,
        "hoard_share": 0.45,
    },
    {
        "name": "wobble",
        "speed": 4.5,
        "cadence": 1.05,
        "wobble": 0.90,
        "heat": 0.48,
        "reserves": 0.55,
        "mode": "ACTIVE",
        "overpedal_streak": 2.0,
        "order_param_R": 0.55,
        "hoard_share": 0.35,
    },
    {
        "name": "high_sync",
        "speed": 7.5,
        "cadence": 1.8,
        "wobble": 0.22,
        "heat": 0.42,
        "reserves": 0.58,
        "mode": "ACTIVE",
        "overpedal_streak": 0.0,
        "order_param_R": 0.92,
        "hoard_share": 0.30,
    },
    {
        "name": "high_hoard",
        "speed": 9.5,
        "cadence": 2.4,
        "wobble": 0.35,
        "heat": 0.62,
        "reserves": 0.36,
        "mode": "ACTIVE",
        "overpedal_streak": 5.0,
        "order_param_R": 0.84,
        "hoard_share": 0.68,
    },
    {
        "name": "recovery",
        "speed": 3.4,
        "cadence": 0.85,
        "wobble": 0.12,
        "heat": 0.28,
        "reserves": 0.80,
        "mode": "RECOVERY",
        "overpedal_streak": 0.0,
        "order_param_R": 0.50,
        "hoard_share": 0.22,
    },
)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clamp01(value: Any, default: float = 0.0) -> float:
    return _clamp(_as_float(value, default), 0.0, 1.0)


def _round4(value: Any) -> float:
    return round(_as_float(value, 0.0), 4)


def _mean(values: Sequence[float], default: float = 0.0) -> float:
    if not values:
        return default
    return sum(float(value) for value in values) / len(values)


def _canonical_json(payload: Any) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


class _FastSimArchive:
    """Benchmark-local archive writer with a per-path sequence cache.

    ``edu_commons.sim_archive.SimArchive`` re-reads the whole JSONL when a new
    instance asks for ``count()``; the lab currently archives 3 records per tick
    and 500 ticks would otherwise be O(n^2). The on-disk records are identical.
    """

    _counts: dict[str, int] = {}

    def __init__(self, path: Path | str, env: Mapping[str, str] | None = None):
        self.path = Path(path)

    def _key(self) -> str:
        return str(self.path.resolve())

    def count(self) -> int:
        key = self._key()
        if key not in self._counts:
            total = 0
            if self.path.is_file():
                with self.path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        if line.strip():
                            total += 1
            self._counts[key] = total
        return self._counts[key]

    def append(self, record: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(record, Mapping):
            raise TypeError("archive records must be mappings")
        key = self._key()
        seq = self.count() + 1
        stored: dict[str, Any] = {"seq": seq}
        for field, value in record.items():
            text = str(field)
            if text == "seq":
                raise ValueError("archive records may not set 'seq' themselves")
            stored[text] = value
        line = _canonical_json(stored)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        self._counts[key] = seq
        return stored

    def read_all(self) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        if not self.path.is_file():
            return records
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if text:
                    records.append(json.loads(text))
        return records


class SimulatedPlayer:
    """Closed-loop rider whose archetype is switched by the experiment."""

    def __init__(
        self, archetype: str = "rotating_cohort", seed: int = 42
    ) -> None:
        if archetype not in ARCHETYPES:
            raise ValueError(
                "unknown archetype %r (expected one of %s)"
                % (archetype, ", ".join(ARCHETYPES))
            )
        self.archetype = archetype
        self.seed = int(seed)
        self._rng = random.Random(self.seed)
        self._tick = 0
        self._last_archetype: str | None = None
        self._coast_remaining = 0
        self._damp_remaining = 0
        self._chaos_index = 0
        self._chaos_state = "wobble_spike"
        self._chaos_remaining = 0
        self._chaos_gift_pending = False
        self._chaos_gift_to: str | None = None
        self._overpedal_streak = 0.0
        self._distance_m = 0.0
        self._fish_collected = 0

    def active_archetype(self, tick: int | None = None) -> str:
        tick = self._tick if tick is None else max(0, int(tick))
        if self.archetype == "rotating_cohort":
            return COHORT_CYCLE[(tick // 50) % len(COHORT_CYCLE)]
        return self.archetype

    def _begin_phase(self, archetype: str) -> None:
        self._last_archetype = archetype
        self._coast_remaining = 0
        self._damp_remaining = 0
        self._chaos_index = 0
        self._chaos_state = "wobble_spike"
        self._chaos_remaining = 0
        self._chaos_gift_pending = False
        self._chaos_gift_to = None
        self._overpedal_streak = 0.0

    def _receive_decree(self, decree: Mapping[str, Any]) -> tuple[str, str]:
        glyph = str(decree.get("glyph") or "").strip().upper()
        legacy = str(decree.get("legacy_action") or "").strip().upper()
        if not glyph and legacy:
            glyph = "FALLOW_HUSH" if legacy == "FALLOW_BREEZE" else ""
        return glyph, legacy

    def _steady_flow(
        self, tick: int, balances: Mapping[str, float]
    ) -> dict[str, Any]:
        gift_to: str | None = None
        gift_amount = 0.0
        if self._coast_remaining > 0:
            speed = 3.5
            cadence = 0.8
            wobble = 0.06
            mode = "RECOVERY"
            fallow_locked = True
            player_action = "rest_coast"
            self._coast_remaining -= 1
            self._overpedal_streak = 0.0
        else:
            speed = round(5.0 + 1.5 * self._rng.random(), 4)
            cadence = round(1.2 + 0.4 * self._rng.random(), 4)
            wobble = round(0.05 + 0.13 * self._rng.random(), 4)
            mode = "ACTIVE"
            fallow_locked = False
            player_action = "cruising_steady"
            self._overpedal_streak = 0.0
        if (tick + 1) % 8 == 0 and _as_float(balances.get("player"), 0.0) > 2.5:
            if BROKER_ROTATION:
                gift_to = min(
                    BROKER_ROTATION,
                    key=lambda organism: (
                        _as_float(balances.get(organism), 0.0),
                        organism,
                    ),
                )
                gift_amount = 0.35
        return {
            "cadence": cadence,
            "fallow_locked": fallow_locked,
            "kula_gift_amount": gift_amount,
            "kula_gift_to": gift_to,
            "mode": mode,
            "player_action": player_action,
            "speed": speed,
            "wobble": wobble,
        }

    def _hoarding_sprinter(self) -> dict[str, Any]:
        if self._damp_remaining > 0:
            speed = round(7.0 + 1.0 * self._rng.random(), 4)
            cadence = round(0.8 + 0.2 * self._rng.random(), 4)
            wobble = round(0.30 + 0.10 * self._rng.random(), 4)
            mode = "RECOVERY"
            player_action = "rest_coast"
            self._damp_remaining -= 1
            self._overpedal_streak = max(
                0.0, self._overpedal_streak - 1.0
            )
        else:
            speed = round(10.5 + 1.0 * self._rng.random(), 4)
            cadence = round(2.6 + 0.4 * self._rng.random(), 4)
            wobble = round(0.45 + 0.30 * self._rng.random(), 4)
            mode = "OVERPEDAL"
            player_action = "sprint_max"
            self._overpedal_streak = min(
                20.0, self._overpedal_streak + 1.0
            )
        return {
            "cadence": cadence,
            "fallow_locked": False,
            "kula_gift_amount": 0.0,
            "kula_gift_to": None,
            "mode": mode,
            "player_action": player_action,
            "speed": speed,
            "wobble": wobble,
        }

    def _chaos_boundary(self) -> dict[str, Any]:
        if self._chaos_remaining <= 0:
            states = ("wobble_spike", "stall", "kula_burst")
            self._chaos_state = states[self._chaos_index % len(states)]
            self._chaos_index += 1
            self._chaos_remaining = int(self._rng.randint(7, 11))
            if self._chaos_state == "kula_burst":
                self._chaos_gift_pending = True
                self._chaos_gift_to = (
                    BROKER_ROTATION[self._rng.randrange(len(BROKER_ROTATION))]
                    if BROKER_ROTATION
                    else None
                )
            else:
                self._chaos_gift_pending = False
                self._chaos_gift_to = None
        state = self._chaos_state
        gift_to: str | None = None
        gift_amount = 0.0
        if state == "wobble_spike":
            speed = round(5.5 + 1.5 * self._rng.random(), 4)
            cadence = round(1.3 + 0.5 * self._rng.random(), 4)
            wobble = round(0.75 + 0.20 * self._rng.random(), 4)
            mode = "ACTIVE"
            player_action = "wobble_spike"
            self._overpedal_streak = 4.0
        elif state == "stall":
            speed = 0.4
            cadence = 0.1
            wobble = round(0.08 + 0.10 * self._rng.random(), 4)
            mode = "STALLED"
            player_action = "rest_stall"
            self._overpedal_streak = 0.0
        else:
            speed = round(5.0 + 1.0 * self._rng.random(), 4)
            cadence = round(1.2 + 0.4 * self._rng.random(), 4)
            wobble = round(0.15 + 0.20 * self._rng.random(), 4)
            mode = "ACTIVE"
            player_action = "kula_burst"
            self._overpedal_streak = 1.0
            if self._chaos_gift_pending and self._chaos_gift_to:
                gift_to = self._chaos_gift_to
                gift_amount = 1.2
                self._chaos_gift_pending = False
        self._chaos_remaining -= 1
        return {
            "cadence": cadence,
            "fallow_locked": False,
            "kula_gift_amount": gift_amount,
            "kula_gift_to": gift_to,
            "mode": mode,
            "player_action": player_action,
            "speed": speed,
            "wobble": wobble,
        }

    def next(
        self,
        *,
        last_decree: Mapping[str, Any] | None = None,
        last_kula_balances: Mapping[str, float] | None = None,
    ) -> dict[str, Any]:
        tick = self._tick
        self._tick += 1
        archetype = self.active_archetype(tick)
        if archetype != self._last_archetype:
            self._begin_phase(archetype)
        decree = last_decree if isinstance(last_decree, Mapping) else {}
        balances = (
            last_kula_balances
            if isinstance(last_kula_balances, Mapping)
            else {}
        )
        glyph, _legacy = self._receive_decree(decree)
        if glyph == "FALLOW_HUSH" and archetype == "steady_flow":
            self._coast_remaining = 2
        if (
            glyph in ("SEAT6_DAMP", "FALLOW_HUSH")
            and archetype == "hoarding_sprinter"
        ):
            self._damp_remaining = 3
        if archetype == "steady_flow":
            payload = self._steady_flow(tick, balances)
        elif archetype == "hoarding_sprinter":
            payload = self._hoarding_sprinter()
        else:
            payload = self._chaos_boundary()

        speed = _clamp(_as_float(payload["speed"]), 0.0, 11.5)
        cadence = _clamp(_as_float(payload["cadence"]), 0.0, 3.0)
        wobble = _clamp01(payload["wobble"])
        self._distance_m = min(
            100000.0, self._distance_m + speed * 0.1
        )
        if speed >= 4.0 and wobble < 0.5:
            self._fish_collected = min(500, self._fish_collected + 1)
        context = {
            "cadence": round(cadence, 4),
            "distance_m": round(self._distance_m, 4),
            "fallow_locked": bool(payload["fallow_locked"]),
            "fish_collected": int(self._fish_collected),
            "heat": round(0.35 + 0.25 * wobble, 4),
            "mode": str(payload["mode"]),
            "overpedal_streak": round(
                _clamp(self._overpedal_streak, 0.0, 20.0), 4
            ),
            "reserves": round(0.65 - 0.15 * wobble, 4),
            "speed": round(speed, 4),
            "wobble": round(wobble, 4),
        }
        return {
            "context": context,
            "kula_gift_amount": round(
                _as_float(payload["kula_gift_amount"]), 4
            ),
            "kula_gift_to": payload["kula_gift_to"],
            "player_action": str(payload["player_action"]),
        }


def _extract_json_after(text: str, marker: str) -> dict[str, Any]:
    index = text.find(marker)
    if index < 0:
        return {}
    raw = text[index + len(marker) :].lstrip()
    try:
        value, _end = json.JSONDecoder().raw_decode(raw)
    except (json.JSONDecodeError, ValueError):
        return {}
    return dict(value) if isinstance(value, Mapping) else {}


def _parse_allowed_actions(system_text: str) -> list[str]:
    match = re.search(r"ACTION must be one of:\s*([^.\n]+)", system_text)
    raw = match.group(1) if match else ""
    actions = [
        token.strip().upper()
        for token in raw.split(",")
        if token.strip()
    ]
    filtered = [action for action in actions if action in DIRECTOR_ACTIONS]
    return filtered or list(DIRECTOR_ACTIONS)


def _parse_learned_priors(system_text: str) -> list[str]:
    match = re.search(
        r"LEARNED PRIORS:\n(.*?)(?:\nYou are |\nACTION must |\Z)",
        system_text,
        flags=re.S,
    )
    if not match:
        return []
    priors: list[str] = []
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            text = stripped[2:].strip()
            if text:
                priors.append(text)
    return priors


class DeterministicTribalLLM:
    """Fast local cortical stub compatible with ``TribalCircle.step``."""

    MODEL_ID = "emergence-deterministic-cortex-v1"

    def __init__(self, seed: int = 42) -> None:
        self.seed = int(seed)
        self.calls = 0

    @staticmethod
    def _split_messages(
        messages: Sequence[Mapping[str, Any]],
    ) -> tuple[str, str]:
        system_parts: list[str] = []
        user_parts: list[str] = []
        for message in messages or ():
            if not isinstance(message, Mapping):
                continue
            role = str(message.get("role") or "")
            content = str(message.get("content") or "")
            if role == "system":
                system_parts.append(content)
            elif role == "user":
                user_parts.append(content)
        return "\n".join(system_parts), "\n".join(user_parts)

    def _action_score(
        self,
        action: str,
        *,
        speaker: str,
        cf_map: Mapping[str, Mapping[str, Any]],
        regime: str,
        surprise: float,
        audit: bool,
        heat: float,
        reserves: float,
        priors: Sequence[str],
        mpc_bonus: Mapping[str, float],
        position: int,
        previous_action: str,
        previous_verdict: str,
    ) -> float:
        cf = cf_map.get(action) or {}
        pred_heat = _clamp01(cf.get("pred_heat"), heat)
        pred_reserves = _clamp01(cf.get("pred_reserves"), reserves)
        pred_wobble = _clamp01(cf.get("pred_wobble"), 0.0)
        score = 1.5 * pred_reserves - 2.2 * pred_heat - 0.6 * pred_wobble
        if cf.get("cbf_ok"):
            score += 0.75
        preferences = ROLE_PREFERENCES.get(
            speaker, ROLE_PREFERENCES["harbor_keeper"]
        )
        if action in preferences:
            score += 0.65 - 0.14 * preferences.index(action)
        regime_bonus = {
            "OVERPEDAL_SPIRAL": {
                "FALLOW_BREEZE": 0.85,
                "GUST": 0.50,
                "FISH_DROP": 0.35,
                "CHEER": 0.25,
                "TAILWIND": -0.65,
                "TRICKSTER_BUMP": -0.15,
            },
            "WOBBLE_INSTABILITY": {
                "GUST": 0.65,
                "CHEER": 0.35,
                "FALLOW_BREEZE": 0.45,
                "TRICKSTER_BUMP": 0.30,
                "TAILWIND": -0.50,
            },
            "STALLED_IDLE": {
                "TAILWIND": 0.55,
                "FISH_DROP": 0.35,
                "CHEER": 0.10,
                "FALLOW_BREEZE": -0.25,
                "GUST": -0.20,
            },
        }
        if regime == "FALLOW_GLIDE":
            score += 0.90 if action == "FALLOW_BREEZE" else -0.20
        elif regime in regime_bonus:
            score += regime_bonus[regime].get(action, 0.0)
        else:
            score += 0.15 if action in ("CHEER", "TAILWIND", "FISH_DROP") else 0.0
        if audit:
            if speaker == "seat6_trickster":
                score += 0.55 if action == "TRICKSTER_BUMP" else 0.0
            elif action in ("GUST", "CHEER", "FALLOW_BREEZE"):
                score += 0.20
        if surprise >= 0.25:
            if speaker == "seat6_trickster" and action == "TRICKSTER_BUMP":
                score += 0.25
            elif action in ("GUST", "CHEER", "FALLOW_BREEZE"):
                score += 0.10
        if heat >= 0.62 or reserves <= 0.38:
            score += {
                "FALLOW_BREEZE": 0.45,
                "CHEER": 0.20,
                "FISH_DROP": 0.15,
                "TAILWIND": -0.25,
                "TRICKSTER_BUMP": -0.10,
            }.get(action, 0.0)
        for prior in priors:
            lowered = prior.lower()
            keywords = ACTION_KEYWORDS.get(action, ())
            if any(keyword in lowered for keyword in keywords):
                score += 0.18
        score += _as_float(mpc_bonus.get(action), 0.0)
        if previous_verdict == "FALSIFIED":
            score += -0.15 if action == previous_action else 0.04
        tie = ((self.calls * 31 + self.seed + position * 17) % 13) * 1e-5
        return score + tie - 1e-6 * position

    def _select_action(
        self,
        *,
        speaker: str,
        allowed: Sequence[str],
        brief: Mapping[str, Any],
        context: Mapping[str, Any],
        priors: Sequence[str],
        fallow: bool,
    ) -> tuple[str, list[dict[str, Any]]]:
        counterfactuals = brief.get("counterfactuals")
        if not isinstance(counterfactuals, list):
            counterfactuals = []
        cf_map = {
            str(item.get("action") or "").upper(): item
            for item in counterfactuals
            if isinstance(item, Mapping)
        }
        if fallow and "FALLOW_BREEZE" in allowed:
            return "FALLOW_BREEZE", counterfactuals
        safe = [
            action
            for action in allowed
            if bool((cf_map.get(action) or {}).get("cbf_ok"))
        ]
        candidates = safe or list(allowed)
        if not candidates:
            return "CHEER", counterfactuals
        regime = str(brief.get("regime") or "UNKNOWN").upper()
        surprise = _as_float(brief.get("surprise_l2"), 0.0)
        tribal = brief.get("tribal_context")
        tribal = tribal if isinstance(tribal, Mapping) else {}
        audit = bool(tribal.get("seat6_audit_active"))
        self_node = brief.get("self_node")
        self_node = self_node if isinstance(self_node, Mapping) else {}
        previous = brief.get("prev_hypothesis")
        previous = previous if isinstance(previous, Mapping) else {}
        previous_verdict = str(previous.get("verdict") or "").upper()
        previous_action = str(self_node.get("last_action") or "").upper()
        heat = _clamp01(
            context.get("heat"), _clamp01(self_node.get("heat"), 0.5)
        )
        reserves = _clamp01(
            context.get("reserves"),
            _clamp01(self_node.get("reserves"), 0.5),
        )
        mpc_raw = tribal.get("mpc_scores")
        mpc_bonus: dict[str, float] = {}
        if isinstance(mpc_raw, Mapping):
            values = [_as_float(value) for value in mpc_raw.values()]
            low = min(values) if values else 0.0
            high = max(values) if values else 0.0
            span = max(1e-6, high - low)
            for glyph, value in mpc_raw.items():
                legacy = GLYPH_TO_LEGACY_ACTION.get(str(glyph).upper())
                if not legacy:
                    continue
                normalized = (_as_float(value) - low) / span
                mpc_bonus[legacy] = max(
                    mpc_bonus.get(legacy, 0.0), 0.15 * normalized
                )
        best_action = candidates[0]
        best_key: tuple[float, int] | None = None
        for position, action in enumerate(candidates):
            score = self._action_score(
                action,
                speaker=speaker,
                cf_map=cf_map,
                regime=regime,
                surprise=surprise,
                audit=audit,
                heat=heat,
                reserves=reserves,
                priors=priors,
                mpc_bonus=mpc_bonus,
                position=position,
                previous_action=previous_action,
                previous_verdict=previous_verdict,
            )
            key = (score, -position)
            if best_key is None or key > best_key:
                best_key = key
                best_action = action
        return best_action, counterfactuals

    @staticmethod
    def _expected_delta(
        action: str,
        context: Mapping[str, Any],
        cf_map: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, str]:
        current = [
            _clamp01(_as_float(context.get("speed")) / 11.5),
            _clamp01(_as_float(context.get("cadence")) / 3.0),
            _clamp01(context.get("wobble")),
            _clamp01(context.get("heat"), 0.5),
            _clamp01(context.get("reserves"), 0.5),
        ]
        cf = cf_map.get(action) or {}
        predicted = cf.get("pred_vector")
        if isinstance(predicted, (list, tuple)) and len(predicted) == len(DIMS):
            differences = [
                (DIMS[index], _as_float(predicted[index]) - current[index])
                for index in range(len(DIMS))
            ]
            ranked = sorted(
                range(len(differences)),
                key=lambda index: (-abs(differences[index][1]), index),
            )[:3]
            delta: dict[str, str] = {}
            for index in ranked:
                name, value = differences[index]
                delta[name] = (
                    "up"
                    if value > 0.02
                    else ("down" if value < -0.02 else "stable")
                )
            return delta
        return {
            "FALLOW_BREEZE": {
                "heat": "down",
                "speed": "down",
                "reserves": "up",
            },
            "GUST": {"speed": "down", "wobble": "up", "heat": "down"},
            "TAILWIND": {
                "speed": "up",
                "cadence": "up",
                "wobble": "down",
            },
            "FISH_DROP": {
                "speed": "up",
                "reserves": "up",
                "wobble": "down",
            },
            "TRICKSTER_BUMP": {
                "wobble": "up",
                "speed": "down",
                "heat": "down",
            },
            "CHEER": {"wobble": "down", "heat": "down", "reserves": "up"},
        }.get(action, {"heat": "down", "reserves": "up"})

    def complete(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        max_tokens: int = 180,
    ) -> tuple[str, str]:
        self.calls += 1
        system_text, user_text = self._split_messages(messages)
        allowed = _parse_allowed_actions(system_text)
        speaker_match = re.search(
            r"You are ([a-z0-9_]+) in a HD-2D", system_text
        )
        speaker = (
            speaker_match.group(1) if speaker_match else "harbor_keeper"
        )
        context = _extract_json_after(user_text, "context: ")
        brief = _extract_json_after(user_text, "self_referential_brief: ")
        priors = _parse_learned_priors(system_text)
        fallow = bool(
            context.get("fallow_locked")
            or "fallow_locked is true" in system_text.lower()
        )
        chosen, counterfactuals = self._select_action(
            speaker=speaker,
            allowed=allowed,
            brief=brief,
            context=context,
            priors=priors,
            fallow=fallow,
        )
        cf_map = {
            str(item.get("action") or "").upper(): item
            for item in counterfactuals
            if isinstance(item, Mapping)
        }
        expected_delta = self._expected_delta(chosen, context, cf_map)
        regime = str(brief.get("regime") or "UNKNOWN").upper()
        surprise = _as_float(brief.get("surprise_l2"), 0.0)
        if chosen == "FALLOW_BREEZE":
            mood = "calm glide"
            line = "Rest in the hush; the circle will wake soon."
        elif chosen == "GUST":
            mood = "alert balance"
            line = "Let the gust pass and steady the bars."
        elif chosen == "TRICKSTER_BUMP":
            mood = "audit curious"
            line = "A gentle bump wakes the sleepy lock."
        elif chosen == "TAILWIND":
            mood = "steady flow"
            line = "Lean into the tailwind and keep the spin smooth."
        elif chosen == "FISH_DROP":
            mood = "generous tide"
            line = "Share the tide and keep the circle fed."
        else:
            mood = "warm cheer"
            line = "Hold the rhythm and breathe with the circle."
        belief = "%s in %s (surprise %.2f, priors %d)" % (
            chosen,
            regime,
            surprise,
            len(priors),
        )
        if priors:
            belief += ": " + priors[0][:48]
        payload = {
            "action": chosen,
            "belief_update": belief[:120],
            "expected_delta": expected_delta,
            "line": line[:90],
            "mood": mood,
        }
        return (
            json.dumps(payload, sort_keys=True, separators=(",", ":")),
            self.MODEL_ID,
        )


def _probe_choice(
    organism_id: str,
    counterfactuals: Sequence[Mapping[str, Any]],
    probe: Mapping[str, Any],
    regime: str,
) -> str:
    items = [item for item in counterfactuals if isinstance(item, Mapping)]
    if not items:
        return "CHEER"
    safe = [item for item in items if item.get("cbf_ok")] or items
    safe_actions = [
        str(item.get("action") or "").upper() for item in safe
    ]
    if probe.get("mode") == "RECOVERY":
        ordered = (
            "FALLOW_BREEZE",
            "FISH_DROP",
            "CHEER",
            "GUST",
            "TAILWIND",
            "TRICKSTER_BUMP",
        )
    elif regime == "OVERPEDAL_SPIRAL" or _as_float(probe.get("heat")) >= 0.60:
        ordered = (
            "FALLOW_BREEZE",
            "GUST",
            "FISH_DROP",
            "CHEER",
            "TRICKSTER_BUMP",
            "TAILWIND",
        )
    elif (
        regime == "WOBBLE_INSTABILITY"
        or _as_float(probe.get("wobble")) >= 0.70
    ):
        ordered = (
            "GUST",
            "CHEER",
            "FALLOW_BREEZE",
            "TRICKSTER_BUMP",
            "FISH_DROP",
            "TAILWIND",
        )
    elif regime == "STALLED_IDLE" or _as_float(probe.get("speed")) < 2.0:
        ordered = (
            "TAILWIND",
            "FISH_DROP",
            "CHEER",
            "GUST",
            "TRICKSTER_BUMP",
            "FALLOW_BREEZE",
        )
    else:
        ordered = ROLE_PREFERENCES.get(
            organism_id, ROLE_PREFERENCES["harbor_keeper"]
        )
    for action in ordered:
        if action in safe_actions:
            return action
    return safe_actions[0]


def _probe_divergence(
    circle: TribalCircle, manifest: EduCartridgeManifest
) -> dict[str, Any]:
    """Mean pairwise L1/L2 disagreement on the fixed six-state probe grid."""
    pairs = [
        (ORGANISM_ROSTER[i], ORGANISM_ROSTER[j])
        for i in range(len(ORGANISM_ROSTER))
        for j in range(i + 1, len(ORGANISM_ROSTER))
    ]
    l1_values: list[float] = []
    l2_values: list[float] = []
    for probe in PROBE_GRID:
        base = [
            _clamp01(_as_float(probe.get("speed")) / 11.5),
            _clamp01(_as_float(probe.get("cadence")) / 3.0),
            _clamp01(probe.get("wobble")),
            _clamp01(probe.get("heat")),
            _clamp01(probe.get("reserves")),
        ]
        features: dict[str, list[float]] = {}
        for organism_id in ORGANISM_ROSTER:
            organism = circle.organisms[organism_id]
            kipu = organism.kipu_state
            heat = _round4(0.5 * base[3] + 0.5 * kipu.heat)
            reserves = _round4(0.5 * base[4] + 0.5 * kipu.reserves)
            x = [base[0], base[1], base[2], heat, reserves]
            fallow = bool(
                probe.get("mode") == "RECOVERY"
                or str(getattr(kipu, "posture", ""))
                == FALLOW_LOCK_POSTURE
            )
            regime, _similarity = classify_regime(x, fallow)
            counterfactuals = score_counterfactuals(
                x, list(organism.allowed_actions), kipu
            )
            chosen = _probe_choice(
                organism_id, counterfactuals, probe, regime
            )
            chosen_cf = next(
                (
                    item
                    for item in counterfactuals
                    if str(item.get("action") or "").upper() == chosen
                ),
                counterfactuals[0] if counterfactuals else {},
            )
            predicted = chosen_cf.get("pred_vector")
            if not (
                isinstance(predicted, (list, tuple))
                and len(predicted) == len(DIMS)
            ):
                predicted = x
            advisory = advisory_for(
                manifest,
                kipu,
                [kipu.reserves, reserves],
                [kipu.heat, heat],
            )
            features[organism_id] = [
                _round4(predicted[index]) for index in range(len(DIMS))
            ] + [
                _round4(advisory.predicted_reserves),
                _round4(advisory.predicted_heat),
            ]
        for first, second in pairs:
            left = features[first]
            right = features[second]
            l1_values.append(
                _mean([abs(a - b) for a, b in zip(left, right)])
            )
            l2_values.append(
                math.sqrt(
                    sum((a - b) ** 2 for a, b in zip(left, right))
                )
            )
    return {
        "pair_count": len(pairs) * len(PROBE_GRID),
        "pairwise_l1": _round4(_mean(l1_values)),
        "pairwise_l2": _round4(_mean(l2_values)),
        "probe_count": len(PROBE_GRID),
    }


def _gini(values: Sequence[float]) -> float:
    numbers = [_as_float(value) for value in values]
    total = sum(numbers)
    if total <= 0.0 or not numbers:
        return 0.0
    count = len(numbers)
    difference_sum = sum(
        abs(left - right) for left in numbers for right in numbers
    )
    return round(difference_sum / (2.0 * count * total), 4)


def _pairwise_regime_l1(
    regime_counts: Mapping[str, Mapping[str, int]]
) -> float:
    labels = sorted(
        {
            label
            for counts in regime_counts.values()
            for label in counts
        }
    )
    distributions: dict[str, dict[str, float]] = {}
    for organism_id in ORGANISM_ROSTER:
        counts = regime_counts.get(organism_id, {})
        total = sum(int(counts.get(label, 0)) for label in labels)
        distributions[organism_id] = {
            label: (
                int(counts.get(label, 0)) / float(total)
                if total > 0
                else 0.0
            )
            for label in labels
        }
    distances: list[float] = []
    for i in range(len(ORGANISM_ROSTER)):
        for j in range(i + 1, len(ORGANISM_ROSTER)):
            left = distributions[ORGANISM_ROSTER[i]]
            right = distributions[ORGANISM_ROSTER[j]]
            distances.append(
                0.5
                * sum(
                    abs(left.get(label, 0.0) - right.get(label, 0.0))
                    for label in labels
                )
            )
    return _round4(_mean(distances))


class _DisabledSidecarClient:
    """Offline stub so analytic runs never resolve an ambient sidecar env."""

    def step_tribe(self, *args: Any, **kwargs: Any) -> None:
        return None

    def commit_tribe(self, *args: Any, **kwargs: Any) -> None:
        return None

    def train_offline(self, *args: Any, **kwargs: Any) -> None:
        return None


_DISABLED_SIDECAR = _DisabledSidecarClient()
_HOARDING_PLAYER_KULA_TARGET = 8.25
_HOARDING_ORG_TRANSFER_CAP = 1.75


def _inject_hoarding_pressure(circle: TribalCircle) -> None:
    """Concentrate the player's hoard in-harness while conserving 12.0."""
    ledger = circle.kula_ledger
    gap = round(
        _HOARDING_PLAYER_KULA_TARGET
        - _as_float(ledger.balances.get("player"), 0.0),
        4,
    )
    if gap <= 0.0:
        return
    for organism_id in BROKER_ROTATION:
        if gap <= 0.0:
            break
        available = max(
            0.0, _as_float(ledger.balances.get(organism_id), 0.0)
        )
        amount = min(
            available, gap, _HOARDING_ORG_TRANSFER_CAP
        )
        if amount <= 0.0:
            continue
        actual = ledger.transfer(organism_id, "player", amount)
        gap = round(gap - actual, 4)


def _start_sidecar(seed: int) -> tuple[Any, Any]:
    """Lazily spawn the loopback sidecar on an ephemeral 127.0.0.1 port."""
    from edu_commons.jepa_sidecar import (
        JepaSidecar,
        JepaSidecarClient,
        create_sidecar_server,
    )

    engine = JepaSidecar(seed=int(seed))
    server = create_sidecar_server("127.0.0.1", 0, engine=engine)
    server.start_background()
    client = JepaSidecarClient(
        server.base_url, timeout_s=5.0, keepalive=True
    )
    return server, client


def _training_metrics(training: Any) -> dict[str, Any]:
    payload = training if isinstance(training, Mapping) else {}
    phase1 = payload.get("phase1")
    phase1 = phase1 if isinstance(phase1, Mapping) else {}
    phase2 = payload.get("phase2")
    phase2 = phase2 if isinstance(phase2, Mapping) else {}
    heads = payload.get("heads")
    if not isinstance(heads, Mapping):
        heads = payload.get("per_head")
    heads = heads if isinstance(heads, Mapping) else {}
    promoted = payload.get("promoted_heads")
    if not isinstance(promoted, (list, tuple)):
        promoted = [
            organism
            for organism in ORGANISM_ROSTER
            if isinstance(heads.get(organism), Mapping)
            and heads[organism].get("promoted")
        ]
    rejected = payload.get("rejected_heads")
    if not isinstance(rejected, (list, tuple)):
        rejected = phase2.get("rejected_heads")
    if not isinstance(rejected, (list, tuple)):
        gate = payload.get("shadow_cbf_gate")
        gate = gate if isinstance(gate, Mapping) else {}
        rejected = gate.get("rejected_heads", [])
    min_dim_std = _as_float(
        phase1.get("min_dim_std", payload.get("min_dim_std", 0.0)),
        0.0,
    )
    return {
        "checked": bool(payload.get("checked", False)),
        "epochs_trained": int(
            payload.get("epochs_trained", 0)
            if isinstance(payload.get("epochs_trained"), (int, float))
            else 0
        ),
        "mean_dim_std": _round4(phase1.get("mean_dim_std", 0.0)),
        "min_dim_std": round(min_dim_std, 6),
        "phase1_loss": _round4(phase1.get("vicreg_loss", 0.0)),
        "promoted": bool(payload.get("promoted", False)),
        "promoted_heads": sorted(
            str(organism) for organism in promoted
        ),
        "rejected_heads": sorted(
            str(organism) for organism in rejected
        ),
        "status": str(payload.get("status") or "skipped_sidecar_offline"),
    }


def _summarize_training(epochs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    heads_promoted = {organism: 0 for organism in ORGANISM_ROSTER}
    heads_rolled_back = {organism: 0 for organism in ORGANISM_ROSTER}
    trainings: list[dict[str, Any]] = []
    min_std_by_epoch: list[float] = []
    trained_epochs = 0
    promotions = 0
    rollbacks = 0
    last_promoted: list[str] = []
    last_rejected: list[str] = []
    for checkpoint in epochs:
        detail = checkpoint.get("jepa_training")
        detail = detail if isinstance(detail, Mapping) else {}
        status = str(detail.get("status") or "skipped_sidecar_offline")
        promoted_heads = sorted(
            str(item) for item in detail.get("promoted_heads", []) or []
        )
        rejected_heads = sorted(
            str(item) for item in detail.get("rejected_heads", []) or []
        )
        min_std = _as_float(detail.get("min_dim_std"), 0.0)
        trainings.append(
            {
                "epoch": int(checkpoint.get("epoch", 0)),
                "min_dim_std": round(min_std, 6),
                "promoted_heads": promoted_heads,
                "rejected_heads": rejected_heads,
                "status": status,
            }
        )
        if status != "trained":
            continue
        trained_epochs += 1
        min_std_by_epoch.append(round(min_std, 6))
        promotions += len(promoted_heads)
        rollbacks += len(rejected_heads)
        for organism in promoted_heads:
            if organism in heads_promoted:
                heads_promoted[organism] += 1
        for organism in rejected_heads:
            if organism in heads_rolled_back:
                heads_rolled_back[organism] += 1
        last_promoted = promoted_heads
        last_rejected = rejected_heads
    final_std = min_std_by_epoch[-1] if min_std_by_epoch else 0.0
    return {
        "checked": bool(trained_epochs > 0),
        "dream_epochs": len(epochs),
        "epochs_trained": trained_epochs,
        "final_min_dim_std": round(final_std, 6),
        "heads_promoted": heads_promoted,
        "heads_rolled_back": heads_rolled_back,
        "max_min_dim_std": (
            round(max(min_std_by_epoch), 6) if min_std_by_epoch else 0.0
        ),
        "min_across_epochs": (
            round(min(min_std_by_epoch), 6) if min_std_by_epoch else 0.0
        ),
        "min_dim_std": round(final_std, 6),
        "min_dim_std_by_epoch": min_std_by_epoch,
        "offline_dream_epochs": trained_epochs,
        "promoted_heads": last_promoted,
        "promotions": promotions,
        "rollbacks": rollbacks,
        "rolled_back_heads": last_rejected,
        "trainings": trainings,
    }


def _run_single(
    *,
    mode: str,
    ticks: int,
    dream_every: int,
    archetype: str,
    seed: int,
) -> dict[str, Any]:
    if mode not in ("analytic", "sidecar"):
        raise ValueError("single mode must be 'analytic' or 'sidecar'")
    if ticks <= 0:
        raise ValueError("ticks must be positive")
    if dream_every <= 0:
        raise ValueError("dream_every must be positive")
    manifest = load_manifest()
    player = SimulatedPlayer(archetype, seed=seed)
    worker = DeterministicTribalLLM(seed=seed)
    sidecar_server: Any = None
    sidecar_client: Any = None
    if mode == "sidecar":
        sidecar_server, sidecar_client = _start_sidecar(seed)
    import edu_commons.tribal_circle as tribal_module

    original_archive_class = tribal_module.SimArchive
    _FastSimArchive._counts.clear()
    patched_archive = False
    try:
        tribal_module.SimArchive = _FastSimArchive
        patched_archive = True
        with tempfile.TemporaryDirectory(
            prefix="edu_emergence_"
        ) as temporary:
            saves_dir = Path(temporary)
            circle = TribalCircle(
                student_id=STUDENT_ID,
                saves_dir=saves_dir,
                manifest=manifest,
                sidecar_client=(
                    sidecar_client
                    if sidecar_client is not None
                    else _DISABLED_SIDECAR
                ),
            )
            if mode == "analytic":
                circle.sidecar_client = None
            dream_client = (
                sidecar_client
                if sidecar_client is not None
                else _DISABLED_SIDECAR
            )
            if archetype == "hoarding_sprinter":
                _inject_hoarding_pressure(circle)
            R_values: list[float] = []
            audit_flags: list[bool] = []
            gini_values: list[float] = []
            tick_surprises: list[dict[str, float]] = []
            regime_counts: dict[str, dict[str, int]] = {
                organism: {} for organism in ORGANISM_ROSTER
            }
            fallow_ticks: dict[str, int] = {
                organism: 0 for organism in ORGANISM_ROSTER
            }
            broker_counts: dict[str, int] = {
                organism: 0 for organism in ORGANISM_ROSTER
            }
            jepa_source_counts: dict[str, int] = {
                "sidecar": 0,
                "analytic_fallback": 0,
            }
            window_surprise: dict[str, list[float]] = {
                organism: [] for organism in ORGANISM_ROSTER
            }
            prior_by_organism: dict[str, list[str]] = {
                organism: [] for organism in ORGANISM_ROSTER
            }
            epochs: list[dict[str, Any]] = []
            probe_divergence_by_epoch: list[dict[str, Any]] = []
            epoch_number = 0
            window_start = 1
            audit_ticks = 0
            preemption_count = 0
            seat6_damp_count = 0
            demurrage_events = 0
            demurrage_redistributed = 0.0
            total_kula_circulated = 0.0
            conservation_max_err = 0.0
            last_balances: dict[str, float] = {
                actor: _as_float(value)
                for actor, value in circle.kula_ledger.balances.items()
            }
            last_decree: dict[str, Any] | None = None
            for tick_index in range(ticks):
                if (
                    archetype == "rotating_cohort"
                    and tick_index % 50 == 0
                    and player.active_archetype(tick_index)
                    == "hoarding_sprinter"
                ):
                    _inject_hoarding_pressure(circle)
                    last_balances = {
                        actor: _as_float(value)
                        for actor, value in circle.kula_ledger.balances.items()
                    }
                action = player.next(
                    last_decree=last_decree,
                    last_kula_balances=last_balances,
                )
                snapshot = circle.step(
                    context=action["context"],
                    player_action=action["player_action"],
                    llm_worker=worker,
                    saves_dir=saves_dir,
                    student_id=STUDENT_ID,
                    kula_gift_to=action["kula_gift_to"],
                    kula_gift_amount=action["kula_gift_amount"],
                )
                decree = snapshot.get("decree")
                decree = decree if isinstance(decree, Mapping) else {}
                last_decree = dict(decree) if decree else None
                kula = snapshot.get("kula")
                kula = kula if isinstance(kula, Mapping) else {}
                balances_raw = kula.get("balances")
                balances_raw = (
                    balances_raw
                    if isinstance(balances_raw, Mapping)
                    else {}
                )
                balances = {
                    actor: _as_float(balances_raw.get(actor), 0.0)
                    for actor in ACTIVE_KULA_ACTORS
                }
                last_balances = {
                    str(actor): _as_float(value)
                    for actor, value in balances_raw.items()
                }
                total_all = sum(
                    _as_float(value) for value in balances_raw.values()
                )
                conservation_max_err = max(
                    conservation_max_err, abs(total_all - TOTAL_KULA)
                )
                R_values.append(_round4(snapshot.get("order_param_R")))
                audit = bool(snapshot.get("seat6_audit_active"))
                audit_flags.append(audit)
                audit_ticks += 1 if audit else 0
                preemption_count += (
                    1 if snapshot.get("preempted_by_seat6") else 0
                )
                glyph = str(decree.get("glyph") or "").upper()
                seat6_damp_count += 1 if glyph == "SEAT6_DAMP" else 0
                broker = str(snapshot.get("active_broker") or "")
                if broker in broker_counts:
                    broker_counts[broker] += 1
                gini_values.append(
                    _gini(
                        [
                            balances.get(actor, 0.0)
                            for actor in ACTIVE_KULA_ACTORS
                        ]
                    )
                )
                params = decree.get("params")
                params = params if isinstance(params, Mapping) else {}
                kula_delta = max(
                    0.0, _as_float(params.get("kula_delta"), 0.0)
                )
                gift = snapshot.get("kula_gift")
                gift = gift if isinstance(gift, Mapping) else {}
                gift_amount = max(
                    0.0, _as_float(gift.get("amount"), 0.0)
                )
                demurrage = snapshot.get("settled_demurrage_events")
                demurrage = (
                    demurrage if isinstance(demurrage, list) else []
                )
                demurrage_events += len(demurrage)
                demurrage_amount = sum(
                    max(0.0, _as_float(event.get("amount")))
                    for event in demurrage
                    if isinstance(event, Mapping)
                )
                demurrage_redistributed += demurrage_amount
                total_kula_circulated += (
                    kula_delta + gift_amount + demurrage_amount
                )
                source = str(
                    snapshot.get("jepa_source")
                    or circle.jepa_source
                    or "analytic_fallback"
                )
                jepa_source_counts[source] = (
                    jepa_source_counts.get(source, 0) + 1
                )
                organisms = snapshot.get("organisms")
                organisms = (
                    organisms if isinstance(organisms, Mapping) else {}
                )
                tick_surprise: dict[str, float] = {}
                for organism_id in ORGANISM_ROSTER:
                    org_snapshot = organisms.get(organism_id)
                    org_snapshot = (
                        org_snapshot
                        if isinstance(org_snapshot, Mapping)
                        else {}
                    )
                    surprise = _round4(org_snapshot.get("surprise_l2"))
                    tick_surprise[organism_id] = surprise
                    window_surprise[organism_id].append(surprise)
                    regime = str(
                        org_snapshot.get("regime") or "UNKNOWN"
                    )
                    counts = regime_counts[organism_id]
                    counts[regime] = counts.get(regime, 0) + 1
                    if (
                        bool(org_snapshot.get("fallow_locked"))
                        or str(org_snapshot.get("posture") or "")
                        == FALLOW_LOCK_POSTURE
                    ):
                        fallow_ticks[organism_id] += 1
                tick_surprises.append(tick_surprise)
                should_dream = (
                    (tick_index + 1) % dream_every == 0
                    or (tick_index + 1) == ticks
                )
                if should_dream:
                    epoch_number += 1
                    end_tick = tick_index + 1
                    dream_report = consolidate_tribe(
                        STUDENT_ID,
                        saves_dir,
                        sidecar_client=dream_client,
                    )
                    reports_by_org = dream_report.get("organisms")
                    if not isinstance(reports_by_org, Mapping):
                        reports_by_org = {}
                    training = _training_metrics(
                        dream_report.get("jepa_training")
                    )
                    mean_surprise = {
                        organism_id: _round4(
                            _mean(window_surprise[organism_id])
                        )
                        for organism_id in ORGANISM_ROSTER
                    }
                    confirmed = {
                        organism_id: int(
                            (
                                reports_by_org.get(organism_id) or {}
                            ).get("confirmed_count", 0)
                        )
                        for organism_id in ORGANISM_ROSTER
                    }
                    falsified = {
                        organism_id: int(
                            (
                                reports_by_org.get(organism_id) or {}
                            ).get("falsified_count", 0)
                        )
                        for organism_id in ORGANISM_ROSTER
                    }
                    probe = _probe_divergence(circle, manifest)
                    probe_divergence_by_epoch.append(
                        {
                            "epoch": epoch_number,
                            "pair_count": probe["pair_count"],
                            "pairwise_l1": probe["pairwise_l1"],
                            "pairwise_l2": probe["pairwise_l2"],
                            "probe_count": probe["probe_count"],
                        }
                    )
                    epochs.append(
                        {
                            "confirmed": confirmed,
                            "epoch": epoch_number,
                            "falsified": falsified,
                            "jepa_training": {
                                "checked": training["checked"],
                                "mean_dim_std": training["mean_dim_std"],
                                "min_dim_std": training["min_dim_std"],
                                "phase1_loss": training["phase1_loss"],
                                "promoted": training["promoted"],
                                "promoted_heads": list(
                                    training["promoted_heads"]
                                ),
                                "rejected_heads": list(
                                    training["rejected_heads"]
                                ),
                                "status": training["status"],
                            },
                            "mean_surprise_l2": mean_surprise,
                            "probe_divergence": {
                                "pairwise_l1": probe["pairwise_l1"],
                                "pairwise_l2": probe["pairwise_l2"],
                                "probe_count": probe["probe_count"],
                            },
                            "tick_range": [window_start, end_tick],
                        }
                    )
                    for organism_id in ORGANISM_ROSTER:
                        report = reports_by_org.get(organism_id)
                        if isinstance(report, Mapping):
                            priors = report.get("learned_priors")
                            if isinstance(priors, list):
                                prior_by_organism[organism_id] = [
                                    str(item) for item in priors
                                ]
                    window_surprise = {
                        organism_id: []
                        for organism_id in ORGANISM_ROSTER
                    }
                    window_start = end_tick + 1
            tick_count = max(1, len(R_values))
            mean_R = _mean(R_values)
            std_R = (
                math.sqrt(
                    sum((value - mean_R) ** 2 for value in R_values)
                    / tick_count
                )
                if R_values
                else 0.0
            )
            pct_edge = (
                sum(
                    1
                    for value in R_values
                    if EDGE_OF_CHAOS_LOW <= value <= EDGE_OF_CHAOS_HIGH
                )
                / tick_count
            )
            pct_hive = (
                sum(1 for value in R_values if value >= HIVE_LOCK_R)
                / tick_count
            )
            pct_incoherent = (
                sum(
                    1
                    for value in R_values
                    if value < EDGE_OF_CHAOS_LOW
                )
                / tick_count
            )
            mean_gini = _round4(_mean(gini_values))
            max_gini = _round4(max(gini_values) if gini_values else 0.0)
            final_gini = _round4(gini_values[-1] if gini_values else 0.0)
            post_audit_deltas = [
                R_values[index + 1] - R_values[index]
                for index in range(len(R_values) - 1)
                if audit_flags[index]
            ]
            mean_post_audit = (
                _round4(_mean(post_audit_deltas))
                if post_audit_deltas
                else 0.0
            )
            broker_share = {
                organism_id: _round4(
                    broker_counts[organism_id] / tick_count
                )
                for organism_id in ORGANISM_ROSTER
            }
            surprise_pair_diffs: list[float] = []
            for tick in tick_surprises:
                for i in range(len(ORGANISM_ROSTER)):
                    for j in range(i + 1, len(ORGANISM_ROSTER)):
                        surprise_pair_diffs.append(
                            abs(
                                tick.get(ORGANISM_ROSTER[i], 0.0)
                                - tick.get(ORGANISM_ROSTER[j], 0.0)
                            )
                        )
            pairwise_surprise_l1 = _round4(_mean(surprise_pair_diffs))
            pairwise_regime_l1 = _pairwise_regime_l1(regime_counts)
            if epochs:
                first_surprise = dict(
                    epochs[0]["mean_surprise_l2"]
                )
                final_surprise = dict(
                    epochs[-1]["mean_surprise_l2"]
                )
            else:
                first_surprise = {
                    organism_id: 0.0
                    for organism_id in ORGANISM_ROSTER
                }
                final_surprise = dict(first_surprise)
            surprise_delta = {
                organism_id: _round4(
                    final_surprise.get(organism_id, 0.0)
                    - first_surprise.get(organism_id, 0.0)
                )
                for organism_id in ORGANISM_ROSTER
            }
            surprise_by_epoch = {
                "by_epoch": [
                    {
                        "epoch": checkpoint["epoch"],
                        "mean_surprise_l2": checkpoint[
                            "mean_surprise_l2"
                        ],
                    }
                    for checkpoint in epochs
                ],
                "epoch_1": first_surprise,
                "final_epoch": final_surprise,
                "surprise_delta": surprise_delta,
            }
            total_priors = sum(
                len(prior_by_organism[organism_id])
                for organism_id in ORGANISM_ROSTER
            )
            unique_prior_texts = sorted(
                {
                    text
                    for organism_id in ORGANISM_ROSTER
                    for text in prior_by_organism[organism_id]
                }
            )
            unique_priors = len(unique_prior_texts)
            uniqueness_ratio = (
                _round4(unique_priors / max(1, total_priors))
                if total_priors > 0
                else 0.0
            )
            prior_divergence = {
                "by_organism": {
                    organism_id: len(
                        prior_by_organism[organism_id]
                    )
                    for organism_id in ORGANISM_ROSTER
                },
                "total_priors": total_priors,
                "unique_prior_texts": unique_prior_texts,
                "unique_priors": unique_priors,
                "uniqueness_ratio": uniqueness_ratio,
            }
            training_summary = _summarize_training(epochs)
            sidecar_ticks = int(jepa_source_counts.get("sidecar", 0))
            jepa_source_counts = {
                str(source): int(count)
                for source, count in sorted(jepa_source_counts.items())
            }
            jepa_sources_seen = sorted(
                source
                for source, count in jepa_source_counts.items()
                if count > 0
            )
            sidecar_tick_fraction = _round4(
                sidecar_ticks / tick_count
            )
            kuramoto_metrics = {
                "max_R": _round4(max(R_values) if R_values else 0.0),
                "mean_R": _round4(mean_R),
                "min_R": _round4(min(R_values) if R_values else 0.0),
                "pct_edge_of_chaos": _round4(pct_edge),
                "pct_hive_lock": _round4(pct_hive),
                "pct_incoherent": _round4(pct_incoherent),
                "std_R": _round4(std_R),
            }
            kula_metrics = {
                "conservation_max_err": round(conservation_max_err, 6),
                "demurrage_events": int(demurrage_events),
                "demurrage_redistributed": _round4(
                    demurrage_redistributed
                ),
                "final_gini": final_gini,
                "max_gini": max_gini,
                "mean_gini": mean_gini,
                "total_kula_circulated": _round4(
                    total_kula_circulated
                ),
            }
            seat6_metrics = {
                "audit_rate": _round4(audit_ticks / tick_count),
                "audit_ticks": int(audit_ticks),
                "broker_share": broker_share,
                "fallow_ticks": {
                    organism_id: int(fallow_ticks[organism_id])
                    for organism_id in ORGANISM_ROSTER
                },
                "mean_post_audit_delta_R": mean_post_audit,
                "preemption_count": int(preemption_count),
                "seat6_damp_count": int(seat6_damp_count),
            }
            predictor_metrics = {
                "jepa_source_counts": jepa_source_counts,
                "jepa_sources_seen": jepa_sources_seen,
                "jepa_training_summary": training_summary,
                "pairwise_regime_l1": pairwise_regime_l1,
                "pairwise_surprise_l1": pairwise_surprise_l1,
                "prior_divergence": prior_divergence,
                "probe_divergence_by_epoch": (
                    probe_divergence_by_epoch
                ),
                "sidecar_tick_count": sidecar_ticks,
                "sidecar_tick_fraction": sidecar_tick_fraction,
                "sidecar_ticks": sidecar_ticks,
                "surprise_by_epoch": surprise_by_epoch,
                "surprise_delta": surprise_delta,
            }
            return {
                "archetype": archetype,
                "audit_rate": seat6_metrics["audit_rate"],
                "audit_ticks": seat6_metrics["audit_ticks"],
                "broker_share": broker_share,
                "conservation_max_err": kula_metrics[
                    "conservation_max_err"
                ],
                "demurrage_events": kula_metrics["demurrage_events"],
                "demurrage_redistributed": kula_metrics[
                    "demurrage_redistributed"
                ],
                "dream_every": int(dream_every),
                "dreams_run": len(epochs),
                "epochs": epochs,
                "fallow_ticks": seat6_metrics["fallow_ticks"],
                "final_gini": final_gini,
                "jepa_source_counts": jepa_source_counts,
                "jepa_sources_seen": jepa_sources_seen,
                "jepa_training_summary": training_summary,
                "kula": kula_metrics,
                "kuramoto": kuramoto_metrics,
                "max_R": kuramoto_metrics["max_R"],
                "max_gini": max_gini,
                "mean_R": kuramoto_metrics["mean_R"],
                "mean_gini": mean_gini,
                "mean_post_audit_delta_R": mean_post_audit,
                "min_R": kuramoto_metrics["min_R"],
                "mode": mode,
                "pairwise_regime_l1": pairwise_regime_l1,
                "pairwise_surprise_l1": pairwise_surprise_l1,
                "pct_edge_of_chaos": kuramoto_metrics[
                    "pct_edge_of_chaos"
                ],
                "pct_hive_lock": kuramoto_metrics["pct_hive_lock"],
                "pct_incoherent": kuramoto_metrics["pct_incoherent"],
                "predictor": predictor_metrics,
                "preemption_count": seat6_metrics["preemption_count"],
                "prior_divergence": prior_divergence,
                "probe_divergence_by_epoch": (
                    probe_divergence_by_epoch
                ),
                "schema_version": SCHEMA_VERSION,
                "seat6": seat6_metrics,
                "seat6_damp_count": seat6_metrics["seat6_damp_count"],
                "seed": int(seed),
                "sidecar_tick_count": sidecar_ticks,
                "sidecar_tick_fraction": sidecar_tick_fraction,
                "sidecar_ticks": sidecar_ticks,
                "std_R": kuramoto_metrics["std_R"],
                "surprise_by_epoch": surprise_by_epoch,
                "surprise_delta": surprise_delta,
                "ticks": int(ticks),
                "total_kula_circulated": kula_metrics[
                    "total_kula_circulated"
                ],
            }
    finally:
        if patched_archive:
            tribal_module.SimArchive = original_archive_class
        if sidecar_client is not None:
            sidecar_client.close()
        if sidecar_server is not None:
            sidecar_server.stop_background()


_COMPARE_KEYS = (
    "mean_R",
    "std_R",
    "min_R",
    "max_R",
    "pct_edge_of_chaos",
    "pct_hive_lock",
    "pct_incoherent",
    "mean_gini",
    "max_gini",
    "final_gini",
    "demurrage_events",
    "total_kula_circulated",
    "conservation_max_err",
    "audit_ticks",
    "audit_rate",
    "preemption_count",
    "seat6_damp_count",
    "mean_post_audit_delta_R",
    "pairwise_surprise_l1",
    "pairwise_regime_l1",
    "sidecar_ticks",
)


def _compare_summaries(
    analytic: Mapping[str, Any], sidecar: Mapping[str, Any]
) -> dict[str, Any]:
    metrics: dict[str, dict[str, Any]] = {}
    for key in _COMPARE_KEYS:
        left = analytic.get(key)
        right = sidecar.get(key)
        if (
            isinstance(left, (int, float))
            and not isinstance(left, bool)
            and isinstance(right, (int, float))
            and not isinstance(right, bool)
        ):
            metrics[key] = {
                "analytic": _round4(left),
                "delta": _round4(float(right) - float(left)),
                "sidecar": _round4(right),
            }
        else:
            metrics[key] = {"analytic": left, "sidecar": right}
    analytic_prior = analytic.get("prior_divergence") or {}
    sidecar_prior = sidecar.get("prior_divergence") or {}
    return {
        "jepa_training": {
            "analytic": analytic.get("jepa_training_summary") or {},
            "sidecar": sidecar.get("jepa_training_summary") or {},
        },
        "metrics": metrics,
        "prior_uniqueness": {
            "analytic": analytic_prior.get("uniqueness_ratio", 0.0),
            "sidecar": sidecar_prior.get("uniqueness_ratio", 0.0),
        },
    }


def _write_report_files(report: Mapping[str, Any], directory: Path) -> None:
    _atomic_write_text(
        directory / REPORT_JSON_FILENAME,
        _canonical_json(report) + "\n",
    )
    _atomic_write_text(
        directory / REPORT_MD_FILENAME,
        render_markdown(report),
    )


def run_emergence_experiment(
    *,
    ticks: int = 500,
    dream_every: int = 100,
    archetype: str = "rotating_cohort",
    mode: str = "analytic",
    seed: int = 42,
    out_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run a closed-loop emergence experiment and optionally write reports."""
    if mode not in MODES:
        raise ValueError(
            "unknown mode %r (expected one of %s)"
            % (mode, ", ".join(MODES))
        )
    if archetype not in ARCHETYPES:
        raise ValueError(
            "unknown archetype %r (expected one of %s)"
            % (archetype, ", ".join(ARCHETYPES))
        )
    if ticks <= 0:
        raise ValueError("ticks must be positive")
    if dream_every <= 0:
        raise ValueError("dream_every must be positive")
    output_dir = Path(out_dir) if out_dir is not None else None
    if mode == "compare":
        analytic = _run_single(
            mode="analytic",
            ticks=ticks,
            dream_every=dream_every,
            archetype=archetype,
            seed=seed,
        )
        sidecar = _run_single(
            mode="sidecar",
            ticks=ticks,
            dream_every=dream_every,
            archetype=archetype,
            seed=seed,
        )
        combined = {
            "analytic": analytic,
            "archetype": archetype,
            "comparison": _compare_summaries(analytic, sidecar),
            "dream_every": int(dream_every),
            "mode": "compare",
            "schema_version": SCHEMA_VERSION,
            "seed": int(seed),
            "sidecar": sidecar,
            "ticks": int(ticks),
        }
        if output_dir is not None:
            _write_report_files(analytic, output_dir / "analytic")
            _write_report_files(sidecar, output_dir / "sidecar")
            _write_report_files(combined, output_dir)
        return combined
    summary = _run_single(
        mode=mode,
        ticks=ticks,
        dream_every=dream_every,
        archetype=archetype,
        seed=seed,
    )
    if output_dir is not None:
        _write_report_files(summary, output_dir)
    return summary


def _md_table(
    headers: Sequence[str], rows: Sequence[Sequence[Any]]
) -> list[str]:
    lines = [
        "| " + " | ".join(str(header) for header in headers) + " |",
        "| " + " | ".join("---" for _header in headers) + " |",
    ]
    for row in rows:
        lines.append(
            "| " + " | ".join(str(cell) for cell in row) + " |"
        )
    return lines


def _fmt(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return "%.4f" % value
    return "—" if value is None else str(value)


def _fmt6(value: Any) -> str:
    return "%.6f" % _as_float(value)


def _fmt_counts(mapping: Mapping[str, Any]) -> str:
    if not mapping:
        return "—"
    return ", ".join(
        "%s=%s" % (key, mapping[key]) for key in sorted(mapping)
    )


def _render_mode_sections(
    summary: Mapping[str, Any], level: str = "##"
) -> list[str]:
    lines: list[str] = []
    kuramoto = summary.get("kuramoto") or {}
    lines.extend([f"{level} Kuramoto Stability", ""])
    lines.extend(
        _md_table(
            ["metric", "value"],
            [
                (key, _fmt(kuramoto.get(key)))
                for key in (
                    "mean_R",
                    "std_R",
                    "min_R",
                    "max_R",
                    "pct_edge_of_chaos",
                    "pct_hive_lock",
                    "pct_incoherent",
                )
            ],
        )
    )
    lines.append("")
    kula = summary.get("kula") or {}
    lines.extend([f"{level} Kula Circulation", ""])
    lines.extend(
        _md_table(
            ["metric", "value"],
            [
                (key, _fmt(kula.get(key)))
                for key in (
                    "mean_gini",
                    "max_gini",
                    "final_gini",
                    "demurrage_events",
                    "demurrage_redistributed",
                    "total_kula_circulated",
                    "conservation_max_err",
                )
            ],
        )
    )
    lines.append("")
    seat6 = summary.get("seat6") or {}
    lines.extend([f"{level} Seat-6 / Fallow Activity", ""])
    seat6_rows: list[tuple[str, str]] = [
        (key, _fmt(seat6.get(key)))
        for key in (
            "audit_ticks",
            "audit_rate",
            "preemption_count",
            "seat6_damp_count",
            "mean_post_audit_delta_R",
        )
    ]
    broker_share = seat6.get("broker_share") or {}
    fallow_ticks = seat6.get("fallow_ticks") or {}
    for organism_id in ORGANISM_ROSTER:
        seat6_rows.append(
            (
                "broker_share[%s]" % organism_id,
                _fmt(broker_share.get(organism_id)),
            )
        )
        seat6_rows.append(
            (
                "fallow_ticks[%s]" % organism_id,
                _fmt(fallow_ticks.get(organism_id)),
            )
        )
    lines.extend(_md_table(["metric", "value"], seat6_rows))
    lines.append("")
    lines.extend([f"{level} Epoch Surprise Trajectory", ""])
    epoch_headers = [
        "epoch",
        "tick_range",
        *ORGANISM_ROSTER,
        "confirmed",
        "falsified",
        "jepa_status",
        "promoted_heads",
        "rolled_back_heads",
        "min_dim_std",
        "probe_l1",
    ]
    epoch_rows: list[list[Any]] = []
    for checkpoint in summary.get("epochs") or []:
        mean_surprise = checkpoint.get("mean_surprise_l2") or {}
        confirmed = checkpoint.get("confirmed") or {}
        falsified = checkpoint.get("falsified") or {}
        jepa = checkpoint.get("jepa_training") or {}
        probe = checkpoint.get("probe_divergence") or {}
        tick_range = checkpoint.get("tick_range") or []
        epoch_rows.append(
            [
                checkpoint.get("epoch"),
                "%s–%s"
                % (
                    tick_range[0] if len(tick_range) > 0 else "—",
                    tick_range[1] if len(tick_range) > 1 else "—",
                ),
                *[
                    _fmt(mean_surprise.get(organism_id))
                    for organism_id in ORGANISM_ROSTER
                ],
                sum(
                    int(value)
                    for value in confirmed.values()
                    if isinstance(value, (int, float))
                ),
                sum(
                    int(value)
                    for value in falsified.values()
                    if isinstance(value, (int, float))
                ),
                str(jepa.get("status") or "skipped_sidecar_offline"),
                ",".join(jepa.get("promoted_heads") or []) or "—",
                ",".join(jepa.get("rejected_heads") or []) or "—",
                _fmt6(jepa.get("min_dim_std", 0.0)),
                _fmt(probe.get("pairwise_l1")),
            ]
        )
    if not epoch_rows:
        epoch_rows.append(["—"] * len(epoch_headers))
    lines.extend(_md_table(epoch_headers, epoch_rows))
    lines.append("")

    predictor = summary.get("predictor") or {}
    prior = summary.get("prior_divergence") or {}
    training = summary.get("jepa_training_summary") or {}
    probe_entries = summary.get("probe_divergence_by_epoch") or []
    probe_l1 = (
        _round4(
            _mean(
                [
                    _as_float(entry.get("pairwise_l1"))
                    for entry in probe_entries
                ]
            )
        )
        if probe_entries
        else 0.0
    )
    probe_l2 = (
        _round4(
            _mean(
                [
                    _as_float(entry.get("pairwise_l2"))
                    for entry in probe_entries
                ]
            )
        )
        if probe_entries
        else 0.0
    )
    surprise_delta = summary.get("surprise_delta") or {}
    predictor_rows: list[tuple[str, str]] = [
        (
            "jepa_source_counts",
            _fmt_counts(summary.get("jepa_source_counts") or {}),
        ),
        ("sidecar_ticks", _fmt(int(summary.get("sidecar_ticks", 0)))),
        (
            "sidecar_tick_fraction",
            _fmt(_as_float(summary.get("sidecar_tick_fraction"))),
        ),
        (
            "pairwise_surprise_l1",
            _fmt(predictor.get("pairwise_surprise_l1")),
        ),
        (
            "pairwise_regime_l1",
            _fmt(predictor.get("pairwise_regime_l1")),
        ),
        ("prior_total", _fmt(prior.get("total_priors", 0))),
        ("prior_unique", _fmt(prior.get("unique_priors", 0))),
        (
            "prior_uniqueness_ratio",
            _fmt(prior.get("uniqueness_ratio", 0.0)),
        ),
        (
            "jepa_training_epochs",
            _fmt(training.get("epochs_trained", 0)),
        ),
        ("jepa_promotions", _fmt(training.get("promotions", 0))),
        ("jepa_rollbacks", _fmt(training.get("rollbacks", 0))),
        ("min_dim_std", _fmt6(training.get("min_dim_std", 0.0))),
        (
            "final_min_dim_std",
            _fmt6(training.get("final_min_dim_std", 0.0)),
        ),
        ("probe_mean_pairwise_l1", _fmt(probe_l1)),
        ("probe_mean_pairwise_l2", _fmt(probe_l2)),
    ]
    for organism_id in ORGANISM_ROSTER:
        predictor_rows.append(
            (
                "surprise_delta[%s]" % organism_id,
                _fmt(surprise_delta.get(organism_id)),
            )
        )
    lines.extend([f"{level} Predictor & Prior Divergence", ""])
    lines.extend(_md_table(["metric", "value"], predictor_rows))
    lines.append("")
    return lines


def render_markdown(report: Mapping[str, Any]) -> str:
    mode = str(report.get("mode") or "unknown")
    lines = [
        "# EMERGENCE_REPORT — %s" % mode,
        "",
        "- archetype: %s" % report.get("archetype", ""),
        "- seed: %s" % report.get("seed", ""),
        "- ticks: %s" % report.get("ticks", ""),
        "- dream_every: %s" % report.get("dream_every", ""),
        "- mode: %s" % mode,
        "",
    ]
    if mode == "compare":
        comparison = report.get("comparison") or {}
        metrics = comparison.get("metrics") or {}
        lines.extend(["## Side-by-Side Comparison", ""])
        rows: list[tuple[str, str, str, str]] = []
        for key in _COMPARE_KEYS:
            entry = metrics.get(key)
            entry = entry if isinstance(entry, Mapping) else {}
            rows.append(
                (
                    key,
                    _fmt(entry.get("analytic")),
                    _fmt(entry.get("sidecar")),
                    _fmt(entry.get("delta")),
                )
            )
        lines.extend(
            _md_table(
                ["metric", "analytic", "sidecar", "delta"], rows
            )
        )
        lines.append("")
        for label in ("analytic", "sidecar"):
            summary = report.get(label)
            summary = summary if isinstance(summary, Mapping) else {}
            lines.extend(["## Mode: %s" % label, ""])
            lines.extend(_render_mode_sections(summary, "###"))
        return "\n".join(lines).rstrip("\n") + "\n"
    lines.extend(_render_mode_sections(report, "##"))
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the deterministic 500-tick tribal emergence benchmark."
        )
    )
    parser.add_argument("--ticks", type=int, default=500)
    parser.add_argument("--dream-every", type=int, default=100)
    parser.add_argument(
        "--archetype", choices=ARCHETYPES, default="rotating_cohort"
    )
    parser.add_argument("--mode", choices=MODES, default="analytic")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)
    report = run_emergence_experiment(
        ticks=args.ticks,
        dream_every=args.dream_every,
        archetype=args.archetype,
        mode=args.mode,
        seed=args.seed,
        out_dir=args.out_dir,
    )
    sys.stdout.write(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
