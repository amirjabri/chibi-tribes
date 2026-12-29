"""Append-only JSONL archive of game telemetry and director turns (pure stdlib).

``sim_archive.jsonl`` is the harness's evidence log: every telemetry event and
every bounded director turn is appended as one canonical-JSON line, with a
monotonic ``seq`` and **no wall-clock timestamp** — a deterministic archive can
be replayed and digested bit-for-bit.

The file lives in the writable save zone (``EDU_ARCHIVE_DIR``, else
``EDU_SAVES_DIR``, else ``~/edu-commons-saves``), never inside a read-only
pack or code zone.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator, Mapping

from core.harness.canonical import canonical_json, canonical_sha256
from core.harness.charter import CharterViolation, require

ARCHIVE_FILENAME = "sim_archive.jsonl"

#: Environment override for the archive directory.
ENV_ARCHIVE_DIR = "EDU_ARCHIVE_DIR"
ENV_SAVES_DIR = "EDU_SAVES_DIR"


def default_archive_path(env: Mapping[str, str] | None = None) -> Path:
    """Resolve ``sim_archive.jsonl`` inside the writable save zone."""
    environ = os.environ if env is None else env
    override = environ.get(ENV_ARCHIVE_DIR)
    if override:
        return Path(override) / ARCHIVE_FILENAME
    saves = environ.get(ENV_SAVES_DIR)
    base = Path(saves) if saves else Path.home() / "edu-commons-saves"
    return base / ARCHIVE_FILENAME


class SimArchive:
    """One JSONL file, append-only, canonical, digestible."""

    def __init__(self, path: Path | str | None = None, env: Mapping[str, str] | None = None):
        self.path = Path(path) if path is not None else default_archive_path(env)
        self._count: int | None = None

    # -- writing ---------------------------------------------------------
    def append(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Append one record; returns what was stored (with its ``seq``)."""
        require(isinstance(record, Mapping), "archive records must be mappings")
        stored: dict[str, Any] = {"seq": self.count() + 1}
        for key, value in record.items():
            text = str(key)
            require(text != "seq", "archive records may not set 'seq' themselves")
            stored[text] = value
        line = canonical_json(stored)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._count = stored["seq"]
        return stored

    # -- reading ---------------------------------------------------------
    def _iter_lines(self) -> Iterator[str]:
        if not self.path.is_file():
            return
        with open(self.path, "r", encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if text:
                    yield text

    def read_all(self) -> list[dict[str, Any]]:
        """Every record, in order. A corrupt line is a charter violation."""
        records: list[dict[str, Any]] = []
        for text in self._iter_lines():
            try:
                decoded = json.loads(text)
            except json.JSONDecodeError as exc:
                raise CharterViolation(
                    "corrupt sim_archive line in %s: %s" % (self.path, exc)
                ) from exc
            require(
                isinstance(decoded, dict),
                "sim_archive line is not an object: %r" % (text[:80],),
            )
            records.append(decoded)
        return records

    def tail(self, limit: int = 20) -> list[dict[str, Any]]:
        records = self.read_all()
        return records[-limit:] if limit > 0 else []

    def count(self) -> int:
        if self._count is None:
            self._count = len(self.read_all())
        return self._count

    def digest(self) -> str:
        """``canonical_sha256`` over the whole archive — replay evidence."""
        return canonical_sha256(self.read_all())

    def clear(self) -> None:
        """Truncate the archive (used by tests and by a fresh class set)."""
        if self.path.is_file():
            self.path.unlink()
        self._count = 0


def record_game_event(
    archive: SimArchive,
    *,
    student_id: str,
    event: Mapping[str, Any],
    kipu: Mapping[str, Any],
) -> dict[str, Any]:
    """Append one game telemetry record in the standard shape."""
    return archive.append(
        {
            "kind": "game_event",
            "student_id": student_id,
            "event": dict(event),
            "kipu": dict(kipu),
        }
    )


def record_director_turn(
    archive: SimArchive,
    *,
    student_id: str,
    request: Mapping[str, Any],
    decision: Mapping[str, Any],
) -> dict[str, Any]:
    """Append one bounded director turn in the standard shape."""
    return archive.append(
        {
            "kind": "director_turn",
            "student_id": student_id,
            "request": dict(request),
            "decision": dict(decision),
        }
    )


def record_self_turn(
    archive: SimArchive,
    *,
    student_id: str,
    **fields: Any,
) -> dict[str, Any]:
    """Append one second-order self turn (``game.self_turn``) canonically."""
    record: dict[str, Any] = {"kind": "game.self_turn", "student_id": student_id}
    record.update(fields)
    return archive.append(record)


__all__ = [
    "ARCHIVE_FILENAME",
    "SimArchive",
    "default_archive_path",
    "record_director_turn",
    "record_game_event",
    "record_self_turn",
]