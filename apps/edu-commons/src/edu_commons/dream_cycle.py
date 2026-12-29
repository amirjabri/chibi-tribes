"""Wake-sleep consolidation: replay the archive into Kintsugi field notes.

Pure Python stdlib. Reads a student's simulation archive (per-student
``<saves_dir>/<student_id>/sim_archive.jsonl`` or the shared
``<saves_dir>/sim_archive.jsonl``), filters second-order self turns, falsified
hypotheses, high-surprise turns and every error/fallback trace, and writes two
deterministic artefacts back into the student slot:

* ``MY_FIELD_JOURNAL.md`` — Session Summary, Regime Breakdown, Kintsugi Field
  Notes (the 12 most salient entries, error traces first) and Distilled Causal
  Priors. The raw archive is never mutated and every error trace is preserved.
* ``organism_priors.json`` — canonical sorted-key JSON with up to 3 distilled
  ``learned_priors`` merged with any prior file, explicitly
  ``"auto_merge": false``. ``manifest.yaml`` and viability floors are never
  touched.

No wall-clock timestamps are written: the same archive always produces
byte-identical files.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping

from core.harness.canonical import canonical_json
from core.harness.charter import CharterViolation, require

from .profile_store import STUDENT_ID_PATTERN, atomic_write_text
from .sim_archive import SimArchive

PRIORS_FILENAME = "organism_priors.json"
JOURNAL_FILENAME = "MY_FIELD_JOURNAL.md"
ARCHIVE_FILENAME = "sim_archive.jsonl"
SCHEMA_VERSION = "1.0"
DEFAULT_SURPRISE_THRESHOLD = 0.25
MAX_FIELD_NOTES = 12
MAX_LEARNED_PRIORS = 3
MAX_STORED_PRIORS = 12
MAX_PRIOR_CHARS = 120
ERROR_GATES = frozenset({"UNPARSEABLE_REPLY", "OFFLINE_FALLBACK"})


def _clamp(value: Any, limit: int = MAX_PRIOR_CHARS) -> str:
    """One-line deterministic text clamped to ``limit`` characters."""
    text = " ".join(str(value or "").replace("`", " ").split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _student_slot(student_id: str, saves_dir: Path | str) -> Path:
    """Resolve (and contain) the student's writable save slot."""
    require(
        isinstance(student_id, str)
        and STUDENT_ID_PATTERN.match(student_id) is not None,
        "student_id %r must match %s" % (student_id, STUDENT_ID_PATTERN.pattern),
    )
    root = Path(saves_dir).resolve()
    slot = (Path(saves_dir) / student_id).resolve()
    require(
        slot.is_relative_to(root) and slot != root,
        "student slot %s escapes saves_dir %s" % (slot, root),
    )
    return slot


def _read_records(student_id: str, saves_dir: Path | str) -> list[dict[str, Any]]:
    """Read the per-student archive, else the shared archive filtered by id."""
    slot = _student_slot(student_id, saves_dir)
    per_student = slot / ARCHIVE_FILENAME
    shared = Path(saves_dir) / ARCHIVE_FILENAME
    if per_student.is_file() and per_student.stat().st_size > 0:
        return SimArchive(per_student).read_all()
    if shared.is_file() and shared.stat().st_size > 0:
        records = SimArchive(shared).read_all()
        return [
            record
            for record in records
            if str(record.get("student_id", student_id)) == student_id
        ]
    return []


def _has_self_fields(record: Mapping[str, Any]) -> bool:
    for key in ("surprise_l2", "prev_hypothesis_verdict"):
        if key in record:
            return True
    decision = record.get("decision")
    if isinstance(decision, Mapping):
        for key in ("surprise_l2", "prev_hypothesis_verdict"):
            if key in decision:
                return True
    return False


