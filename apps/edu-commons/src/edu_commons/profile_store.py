"""Portable student save slots on a USB stick (pure Python stdlib).

One student, one file: ``<saves_dir>/<student_id>/student_cognitive_profile.json``.
Everything here is written for the moment the power cuts out mid-save and the
moment a curious student edits the JSON by hand:

* **Path safety** — ``student_id`` must match ``^[a-zA-Z0-9_-]{1,48}$`` and the
  *resolved* slot path must stay inside ``saves_dir``. ``..``, absolute ids and
  symlinks that point into ``app_root`` or ``packs_dir`` are refused.
* **Power-loss safe flush** — canonical JSON goes to a temp file in the same
  directory, is ``flush()``-ed and ``fsync()``-ed, then ``os.replace()``-d over
  the target (and the directory entry is fsync-ed too).
* **Tamper detection** — the file is an envelope ``{digest, profile}``; the
  digest is ``canonical_sha256`` of the profile payload, verified on load.
* **Manifest merge** — :func:`apply_profile_priors_to_manifest` hot-reloads the
  pacing priors through ``EduCartridgeManifest.override``, so an unsafe prior
  raises ``CharterViolation`` instead of weakening a floor or inverting the
  fallow bands.

Stdlib only (``dataclasses``, ``json``, ``os``, ``re``, ``tempfile``); the
lint gate holds it to that.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from core.harness.canonical import canonical_json, canonical_sha256, quantize
from core.harness.charter import CharterViolation, require

from .manifest_schema import EduCartridgeManifest, StorageZones

SCHEMA_VERSION = "1.0"
PROFILE_FILENAME = "student_cognitive_profile.json"

#: A student id is a filename component and nothing else. ``\Z`` (not ``$``)
#: so a trailing newline cannot sneak into a directory name.
STUDENT_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,48}\Z")

#: The five learning primitives the planner targets.
PRIMITIVES = (
    "causal_prediction",
    "symbolic_abstraction",
    "constraint_logic",
    "spatial_pattern",
    "error_recovery",
)

#: Strategy families. ``plan_next_turn`` picks one of each.
BRIDGES = ("bridge_spatial_first", "bridge_physical_esp32", "bridge_symbolic_first")
SCAFFOLDS = ("scaffold_blanks", "scaffold_worked_modify", "scaffold_socratic")
TACTICS = BRIDGES + SCAFFOLDS

MASTERY_RANGE = (0.0, 1.0)
UNCERTAINTY_RANGE = (0.05, 0.50)
TACTIC_WEIGHT_RANGE = (0.10, 0.90)
NEUTRAL_TACTIC_WEIGHT = 0.50
CHUNK_LINES_RANGE = (6, 15)


class ProfileStoreError(CharterViolation):
    """The profile, or the path to it, is not admissible."""


def _in_range(value: Any, bounds: tuple[float, float], where: str) -> float:
    require(
        isinstance(value, (int, float)) and not isinstance(value, bool),
        "%s must be a number, got %r" % (where, value),
    )
    number = float(value)
    require(
        bounds[0] <= number <= bounds[1],
        "%s must be within [%s, %s], got %r" % (where, bounds[0], bounds[1], value),
    )
    return quantize(number)


def _exact_keys(data: Mapping[str, Any], expected: Any, where: str) -> None:
    keys = set(data)
    wanted = set(expected)
    require(not (wanted - keys), "%s is missing keys: %s" % (where, sorted(wanted - keys)))
    require(not (keys - wanted), "%s has unknown keys: %s" % (where, sorted(keys - wanted)))


@dataclass
class PrimitiveState:
    """One primitive's rolling estimate: mastery, uncertainty and staleness."""

    mastery: float = 0.50
    uncertainty: float = 0.25
    last_transfer_sessions_ago: int = 0

    def __post_init__(self) -> None:
        self.mastery = _in_range(self.mastery, MASTERY_RANGE, "primitive mastery")
        self.uncertainty = _in_range(self.uncertainty, UNCERTAINTY_RANGE, "primitive uncertainty")
        require(
            isinstance(self.last_transfer_sessions_ago, int)
            and not isinstance(self.last_transfer_sessions_ago, bool)
            and self.last_transfer_sessions_ago >= 0,
            "last_transfer_sessions_ago must be an int >= 0, got %r"
            % (self.last_transfer_sessions_ago,),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "last_transfer_sessions_ago": self.last_transfer_sessions_ago,
            "mastery": quantize(self.mastery),
            "uncertainty": quantize(self.uncertainty),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], where: str = "primitive") -> "PrimitiveState":
        require(isinstance(data, Mapping), "%s must be a mapping, got %r" % (where, data))
        _exact_keys(data, ("last_transfer_sessions_ago", "mastery", "uncertainty"), where)
        return cls(
            mastery=data["mastery"],
            uncertainty=data["uncertainty"],
            last_transfer_sessions_ago=data["last_transfer_sessions_ago"],
        )


