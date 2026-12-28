"""``edu_commons`` — Tier 3 student commons.

Importing this package pulls **no third-party wheels**: the manifest schema,
the hardware probe, the Kipu reducer, the profile store, the planner, the LLM
worker, the game gateway, the archive, the advisory, the llama launcher and the
studio launcher are all pure stdlib on top of ``core.harness``. Only two things
are optional and imported by the caller on purpose:

* :mod:`edu_commons.verifiers` (``sympy`` / ``z3-solver``), and
* :mod:`edu_commons.server_mount` (FastAPI/uvicorn, the loopback API).

``tools/ast_lint.py`` holds the stdlib-only modules to that standard.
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
from .game_gateway import (
    DIRECTOR_ACTIONS,
    FALLOW_ACTION,
    DirectorDecision,
    canned_line,
    handle_npc_turn,
    kipu_event_for,
    normalize_telemetry,
    offline_director_action,
    parse_director_reply,
)
from .hardware_probe import (
    DetectedDevice,
    HardwareLaunchPlan,
    HardwareProbeResult,
    parse_llama_devices_output,
    probe_host_hardware,
    select_hardware_profile,
)
from .jepa_advisory import (
    KipuAdvisory,
    advisory_for,
    advisory_from_records,
    predict_next,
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
from .sim_archive import (
    SimArchive,
    default_archive_path,
    record_director_turn,
    record_game_event,
)
from .studio_launcher import (
    TARGETS,
    LaunchPlan,
    launch,
    plan_launch,
    upbge_binary,
)

__version__ = "0.1.0"

__all__ = [
    "Adjustment",
    "CharterViolation",
    "CoachReply",
    "DIRECTOR_ACTIONS",
    "DetectedDevice",
    "DirectorDecision",
    "EduCartridgeManifest",
    "EduEvent",
    "EduKipuReducer",
    "EventSchemaError",
    "FALLOW_ACTION",
    "HEARTH_NODES",
    "HardwareLaunchPlan",
    "HardwareProbeResult",
    "HardwareTier",
    "HardwareTierSet",
    "HearthConfig",
    "KipuAdvisory",
    "LaunchPlan",
    "LearningOutcome",
    "LlmWorker",
    "ManifestParseError",
    "PacingPriors",
    "PrimitiveState",
    "ProfileStore",
    "ReductionOutcome",
    "SimArchive",
    "StoragePaths",
    "StorageZones",
    "StudentCognitiveProfile",
    "TARGETS",
    "TransferSeed",
    "TunableCharter",
    "TurnPrescription",
    "ViabilityFloors",
    "__version__",
    "advisory_for",
    "advisory_from_records",
    "apply_profile_priors_to_manifest",
    "apply_session_demurrage",
    "canned_line",
    "default_archive_path",
    "default_profile",
    "handle_npc_turn",
    "kipu_event_for",
    "launch",
    "load_cheatsheet",
    "load_manifest",
    "manifest_from_dict",
    "normalize_telemetry",
    "offline_director_action",
    "parse_director_reply",
    "parse_llama_devices_output",
    "parse_manifest_text",
    "plan_launch",
    "plan_next_turn",
    "predict_next",
    "probe_host_hardware",
    "record_director_turn",
    "record_game_event",
    "record_learning_outcome",
    "reducer_from_manifest",
    "select_hardware_profile",
    "upbge_binary",
]
