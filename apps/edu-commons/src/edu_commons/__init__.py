"""``edu_commons`` — Tier 3 student commons (Sprint 1).

Importing this package pulls **no third-party wheels**: the manifest schema,
the hardware probe and the Kipu reducer are pure stdlib on top of
``core.harness``. The symbolic graders live in :mod:`edu_commons.verifiers`
and are imported lazily by the caller, so a distro image can read its manifest
and probe its GPU before ``sympy`` or ``z3-solver`` are installed.

``tools/ast_lint.py`` holds the manifest, probe, reducer and the stdlib
verifiers to that standard.
"""

from .cognitive_planner import (
    Adjustment,
    LearningOutcome,
    TurnPrescription,
    apply_session_demurrage,
    plan_next_turn,
    record_learning_outcome,
)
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
from .llm_worker import (
    CoachReply,
    LlmWorker,
    load_cheatsheet,
    request_coach_reply,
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
from .profile_store import (
    PacingPriors,
    PrimitiveState,
    ProfileStore,
    StudentCognitiveProfile,
    TransferSeed,
    apply_profile_priors_to_manifest,
    default_profile,
)

__version__ = "0.1.0"

__all__ = [
    "Adjustment",
    "CharterViolation",
    "CoachReply",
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
    "LearningOutcome",
    "LlmWorker",
    "ManifestParseError",
    "PacingPriors",
    "PrimitiveState",
    "ProfileStore",
    "ReductionOutcome",
    "StoragePaths",
    "StorageZones",
    "StudentCognitiveProfile",
    "TransferSeed",
    "TunableCharter",
    "TurnPrescription",
    "ViabilityFloors",
    "__version__",
    "apply_profile_priors_to_manifest",
    "apply_session_demurrage",
    "default_profile",
    "load_cheatsheet",
    "load_manifest",
    "manifest_from_dict",
    "parse_llama_devices_output",
    "parse_manifest_text",
    "plan_next_turn",
    "probe_host_hardware",
    "record_learning_outcome",
    "reducer_from_manifest",
    "select_hardware_profile",
]
