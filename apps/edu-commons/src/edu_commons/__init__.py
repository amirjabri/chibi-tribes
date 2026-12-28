"""``edu_commons`` — Tier 3 student commons (Sprint 1).

Importing this package pulls **no third-party wheels**: the manifest schema,
the hardware probe and the Kipu reducer are pure stdlib on top of
``core.harness``. The symbolic graders live in :mod:`edu_commons.verifiers`
and are imported lazily by the caller, so a distro image can read its manifest
and probe its GPU before ``sympy`` or ``z3-solver`` are installed.

``tools/ast_lint.py`` holds the manifest, probe, reducer and the stdlib
verifiers to that standard.
"""

from .edu_kipu_reducer import (
    HEARTH_NODES,
    EduEvent,
    EduKipuReducer,
    EventSchemaError,
    HearthConfig,
    ReductionOutcome,
    reducer_from_manifest,
)
from .hardware_probe import (
    DetectedDevice,
    HardwareLaunchPlan,
    HardwareProbeResult,
    parse_llama_devices_output,
    probe_host_hardware,
    select_hardware_profile,
)
from .manifest_schema import (
    CharterViolation,
    EduCartridgeManifest,
    HardwareTier,
    HardwareTierSet,
    ManifestParseError,
    StoragePaths,
    StorageZones,
    TunableCharter,
    ViabilityFloors,
    load_manifest,
    manifest_from_dict,
    parse_manifest_text,
)

__version__ = "0.1.0"

__all__ = [
    "CharterViolation",
    "DetectedDevice",
    "EduCartridgeManifest",
    "EduEvent",
    "EduKipuReducer",
    "EventSchemaError",
    "HEARTH_NODES",
    "HardwareLaunchPlan",
    "HardwareProbeResult",
    "HardwareTier",
    "HardwareTierSet",
    "HearthConfig",
    "ManifestParseError",
    "ReductionOutcome",
    "StoragePaths",
    "StorageZones",
    "TunableCharter",
    "ViabilityFloors",
    "__version__",
    "load_manifest",
    "manifest_from_dict",
    "parse_llama_devices_output",
    "parse_manifest_text",
    "probe_host_hardware",
    "reducer_from_manifest",
    "select_hardware_profile",
]