@dataclass(frozen=True)
class TransferSeed:
    """A concept seen in one domain that is due to be re-met in another."""

    seed_id: str
    primitive: str
    source_domain: str
    target_domain: str
    due_after_sessions: int = 0

    def __post_init__(self) -> None:
        require(
            isinstance(self.seed_id, str) and self.seed_id.strip() != "",
            "TransferSeed.seed_id must be a non-empty string, got %r" % (self.seed_id,),
        )
        require(
            self.primitive in PRIMITIVES,
            "TransferSeed.primitive %r is not one of %s" % (self.primitive, list(PRIMITIVES)),
        )
        for name in ("source_domain", "target_domain"):
            value = getattr(self, name)
            require(
                isinstance(value, str) and value.strip() != "",
                "TransferSeed.%s must be a non-empty string, got %r" % (name, value),
            )
        require(
            isinstance(self.due_after_sessions, int)
            and not isinstance(self.due_after_sessions, bool)
            and self.due_after_sessions >= 0,
            "TransferSeed.due_after_sessions must be an int >= 0, got %r"
            % (self.due_after_sessions,),
        )

    @property
    def is_due(self) -> bool:
        return self.due_after_sessions <= 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "due_after_sessions": self.due_after_sessions,
            "primitive": self.primitive,
            "seed_id": self.seed_id,
            "source_domain": self.source_domain,
            "target_domain": self.target_domain,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], where: str = "TransferSeed") -> "TransferSeed":
        require(isinstance(data, Mapping), "%s must be a mapping, got %r" % (where, data))
        keys = ("due_after_sessions", "primitive", "seed_id", "source_domain", "target_domain")
        _exact_keys(data, keys, where)
        return cls(**{key: data[key] for key in keys})


@dataclass
class PacingPriors:
    """The knobs a profile may push into the manifest and the planner."""

    optimal_chunk_lines: int = 12
    fallow_enter_reserves: float = 0.30
    fallow_release_reserves: float = 0.72

    def __post_init__(self) -> None:
        require(
            isinstance(self.optimal_chunk_lines, int)
            and not isinstance(self.optimal_chunk_lines, bool),
            "optimal_chunk_lines must be an int, got %r" % (self.optimal_chunk_lines,),
        )
        require(
            CHUNK_LINES_RANGE[0] <= self.optimal_chunk_lines <= CHUNK_LINES_RANGE[1],
            "optimal_chunk_lines must be within %s, got %r"
            % (list(CHUNK_LINES_RANGE), self.optimal_chunk_lines),
        )
        self.fallow_enter_reserves = _in_range(
            self.fallow_enter_reserves, (0.0, 1.0), "fallow_enter_reserves"
        )
        self.fallow_release_reserves = _in_range(
            self.fallow_release_reserves, (0.0, 1.0), "fallow_release_reserves"
        )
        require(
            self.fallow_enter_reserves < self.fallow_release_reserves,
            "inverted reserves hysteresis in profile priors: enter (%r) must be below "
            "release (%r)" % (self.fallow_enter_reserves, self.fallow_release_reserves),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "fallow_enter_reserves": quantize(self.fallow_enter_reserves),
            "fallow_release_reserves": quantize(self.fallow_release_reserves),
            "optimal_chunk_lines": self.optimal_chunk_lines,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], where: str = "pacing_priors") -> "PacingPriors":
        require(isinstance(data, Mapping), "%s must be a mapping, got %r" % (where, data))
        keys = ("fallow_enter_reserves", "fallow_release_reserves", "optimal_chunk_lines")
        _exact_keys(data, keys, where)
        return cls(**{key: data[key] for key in keys})


def _default_primitives() -> dict[str, PrimitiveState]:
    return {name: PrimitiveState() for name in PRIMITIVES}


def _default_tactic_weights() -> dict[str, float]:
    return {name: NEUTRAL_TACTIC_WEIGHT for name in TACTICS}


