"""The ``edu-commons`` cartridge manifest: parse, validate, refuse weakening.

Pure Python stdlib (``dataclasses``, ``json``, ``pathlib``, ``re``, ``os``).
No Pydantic, no PyYAML: the manifest is read with the small YAML *subset*
parser in this module (block mappings, scalars, block sequences, comments), and
a JSON document is accepted too because JSON is a subset of YAML.

Three rules are enforced here rather than trusted to a config file:

1. ``viability_floors`` are immutable — any override that weakens one raises
   :class:`CharterViolation`.
2. ``tunable_charter`` is hot-reloadable only inside hard bounds, and the two
   fallow hysteresis bands may never be inverted.
3. ``storage_paths`` keep the three zones apart (read-only code, read-only
   packs, writable student saves) so the app drops into an immutable
   ``bootc``/``overlayroot`` image without touching code.

The same exception type is raised by the Tier 2 PRIMM machine
(``core.harness.charter.CharterViolation``) — Tier 1 owns it, nobody
redefines it.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from core.harness.canonical import canonical_sha256, quantize
from core.harness.charter import CharterViolation, require
from core.harness.edu_grammar_ext import FallowThresholds

#: Path of the manifest shipped next to this package (``apps/edu-commons``).
DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[2] / "manifest.yaml"

#: Environment overrides for the two mountable zones.
ENV_PACKS_DIR = "EDU_PACKS_DIR"
ENV_SAVES_DIR = "EDU_SAVES_DIR"


class ManifestParseError(ValueError):
    """The manifest text is not valid within the supported YAML subset."""


# ---------------------------------------------------------------------------
# Minimal YAML subset parser (stdlib only)
# ---------------------------------------------------------------------------

_KEY_RE = re.compile(r"^([A-Za-z0-9_.\-]+)\s*:(.*)$")
_INT_RE = re.compile(r"^[+-]?[0-9]+$")
_FLOAT_RE = re.compile(r"^[+-]?([0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)([eE][+-]?[0-9]+)?$")
_ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "t": "\t", "r": "\r"}


def _strip_comment(line: str) -> str:
    """Drop a trailing ``#`` comment that is not inside quotes."""
    out: list[str] = []
    quote = ""
    for char in line:
        if quote:
            out.append(char)
            if char == quote:
                quote = ""
            continue
        if char in ('"', "'"):
            quote = char
            out.append(char)
            continue
        if char == "#":
            break
        out.append(char)
    return "".join(out).rstrip()


