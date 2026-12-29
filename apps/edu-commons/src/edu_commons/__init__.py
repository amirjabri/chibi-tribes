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
from .dream_cycle import load_learned_priors, run_dream_cycle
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
    grade_expected_delta,
    handle_npc_turn,
    kipu_event_for,
    normalize_telemetry,
    offline_director_action,
    parse_director_reply,
)
from .glyph_bus import (
    GLYPH_OPCODES,
    GLYPH_SCOPES,
    GLYPH_TO_LEGACY_ACTION,
    LEGACY_ACTION_TO_GLYPH,
    GlyphBus,
    GlyphDecree,
    verify_glyph_decree,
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
    SelfReferentialWorldModel,
    advisory_for,
    advisory_from_records,
    classify_regime,
    encode_observation,
    predict_next,
    score_counterfactuals,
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
    record_self_turn,
)
from .studio_launcher import (
    TARGETS,
    LaunchPlan,
    launch,
    plan_launch,
    upbge_binary,
)
from .tribal_circle import (
    DEFAULT_ORGANISMS,
    KulaLedger,
    OrganismMind,
    OrganismProfile,
    TribalCircle,
    consolidate_tribe,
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
    "SelfReferentialWorldModel",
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
    "classify_regime",
    "default_archive_path",
    "default_profile",
    "encode_observation",
    "grade_expected_delta",
    "handle_npc_turn",
    "kipu_event_for",
    "launch",
    "load_cheatsheet",
    "load_learned_priors",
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
    "record_self_turn",
    "reducer_from_manifest",
    "run_dream_cycle",
    "score_counterfactuals",
    "DEFAULT_ORGANISMS",
    "GLYPH_OPCODES",
    "GLYPH_SCOPES",
    "GLYPH_TO_LEGACY_ACTION",
    "GlyphBus",
    "GlyphDecree",
    "JepaSidecar",
    "JepaSidecarClient",
    "JepaSidecarServer",
    "KulaLedger",
    "LEGACY_ACTION_TO_GLYPH",
    "OrganismMind",
    "OrganismProfile",
    "TribalCircle",
    "consolidate_tribe",
    "create_sidecar_server",
    "select_hardware_profile",
    "sidecar_client_from_env",
    "upbge_binary",
    "verify_glyph_decree",
]

_SIDECAR_EXPORTS = frozenset(
    {
        "JepaSidecar",
        "JepaSidecarClient",
        "JepaSidecarServer",
        "create_sidecar_server",
        "sidecar_client_from_env",
    }
)


def __getattr__(name: str):
    """Lazy JEPA sidecar exports keep ``python -m`` clean."""
    if name in _SIDECAR_EXPORTS:
        from . import jepa_sidecar

        return getattr(jepa_sidecar, name)
    raise AttributeError("module %r has no attribute %r" % (__name__, name))