def _has_error(record: Mapping[str, Any]) -> bool:
    if record.get("error"):
        return True
    if str(record.get("gate", "")) in ERROR_GATES:
        return True
    decision = record.get("decision")
    if isinstance(decision, Mapping):
        if decision.get("error"):
            return True
        if str(decision.get("gate_action", "")) in ERROR_GATES:
            return True
    return False


def _view(record: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a self turn / director turn / error trace for dream stats."""
    decision = (
        record.get("decision")
        if isinstance(record.get("decision"), Mapping)
        else {}
    )

    def pick(*keys: str, default: Any = None) -> Any:
        for source in (record, decision):
            if not isinstance(source, Mapping):
                continue
            for key in keys:
                if key in source and source[key] is not None:
                    return source[key]
        return default

    action = str(pick("action", default="") or "").upper()
    gate = str(pick("gate", "gate_action", default="") or "")
    verdict = str(pick("prev_hypothesis_verdict", default="NONE") or "NONE").upper()
    regime = str(pick("regime", default="") or "")[:48]
    belief = _clamp(pick("belief_update", default=""), 140)
    try:
        surprise = round(float(pick("surprise_l2", default=0.0) or 0.0), 4)
    except (TypeError, ValueError):
        surprise = 0.0
    raw_expected = pick("expected_delta", default={})
    expected = (
        {str(key): str(value) for key, value in raw_expected.items()}
        if isinstance(raw_expected, Mapping)
        else {}
    )
    error = record.get("error")
    if error is None and gate in ERROR_GATES:
        error = str(pick("reason", default="") or gate)
    if error is None and isinstance(decision, Mapping):
        error = decision.get("error")
    try:
        seq = int(pick("seq", default=0) or 0)
    except (TypeError, ValueError):
        seq = 0
    return {
        "action": action,
        "belief": belief,
        "cbf_ok": bool(pick("cbf_ok", default=False)),
        "error": _clamp(error, 140) if error else "",
        "expected_delta": expected,
        "gate": gate,
        "is_error_trace": bool(error) or gate in ERROR_GATES,
        "regime": regime,
        "seq": seq,
        "surprise_l2": surprise,
        "verdict": verdict,
    }


def _selected_views(
    records: list[dict[str, Any]], *, preserve_error_traces: bool = True
) -> list[dict[str, Any]]:
    """Prefer ``game.self_turn`` records; else legacy turns and error traces."""
    has_self_turns = any(
        str(record.get("kind", "")) == "game.self_turn" for record in records
    )
    selected: list[dict[str, Any]] = []
    for record in records:
        kind = str(record.get("kind", ""))
        if kind == "game.self_turn":
            selected.append(_view(record))
            continue
        if has_self_turns and kind == "director_turn":
            # New turns archive both director_turn (legacy contract) and
            # game.self_turn; never double-count the paired record.
            continue
        if _has_self_fields(record) or (
            preserve_error_traces and _has_error(record)
        ):
            selected.append(_view(record))
    return selected


def _compute_stats(views: list[dict[str, Any]]) -> dict[str, Any]:
    surprises = [view["surprise_l2"] for view in views]
    mean_surprise = round(sum(surprises) / len(surprises), 4) if surprises else 0.0
    max_surprise = round(max(surprises), 4) if surprises else 0.0
    confirmed = sum(1 for view in views if view["verdict"] == "CONFIRMED")
    falsified = sum(1 for view in views if view["verdict"] == "FALSIFIED")
    error_traces = sum(1 for view in views if view["is_error_trace"])
    regime_counts: dict[str, int] = {}
    action_buckets: dict[str, dict[str, Any]] = {}
    for view in views:
        if view["regime"]:
            regime_counts[view["regime"]] = regime_counts.get(view["regime"], 0) + 1
        action = view["action"] or "NONE"
        bucket = action_buckets.setdefault(
            action, {"confirmed": 0, "falsified": 0, "snapshots": [], "total": 0}
        )
        bucket["total"] += 1
        bucket["snapshots"].append(view["surprise_l2"])
        if view["verdict"] == "CONFIRMED":
            bucket["confirmed"] += 1
        elif view["verdict"] == "FALSIFIED":
            bucket["falsified"] += 1
    action_stats: dict[str, dict[str, Any]] = {}
    for action in sorted(action_buckets):
        bucket = action_buckets[action]
        total = bucket["total"]
        action_stats[action] = {
            "confirmed": bucket["confirmed"],
            "confirmation_rate": round(bucket["confirmed"] / total, 4) if total else 0.0,
            "falsified": bucket["falsified"],
            "mean_surprise_l2": (
                round(sum(bucket["snapshots"]) / total, 4) if total else 0.0
            ),
            "total": total,
        }
    return {
        "action_stats": action_stats,
        "confirmed_count": confirmed,
        "error_trace_count": error_traces,
        "falsified_count": falsified,
        "max_surprise_l2": max_surprise,
        "mean_surprise_l2": mean_surprise,
        "regime_counts": {key: regime_counts[key] for key in sorted(regime_counts)},
        "turns_analyzed": len(views),
    }


def _collect_notes(
    views: list[dict[str, Any]], surprise_threshold: float
) -> list[dict[str, Any]]:
    """Pick up to 12 salient entries; every error trace is prioritised."""
    candidates: list[dict[str, Any]] = []
    for view in views:
        falsified = view["verdict"] == "FALSIFIED"
        high = view["surprise_l2"] >= surprise_threshold
        error_trace = view["is_error_trace"]
        if not (falsified or high or error_trace):
            continue
        candidates.append(
            {
                "error_trace": error_trace,
                "falsified": falsified,
                "high": high,
                "seq": view["seq"],
                "surprise": view["surprise_l2"],
                "view": view,
            }
        )
    errors = sorted(
        (entry for entry in candidates if entry["error_trace"]),
        key=lambda entry: (
            entry["seq"],
            entry["view"]["action"],
            entry["view"]["regime"],
        ),
    )
    others = sorted(
        (entry for entry in candidates if not entry["error_trace"]),
        key=lambda entry: (
            -int(entry["falsified"]),
            -entry["surprise"],
            entry["seq"],
            entry["view"]["action"],
        ),
    )
    selected = list(errors[:MAX_FIELD_NOTES])
    remaining = MAX_FIELD_NOTES - len(selected)
    if remaining > 0:
        selected.extend(others[:remaining])
    selected.sort(
        key=lambda entry: (
            entry["seq"],
            entry["view"]["action"],
            entry["view"]["regime"],
        )
    )
    return selected


def _note_line(entry: Mapping[str, Any]) -> str:
    view = entry["view"]
    tags: list[str] = []
    if entry["error_trace"]:
        tags.append("ERROR_TRACE")
    if entry["falsified"]:
        tags.append("FALSIFIED")
    if entry["high"]:
        tags.append("HIGH_SURPRISE")
    parts = [
        "regime=%s" % (view["regime"] or "UNKNOWN"),
        "action=%s" % (view["action"] or "NONE"),
        "err=%.4f" % view["surprise_l2"],
    ]
    if view["verdict"] and view["verdict"] != "NONE":
        parts.append("verdict=%s" % view["verdict"])
    if view["gate"]:
        parts.append("gate=%s" % view["gate"])
    if view["belief"]:
        parts.append("belief=%s" % _clamp(view["belief"], 90))
    if view["error"]:
        parts.append("error=%s" % _clamp(view["error"], 90))
    return "- [%s] %s" % ("+".join(tags), "; ".join(parts))


def _distill_priors(
    views: list[dict[str, Any]], surprise_threshold: float
) -> list[str]:
    """Distill up to 3 deterministic priors from recurring falsifications/surprise."""
    falsified_counts: dict[tuple[str, str], int] = {}
    high_counts: dict[tuple[str, str], int] = {}
    for view in views:
        key = (view["regime"] or "UNKNOWN", view["action"] or "NONE")
        if view["verdict"] == "FALSIFIED":
            falsified_counts[key] = falsified_counts.get(key, 0) + 1
        if view["surprise_l2"] >= surprise_threshold:
            high_counts[key] = high_counts.get(key, 0) + 1
    candidates: list[tuple[int, int, str, str, str]] = []
    for (regime, action), count in sorted(falsified_counts.items()):
        candidates.append(
            (
                count,
                0,
                regime,
                action,
                "Falsified %dx in %s with %s — re-check expected_delta."
                % (count, regime, action),
            )
        )
    for (regime, action), count in sorted(high_counts.items()):
        candidates.append(
            (
                count,
                1,
                regime,
                action,
                "High surprise (>=%.2f) recurs in %s with %s (%dx) — calm the action."
                % (surprise_threshold, regime, action, count),
            )
        )
    recurring = [candidate for candidate in candidates if candidate[0] >= 2]
    pool = recurring if recurring else candidates
    pool.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
    priors: list[str] = []
    for _count, _kind, _regime, _action, text in pool:
        clamped = _clamp(text, MAX_PRIOR_CHARS)
        if clamped and clamped not in priors:
            priors.append(clamped)
        if len(priors) >= MAX_LEARNED_PRIORS:
            break
    return priors


def _load_priors_file(slot: Path) -> list[str]:
    """Read ``learned_priors`` from one slot; missing/corrupt -> ``[]``."""
    path = slot / PRIORS_FILENAME
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return []
    if not isinstance(data, Mapping):
        return []
    raw = data.get("learned_priors")
    if not isinstance(raw, list):
        return []
    priors: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            continue
        text = _clamp(item, MAX_PRIOR_CHARS)
        if text and text not in priors:
            priors.append(text)
        if len(priors) >= MAX_STORED_PRIORS:
            break
    return priors


def _merge_priors(existing: list[str], new_priors: list[str]) -> list[str]:
    merged: list[str] = []
    for item in list(existing) + list(new_priors):
        if isinstance(item, str) and item and item not in merged:
            merged.append(item)
        if len(merged) >= MAX_STORED_PRIORS:
            break
    return merged


def _render_journal(
    student_id: str,
    stats: Mapping[str, Any],
    entries: list[dict[str, Any]],
    priors: list[str],
) -> str:
    lines = [
        "# MY_FIELD_JOURNAL — %s" % student_id,
        "",
        "## Session Summary",
        "",
        "- turns_analyzed: %d" % stats["turns_analyzed"],
        "- mean_surprise_l2: %.4f" % stats["mean_surprise_l2"],
        "- max_surprise_l2: %.4f" % stats["max_surprise_l2"],
        "- confirmed: %d" % stats["confirmed_count"],
        "- falsified: %d" % stats["falsified_count"],
        "- error_traces_preserved: %d" % stats["error_trace_count"],
        "",
        "## Regime Breakdown",
        "",
    ]
    if stats["regime_counts"]:
        for name in sorted(stats["regime_counts"]):
            lines.append("- %s: %d" % (name, stats["regime_counts"][name]))
    else:
        lines.append("- (no regimes recorded)")
    lines.extend(["", "## Kintsugi Field Notes", ""])
    if entries:
        lines.extend(_note_line(entry) for entry in entries)
    else:
        lines.append("- (no salient field notes)")
    lines.extend(["", "## Distilled Causal Priors", ""])
    if priors:
        lines.extend("- %s" % prior for prior in priors)
    else:
        lines.append("- (none yet)")
    return "\n".join(lines) + "\n"


def run_dream_cycle(
    student_id: str,
    saves_dir: Path | str,
    *,
    surprise_threshold: float = DEFAULT_SURPRISE_THRESHOLD,
    preserve_error_traces: bool = True,
    peer_reputation: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Replay the archive and atomically write the journal + organism priors."""
    require(
        isinstance(surprise_threshold, (int, float))
        and not isinstance(surprise_threshold, bool)
        and float(surprise_threshold) >= 0.0,
        "surprise_threshold must be a non-negative number, got %r"
        % (surprise_threshold,),
    )
    threshold = round(float(surprise_threshold), 4)
    cleaned_reputation: dict[str, float] | None = None
    if peer_reputation is not None:
        require(
            isinstance(peer_reputation, Mapping),
            "peer_reputation must be a mapping, got %r"
            % type(peer_reputation).__name__,
        )
        cleaned_reputation = {}
        for peer_id, raw_value in sorted(
            peer_reputation.items(), key=lambda item: str(item[0])
        ):
            require(
                isinstance(raw_value, (int, float))
                and not isinstance(raw_value, bool)
                and math.isfinite(float(raw_value)),
                "peer_reputation values must be finite numbers",
            )
            cleaned_reputation[str(peer_id)] = round(
                max(0.0, min(1.0, float(raw_value))), 4
            )
    slot = _student_slot(student_id, saves_dir)
    records = _read_records(student_id, saves_dir)
    views = _selected_views(
        records, preserve_error_traces=bool(preserve_error_traces)
    )
    if not preserve_error_traces:
        views = [view for view in views if not view["is_error_trace"]]
    stats = _compute_stats(views)
    entries = _collect_notes(views, threshold)
    new_priors = _distill_priors(views, threshold)
    active_priors = _merge_priors(_load_priors_file(slot), new_priors)
    journal_path = slot / JOURNAL_FILENAME
    priors_path = slot / PRIORS_FILENAME
    atomic_write_text(
        journal_path, _render_journal(student_id, stats, entries, active_priors)
    )
    priors_payload = {
        "auto_merge": False,
        "learned_priors": active_priors,
        "schema_version": SCHEMA_VERSION,
        "stats": stats,
        "student_id": student_id,
        "surprise_threshold": threshold,
    }
    if cleaned_reputation is not None:
        priors_payload["peer_reputation"] = cleaned_reputation
    atomic_write_text(priors_path, canonical_json(priors_payload) + "\n")
    result = {
        "action_stats": stats["action_stats"],
        "auto_merge": False,
        "confirmed_count": stats["confirmed_count"],
        "error_trace_count": stats["error_trace_count"],
        "falsified_count": stats["falsified_count"],
        "learned_priors": active_priors,
        "max_surprise_l2": stats["max_surprise_l2"],
        "mean_surprise_l2": stats["mean_surprise_l2"],
        "new_priors": new_priors,
        "paths": {"journal": str(journal_path), "priors": str(priors_path)},
        "regime_counts": stats["regime_counts"],
        "student_id": student_id,
        "surprise_threshold": threshold,
        "turns_analyzed": stats["turns_analyzed"],
    }
    if cleaned_reputation is not None:
        result["peer_reputation"] = cleaned_reputation
    return result


def load_learned_priors(student_id: str, saves_dir: Path | str) -> list[str]:
    """Load active organism priors for one student (``[]`` if missing/corrupt)."""
    slot = _student_slot(student_id, saves_dir)
    return _load_priors_file(slot)


def _jepa_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _derive_self_vec(record: Mapping[str, Any]) -> list[float]:
    raw = record.get("self_vec")
    if isinstance(raw, (list, tuple)) and len(raw) > 0:
        values = [_jepa_float(item, 0.0) for item in raw[:6]]
        values.extend([0.0] * (6 - len(values)))
        return values
    node = record.get("self_node")
    node = node if isinstance(node, Mapping) else {}
    heat = _jepa_float(node.get("heat", 0.5), 0.5)
    reserves = _jepa_float(node.get("reserves", 0.5), 0.5)
    return [0.0, 0.0, 0.0, round(heat, 4), round(reserves, 4), 0.25]


def _derive_world_vec(record: Mapping[str, Any]) -> list[float]:
    raw = record.get("world_state_vec")
    if isinstance(raw, (list, tuple)) and len(raw) > 0:
        values = [_jepa_float(item, 0.0) for item in raw[:8]]
        values.extend([0.0] * (8 - len(values)))
        return values
    node = record.get("self_node")
    node = node if isinstance(node, Mapping) else {}
    heat = round(_jepa_float(node.get("heat", 0.5), 0.5), 4)
    reserves = round(_jepa_float(node.get("reserves", 0.5), 0.5), 4)
    return [
        round(_jepa_float(record.get("order_param_R", 0.0), 0.0), 4),
        1.0 if record.get("seat6_audit_active") else 0.0,
        0.25,
        0.25,
        heat,
        reserves,
        heat,
        reserves,
    ]


def extract_jepa_transitions(
    source: Any, saves_dir: Path | str | None = None
) -> list[dict[str, Any]]:
    """Extract per-organism ``(state -> next_state)`` transitions from archives."""
    records: list[dict[str, Any]]
    if isinstance(source, Mapping):
        records = [dict(source)]
    elif isinstance(source, (list, tuple)):
        records = [dict(item) for item in source if isinstance(item, Mapping)]
    elif isinstance(source, (str, Path)):
        if saves_dir is not None:
            try:
                records = _read_records(str(source), saves_dir)
            except CharterViolation:
                records = []
        else:
            path = Path(source)
            records = SimArchive(path).read_all() if path.is_file() else []
    else:
        records = []
    selected = [
        record
        for record in records
        if str(record.get("kind", "")) == "game.self_turn"
        or "self_vec" in record
        or "prev_hypothesis_verdict" in record
        or "surprise_l2" in record
    ]
    selected.sort(key=lambda record: int(_jepa_float(record.get("seq", 0), 0.0)))
    transitions: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for record in selected:
        current = {
            "organism_id": str(record.get("organism_id", "") or ""),
            "record": record,
            "self_vec": _derive_self_vec(record),
            "seq": int(_jepa_float(record.get("seq", 0), 0.0)),
            "student_id": str(record.get("student_id", "") or ""),
            "world_state_vec": _derive_world_vec(record),
        }
        if previous is not None:
            previous_record = previous["record"]
            decree = previous_record.get("decree")
            decree = decree if isinstance(decree, Mapping) else {}
            glyph = str(decree.get("glyph", "") or "")
            legacy = str(
                decree.get("legacy_action")
                or previous_record.get("action")
                or ""
            )
            params = decree.get("params")
            transitions.append(
                {
                    "action": str(
                        previous_record.get("action") or legacy or ""
                    ),
                    "cbf_ok": bool(previous_record.get("cbf_ok", False)),
                    "from_seq": previous["seq"],
                    "glyph": glyph,
                    "legacy_action": legacy,
                    "next_self_vec": list(current["self_vec"]),
                    "next_state": list(current["self_vec"]),
                    "next_world_state_vec": list(current["world_state_vec"]),
                    "observation": list(previous["self_vec"]),
                    "organism_id": current["organism_id"]
                    or previous["organism_id"],
                    "params": dict(params) if isinstance(params, Mapping) else {},
                    "self_vec": list(previous["self_vec"]),
                    "state": list(previous["self_vec"]),
                    "student_id": current["student_id"]
                    or previous["student_id"],
                    "surprise_l2": round(
                        _jepa_float(
                            previous_record.get("surprise_l2", 0.0), 0.0
                        ),
                        4,
                    ),
                    "to_seq": current["seq"],
                    "world_state_vec": list(previous["world_state_vec"]),
                    "world_vec": list(previous["world_state_vec"]),
                }
            )
        previous = current
    return transitions


__all__ = [
    "ARCHIVE_FILENAME",
    "DEFAULT_SURPRISE_THRESHOLD",
    "JOURNAL_FILENAME",
    "MAX_FIELD_NOTES",
    "MAX_LEARNED_PRIORS",
    "PRIORS_FILENAME",
    "SCHEMA_VERSION",
    "extract_jepa_transitions",
    "load_learned_priors",
    "run_dream_cycle",
]