@dataclass
class StudentCognitiveProfile:
    """Everything the coach remembers about one student, in one JSON file."""

    student_id: str
    schema_version: str = SCHEMA_VERSION
    sessions_completed: int = 0
    primitives: dict[str, PrimitiveState] = field(default_factory=_default_primitives)
    tactic_weights: dict[str, float] = field(default_factory=_default_tactic_weights)
    pacing_priors: PacingPriors = field(default_factory=PacingPriors)
    pending_transfer_seeds: list[TransferSeed] = field(default_factory=list)

    def __post_init__(self) -> None:
        require(
            isinstance(self.student_id, str)
            and STUDENT_ID_PATTERN.match(self.student_id) is not None,
            "student_id %r must match %s" % (self.student_id, STUDENT_ID_PATTERN.pattern),
        )
        require(
            self.schema_version == SCHEMA_VERSION,
            "unsupported profile schema_version %r (expected %r)"
            % (self.schema_version, SCHEMA_VERSION),
        )
        require(
            isinstance(self.sessions_completed, int)
            and not isinstance(self.sessions_completed, bool)
            and self.sessions_completed >= 0,
            "sessions_completed must be an int >= 0, got %r" % (self.sessions_completed,),
        )
        require(
            set(self.primitives) == set(PRIMITIVES),
            "primitives must be exactly %s, got %s" % (list(PRIMITIVES), sorted(self.primitives)),
        )
        for name, state in self.primitives.items():
            require(
                isinstance(state, PrimitiveState),
                "primitive %r must be a PrimitiveState, got %r" % (name, state),
            )
        require(
            set(self.tactic_weights) == set(TACTICS),
            "tactic_weights must be exactly %s, got %s"
            % (list(TACTICS), sorted(self.tactic_weights)),
        )
        for name in TACTICS:
            self.tactic_weights[name] = _in_range(
                self.tactic_weights[name], TACTIC_WEIGHT_RANGE, "tactic_weights[%r]" % name
            )
        require(
            isinstance(self.pacing_priors, PacingPriors),
            "pacing_priors must be a PacingPriors, got %r" % (self.pacing_priors,),
        )
        require(
            all(isinstance(seed, TransferSeed) for seed in self.pending_transfer_seeds),
            "pending_transfer_seeds must hold TransferSeed records",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "pacing_priors": self.pacing_priors.to_dict(),
            "pending_transfer_seeds": [seed.to_dict() for seed in self.pending_transfer_seeds],
            "primitives": {name: self.primitives[name].to_dict() for name in PRIMITIVES},
            "schema_version": self.schema_version,
            "sessions_completed": self.sessions_completed,
            "student_id": self.student_id,
            "tactic_weights": {name: quantize(self.tactic_weights[name]) for name in TACTICS},
        }

    def digest(self) -> str:
        """``canonical_sha256`` of :meth:`to_dict` — the save-slot checksum."""
        return canonical_sha256(self.to_dict())

    def clone(self) -> "StudentCognitiveProfile":
        """Deep copy through the canonical dict."""
        return StudentCognitiveProfile.from_dict(self.to_dict())

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "StudentCognitiveProfile":
        require(isinstance(data, Mapping), "profile must be a mapping, got %r" % (data,))
        keys = (
            "pacing_priors",
            "pending_transfer_seeds",
            "primitives",
            "schema_version",
            "sessions_completed",
            "student_id",
            "tactic_weights",
        )
        _exact_keys(data, keys, "profile")
        raw_primitives = data["primitives"]
        require(
            isinstance(raw_primitives, Mapping),
            "profile.primitives must be a mapping, got %r" % (raw_primitives,),
        )
        primitives = {
            name: PrimitiveState.from_dict(raw_primitives[name], "primitives[%r]" % name)
            for name in raw_primitives
        }
        raw_weights = data["tactic_weights"]
        require(
            isinstance(raw_weights, Mapping),
            "profile.tactic_weights must be a mapping, got %r" % (raw_weights,),
        )
        raw_seeds = data["pending_transfer_seeds"]
        require(
            isinstance(raw_seeds, (list, tuple)),
            "profile.pending_transfer_seeds must be a list, got %r" % (raw_seeds,),
        )
        return cls(
            student_id=data["student_id"],
            schema_version=data["schema_version"],
            sessions_completed=data["sessions_completed"],
            primitives=primitives,
            tactic_weights=dict(raw_weights),
            pacing_priors=PacingPriors.from_dict(data["pacing_priors"]),
            pending_transfer_seeds=[
                TransferSeed.from_dict(seed, "pending_transfer_seeds[%d]" % position)
                for position, seed in enumerate(raw_seeds)
            ],
        )


def default_profile(student_id: str) -> StudentCognitiveProfile:
    """A fresh profile: neutral mastery, neutral tactic weights, no seeds."""
    return StudentCognitiveProfile(student_id=student_id)


# ---------------------------------------------------------------------------
# Path safety — one save slot, always inside saves_dir
# ---------------------------------------------------------------------------


