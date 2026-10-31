"""User presets: versionable JSON files, validated and written atomically.

A preset is a *structural motif* built from the fixed 24-glyph alphabet: titles,
four slot glyphs per vessel, stock, three organ rules and the child lattice.  The
alphabet itself is not extensible here — that is what keeps the 40x40 basis and
the LLM vocabulary contract stable.

Layout::

    presets/<key>.json          # {"schema": 1, "key": ..., "spec": {"title":..., "triad": {...}}}

``URP_PRESET_DIR`` overrides the directory so tests can point at a temporary
directory and never dirty the working tree.  Built-in scenarios are read-only:
they are compiled into :mod:`presets` at import and back the test suite, so an
edit has to start from a fork.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Dict, List, Optional

from .presets import SCENARIO_SPECS, build_triad
from .radical_grammar import TRIAD_KEYS, Triad, validate_triad

#: Repo root, used for the default directory.
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = ROOT / "presets"

SCHEMA_VERSION = 1
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")


class StoreError(ValueError):
    """A preset could not be validated, written or removed."""


def preset_dir() -> Path:
    override = os.environ.get("URP_PRESET_DIR", "").strip()
    return Path(override) if override else DEFAULT_DIR


def _path(key: str) -> Path:
    return preset_dir() / ("%s.json" % key)


def check_key(key: str) -> str:
    if not SLUG.match(key or ""):
        raise StoreError(
            "key %r must match %s" % (key, SLUG.pattern)
        )
    if key in SCENARIO_SPECS:
        raise StoreError("%r is a built-in preset; fork it instead" % key)
    return key


def validate_spec(spec: object) -> Triad:
    """Build a triad from a user spec and run the structural checks.

    ``build_triad`` enforces the pydantic schema (glyph keys, organ rules with a
    measurable threshold, stock bounds); ``validate_triad`` adds the lattice
    rules.  The organ count is checked here because depth-2 derivation indexes
    exactly three rules per vessel.
    """
    if not isinstance(spec, dict) or "triad" not in spec:
        raise StoreError("spec must be an object with 'triad' and 'title'")
    if not isinstance(spec.get("title"), str) or not spec["title"].strip():
        raise StoreError("spec.title must be a non-empty string")
    body = spec["triad"]
    if not isinstance(body, dict):
        raise StoreError("spec.triad must be an object")
    try:
        if "holons" in body:
            # A Triad projection: what ``fork`` and an exported preset produce.
            triad = Triad.model_validate(body)
        else:
            # An authored spec block: what a hand-written preset looks like.
            triad = build_triad(body)
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        raise StoreError("invalid triad: %s" % exc) from exc
    for step in TRIAD_KEYS:
        holon = triad.holons[step]
        if holon.children is None and not holon.micro:
            raise StoreError(
                "vessel %s needs three organ rules (depth-2 leaves are derived "
                "from them)" % step
            )
        if len(holon.organs) != 3:
            raise StoreError(
                "vessel %s needs exactly three organ rules, found %d"
                % (step, len(holon.organs))
            )
    issues = validate_triad(triad)
    if issues:
        raise StoreError("; ".join(issues))
    return triad


def load(key: str) -> Optional[Triad]:
    """The stored triad for ``key``, or ``None`` when it does not exist."""
    body = _read(_path(key))
    if body is None:
        return None
    try:
        return validate_spec(body.get("spec"))
    except StoreError:
        return None


def spec_of(key: str) -> Optional[dict]:
    body = _read(_path(key))
    return body.get("spec") if body else None


def load_all() -> Dict[str, Triad]:
    """Every valid user preset.  Broken files are skipped, never fatal."""
    out: Dict[str, Triad] = {}
    directory = preset_dir()
    if not directory.is_dir():
        return out
    for path in sorted(directory.glob("*.json")):
        triad = load(path.stem)
        if triad is not None:
            out[path.stem] = triad
    return out


def save(key: str, spec: dict) -> Triad:
    """Validate, then write atomically (tmp file + ``os.replace``)."""
    check_key(key)
    triad = validate_spec(spec)
    directory = preset_dir()
    directory.mkdir(parents=True, exist_ok=True)
    payload = {"schema": SCHEMA_VERSION, "key": key, "spec": spec}
    handle, tmp = tempfile.mkstemp(dir=str(directory), suffix=".json.tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
        os.replace(tmp, _path(key))
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise StoreError("could not write preset: %s" % exc) from exc
    return triad


def delete(key: str) -> bool:
    check_key(key)
    path = _path(key)
    if not path.exists():
        return False
    path.unlink()
    return True


def spec_from_triad(title: str, triad: Triad) -> dict:
    """A stored-spec projection of an existing triad (used by ``fork``)."""
    return {"title": title, "triad": triad.model_dump()}


def _read(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(body, dict) or body.get("schema") != SCHEMA_VERSION:
        return None
    return body


__all__ = [
    "DEFAULT_DIR",
    "SCHEMA_VERSION",
    "StoreError",
    "check_key",
    "delete",
    "load",
    "load_all",
    "preset_dir",
    "save",
    "spec_from_triad",
    "spec_of",
    "validate_spec",
]