def _prepare_lines(text: str) -> list[tuple[int, str]]:
    prepared: list[tuple[int, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw:
            raise ManifestParseError("line %d: tabs are not allowed, indent with spaces" % number)
        line = _strip_comment(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        prepared.append((indent, line.strip()))
    return prepared


def _unescape_double(body: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            out.append(_ESCAPES.get(body[index + 1], body[index + 1]))
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _parse_scalar(text: str) -> Any:
    if not text:
        raise ManifestParseError("empty scalar value")
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return _unescape_double(text[1:-1])
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    if text[0] in "[{":
        raise ManifestParseError("flow collections are not supported: %r" % text)
    if ": " in text:
        raise ManifestParseError("inline mappings are not supported: %r" % text)
    lowered = text.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in ("null", "~"):
        return None
    if _INT_RE.match(text):
        return int(text)
    if _FLOAT_RE.match(text):
        return float(text)
    return text


def _parse_block(lines: list[tuple[int, str]], index: int, indent: int) -> tuple[Any, int]:
    if lines[index][1].startswith("- "):
        return _parse_sequence(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_sequence(
    lines: list[tuple[int, str]], index: int, indent: int
) -> tuple[list[Any], int]:
    items: list[Any] = []
    while index < len(lines):
        current_indent, text = lines[index]
        if current_indent < indent:
            break
        if current_indent > indent:
            raise ManifestParseError("unexpected indentation at %r" % text)
        if not text.startswith("- "):
            raise ManifestParseError("expected a '- item' entry, got %r" % text)
        items.append(_parse_scalar(text[2:].strip()))
        index += 1
    return items, index


def _parse_mapping(
    lines: list[tuple[int, str]], index: int, indent: int
) -> tuple[dict[str, Any], int]:
    mapping: dict[str, Any] = {}
    while index < len(lines):
        current_indent, text = lines[index]
        if current_indent < indent:
            break
        if current_indent > indent:
            raise ManifestParseError("unexpected indentation at %r" % text)
        match = _KEY_RE.match(text)
        if not match:
            raise ManifestParseError("expected 'key: value', got %r" % text)
        key = match.group(1)
        rest = match.group(2).strip()
        if key in mapping:
            raise ManifestParseError("duplicate key %r" % key)
        if rest:
            mapping[key] = _parse_scalar(rest)
            index += 1
            continue
        if index + 1 >= len(lines) or lines[index + 1][0] <= indent:
            raise ManifestParseError("key %r has no value" % key)
        mapping[key], index = _parse_block(lines, index + 1, lines[index + 1][0])
    return mapping, index


def parse_manifest_text(text: str) -> dict[str, Any]:
    """Parse manifest text (YAML subset, or JSON) into a plain dict."""
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ManifestParseError("invalid JSON manifest: %s" % exc) from exc
        if not isinstance(data, dict):
            raise ManifestParseError("manifest must be a mapping at the top level")
        return data
    lines = _prepare_lines(text)
    if not lines:
        raise ManifestParseError("manifest is empty")
    if lines[0][0] != 0:
        raise ManifestParseError("the top-level mapping must start at column 0")
    value, index = _parse_block(lines, 0, 0)
    if index != len(lines):
        raise ManifestParseError("trailing content at %r" % (lines[index][1],))
    if not isinstance(value, dict):
        raise ManifestParseError("manifest must be a mapping at the top level")
    return value


def _require_keys(data: Mapping[str, Any], expected: Any, where: str) -> None:
    """Exactly ``expected`` keys, no more and no fewer."""
    keys = set(data)
    wanted = set(expected)
    missing = sorted(wanted - keys)
    unknown = sorted(keys - wanted)
    require(not missing, "%s is missing keys: %s" % (where, missing))
    require(not unknown, "%s has unknown keys: %s" % (where, unknown))


# ---------------------------------------------------------------------------
# 1. viability_floors — immutable
# ---------------------------------------------------------------------------

#: Hard caps. A manifest may be *stricter* than these, never looser.
FLOOR_CAPS: dict[str, Any] = {
    "airgap_enforced": True,
    "max_code_lines_per_turn": 15,
    "max_slew_per_event": 0.15,
    "deterministic_grading_required": True,
    "preserve_error_traces": True,
    "solo_demurrage_bypass": True,
}
FLOOR_BOOLS = frozenset(
    {
        "airgap_enforced",
        "deterministic_grading_required",
        "preserve_error_traces",
        "solo_demurrage_bypass",
    }
)


@dataclass(frozen=True)
class ViabilityFloors:
    """Immutable floors. Construction itself refuses any weakening."""

    airgap_enforced: bool = True
    max_code_lines_per_turn: int = 15
    max_slew_per_event: float = 0.15
    deterministic_grading_required: bool = True
    preserve_error_traces: bool = True
    solo_demurrage_bypass: bool = True

    def __post_init__(self) -> None:
        for name in sorted(FLOOR_BOOLS):
            value = getattr(self, name)
            require(
                value is True,
                "viability floor %s may not be weakened (got %r)" % (name, value),
            )
        lines = self.max_code_lines_per_turn
        require(
            isinstance(lines, int) and not isinstance(lines, bool),
            "viability floor max_code_lines_per_turn must be an int, got %r" % (lines,),
        )
        require(
            1 <= lines <= FLOOR_CAPS["max_code_lines_per_turn"],
            "viability floor max_code_lines_per_turn may not exceed %d (got %r)"
            % (FLOOR_CAPS["max_code_lines_per_turn"], lines),
        )
        slew = self.max_slew_per_event
        require(
            isinstance(slew, (int, float)) and not isinstance(slew, bool),
            "viability floor max_slew_per_event must be a number, got %r" % (slew,),
        )
        require(
            0.0 < float(slew) <= float(FLOOR_CAPS["max_slew_per_event"]),
            "viability floor max_slew_per_event may not exceed %r (got %r)"
            % (FLOOR_CAPS["max_slew_per_event"], slew),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "airgap_enforced": self.airgap_enforced,
            "deterministic_grading_required": self.deterministic_grading_required,
            "max_code_lines_per_turn": self.max_code_lines_per_turn,
            "max_slew_per_event": quantize(self.max_slew_per_event),
            "preserve_error_traces": self.preserve_error_traces,
            "solo_demurrage_bypass": self.solo_demurrage_bypass,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ViabilityFloors":
        _require_keys(data, FLOOR_CAPS, "viability_floors")
        return cls(**{key: data[key] for key in FLOOR_CAPS})

    def with_overrides(self, overrides: Mapping[str, Any]) -> "ViabilityFloors":
        """Apply a partial override; weakening any floor raises CharterViolation."""
        unknown = sorted(set(overrides) - set(FLOOR_CAPS))
        require(not unknown, "viability_floors override has unknown keys: %s" % unknown)
        merged = self.to_dict()
        merged.update(overrides)
        return ViabilityFloors(**merged)


# ---------------------------------------------------------------------------
# 2. tunable_charter — hot-reloadable inside hard bounds
# ---------------------------------------------------------------------------

TUNABLE_BOUNDS: dict[str, tuple[float, float]] = {
    "fallow_enter_reserves": (0.05, 0.60),
    "fallow_enter_heat": (0.45, 0.95),
    "fallow_release_reserves": (0.50, 0.98),
    "fallow_release_heat": (0.05, 0.60),
    "max_hint_rung": (1, 5),
    "trickster_interval_steps": (1, 5),
    "demurrage_decay_factor": (0.50, 0.99),
    "kula_ring_min_hops": (2, 6),
    "exploration_epsilon": (0.00, 0.35),
}
TUNABLE_INT_FIELDS = frozenset(
    {"max_hint_rung", "trickster_interval_steps", "kula_ring_min_hops"}
)


@dataclass(frozen=True)
class TunableCharter:
    """Hot-reloadable knobs, valid only inside :data:`TUNABLE_BOUNDS`.

    The fallow bands additionally have to stay ordered — the ordering rule
    lives in :class:`core.harness.edu_grammar_ext.FallowThresholds` so the
    machine and the manifest cannot disagree about what "inverted" means.
    """

    fallow_enter_reserves: float = 0.30
    fallow_enter_heat: float = 0.75
    fallow_release_reserves: float = 0.72
    fallow_release_heat: float = 0.35
    max_hint_rung: int = 3
    trickster_interval_steps: int = 2
    demurrage_decay_factor: float = 0.85
    kula_ring_min_hops: int = 3
    exploration_epsilon: float = 0.15

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        for name, (low, high) in TUNABLE_BOUNDS.items():
            value = getattr(self, name)
            if name in TUNABLE_INT_FIELDS:
                require(
                    isinstance(value, int) and not isinstance(value, bool),
                    "tunable %s must be an int, got %r" % (name, value),
                )
            else:
                require(
                    isinstance(value, (int, float)) and not isinstance(value, bool),
                    "tunable %s must be a number, got %r" % (name, value),
                )
            require(
                low <= float(value) <= high,
                "tunable %s must be within [%r, %r], got %r" % (name, low, high, value),
            )
        self.fallow_thresholds()  # raises CharterViolation on inverted hysteresis

    def fallow_thresholds(self) -> FallowThresholds:
        """The two bands as the Tier 2 machine consumes them."""
        return FallowThresholds(
            enter_reserves=float(self.fallow_enter_reserves),
            enter_heat=float(self.fallow_enter_heat),
            release_reserves=float(self.fallow_release_reserves),
            release_heat=float(self.fallow_release_heat),
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for name in sorted(TUNABLE_BOUNDS):
            value = getattr(self, name)
            data[name] = value if name in TUNABLE_INT_FIELDS else quantize(value)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TunableCharter":
        _require_keys(data, TUNABLE_BOUNDS, "tunable_charter")
        return cls(**{key: data[key] for key in TUNABLE_BOUNDS})

    def with_overrides(self, overrides: Mapping[str, Any]) -> "TunableCharter":
        """Apply an override; out-of-bounds or inverted bands raise."""
        for key in overrides:
            require(
                key in TUNABLE_BOUNDS,
                "unknown tunable_charter field %r (known: %s)" % (key, sorted(TUNABLE_BOUNDS)),
            )
        merged = self.to_dict()
        merged.update(overrides)
        return TunableCharter(**merged)


# ---------------------------------------------------------------------------
# 3. storage_paths — three-zone separation for immutable images
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StoragePaths:
    """Declared zone roots. ``app_root`` comes from the code tree, not here."""

    packs_dir: str = "/var/lib/edu-packs"
    saves_dir: str = "/mnt/student_saves"

    def __post_init__(self) -> None:
        for name in ("packs_dir", "saves_dir"):
            value = getattr(self, name)
            require(
                isinstance(value, str) and value.strip() != "",
                "storage_paths.%s must be a non-empty string, got %r" % (name, value),
            )
            require(
                os.path.isabs(value),
                "storage_paths.%s must be an absolute path, got %r" % (name, value),
            )
        require(
            self.packs_dir != self.saves_dir,
            "storage_paths.packs_dir and saves_dir must differ (both %r)" % (self.packs_dir,),
        )

    def to_dict(self) -> dict[str, str]:
        return {"packs_dir": self.packs_dir, "saves_dir": self.saves_dir}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "StoragePaths":
        _require_keys(data, ("packs_dir", "saves_dir"), "storage_paths")
        return cls(packs_dir=data["packs_dir"], saves_dir=data["saves_dir"])


@dataclass(frozen=True)
class StorageZones:
    """The three resolved zones: code (ro), packs (ro), saves (rw).

    ``resolve`` applies ``EDU_PACKS_DIR`` / ``EDU_SAVES_DIR`` and refuses any
    layout where a writable zone sits inside a read-only one — that would
    break the moment the OS image is mounted read-only.
    """

    app_root: Path
    packs_dir: Path
    saves_dir: Path

    def __post_init__(self) -> None:
        self.validate()

    @classmethod
    def resolve(
        cls,
        manifest: "EduCartridgeManifest",
        env: Mapping[str, str] | None = None,
        app_root: Path | str | None = None,
    ) -> "StorageZones":
        environ = os.environ if env is None else env
        packs = environ.get(ENV_PACKS_DIR) or manifest.storage_paths.packs_dir
        saves = environ.get(ENV_SAVES_DIR) or manifest.storage_paths.saves_dir
        root = Path(DEFAULT_MANIFEST_PATH.parent if app_root is None else app_root).resolve()
        zones = cls(app_root=root, packs_dir=Path(packs), saves_dir=Path(saves))
        zones.validate()
        return zones

    def validate(self) -> None:
        for name in ("packs_dir", "saves_dir"):
            require(
                getattr(self, name).is_absolute(),
                "storage zone %s must be absolute, got %r" % (name, getattr(self, name)),
            )
        require(
            not any(
                zone.is_relative_to(self.app_root)
                for zone in (self.packs_dir, self.saves_dir)
            ),
            "neither packs_dir nor saves_dir may live inside app_root (%s)" % self.app_root,
        )
        require(
            not self.saves_dir.is_relative_to(self.packs_dir)
            and not self.packs_dir.is_relative_to(self.saves_dir),
            "packs_dir (%s) and saves_dir (%s) must be disjoint"
            % (self.packs_dir, self.saves_dir),
        )

    @property
    def packs_available(self) -> bool:
        return self.packs_dir.is_dir()

    def ensure_saves_dir(self) -> Path:
        """Create the writable zone (and only that one) if it is missing."""
        self.saves_dir.mkdir(parents=True, exist_ok=True)
        return self.saves_dir


# ---------------------------------------------------------------------------
# 4. hardware_tiers — standard OpenAI-compatible llama-server contract
# ---------------------------------------------------------------------------

TIER_LAUNCH_KEYS = (
    "min_free_vram_mib",
    "ctx_size",
    "n_gpu_layers",
    "cache_type_k",
    "cache_type_v",
    "flash_attn",
    "recommended_model",
)
TIER_SET_KEYS = ("api_base", "force_nonempty_content", "temperature", "tiers")
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
CPU_TIER = "cpu_fallback"


@dataclass(frozen=True)
class HardwareTier:
    """One launch profile for ``llama-server``."""

    name: str
    min_free_vram_mib: int = 0
    ctx_size: int = 4096
    n_gpu_layers: int = 0
    cache_type_k: str = "q8_0"
    cache_type_v: str = "q8_0"
    flash_attn: bool = False
    recommended_model: str = "1.5b-3b-q4_k_m"

    def __post_init__(self) -> None:
        require(
            isinstance(self.name, str) and self.name.strip() != "",
            "hardware tier needs a non-empty name, got %r" % (self.name,),
        )
        for field_name in ("min_free_vram_mib", "ctx_size", "n_gpu_layers"):
            value = getattr(self, field_name)
            require(
                isinstance(value, int) and not isinstance(value, bool) and value >= 0,
                "%s.%s must be a non-negative int, got %r" % (self.name, field_name, value),
            )
        require(self.ctx_size > 0, "%s.ctx_size must be > 0" % self.name)
        for field_name in ("cache_type_k", "cache_type_v", "recommended_model"):
            value = getattr(self, field_name)
            require(
                isinstance(value, str) and value.strip() != "",
                "%s.%s must be a non-empty string, got %r" % (self.name, field_name, value),
            )
        require(
            isinstance(self.flash_attn, bool),
            "%s.flash_attn must be a bool, got %r" % (self.name, self.flash_attn),
        )
        if self.name == CPU_TIER:
            require(
                self.n_gpu_layers == 0,
                "%s.n_gpu_layers must be 0 (it is the CPU fallback)" % CPU_TIER,
            )
            require(
                self.min_free_vram_mib == 0,
                "%s.min_free_vram_mib must be 0 (it is the CPU fallback)" % CPU_TIER,
            )
        elif self.name.startswith("gpu_"):
            require(
                self.n_gpu_layers > 0,
                "%s.n_gpu_layers must be > 0 for a GPU tier" % self.name,
            )
            require(
                self.min_free_vram_mib > 0,
                "%s.min_free_vram_mib must be > 0 for a GPU tier" % self.name,
            )
        else:
            raise CharterViolation(
                "hardware tier %r must be named gpu_* or %s" % (self.name, CPU_TIER)
            )

    def to_payload(self) -> dict[str, Any]:
        return {
            "cache_type_k": self.cache_type_k,
            "cache_type_v": self.cache_type_v,
            "ctx_size": self.ctx_size,
            "flash_attn": self.flash_attn,
            "min_free_vram_mib": self.min_free_vram_mib,
            "n_gpu_layers": self.n_gpu_layers,
            "recommended_model": self.recommended_model,
        }

    @classmethod
    def from_dict(cls, name: str, data: Mapping[str, Any]) -> "HardwareTier":
        _require_keys(data, TIER_LAUNCH_KEYS, "hardware_tiers.tiers.%s" % name)
        return cls(name=name, **{key: data[key] for key in TIER_LAUNCH_KEYS})


@dataclass(frozen=True)
class HardwareTierSet:
    """The llama-server endpoint plus every tier it may be launched with."""

    api_base: str = "http://127.0.0.1:8080/v1"
    force_nonempty_content: bool = True
    temperature: float = 0.25
    tiers: Mapping[str, HardwareTier] = field(default_factory=dict)

    def __post_init__(self) -> None:
        require(
            isinstance(self.api_base, str)
            and (self.api_base.startswith("http://") or self.api_base.startswith("https://")),
            "hardware_tiers.api_base must be an http(s) URL, got %r" % (self.api_base,),
        )
        host = urlsplit(self.api_base).hostname or ""
        require(
            host in LOCAL_HOSTS,
            "airgap_enforced: hardware_tiers.api_base must target a local llama-server, got %r"
            % self.api_base,
        )
        require(
            isinstance(self.force_nonempty_content, bool),
            "hardware_tiers.force_nonempty_content must be a bool, got %r"
            % (self.force_nonempty_content,),
        )
        require(
            isinstance(self.temperature, (int, float))
            and not isinstance(self.temperature, bool)
            and 0.0 <= float(self.temperature) <= 1.0,
            "hardware_tiers.temperature must be in [0, 1], got %r" % (self.temperature,),
        )
        tiers = dict(self.tiers)
        require(tiers, "hardware_tiers.tiers must define at least one tier")
        for name, tier in tiers.items():
            require(
                isinstance(tier, HardwareTier) and tier.name == name,
                "hardware_tiers.tiers[%r] is not a HardwareTier named %r" % (name, name),
            )
        require(
            CPU_TIER in tiers,
            "hardware_tiers.tiers must define %s so the probe always has a floor" % CPU_TIER,
        )
        require(
            any(name.startswith("gpu_") for name in tiers),
            "hardware_tiers.tiers must define at least one gpu_* tier",
        )
        object.__setattr__(self, "tiers", {name: tiers[name] for name in sorted(tiers)})

    def tier(self, name: str) -> HardwareTier:
        require(name in self.tiers, "unknown hardware tier %r" % (name,))
        return self.tiers[name]

    @property
    def port(self) -> int:
        """TCP port parsed out of ``api_base`` (defaults to 8080)."""
        parsed = urlsplit(self.api_base)
        return parsed.port or 8080

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_base": self.api_base,
            "force_nonempty_content": self.force_nonempty_content,
            "temperature": quantize(self.temperature),
            "tiers": {name: tier.to_payload() for name, tier in self.tiers.items()},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "HardwareTierSet":
        _require_keys(data, TIER_SET_KEYS, "hardware_tiers")
        raw_tiers = data["tiers"]
        require(
            isinstance(raw_tiers, Mapping) and raw_tiers,
            "hardware_tiers.tiers must be a non-empty mapping, got %r" % (raw_tiers,),
        )
        tiers = {
            str(name): HardwareTier.from_dict(str(name), payload)
            for name, payload in raw_tiers.items()
        }
        return cls(
            api_base=data["api_base"],
            force_nonempty_content=data["force_nonempty_content"],
            temperature=data["temperature"],
            tiers=tiers,
        )


# ---------------------------------------------------------------------------
# The manifest
# ---------------------------------------------------------------------------

MANIFEST_BLOCKS = (
    "hardware_tiers",
    "storage_paths",
    "tunable_charter",
    "viability_floors",
)


@dataclass(frozen=True)
class EduCartridgeManifest:
    """The four blocks, validated. Frozen: overrides return a new manifest."""

    viability_floors: ViabilityFloors
    tunable_charter: TunableCharter
    storage_paths: StoragePaths
    hardware_tiers: HardwareTierSet

    def __post_init__(self) -> None:
        require(
            isinstance(self.viability_floors, ViabilityFloors),
            "manifest.viability_floors must be a ViabilityFloors",
        )
        require(
            isinstance(self.tunable_charter, TunableCharter),
            "manifest.tunable_charter must be a TunableCharter",
        )
        require(
            isinstance(self.storage_paths, StoragePaths),
            "manifest.storage_paths must be a StoragePaths",
        )
        require(
            isinstance(self.hardware_tiers, HardwareTierSet),
            "manifest.hardware_tiers must be a HardwareTierSet",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "hardware_tiers": self.hardware_tiers.to_dict(),
            "storage_paths": self.storage_paths.to_dict(),
            "tunable_charter": self.tunable_charter.to_dict(),
            "viability_floors": self.viability_floors.to_dict(),
        }

    def digest(self) -> str:
        """``canonical_sha256`` of the whole manifest — the cartridge identity."""
        return canonical_sha256(self.to_dict())

    def fallow_thresholds(self) -> FallowThresholds:
        return self.tunable_charter.fallow_thresholds()

    def storage_zones(
        self,
        env: Mapping[str, str] | None = None,
        app_root: Path | str | None = None,
    ) -> StorageZones:
        return StorageZones.resolve(self, env=env, app_root=app_root)

    def override(
        self,
        *,
        viability_floors: Mapping[str, Any] | None = None,
        tunable_charter: Mapping[str, Any] | None = None,
    ) -> "EduCartridgeManifest":
        """Apply hot-reload overrides and revalidate the whole manifest.

        Only the two governance blocks are overridable; storage zones are a
        filesystem fact and hardware tiers come from the manifest + probe.
        """
        floors = (
            self.viability_floors
            if viability_floors is None
            else self.viability_floors.with_overrides(viability_floors)
        )
        tunables = (
            self.tunable_charter
            if tunable_charter is None
            else self.tunable_charter.with_overrides(tunable_charter)
        )
        return EduCartridgeManifest(
            viability_floors=floors,
            tunable_charter=tunables,
            storage_paths=self.storage_paths,
            hardware_tiers=self.hardware_tiers,
        )


def manifest_from_dict(data: Mapping[str, Any]) -> EduCartridgeManifest:
    """Validate a parsed manifest dict; unknown or missing blocks raise."""
    require(isinstance(data, Mapping), "manifest must be a mapping, got %r" % (type(data),))
    _require_keys(data, MANIFEST_BLOCKS, "manifest")
    return EduCartridgeManifest(
        viability_floors=ViabilityFloors.from_dict(data["viability_floors"]),
        tunable_charter=TunableCharter.from_dict(data["tunable_charter"]),
        storage_paths=StoragePaths.from_dict(data["storage_paths"]),
        hardware_tiers=HardwareTierSet.from_dict(data["hardware_tiers"]),
    )


def load_manifest(path: Path | str | None = None) -> EduCartridgeManifest:
    """Read and validate a manifest file (default: the shipped ``manifest.yaml``)."""
    target = Path(DEFAULT_MANIFEST_PATH if path is None else path)
    require(target.is_file(), "manifest not found: %s" % target)
    try:
        data = parse_manifest_text(target.read_text(encoding="utf-8"))
    except ManifestParseError as exc:
        raise CharterViolation("%s: %s" % (target, exc)) from exc
    return manifest_from_dict(data)