def profile_path(student_id: str, zones: StorageZones) -> Path:
    """Resolve ``student_id``'s save slot, refusing anything outside ``saves_dir``.

    ``student_id`` is a filename component, so it is validated as one; the
    *resolved* path (symlinks followed) must stay under ``saves_dir`` and must
    never land in the read-only ``packs_dir`` or ``app_root``.
    """
    require(
        isinstance(student_id, str) and STUDENT_ID_PATTERN.match(student_id) is not None,
        "student_id %r must match %s" % (student_id, STUDENT_ID_PATTERN.pattern),
    )
    saves_root = zones.saves_dir.resolve()
    candidate = zones.saves_dir / student_id / PROFILE_FILENAME
    resolved = candidate.resolve()
    require(
        resolved.is_relative_to(saves_root) and resolved != saves_root,
        "save slot %s escapes saves_dir %s" % (resolved, saves_root),
    )
    for zone_name, zone in (("packs_dir", zones.packs_dir), ("app_root", zones.app_root)):
        require(
            not resolved.is_relative_to(zone.resolve()),
            "save slot %s would write into the read-only %s" % (resolved, zone_name),
        )
    return candidate


def _fsync_directory(directory: Path) -> None:
    """fsync the directory entry so the rename survives power loss (best effort)."""
    try:
        descriptor = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def atomic_write_text(target: Path, text: str) -> Path:
    """Write ``text`` to ``target`` with temp-file + fsync + ``os.replace``."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=str(target.parent),
        prefix=".%s." % target.name,
        suffix=".tmp",
        delete=False,
    )
    tmp_path = Path(handle.name)
    try:
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        _fsync_directory(target.parent)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - nothing left to clean up
            pass
        raise
    return target


# ---------------------------------------------------------------------------
# Load / save
# ---------------------------------------------------------------------------


def save_profile(profile: StudentCognitiveProfile, zones: StorageZones) -> Path:
    """Atomically persist ``profile`` into its save slot."""
    target = profile_path(profile.student_id, zones)
    envelope = {"digest": profile.digest(), "profile": profile.to_dict()}
    return atomic_write_text(target, canonical_json(envelope) + "\n")


def load_profile(
    student_id: str, zones: StorageZones, *, create_if_missing: bool = True
) -> StudentCognitiveProfile:
    """Read a save slot, verifying its digest; a missing slot yields a default."""
    target = profile_path(student_id, zones)
    if not target.is_file():
        if not create_if_missing:
            raise ProfileStoreError("no profile at %s" % target)
        return default_profile(student_id)
    try:
        envelope = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileStoreError("cannot read profile %s: %s" % (target, exc)) from exc
    require(
        isinstance(envelope, Mapping) and set(envelope) == {"digest", "profile"},
        "profile file %s has an unexpected shape" % target,
    )
    profile = StudentCognitiveProfile.from_dict(envelope["profile"])
    require(
        profile.student_id == student_id,
        "profile %s belongs to %r, not %r" % (target, profile.student_id, student_id),
    )
    require(
        profile.digest() == envelope["digest"],
        "profile %s failed its digest check (tampered or truncated)" % target,
    )
    return profile


class ProfileStore:
    """Save-slot access bound to one :class:`StorageZones` (one USB stick)."""

    def __init__(self, zones: StorageZones) -> None:
        self.zones = zones

    @classmethod
    def from_manifest(
        cls,
        manifest: EduCartridgeManifest,
        env: Mapping[str, str] | None = None,
        app_root: Path | str | None = None,
    ) -> "ProfileStore":
        return cls(manifest.storage_zones(env=env, app_root=app_root))

    def path_for(self, student_id: str) -> Path:
        return profile_path(student_id, self.zones)

    def ensure_slot(self, student_id: str) -> Path:
        """Create the student's slot directory (never the file)."""
        slot = self.path_for(student_id).parent
        slot.mkdir(parents=True, exist_ok=True)
        return slot

    def load(
        self, student_id: str, *, create_if_missing: bool = True
    ) -> StudentCognitiveProfile:
        return load_profile(student_id, self.zones, create_if_missing=create_if_missing)

    def save(self, profile: StudentCognitiveProfile) -> Path:
        return save_profile(profile, self.zones)


# ---------------------------------------------------------------------------
# Safe manifest hot-reload merge
# ---------------------------------------------------------------------------


def apply_profile_priors_to_manifest(
    profile: StudentCognitiveProfile, manifest: EduCartridgeManifest
) -> EduCartridgeManifest:
    """Merge the profile's pacing priors into a fresh manifest.

    Only ``tunable_charter`` is touched — ``viability_floors`` stay immutable —
    and ``EduCartridgeManifest.override`` revalidates bounds and hysteresis, so
    an unsafe prior raises :class:`CharterViolation` instead of taking effect.
    """
    priors = profile.pacing_priors
    return manifest.override(
        tunable_charter={
            "fallow_enter_reserves": priors.fallow_enter_reserves,
            "fallow_release_reserves": priors.fallow_release_reserves,
        }
    )
