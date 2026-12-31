"""Tier 3 Simulation Adapter for Chibi Tribes v9 (Tribal Shamanic Sandbox & Full Moon Bonfire Ensemble).

Integrates:
  - Playable 6-instrument Full Moon Bonfire Singing Circle ensemble (hand_drum, bamboo_flute,
    gourd_rattle, didgeridoo, bone_chimes, throat_voice) with Kuramoto phase-lock (r)
  - Spirit-Sight Trance mode (`(* 🌙 + ✨ *)`) revealing Social Storage cords, `🌀` disharmony knots,
    rotting locked hoards, and 3-glyph Dream Omens
  - 3-Beat Ritual Healing of disharmony knots (`HUBRIS_BURNOUT`, `ECHO_GRIEF`, `TRICKSTER_TANGLE`)
  - Animistic Ecology (`hearth`, `river`, `soil`, `woods` -> GENEROUS / WARY / SILENT) & roaming Animal Guides
  - Petroglyph Stone archive, Annual Winter Fool's Tribunal, Tap-to-Walk, Ambient NPC Banter, & Cold Hearth Opening
  - Full v4 Social Storage demurrage + UO persistent world_items + 6-skill soft cap + Hearth Keeper trade mat
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Optional

from .comm_store import CommStore, SHELF_LIFE
from .glyph_ir import MANIFEST

TOTAL_KULA = 12.0
KULA_WORLD_COMMONS = "world_commons"
CORE_KULA_ACTORS = (
    "player",
    "harbor_keeper",
    "tide_weaver",
    "seat6_trickster",
    KULA_WORLD_COMMONS,
)
CHIBI_TO_CORE_KULA = {
    "mira": "player",
    "kael": "harbor_keeper",
    "lina": "tide_weaver",
    "zor": "seat6_trickster",
}
CORE_TO_CHIBI_KULA = {value: key for key, value in CHIBI_TO_CORE_KULA.items()}
FALLOW_NODE_KEYS = ("solar_plant", "memory_jar", "thermal_core", "lora_radio")
POSE_TO_MEMBRANE = {
    "OPEN": "AURA_SKIN",
    "TOGETHER": "DASHED_SHELL",
    "BLOCK": "ROOT_BARRIER",
    "SOFTEN": "OSMOTIC_VEIL",
    "TRANCE": "SANCTUARY_SHELL",
}
ECOLOGY_TO_PROP = {
    "hearth": "campfire",
    "river": "stream",
    "soil": "berry_bush",
    "woods": "forest_trail",
}
PET_CUE_POSE_ID = "PET_CUE"
FLARE_PLEA_NUDGE_CREDIT = 1.0
FLARE_PLEA_NUDGE_TRUST = 0.75
PASSPORT_SCHEMA_VERSION = 1
PASSPORT_MAX_BYTES = 1536
PASSPORT_POSE_ID = "PASSPORT_IMPORT"
PASSPORT_DOCKED_TAG = "PASSPORT_IMPORTED_VISITOR_DOCKED"
PASSPORT_ALREADY_DOCKED_TAG = "PASSPORT_ALREADY_DOCKED"
PASSPORT_MAX_REMIX_DEPTH = 3
CAMP_TRIBE_SLUGS = {
    "HOME_HEARTH": "home_hearth",
    "CLAY_ISLAND": "clay_island",
    "CEDAR_MARSH": "cedar_marsh",
    "NEIGHBOR_CAMP": "neighbor_camp",
}


def _clamp01(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    if not math.isfinite(number):
        number = float(default)
    return max(0.0, min(1.0, number))


def _flatten_face_spec(face_spec: Optional[Mapping[str, Any]]) -> dict[str, int]:
    face = face_spec or {}
    return {
        "eye": int(face.get("eye", 0) or 0),
        "brow": int(face.get("brow", 0) or 0),
        "mouth": int(face.get("mouth", 0) or 0),
        "accent": int(face.get("accent", 0) or 0),
    }


def _derive_membrane_kind(
    pose_id: Optional[str], membrane_kind: Optional[str]
) -> str:
    """Auto-derive outer membrane from posture unless explicitly overridden."""
    raw = str(membrane_kind or "").strip().upper()
    if raw and raw != "AUTO":
        return raw
    pose = str(pose_id or "").strip().upper()
    return POSE_TO_MEMBRANE.get(pose, "AURA_SKIN")


def _classify_face_tone(face_spec: Optional[Mapping[str, Any]]) -> str:
    face = _flatten_face_spec(face_spec)
    eye, brow, mouth = face["eye"], face["brow"], face["mouth"]
    if brow == 4:
        return "SMUG"
    if eye == 5 and brow == 1 and mouth in (1, 5):
        return "SHOCK"
    if eye in (4, 5) and mouth in (3, 4):
        return "NERVOUS"
    if eye == 2:
        return "PLEA"
    if eye == 1 and mouth == 1:
        return "WARM"
    if brow in (2, 5) or eye == 5:
        return "FIERCE"
    return "NEUTRAL"


def _classify_embodied_tone(
    pose_id: Optional[str], face_spec: Optional[Mapping[str, Any]]
) -> dict[str, Any]:
    """Detect embodied irony/warnings from posture + inner face tone."""
    pose = str(pose_id or "").strip().upper() or "IDLE"
    face_tone = _classify_face_tone(face_spec)
    tone = face_tone
    reluctant_warning = False
    trickster_bluff = False
    alarm = False
    plea = face_tone == "PLEA"
    bonus = 0.0
    if pose == "BLOCK" and face_tone == "NERVOUS":
        tone, reluctant_warning, bonus = "RELUCTANT_WARNING", True, 0.12
    elif pose == "OPEN" and face_tone == "SMUG":
        tone, trickster_bluff, bonus = "TRICKSTER_BLUFF", True, 0.22
    elif pose == "BLOCK" and face_tone == "SHOCK":
        tone, alarm, bonus = "ALARM", True, 0.30
    elif pose in ("SOFTEN", "TOGETHER") and face_tone == "PLEA":
        tone, plea, bonus = "SOFT_PLEA", True, 0.08
    return {
        "pose_id": pose,
        "face_tone": face_tone,
        "tone": tone,
        "reluctant_warning": reluctant_warning,
        "trickster_bluff": trickster_bluff,
        "alarm": alarm,
        "plea": plea,
        "jepa_surprise_bonus": bonus,
    }


def _glyph_content_hash(pixels: list[int]) -> str:
    """Match CommStore.register_custom_glyph() content_hash normalization exactly."""
    payload = json.dumps([int(p) for p in pixels], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def _encode_passport_pixels(pixels: Any) -> str:
    grid = (list(pixels) + [0] * 256)[:256]
    return "".join(str(max(0, min(7, int(v)))) for v in grid)


def _decode_passport_pixels(raw: Any) -> list[int]:
    if isinstance(raw, str):
        if len(raw) != 256 or any(ch < "0" or ch > "7" for ch in raw):
            raise ValueError("passport pixels must be 256 digits 0..7")
        return [int(ch) for ch in raw]
    if isinstance(raw, (list, tuple)) and len(raw) == 256:
        out: list[int] = []
        for value in raw:
            try:
                iv = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("passport pixels must be integers 0..7") from exc
            if iv < 0 or iv > 7:
                raise ValueError("passport pixels must be integers 0..7")
            out.append(iv)
        return out
    raise ValueError("passport pixels must be a 256-digit string or 256-int list")


def _passport_payload_bytes(packet: Mapping[str, Any]) -> int:
    raw = json.dumps(packet, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return len(raw)


def _passport_hash(packet: Mapping[str, Any]) -> str:
    body = {k: v for k, v in packet.items() if k != "passport_hash"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _validate_parent_hash(value: Any) -> Optional[str]:
    """Return normalized lowercase <=12-hex parent hash, '' for empty, None if malformed."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return None
    cleaned = value.strip().lower()
    if cleaned == "":
        return ""
    if len(cleaned) > 12 or any(ch not in "0123456789abcdef" for ch in cleaned):
        return None
    return cleaned


def _derive_lineage_depth(store: Any, parent_hash: str) -> int:
    depth = 0
    seen: set[str] = set()
    cursor = str(parent_hash or "").strip().lower()
    while cursor and depth <= PASSPORT_MAX_REMIX_DEPTH:
        if cursor in seen:
            return 0
        seen.add(cursor)
        depth += 1
        parent = store.get_custom_glyph_by_content_hash(cursor)
        cursor = str(parent.get("parent_hash") or "").strip().lower() if parent else ""
    return min(depth, PASSPORT_MAX_REMIX_DEPTH)


def _passport_lineage_check(
    entry: Mapping[str, Any],
    pixels: list[int],
    packet_map: Mapping[str, str],
) -> tuple[str, str, int, str]:
    """Three-tier lineage policy: ('ok'|'warn'|'reject', parent_hash, depth, reason)."""
    derived = _glyph_content_hash(pixels)
    parent = _validate_parent_hash(entry.get("parent_hash", ""))
    raw_depth = entry.get("depth", 0)
    try:
        if isinstance(raw_depth, bool):
            raise ValueError
        depth = int(raw_depth if raw_depth is not None else 0)
    except (TypeError, ValueError):
        depth = -1
    if parent is None:
        return "warn", "", 0, "malformed_parent_hash"
    if depth < 0 or depth > PASSPORT_MAX_REMIX_DEPTH:
        return "warn", "", 0, "remix_depth_out_of_range"
    if depth == 0 and parent:
        return "warn", "", 0, "parent_hash_without_depth"
    if depth > 0 and not parent:
        return "warn", "", 0, "depth_without_parent_hash"
    if parent:
        if parent == derived:
            return "reject", "", 0, "self_parent"
        cursor = parent
        seen = {derived}
        steps = 0
        while cursor and steps <= PASSPORT_MAX_REMIX_DEPTH:
            if cursor in seen:
                return "reject", "", 0, "lineage_cycle"
            seen.add(cursor)
            nxt = packet_map.get(cursor)
            if nxt is None:
                break
            cursor = nxt
            steps += 1
    return "ok", parent, depth, ""


def _ensure_core_paths() -> None:
    root = Path(__file__).resolve().parents[2]
    for candidate in (root, root / "apps" / "edu-commons" / "src"):
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.append(str(candidate))


class _FallbackFallowThresholds:
    enter_reserves = 0.30
    enter_heat = 0.75
    release_reserves = 0.72
    release_heat = 0.35


@dataclass
class ActorState:
    actor_id: str
    name: str
    role: str
    x: float
    y: float
    vitality: float = 0.80
    thermal: float = 0.25
    kula: int = 1
    pose_id: str = "IDLE"
    face_spec: dict[str, int] = field(default_factory=lambda: {"eye": 0, "brow": 0, "mouth": 0, "accent": 0})
    trust: dict[str, float] = field(default_factory=dict)
    phase: float = 0.0
    instrument: str = "throat_voice"
    worn_outfit_id: Optional[str] = None
    worn_outfit_pattern: Optional[str] = None
    fallow_locked: bool = False


@dataclass
class PropState:
    prop_id: str
    label: str
    emoji: str
    charges: int
    max_charges: int
    level: int = 1
    enriched: bool = False
    trap_armed: bool = False
    trap_ready_tick: int = 0


ROAMING_EVENTS_BY_SEASON = {
    "SPRING": ("STORYTELLER_CANOE", "🛶 Upriver Storyteller Canoe brings new slang!"),
    "SUMMER": ("DRY_SPELL", "☀️ Dry Spell — fast food spoilage (-2/cycle) & hearth smoke!"),
    "AUTUMN": ("SALMON_RUN", "🐟 Autumn Salmon Run — share fresh fish surplus before it spoils!"),
    "WINTER": ("WINTER_FEAST", "❄️ Winter Cold Storage — perishables freeze; Fool's Tribunal & Bonfire Song!"),
}

SEASON_OMENS = {
    "SPRING": ["HEAT", "MEAL", "FLOW"],         # Foreshadows Summer Dry Spell
    "SUMMER": ["FISH", "FLOW", "PHASE_BRAID"],  # Foreshadows Autumn Salmon Run
    "AUTUMN": ["FALLOW", "HEARTH", "RESONANCE"],# Foreshadows Winter Bonfire Feast
    "WINTER": ["BOAT", "SPROUT", "SUMMON"],     # Foreshadows Spring Storyteller Canoe
}

SEASON_DECAY: dict[str, int] = MANIFEST["perishability"]["season_decay"]
EDIBLE_ITEMS: list[str] = list(MANIFEST["perishability"]["edible_items"])
FRESH_PERISHABLES: list[str] = list(MANIFEST["perishability"]["fresh_perishables"])
INSTRUMENTS_BY_ID: dict[str, dict[str, Any]] = {ins["id"]: ins for ins in MANIFEST["instruments"]}
DAY_PHASES = ["DAWN", "NOON", "DUSK", "MOON"]


class _StandaloneKulaLedger:
    """Deterministic local Kula fallback when edu_commons is unavailable."""

    def __init__(self, balances: Optional[Mapping[str, float]] = None) -> None:
        raw = dict(balances or {})
        self.balances: dict[str, float] = {
            actor: round(max(0.0, float(raw.get(actor, 0.0))), 4)
            for actor in CORE_KULA_ACTORS
        }
        self.last_demurrage_events: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self._assert_conservation()

    def _assert_conservation(self) -> None:
        if round(sum(self.balances.values()), 4) != TOTAL_KULA:
            raise ValueError("Kula conservation violated: %r" % (self.balances,))

    def total(self) -> float:
        return round(sum(self.balances.values()), 4)

    def transfer(self, sender: str, receiver: str, amount: float) -> float:
        if sender not in self.balances or receiver not in self.balances:
            raise KeyError("unknown Kula actor")
        if sender == receiver:
            self._assert_conservation()
            return 0.0
        actual = round(
            max(0.0, min(float(amount), self.balances[sender])), 4
        )
        if actual <= 0.0:
            self._assert_conservation()
            return 0.0
        self.balances[sender] = round(self.balances[sender] - actual, 4)
        self.balances[receiver] = round(self.balances[receiver] + actual, 4)
        self.history.append({"amount": actual, "from": sender, "to": receiver})
        self._assert_conservation()
        return actual

    def apply_demurrage(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for actor in ("player", "harbor_keeper", "tide_weaver", "seat6_trickster"):
            balance = self.balances[actor]
            if balance <= 4.0:
                continue
            amount = round((balance - 4.0) * 0.15, 4)
            receiver = min(
                (name for name in CORE_KULA_ACTORS if name != actor),
                key=lambda name: (
                    self.balances[name],
                    0 if name == KULA_WORLD_COMMONS else 1,
                    CORE_KULA_ACTORS.index(name),
                ),
            )
            actual = self.transfer(actor, receiver, amount)
            if actual > 0.0:
                events.append(
                    {
                        "amount": actual,
                        "from": actor,
                        "kind": "demurrage",
                        "to": receiver,
                    }
                )
        self.last_demurrage_events = list(events)
        self._assert_conservation()
        return events

    def snapshot(self) -> dict[str, Any]:
        circulating = sum(
            self.balances[actor]
            for actor in ("player", "harbor_keeper", "tide_weaver", "seat6_trickster")
        )
        top_actor = max(
            ("player", "harbor_keeper", "tide_weaver", "seat6_trickster"),
            key=lambda actor: (self.balances[actor], -CORE_KULA_ACTORS.index(actor)),
        )
        share = self.balances[top_actor] / circulating if circulating > 0.0 else 0.0
        return {
            "balances": {
                actor: round(self.balances[actor], 4) for actor in CORE_KULA_ACTORS
            },
            "demurrage_events": [
                dict(event) for event in self.last_demurrage_events
            ],
            "hoard_share": {"actor": top_actor, "share": round(share, 4)},
            "total": self.total(),
        }


def _load_core_symbols(prefer_core: bool = True) -> dict[str, Any]:
    symbols: dict[str, Any] = {
        "backend": "standalone",
        "components": [],
        "EduEvent": None,
        "EduKipuReducer": None,
        "FallowThresholds": None,
        "GLYPH_SCOPES": {},
        "GlyphBus": None,
        "GlyphDecree": None,
        "HearthConfig": None,
        "KulaLedger": None,
        "verify_glyph_decree": None,
    }
    if not prefer_core:
        return symbols
    components: list[str] = []
    try:
        from core.harness.edu_grammar_ext import FallowThresholds

        symbols["FallowThresholds"] = FallowThresholds
        components.append("core.harness")
    except Exception:
        pass
    _ensure_core_paths()
    try:
        from edu_commons.edu_kipu_reducer import (
            EduEvent,
            EduKipuReducer,
            HearthConfig,
        )

        symbols["EduEvent"] = EduEvent
        symbols["EduKipuReducer"] = EduKipuReducer
        symbols["HearthConfig"] = HearthConfig
        components.append("edu_commons")
    except Exception:
        pass
    try:
        from edu_commons.tribal_circle import KulaLedger

        symbols["KulaLedger"] = KulaLedger
        if "edu_commons" not in components:
            components.append("edu_commons")
    except Exception:
        pass
    try:
        from edu_commons.glyph_bus import (
            GLYPH_SCOPES,
            GlyphBus,
            GlyphDecree,
            verify_glyph_decree,
        )

        symbols["GLYPH_SCOPES"] = GLYPH_SCOPES
        symbols["GlyphBus"] = GlyphBus
        symbols["GlyphDecree"] = GlyphDecree
        symbols["verify_glyph_decree"] = verify_glyph_decree
        if "edu_commons" not in components:
            components.append("edu_commons")
    except Exception:
        pass
    symbols["components"] = components
    symbols["backend"] = "+".join(dict.fromkeys(components)) or "standalone"
    return symbols


class CoreEngineBridge:
    """Optional Tier 0/1 core bridge with a deterministic standalone fallback.

    The v9 simulation remains fully playable without ``core/`` or ``edu_commons``:
    every core-backed operation has a pure-stdlib local equivalent.  No Tier 0/1
    invariant is modified from this Tier 3 module.
    """

    def __init__(
        self,
        initial_kula_balances: Optional[Mapping[str, float]] = None,
        *,
        prefer_core: bool = True,
    ) -> None:
        self.using_core = bool(prefer_core)
        self.symbols = _load_core_symbols(prefer_core=prefer_core)
        self.backend = str(self.symbols.get("backend", "standalone"))
        self.components: list[str] = list(self.symbols.get("components", []))
        self.thresholds = self._build_thresholds()
        self.fallow_states: dict[str, bool] = {}
        self.vitals: dict[str, dict[str, float]] = {}
        self.reducers: dict[str, Any] = {}
        self.reducer: Any = None
        self.kula, self.kula_backend = self._build_kula(initial_kula_balances or {})
        self.kuramoto_last = 0.0
        self.kuramoto_samples = 0
        self.perishable_events = 0
        self.perishable_spoiled = 0
        self.perishable_decay_last = 0
        self.perishable_decay_history: list[dict[str, Any]] = []
        self.seat6_audits = 0
        self.seat6_last: Optional[dict[str, Any]] = None
        self.seat6_history: list[dict[str, Any]] = []
        try:
            self.bus = self.symbols["GlyphBus"]() if self.symbols.get("GlyphBus") else None
        except Exception:
            self.bus = None

    def _build_thresholds(self) -> Any:
        threshold_cls = self.symbols.get("FallowThresholds")
        if threshold_cls is not None:
            try:
                thresholds = threshold_cls()
                thresholds.validate()
                return thresholds
            except Exception:
                pass
        return _FallbackFallowThresholds()

    def _build_kula(
        self, initial_balances: Mapping[str, float]
    ) -> tuple[Any, str]:
        mapped = {core_name: 0.0 for core_name in CORE_KULA_ACTORS}
        circulating_total = 0.0
        for chibi_name, core_name in CHIBI_TO_CORE_KULA.items():
            value = max(0.0, float(initial_balances.get(chibi_name, 0.0)))
            mapped[core_name] = value
            circulating_total += value
        mapped[KULA_WORLD_COMMONS] = round(max(0.0, TOTAL_KULA - circulating_total), 4)
        ledger_cls = self.symbols.get("KulaLedger")
        if ledger_cls is not None:
            try:
                return ledger_cls(balances=mapped), "edu_commons.KulaLedger"
            except Exception:
                pass
        return _StandaloneKulaLedger(mapped), "standalone"

    # ---- FALLOW hysteresis -------------------------------------------
    def _ensure_actor_reducer(self, actor_id: str) -> Any:
        if actor_id in self.reducers:
            return self.reducers[actor_id]
        reducer_cls = self.symbols.get("EduKipuReducer")
        config_cls = self.symbols.get("HearthConfig")
        if reducer_cls is None or config_cls is None or not hasattr(
            self.thresholds, "validate"
        ):
            return None
        try:
            config = config_cls(thresholds=self.thresholds)
            reducer = reducer_cls(config=config)
            self.reducers[actor_id] = reducer
            if self.reducer is None:
                self.reducer = reducer
            return reducer
        except Exception:
            return None

    def sync_actor(self, actor: Any) -> bool:
        actor_id = str(actor.actor_id)
        reserves = _clamp01(actor.vitality)
        heat = _clamp01(actor.thermal)
        self.vitals[actor_id] = {"reserves": reserves, "heat": heat}
        reducer = self._ensure_actor_reducer(actor_id)
        if reducer is not None:
            try:
                for node in ("solar_plant", "memory_jar"):
                    reducer.nodes[node] = reserves
                for node in ("thermal_core", "lora_radio"):
                    reducer.nodes[node] = heat
                reducer.posture = reducer._evaluate_posture()
                locked = reducer.posture == "FALLOW_LOCK"
            except Exception:
                locked = self._standalone_fallow(actor_id, reserves, heat)
        else:
            locked = self._standalone_fallow(actor_id, reserves, heat)
        self.fallow_states[actor_id] = bool(locked)
        actor.fallow_locked = bool(locked)
        return bool(locked)

    def _standalone_fallow(
        self, actor_id: str, reserves: float, heat: float
    ) -> bool:
        thresholds = self.thresholds
        if self.fallow_states.get(actor_id, False):
            return not (
                reserves >= thresholds.release_reserves
                and heat <= thresholds.release_heat
            )
        return (
            reserves <= thresholds.enter_reserves
            or heat >= thresholds.enter_heat
        )

    def sync_actors(self, actors: Mapping[str, Any]) -> None:
        for actor in actors.values():
            self.sync_actor(actor)

    def is_fallow_locked(self, actor_id: str) -> bool:
        return bool(self.fallow_states.get(actor_id, False))

    # ---- KULA conservation -------------------------------------------
    @staticmethod
    def _core_kula_name(actor_id: str) -> str:
        return CHIBI_TO_CORE_KULA.get(actor_id, actor_id)

    def kula_balance(self, actor_id: str) -> float:
        core_name = self._core_kula_name(actor_id)
        return round(float(self.kula.balances.get(core_name, 0.0)), 4)

    def sync_kula_actors(self, actors: Mapping[str, Any]) -> None:
        for actor_id, actor in actors.items():
            core_name = self._core_kula_name(actor_id)
            if core_name in self.kula.balances:
                actor.kula = round(float(self.kula.balances[core_name]), 4)

    def total_kula(self) -> float:
        return round(sum(float(v) for v in self.kula.balances.values()), 4)

    def transfer_kula(
        self, sender_id: str, receiver_id: str, amount: float
    ) -> float:
        actual = float(
            self.kula.transfer(
                self._core_kula_name(sender_id),
                self._core_kula_name(receiver_id),
                amount,
            )
        )
        return round(actual, 4)

    def award_kula(self, actor_id: str, amount: float) -> float:
        """Award Kula from the unallocated commons without minting new shells."""
        return self.transfer_kula(KULA_WORLD_COMMONS, actor_id, amount)

    def apply_kula_demurrage(self) -> list[dict[str, Any]]:
        return [dict(event) for event in self.kula.apply_demurrage()]

    def kula_snapshot(self) -> dict[str, Any]:
        if hasattr(self.kula, "snapshot"):
            snap = self.kula.snapshot()
        else:
            circulating = sum(
                self.kula.balances[name]
                for name in CORE_KULA_ACTORS
                if name != KULA_WORLD_COMMONS
            )
            top_actor = max(
                CORE_KULA_ACTORS, key=lambda name: self.kula.balances[name]
            )
            snap = {
                "balances": {
                    name: round(self.kula.balances[name], 4)
                    for name in CORE_KULA_ACTORS
                },
                "demurrage_events": [dict(e) for e in self.kula.last_demurrage_events],
                "hoard_share": {
                    "actor": top_actor,
                    "share": round(
                        self.kula.balances[top_actor] / max(1e-9, circulating), 4
                    ),
                },
                "total": self.total_kula(),
            }
        snap["legacy_actors"] = {
            actor: self.kula_balance(actor) for actor in CHIBI_TO_CORE_KULA
        }
        return snap

    # ---- Kuramoto phase-lock r ---------------------------------------
    @staticmethod
    def kuramoto_order_parameter(phases: list[float]) -> float:
        if not phases:
            return 0.0
        re_sum = sum(math.cos(float(phase)) for phase in phases)
        im_sum = sum(math.sin(float(phase)) for phase in phases)
        return max(0.0, min(1.0, math.hypot(re_sum, im_sum) / len(phases)))

    def compute_kuramoto_r(self, actors: Mapping[str, Any]) -> float:
        phases = [float(actor.phase) for actor in actors.values()]
        self.kuramoto_last = round(self.kuramoto_order_parameter(phases), 4)
        self.kuramoto_samples += 1
        return self.kuramoto_last

    # ---- Perishable demurrage decay ----------------------------------
    def perishable_demurrage(self, season: str, base_decay: int) -> int:
        decay = max(0, int(base_decay))
        self.perishable_decay_last = decay
        self.perishable_decay_history.append({"season": str(season), "decay": decay})
        if len(self.perishable_decay_history) > 32:
            del self.perishable_decay_history[:-32]
        return decay

    def record_perishable_decay(
        self, season: str, decay: int, spoil_report: Mapping[str, Any]
    ) -> None:
        self.perishable_events += 1
        self.perishable_spoiled += int(spoil_report.get("spoiled_total", 0) or 0)

    # ---- Seat-6 trickster audits -------------------------------------
    def seat6_audit(
        self,
        kind: str,
        subject_id: str,
        *,
        evidence: Optional[Mapping[str, Any]] = None,
    ) -> dict[str, Any]:
        self.seat6_audits += 1
        payload: dict[str, Any] = {
            "evidence": dict(evidence or {}),
            "kind": str(kind),
            "subject": str(subject_id),
            "tick": self.seat6_audits,
        }
        decree_cls = self.symbols.get("GlyphDecree")
        verify = self.symbols.get("verify_glyph_decree")
        if decree_cls is not None and verify is not None:
            try:
                decree = decree_cls(
                    glyph="SEAT6_DAMP",
                    issuer="seat6_trickster",
                    target=self._core_kula_name(subject_id),
                    scope=self.symbols.get("GLYPH_SCOPES", {}).get(
                        "SEAT6_DAMP", "world.wind"
                    ),
                    params={
                        "coupling": 0.0,
                        "intensity": 0.6,
                        "kula_delta": 0.0,
                    },
                    shamanic_role="TRICKSTER",
                    legacy_action="seat6_audit",
                )
                reducer = self._ensure_actor_reducer(subject_id)
                kipu_state = reducer or {"fallow_locked": False, "heat": 0.0}
                verified = verify(
                    decree,
                    kipu_state,
                    self.kula_balance(subject_id),
                )
                if self.bus is not None:
                    verified = self.bus.publish(verified)
                payload["decree"] = verified.to_dict()
                payload["verified"] = True
            except Exception:
                payload["verified"] = False
        else:
            payload["decree"] = {
                "glyph": "SEAT6_DAMP",
                "issuer": "seat6_trickster",
                "params": {"coupling": 0.0, "intensity": 0.6, "kula_delta": 0.0},
                "scope": "world.wind",
            }
            payload["verified"] = False
        self.seat6_last = payload
        self.seat6_history.append(payload)
        if len(self.seat6_history) > 32:
            del self.seat6_history[:-32]
        return payload

    # ---- telemetry ---------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "bus_recent": (
                self.bus.recent_dicts(3) if self.bus is not None else []
            ),
            "components": list(self.components),
            "fallow_locked": dict(self.fallow_states),
            "kula": self.kula_snapshot(),
            "kula_backend": self.kula_backend,
            "kuramoto": {
                "last_r": self.kuramoto_last,
                "samples": self.kuramoto_samples,
            },
            "perishable": {
                "events": self.perishable_events,
                "last_decay": self.perishable_decay_last,
                "spoiled_total": self.perishable_spoiled,
            },
            "seat6": {
                "audits": self.seat6_audits,
                "last": dict(self.seat6_last) if self.seat6_last else None,
            },
            "uses_core": self.using_core and self.backend != "standalone",
            "vitals": {
                actor: dict(values) for actor, values in self.vitals.items()
            },
        }


class ChibiTribesSim:
    """Deterministic Tribal Shamanic Sandbox Simulation (v5)."""

    def __init__(
        self,
        store: Optional[CommStore] = None,
        *,
        prefer_core: bool = True,
    ):
        self.store = store or CommStore(":memory:")
        self.docked_visitors: dict[str, dict[str, Any]] = {}
        for visitor in self.store.list_passport_imports():
            ph = str(visitor.get("passport_hash") or "")
            if ph:
                self.docked_visitors[ph] = dict(visitor)
        self.tick = 0
        self.state_rev = 1
        self.connected_seats: dict[str, str] = {}
        self.day = 1
        self.seasons: list[str] = list(MANIFEST["seasons"])
        self.season_idx = 0
        self.active_roaming_event: str = "STORYTELLER_CANOE"
        self.active_roaming_banner: str = ROAMING_EVENTS_BY_SEASON["SPRING"][1]
        self.biome = "HOME_HEARTH"
        self.full_moon_active = False
        self.spirit_sight_active = False
        self.dream_omen: list[str] = list(SEASON_OMENS["SPRING"])
        self.cold_hearth_stage = 0  # 0=normal sandbox, 1..3=guided wordless opening
        self.sing_bar = 0
        self.kuramoto_r = 0.35
        self.active_mark_id: Optional[str] = None
        self.active_outfit_pattern_id: Optional[str] = None
        self.active_ikaro_id: Optional[str] = None
        self.banter_cursor = 0

        self.satchel: dict[str, int] = {}
        self.satchel_freshness: dict[str, int] = {}
        starter_items = {
            "berry": 2, "herb": 2, "water": 2, "wood": 3, "clay": 2,
            "fish": 1, "hide": 1, "fiber": 2, "berry_stew": 1, "calm_tea": 1,
        }
        existing_totals, _ = self.store.get_satchel_totals_and_freshness("mira")
        if not existing_totals:
            for k, q in starter_items.items():
                self.store.add_satchel_lot("mira", k, q)
        self._sync_satchel_cache()

        self.actors: dict[str, ActorState] = {
            "mira": ActorState("mira", "Mira", "Shaman", 0.36, 0.56, vitality=0.78, thermal=0.30, kula=2,
                               trust={"kael": 0.65, "zor": 0.40, "lina": 0.80}, phase=0.0, instrument="hand_drum"),
            "kael": ActorState("kael", "Kael", "Guardian", 0.58, 0.48, vitality=0.70, thermal=0.78, kula=1,
                               trust={"mira": 0.65, "zor": 0.35, "lina": 0.70}, phase=1.4, instrument="didgeridoo"),
            "zor": ActorState("zor", "Zor", "Trickster", 0.72, 0.68, vitality=0.85, thermal=0.35, kula=3,
                              trust={"mira": 0.40, "kael": 0.35, "lina": 0.50}, phase=3.1, instrument="gourd_rattle"),
            "lina": ActorState("lina", "Lina", "Hearth Keeper", 0.28, 0.68, vitality=0.55, thermal=0.22, kula=1,
                               trust={"mira": 0.80, "kael": 0.70, "zor": 0.50}, phase=4.5, instrument="bamboo_flute"),
        }
        self.core_bridge = CoreEngineBridge(
            initial_kula_balances={aid: a.kula for aid, a in self.actors.items()},
            prefer_core=prefer_core,
        )
        self.core_bridge.sync_actors(self.actors)
        self.core_bridge.sync_kula_actors(self.actors)
        self.props: dict[str, PropState] = {
            "berry_bush": PropState("berry_bush", "Berry Bed", "🍓", charges=2, max_charges=3),
            "herb_patch": PropState("herb_patch", "Herb Patch", "🌿", charges=2, max_charges=3),
            "stream": PropState("stream", "River Eddy", "💧", charges=99, max_charges=99),
            "campfire": PropState("campfire", "Elder Hearth", "🔥", charges=5, max_charges=5, level=1),
            "woodpile": PropState("woodpile", "Timber", "🪵", charges=3, max_charges=4),
            "clay_bank": PropState("clay_bank", "Clay Bank", "🧱", charges=2, max_charges=3),
            "tent": PropState("tent", "Shelter", "⛺", charges=99, max_charges=99, level=1),
            "forest_trail": PropState("forest_trail", "Hunt Trail", "🐾", charges=3, max_charges=3),
            "canoe_dock": PropState("canoe_dock", "Canoe Dock", "🛶", charges=99, max_charges=99),
            "petroglyph_stone": PropState("petroglyph_stone", "Petroglyph", "🗿", charges=99, max_charges=99),
        }
        self.wildlife: list[dict[str, Any]] = [dict(w, mood="CURIOUS") for w in MANIFEST["wildlife_guides"]]
        self.recipes = {r["id"]: r for r in MANIFEST["recipes"]}
        self.biomes = [b["id"] for b in MANIFEST["biomes"]]

        # Seed skills, zones, animistic ecology domains, starter disharmony knot, starter world_items
        self.store.ensure_actor_skills("mira", {"botany": 35.0, "craft_art": 40.0, "kiln_hearth": 30.0, "music_lore": 35.0, "rivercraft": 20.0, "hunting_trapping": 15.0})
        self.store.ensure_actor_skills("kael", {"hunting_trapping": 70.0, "kiln_hearth": 45.0, "rivercraft": 40.0, "botany": 15.0, "music_lore": 20.0, "craft_art": 20.0})
        self.store.ensure_actor_skills("zor", {"hunting_trapping": 55.0, "rivercraft": 50.0, "music_lore": 45.0, "craft_art": 20.0, "botany": 10.0, "kiln_hearth": 15.0})
        self.store.ensure_actor_skills("lina", {"botany": 70.0, "kiln_hearth": 65.0, "craft_art": 40.0, "music_lore": 35.0, "rivercraft": 20.0, "hunting_trapping": 10.0})

        self.store.upsert_camp_zone("dock_trade", "HOME_HEARTH", "Sanctuary Dock & Trade Mat", "SANCTUARY_SHELL", "PUBLIC")
        self.store.upsert_camp_zone("garden_kiln", "HOME_HEARTH", "Garden & Kiln Commons", "OSMOTIC_VEIL", "FRIEND")
        self.store.upsert_camp_zone("shelter_vault", "HOME_HEARTH", "Shelter Inner Stash", "ROOT_BARRIER", "OWNER")
        self.store.upsert_camp_zone("neighbor_hearth", "NEIGHBOR_CAMP", "Neighbor Camp Hearth", "OSMOTIC_VEIL", "FRIEND")

        for dom in MANIFEST["ecology_domains"]:
            self.store.ensure_ecology_domain(dom["id"], 0.72)

        if not self.store.list_disharmony_knots():
            self.store.set_disharmony_knot("kael", "HUBRIS_BURNOUT", ["HEAT", "THIS_IS_FINE", "HEARTH"], tick=0)
            self.store.set_disharmony_knot("lina", "ECHO_GRIEF", ["ECHO_LOOP", "FALLOW", "RESONANCE"], tick=0)

        if not any(g.get("kind") == "IKARO_PATTERN" for g in self.store.list_custom_glyphs()):
            starter_ikaro = [0] * 256
            # Symmetric Shipibo-inspired kene pattern: drum base (1), flute mid (5), chimes high (6), rattle accents (3)
            for x in range(16):
                if x % 4 == 0:
                    starter_ikaro[14 * 16 + x] = 1  # Charcoal -> Frame Drum
                if x % 4 == 2:
                    starter_ikaro[11 * 16 + x] = 3  # Crimson -> Seed Rattle
                if x in (1, 3, 5, 9, 11, 13):
                    y_flute = 6 + (x % 4)
                    starter_ikaro[y_flute * 16 + x] = 5  # Sage -> Cedar Flute
                if x in (0, 6, 8, 14):
                    starter_ikaro[2 * 16 + x] = 6  # Teal -> Shell Chimes
            rec = self.store.register_custom_glyph(
                label="Hearth Spiral Ikaro",
                author_id="mira",
                created_tick=0,
                base_anchors=["RESONANCE", "HEARTH", "FALLOW"],
                pixels=starter_ikaro,
                meaning_hint="Starter river-hearth visual ikaro",
                kind="IKARO_PATTERN",
                origin_tribe_id="home_hearth",
            )
            self.active_ikaro_id = rec["custom_id"]
        else:
            existing_ik = next((g for g in self.store.list_custom_glyphs() if g.get("kind") == "IKARO_PATTERN"), None)
            self.active_ikaro_id = existing_ik["custom_id"] if existing_ik else None

        if not self.store.list_world_items():
            self.store.place_world_item("HOME_HEARTH", 0.44, 0.58, "berry_stew", owner_id="kael", locked=False, uses_left=2, freshness=2, created_tick=0)
            self.store.place_world_item("HOME_HEARTH", 0.30, 0.30, "kula_vessel", owner_id="lina", locked=True, uses_left=5, freshness=-1, created_tick=0)

    def _sync_satchel_cache(self) -> None:
        totals, min_fresh = self.store.get_satchel_totals_and_freshness("mira")
        self.satchel = totals
        self.satchel_freshness = min_fresh

    def _add_item(self, item_key: str, qty: int = 1, freshness: Optional[int] = None) -> None:
        self.store.add_satchel_lot("mira", item_key, qty=qty, freshness=freshness)
        self._sync_satchel_cache()

    def _take_item(self, item_key: str, qty: int = 1, prefer_freshest: bool = False) -> tuple[bool, int]:
        ok, fresh = self.store.take_satchel_lot("mira", item_key, qty=qty, prefer_freshest=prefer_freshest)
        self._sync_satchel_cache()
        return ok, fresh

    @property
    def season(self) -> str:
        return self.seasons[self.season_idx]

    @property
    def day_phase(self) -> str:
        if self.full_moon_active:
            return "MOON"
        return DAY_PHASES[self.tick % len(DAY_PHASES)]

    def snapshot(self) -> dict[str, Any]:
        self._sync_satchel_cache()
        aging_keys = [k for k, f in self.satchel_freshness.items() if f == 1]
        fresh_surplus = [k for k in FRESH_PERISHABLES if self.satchel.get(k, 0) > 0]
        return {
            "tick": self.tick,
            "state_rev": self.state_rev,
            "connected_seats": dict(self.connected_seats),
            "day": self.day,
            "day_phase": self.day_phase,
            "season": self.season,
            "season_decay": SEASON_DECAY[self.season],
            "roaming_event": self.active_roaming_event,
            "roaming_banner": self.active_roaming_banner,
            "biome": self.biome,
            "full_moon_active": self.full_moon_active,
            "spirit_sight_active": self.spirit_sight_active,
            "dream_omen": list(self.dream_omen),
            "cold_hearth_stage": self.cold_hearth_stage,
            "sing_bar": self.sing_bar,
            "kuramoto_r": round(self.kuramoto_r, 3),
            "core_engine": self.core_bridge.snapshot(),
            "active_mark_id": self.active_mark_id,
            "active_outfit_pattern_id": self.active_outfit_pattern_id,
            "active_ikaro_id": self.active_ikaro_id,
            "ensemble": {aid: a.instrument for aid, a in self.actors.items()},
            "satchel": dict(self.satchel),
            "satchel_freshness": dict(self.satchel_freshness),
            "aging_warning": aging_keys,
            "fresh_surplus": fresh_surplus,
            "actors": {k: asdict(v) for k, v in self.actors.items()},
            "props": {k: asdict(v) for k, v in self.props.items()},
            "wildlife": [] if self.store.ensure_ecology_domain("woods").get("mood") == "COLLAPSED" else [w for w in self.wildlife if w["biome"] == self.biome],
            "ecology_relations": self.store.list_ecology_relations(),
            "disharmony_knots": self.store.list_disharmony_knots(),
            "petroglyphs": self.store.list_petroglyphs(),
            "tribal_norms": self.store.list_tribal_norms(),
            "world_items": self.store.list_world_items(biome=self.biome),
            "all_world_items": self.store.list_world_items(),
            "skills": self.store.list_all_skills(),
            "reciprocity_credits": self.store.list_reciprocity_credits(creditor_id="mira"),
            "camp_zones": self.store.list_camp_zones(),
            "trade_offers": self.store.list_trade_offers(),
            "motifs": self.store.list_motifs(),
            "custom_glyphs": self.store.list_custom_glyphs(),
            "top_memes": self.store.list_top_memes(4),
            "pet_state": self._derive_pet_state(),
            "pet_cue": self._latest_pet_cue(),
            "visitors": [dict(v) for v in self.docked_visitors.values()],
            "crafted_goods": self.store.list_crafted_goods(),
        }

    def _latest_pet_cue(self) -> Optional[dict[str, Any]]:
        if self.store.latest_event_tick(PET_CUE_POSE_ID) <= 0:
            return None
        for ev in reversed(self.store.query_recent(limit=24)):
            if ev.get("pose_id") == PET_CUE_POSE_ID:
                return dict(ev)
        return None

    def _derive_pet_state(self) -> dict[str, Any]:
        """Derive the camp pet's lightweight omen state from persistent camp facts."""
        knots = [k for k in self.store.list_disharmony_knots() if not k.get("resolved")]
        ecology = self.store.list_ecology_relations()
        gaze_target = "campfire"
        suggested_root = (self.dream_omen or ["RESONANCE"])[0]
        if knots:
            knot = sorted(knots, key=lambda k: str(k.get("actor_id", "")))[0]
            gaze_target = str(knot["actor_id"])
            suggested_root = "MEND"
        else:
            weak_domains = ("SILENT", "COLLAPSED", "WARY")
            weak = [
                dom
                for dom in ("woods", "river", "soil", "hearth")
                if (ecology.get(dom) or {}).get("mood") in weak_domains
            ]
            if weak:
                worst = max(
                    weak,
                    key=lambda dom: (
                        weak_domains.index((ecology.get(dom) or {}).get("mood", "WARY")),
                        float((ecology.get(dom) or {}).get("herd_stock", 1.0)),
                    ),
                )
                gaze_target = ECOLOGY_TO_PROP.get(worst, "campfire")
                suggested_root = "FALLOW" if worst == "woods" else "GIVE"
            elif self.full_moon_active:
                gaze_target = "campfire"
                suggested_root = "RESONANCE"
            elif self.active_roaming_event == "STORYTELLER_CANOE":
                gaze_target = "canoe_dock"
                suggested_root = "WITNESS"
        woods = ecology.get("woods") or {}
        if self.spirit_sight_active:
            stance = "TRANCE"
        elif (
            knots
            or woods.get("mood") in ("SILENT", "COLLAPSED")
            or float(woods.get("herd_stock", 0.75)) < 0.25
        ):
            stance = "ALERT"
        elif self.full_moon_active:
            stance = "PLAYFUL"
        elif self.active_roaming_event:
            stance = "CURIOUS"
        else:
            stance = "CALM"
        arousal = _clamp01(
            0.25
            + 0.5 * float(self.kuramoto_r)
            + (0.20 if self.full_moon_active else 0.0)
            + (0.15 if self.spirit_sight_active else 0.0)
        )
        suggested_pose = {
            "TRANCE": "TRANCE",
            "ALERT": "BLOCK",
            "PLAYFUL": "TOGETHER",
            "CURIOUS": "OPEN",
            "CALM": "SOFTEN",
        }.get(stance, "OPEN")
        return {
            "gaze_target": gaze_target,
            "stance": stance,
            "arousal": round(arousal, 3),
            "last_cue_tick": self.store.latest_event_tick(PET_CUE_POSE_ID),
            "suggested_root": suggested_root,
            "suggested_pose": suggested_pose,
        }

    def emit_pet_cue(
        self,
        actor_id: str = "mira",
        root: Optional[str] = None,
        stance: Optional[str] = None,
    ) -> dict[str, Any]:
        """Record a non-verbal camp-pet omen cue as a normal PET_CUE comm_event."""
        self.tick += 1
        pet_state = self._derive_pet_state()
        cue_root = str(root or pet_state["suggested_root"])
        cue_pose = str(stance or pet_state["suggested_pose"])
        cue_membrane = _derive_membrane_kind(cue_pose, "AUTO")
        cue: dict[str, Any] = {
            "tick": self.tick,
            "speaker_id": "camp_pet",
            "target_id": actor_id,
            "location_tag": f"{self.biome}:CLEARING",
            "speaker_state": {
                "gaze_target": pet_state["gaze_target"],
                "pet_stance": pet_state["stance"],
                "suggested_root": cue_root,
                "suggested_pose": cue_pose,
            },
            "witness_ids": self._witnesses_all(),
            "pose_id": PET_CUE_POSE_ID,
            "face_spec": {"eye": 0, "brow": 0, "mouth": 1, "accent": 3},
            "membrane_kind": cue_membrane,
            "glyph_seq": [cue_root],
            "outcome_tag": "PET_CUE_SUGGESTED",
            "jepa_surprise": 0.28,
        }
        cue["event_id"] = self.store.record_event(cue)
        self.bump_rev()
        return {
            "tick": self.tick,
            "outcome_tag": "PET_CUE_SUGGESTED",
            "pet_cue": cue,
            "pet_state": {**pet_state, "last_cue_tick": self.tick},
            "suggested_root": cue_root,
            "suggested_pose": cue_pose,
            "suggested_membrane": cue_membrane,
            "state": self.snapshot(),
        }

    def _camp_tribe_id(self) -> str:
        return CAMP_TRIBE_SLUGS.get(self.biome, self.biome.lower())

    def _passport_glyph_entry(self, glyph: Mapping[str, Any]) -> dict[str, Any]:
        pixels = _decode_passport_pixels(glyph.get("pixels"))
        parent_hash = _validate_parent_hash(glyph.get("parent_hash")) or ""
        entry: dict[str, Any] = {
            "custom_id": str(glyph.get("custom_id", "")),
            "label": str(glyph.get("label", ""))[:24],
            "origin_tribe_id": str(glyph.get("origin_tribe_id") or "home_hearth"),
            "pixels": _encode_passport_pixels(pixels),
            "parent_hash": parent_hash,
            "depth": _derive_lineage_depth(self.store, parent_hash),
        }
        anchors = glyph.get("base_anchors") or []
        if anchors:
            entry["base_anchors"] = [str(a) for a in list(anchors)[:3]]
        return entry

    def _finalize_passport(self, packet: dict[str, Any]) -> dict[str, Any]:
        def measure(p: dict[str, Any]) -> int:
            p["passport_hash"] = _passport_hash(p)
            return _passport_payload_bytes(p)

        size = measure(packet)
        if size <= PASSPORT_MAX_BYTES:
            return packet
        if isinstance(packet.get("latest_anthem"), dict):
            packet["latest_anthem"].pop("title", None)
        entries: list[dict[str, Any]] = []
        if isinstance(packet.get("active_ikaro"), dict):
            entries.append(packet["active_ikaro"])
        for entry in packet.get("top_slang") or []:
            if isinstance(entry, dict):
                entries.append(entry)
        for entry in entries:
            entry.pop("label", None)
        if isinstance(packet.get("open_trade_offer"), dict):
            packet["open_trade_offer"].pop("mark_label", None)
        size = measure(packet)
        if size > PASSPORT_MAX_BYTES and len(packet.get("top_slang") or []) > 1:
            packet["top_slang"] = packet["top_slang"][:1]
            size = measure(packet)
        for key in ("latest_anthem", "open_trade_offer"):
            if size > PASSPORT_MAX_BYTES and packet.get(key) is not None:
                packet[key] = None
                size = measure(packet)
        if size > PASSPORT_MAX_BYTES:
            for entry in entries:
                entry.pop("parent_hash", None)
                entry.pop("depth", None)
            size = measure(packet)
        if size > PASSPORT_MAX_BYTES:
            raise ValueError("cultural passport exceeds 1536 bytes")
        return packet

    def export_cultural_passport(self) -> dict[str, Any]:
        """Export a deterministic compact (<1.5 KB) pure-JSON tribal cultural passport."""
        ikaro_rec = self.store.get_custom_glyph(self.active_ikaro_id) if self.active_ikaro_id else None
        active_ikaro = self._passport_glyph_entry(ikaro_rec) if ikaro_rec else None
        slang = [g for g in self.store.list_custom_glyphs() if g.get("kind") == "SLANG"][:2]
        top_slang = [self._passport_glyph_entry(g) for g in slang]
        anthem = next((s for s in self.store.list_petroglyphs() if s.get("kind") == "ANTHEM"), None)
        latest_anthem = None
        if anthem:
            latest_anthem = {
                "stone_id": str(anthem.get("stone_id", "")),
                "title": str(anthem.get("title", ""))[:40],
                "glyph_sig": [str(g) for g in list(anthem.get("glyph_sig") or [])[:3]],
                "instruments_used": [str(i) for i in list(anthem.get("instruments_used") or [])[:6]],
                "season_stamp": str(anthem.get("season_stamp", ""))[:16],
            }
        offer = next(iter(self.store.list_trade_offers(status="OPEN")), None)
        open_offer = None
        if offer:
            open_offer = {
                "offer_recipe_id": str(offer.get("offer_recipe_id", "")),
                "mark_custom_id": offer.get("mark_custom_id"),
                "want_item": str(offer.get("want_item", "")),
                "want_qty": int(offer.get("want_qty", 1) or 1),
            }
            mark = self.store.get_custom_glyph(offer["mark_custom_id"]) if offer.get("mark_custom_id") else None
            if mark:
                open_offer["mark_label"] = str(mark.get("label", ""))[:24]
        packet: dict[str, Any] = {
            "schema_version": PASSPORT_SCHEMA_VERSION,
            "origin_tribe_id": self._camp_tribe_id(),
            "biome_id": self.biome,
            "exported_at_tick": self.tick,
            "active_ikaro": active_ikaro,
            "top_slang": top_slang,
            "latest_anthem": latest_anthem,
            "open_trade_offer": open_offer,
        }
        return self._finalize_passport(packet)

    def import_cultural_passport(self, packet: Mapping[str, Any]) -> dict[str, Any]:
        """Validate & dock a visiting camp's passport (idempotent by passport_hash)."""
        if not isinstance(packet, Mapping):
            raise ValueError("passport must be a JSON object")
        try:
            schema = int(packet.get("schema_version", 0) or 0)
        except (TypeError, ValueError):
            schema = -1
        if schema != PASSPORT_SCHEMA_VERSION:
            raise ValueError("unsupported passport schema_version")
        if _passport_payload_bytes(packet) > PASSPORT_MAX_BYTES:
            raise ValueError("cultural passport exceeds 1536 bytes")
        computed_hash = _passport_hash(packet)
        provided_hash = packet.get("passport_hash")
        if provided_hash and str(provided_hash) != computed_hash:
            raise ValueError("passport_hash mismatch")
        origin = str(packet.get("origin_tribe_id") or "").strip()
        if not origin or len(origin) > 24:
            raise ValueError("invalid origin_tribe_id")
        biome = str(packet.get("biome_id") or "").strip()
        if not biome or len(biome) > 24:
            raise ValueError("invalid biome_id")
        passport_hash = computed_hash
        existing = self.docked_visitors.get(passport_hash)
        if existing:
            return {
                "outcome_tag": PASSPORT_ALREADY_DOCKED_TAG,
                "already_docked": True,
                "passport_hash": passport_hash,
                "visitor": dict(existing),
                "braided_ikaro_id": existing.get("braided_ikaro_id"),
                "rejected_items": list(existing.get("rejected_items", [])),
                "lineage_warnings": list(existing.get("lineage_warnings", [])),
                "state": self.snapshot(),
            }

        entries: list[tuple[str, dict[str, Any], list[int]]] = []
        ikaro_entry = packet.get("active_ikaro")
        if ikaro_entry is not None:
            if not isinstance(ikaro_entry, Mapping):
                raise ValueError("active_ikaro must be an object")
            entries.append(("ikaro", dict(ikaro_entry), _decode_passport_pixels(ikaro_entry.get("pixels"))))
        slang_raw = packet.get("top_slang") or []
        if not isinstance(slang_raw, list):
            raise ValueError("top_slang must be a list")
        for raw in slang_raw[:2]:
            if not isinstance(raw, Mapping):
                raise ValueError("top_slang entries must be objects")
            entries.append(("slang", dict(raw), _decode_passport_pixels(raw.get("pixels"))))

        packet_map: dict[str, str] = {}
        for _, entry, pixels in entries:
            packet_map[_glyph_content_hash(pixels)] = _validate_parent_hash(entry.get("parent_hash")) or ""
        rejected_items: list[dict[str, str]] = []
        lineage_warnings: list[dict[str, str]] = []
        accepted: list[tuple[str, dict[str, Any], list[int], str]] = []
        for kind, entry, pixels in entries:
            item_id = str(entry.get("custom_id") or f"{kind}_{_glyph_content_hash(pixels)}")[:32]
            status, parent, _depth, reason = _passport_lineage_check(entry, pixels, packet_map)
            if status == "reject":
                rejected_items.append({"item_id": item_id, "kind": kind, "reason": reason})
                continue
            if status == "warn":
                lineage_warnings.append({"item_id": item_id, "kind": kind, "reason": reason})
            accepted.append((kind, entry, pixels, parent))
        self.tick += 1
        visitor_id = f"canoe_{origin[:10]}_{passport_hash[:6]}"
        imported_slang: list[dict[str, Any]] = []
        visitor_ikaro: Optional[dict[str, Any]] = None
        for kind, entry, pixels, parent in accepted:
            label = (
                str(entry.get("label") or "").strip()[:24]
                or ("Visitor Ikaro" if kind == "ikaro" else "Visitor Slang")
            )
            anchors = [str(a) for a in list(entry.get("base_anchors") or [])[:3]]
            if not anchors:
                anchors = ["RESONANCE", "SUMMON"] if kind == "ikaro" else ["MEAL", "KULA"]
            rec = self.store.register_custom_glyph(
                label=label,
                author_id=visitor_id,
                created_tick=self.tick,
                base_anchors=anchors,
                pixels=pixels,
                meaning_hint=f"Passport {kind} from {origin}",
                kind="IKARO_PATTERN" if kind == "ikaro" else "SLANG",
                origin_tribe_id=origin,
                parent_hash=parent,
            )
            if kind == "ikaro":
                visitor_ikaro = rec
            else:
                imported_slang.append(rec)

        trade_offer = None
        open_offer = packet.get("open_trade_offer")
        if isinstance(open_offer, Mapping):
            recipe_id = str(open_offer.get("offer_recipe_id") or "").strip()
            want_item = str(open_offer.get("want_item") or "").strip()
            try:
                want_qty = max(1, min(9, int(open_offer.get("want_qty", 1) or 1)))
            except (TypeError, ValueError):
                want_qty = 1
            valid_recipe = (
                bool(recipe_id)
                and len(recipe_id) <= 32
                and all(ch.isalnum() or ch in "_-" for ch in recipe_id)
            )
            existing_offer = next((
                o for o in self.store.list_trade_offers(status="OPEN")
                if o.get("seller_id") == visitor_id and o.get("offer_recipe_id") == recipe_id
            ), None)
            if existing_offer:
                trade_offer = existing_offer
            elif valid_recipe and want_item and all(ch.isalnum() or ch == "_" for ch in want_item):
                mark_id = open_offer.get("mark_custom_id")
                if mark_id and not self.store.get_custom_glyph(str(mark_id)):
                    mark_id = None
                trade_offer = self.store.post_trade_offer(
                    seller_id=visitor_id,
                    keeper_id="lina",
                    biome=self.biome,
                    offer_recipe_id=recipe_id,
                    want_item=want_item,
                    want_qty=want_qty,
                    mark_custom_id=str(mark_id) if mark_id else None,
                    created_tick=self.tick,
                )
        braided_ikaro = None
        local_ikaro = self.store.get_custom_glyph(self.active_ikaro_id) if self.active_ikaro_id else None
        if (
            local_ikaro
            and visitor_ikaro
            and visitor_ikaro.get("content_hash") != local_ikaro.get("content_hash")
        ):
            local_origin = str(local_ikaro.get("origin_tribe_id") or self._camp_tribe_id())
            braided_ikaro = self.store.braid_hybrid_ikaro(
                pixels_a=list(local_ikaro.get("pixels") or []),
                pixels_b=list(visitor_ikaro.get("pixels") or []),
                label=f"Creole {local_origin}+{origin}"[:32],
                author_id="mira",
                created_tick=self.tick,
                origin_tribe_id=self._camp_tribe_id(),
                parent_hash=str(local_ikaro.get("content_hash") or ""),
            )
            self.active_ikaro_id = braided_ikaro["custom_id"]

        visitor = {
            "visitor_id": visitor_id,
            "origin_tribe_id": origin,
            "biome_id": biome,
            "passport_hash": passport_hash,
            "docked_tick": self.tick,
            "canoe": True,
            "slang_ids": [r["custom_id"] for r in imported_slang],
            "ikaro_id": visitor_ikaro["custom_id"] if visitor_ikaro else None,
            "braided_ikaro_id": braided_ikaro["custom_id"] if braided_ikaro else None,
            "offer_id": trade_offer["offer_id"] if trade_offer else None,
            "rejected_items": rejected_items,
            "lineage_warnings": lineage_warnings,
        }
        self.store.record_event({
            "tick": self.tick,
            "speaker_id": visitor_id,
            "target_id": "mira",
            "location_tag": f"{self.biome}:DOCK",
            "speaker_state": {
                "passport_hash": passport_hash,
                "origin_tribe_id": origin,
                "biome_id": biome,
                "visitor": visitor,
                "braided_ikaro_id": visitor["braided_ikaro_id"],
                "slang_ids": visitor["slang_ids"],
                "offer_id": visitor["offer_id"],
                "rejected_items": rejected_items,
                "lineage_warnings": lineage_warnings,
            },
            "witness_ids": self._witnesses_all(),
            "pose_id": PASSPORT_POSE_ID,
            "face_spec": {"eye": 0, "brow": 0, "mouth": 1, "accent": 2},
            "membrane_kind": "DASHED_SHELL",
            "glyph_seq": ["BOAT", "KULA"],
            "outcome_tag": PASSPORT_DOCKED_TAG,
            "jepa_surprise": 0.72,
        })
        self.docked_visitors[passport_hash] = dict(visitor)
        self.bump_rev()
        return {
            "outcome_tag": PASSPORT_DOCKED_TAG,
            "already_docked": False,
            "passport_hash": passport_hash,
            "visitor": dict(visitor),
            "braided_ikaro": braided_ikaro,
            "braided_ikaro_id": visitor["braided_ikaro_id"],
            "imported_slang": imported_slang,
            "trade_offer": trade_offer,
            "rejected_items": rejected_items,
            "lineage_warnings": lineage_warnings,
            "state": self.snapshot(),
        }

    def _flare_wildlife_witnesses(self) -> list[str]:
        if self.store.ensure_ecology_domain("woods").get("mood") == "COLLAPSED":
            return []
        return [
            str(w["id"])
            for w in self.wildlife
            if w.get("biome") == self.biome and w.get("id")
        ]

    def _witnesses_all(self, stealth: bool = False, flare: bool = False) -> list[str]:
        if stealth and not flare:
            return ["mira"]
        witnesses = list(self.actors.keys())
        if flare:
            for wid in self._flare_wildlife_witnesses():
                if wid not in witnesses:
                    witnesses.append(wid)
        return witnesses

    @staticmethod
    def _classify_embodied_tone(
        pose_id: str, face_spec: Optional[Mapping[str, Any]]
    ) -> dict[str, Any]:
        return _classify_embodied_tone(pose_id, face_spec)

    def _plea_nudge_already_emitted(self, speaker_id: str, npc_id: str) -> bool:
        for ev in self.store.query_recent(limit=24):
            if (
                int(ev.get("tick", -1)) == self.tick
                and ev.get("outcome_tag") == "FLARE_PLEA_ANSWERED"
                and ev.get("speaker_id") == npc_id
                and ev.get("target_id") == speaker_id
            ):
                return True
        return False

    def _is_soft_grouped(self, speaker_id: str, membrane_kind: str) -> bool:
        if membrane_kind == "DASHED_SHELL":
            return True
        s = self.actors[speaker_id]
        return any(
            aid != speaker_id and math.hypot(s.x - o.x, s.y - o.y) <= 0.28
            for aid, o in self.actors.items()
        )

    def _award_skill(self, actor_id: str, skill_key: str, base_pts: float, soft_grouped: bool) -> dict[str, Any]:
        return self.store.train_skill(actor_id, skill_key, base_pts * (1.25 if soft_grouped else 1.0))

    # ------------------------------------------------------------------
    # Tap-to-Walk, Ambient Banter, Cold Hearth Opening, Wildlife, Instruments, Spirit-Sight, Tribunal
    # ------------------------------------------------------------------

    def bump_rev(self) -> int:
        self.state_rev += 1
        return self.state_rev

    def set_cultural_norm(self, actor_id: str, norm_id: str, active: bool = True) -> dict[str, Any]:
        """Set or lift a shared cultural norm/taboo as an active shaman (supports multi-shaman tribes)."""
        self.tick += 1
        norm_meta = next((n for n in MANIFEST.get("cultural_norms", []) if n["id"] == norm_id), None)
        label = norm_meta["label"] if norm_meta else norm_id.replace("_", " ").title()
        rec = self.store.set_tribal_norm(norm_id, label, set_by=actor_id, active=active, tick=self.tick)
        outcome = f"NORM_{norm_id}_{'SET' if active else 'LIFTED'}"
        self.store.record_event({
            "tick": self.tick, "speaker_id": actor_id, "target_id": norm_id,
            "location_tag": f"{self.biome}:ETHOS", "speaker_state": {"norm_active": active},
            "witness_ids": self._witnesses_all(), "pose_id": "DECREE",
            "face_spec": self.actors[actor_id].face_spec,
            "membrane_kind": "ROOT_BARRIER" if active else "AURA_SKIN",
            "glyph_seq": ["FALLOW", "HOLD"] if active else ["FALLOW", "FLOW"],
            "outcome_tag": outcome, "jepa_surprise": 0.48,
        })
        self.bump_rev()
        return {"norm": rec, "outcome_tag": outcome, "state": self.snapshot()}

    def set_active_ikaro(self, custom_id: str) -> dict[str, Any]:
        rec = self.store.get_custom_glyph(custom_id)
        if not rec:
            raise ValueError(f"Unknown ikaro/pattern: {custom_id}")
        self.active_ikaro_id = rec["custom_id"]
        self.bump_rev()
        return {"active_ikaro_id": self.active_ikaro_id, "custom_glyph": rec, "state": self.snapshot()}

    def join_seat(self, actor_id: str, client_name: str = "Player") -> dict[str, Any]:
        if actor_id not in self.actors:
            raise ValueError(f"Unknown tribe seat: {actor_id}")
        self.connected_seats[actor_id] = client_name[:24] or actor_id.title()
        self.bump_rev()
        return {
            "actor_id": actor_id,
            "client_name": self.connected_seats[actor_id],
            "state": self.snapshot(),
        }

    def set_cold_hearth_stage(self, stage: int) -> dict[str, Any]:
        self.cold_hearth_stage = max(0, min(3, int(stage)))
        self.bump_rev()
        self.bump_rev()
        return {"cold_hearth_stage": self.cold_hearth_stage, "state": self.snapshot()}

    def resolve_fishing_ripple(self, actor_id: str = "mira", golden_hit: bool = False) -> dict[str, Any]:
        """Tactile 2-second fishing ripple catch (golden timing grants +1 bonus fish, never punishing)."""
        self.tick += 1
        river = self.store.ensure_ecology_domain("river")
        if river["mood"] == "SILENT":
            self.bump_rev()
            return {"outcome_tag": "RIVER_SPIRIT_SILENT_NEEDS_REST", "golden_hit": False, "qty": 0, "state": self.snapshot()}
        qty = 2 if golden_hit else 1
        if self.biome == "CLAY_ISLAND" or self.active_roaming_event == "SALMON_RUN":
            qty += 1
        self._add_item("fish", qty)
        self.store.shift_ecology("river", -0.10 if golden_hit else -0.14, self.tick)
        self._award_skill(actor_id, "rivercraft", 7.0 if golden_hit else 4.5, soft_grouped=self._is_soft_grouped(actor_id, "AURA_SKIN"))
        outcome = "GOLDEN_RIPPLE_FISH_CATCH" if golden_hit else "CAUGHT_FISH"
        self.store.record_event({
            "tick": self.tick, "speaker_id": actor_id, "target_id": "stream",
            "location_tag": f"{self.biome}:STREAM", "speaker_state": {"golden_hit": golden_hit, "qty": qty},
            "witness_ids": self._witnesses_all(), "pose_id": "FISH",
            "face_spec": self.actors[actor_id].face_spec, "membrane_kind": "AURA_SKIN",
            "glyph_seq": ["FISH", "SUMMON"] if golden_hit else ["FISH"],
            "outcome_tag": outcome, "jepa_surprise": 0.55 if golden_hit else 0.30,
        })
        self.bump_rev()
        return {"outcome_tag": outcome, "golden_hit": golden_hit, "qty": qty, "comedy_highlight": False, "state": self.snapshot()}

    def move_actor(self, actor_id: str, x: float, y: float) -> dict[str, Any]:
        act = self.actors[actor_id]
        act.x = round(max(0.10, min(0.78, float(x))), 3)
        act.y = round(max(0.18, min(0.86, float(y))), 3)
        self.bump_rev()
        return {"actor_id": actor_id, "x": act.x, "y": act.y, "state": self.snapshot()}

    def equip_instrument(self, actor_id: str, instrument_id: str) -> dict[str, Any]:
        if instrument_id not in INSTRUMENTS_BY_ID:
            raise ValueError(f"Unknown instrument: {instrument_id}")
        self.actors[actor_id].instrument = instrument_id
        self.bump_rev()
        return {"actor_id": actor_id, "instrument": instrument_id, "state": self.snapshot()}

    def equip_outfit(self, actor_id: str, recipe_id: str, pattern_id: Optional[str] = None) -> dict[str, Any]:
        if recipe_id not in ("woven_tunic", "dyed_cloak", "ceremonial_sash", "fur_parka"):
            raise ValueError(f"Not a wearable outfit: {recipe_id}")
        act = self.actors[actor_id]
        act.worn_outfit_id = recipe_id
        act.worn_outfit_pattern = pattern_id or self.active_outfit_pattern_id
        # Functional perk feedback
        if recipe_id == "woven_tunic":
            act.thermal = max(0.1, act.thermal - 0.12)
        elif recipe_id == "fur_parka" and self.season == "WINTER":
            act.vitality = min(1.0, act.vitality + 0.15)
        self.bump_rev()
        return {"actor_id": actor_id, "worn_outfit_id": act.worn_outfit_id, "worn_outfit_pattern": act.worn_outfit_pattern, "state": self.snapshot()}

    def mend_outfit(self, actor_id: str, good_id: str) -> dict[str, Any]:
        self.tick += 1
        ok, _ = self._take_item("fiber", 1)
        if not ok:
            ok, _ = self._take_item("herb", 1)
        if not ok:
            return {"outcome_tag": "MEND_NEEDS_FIBER_OR_HERB", "state": self.snapshot()}
        updated = self.store.mend_crafted_good(good_id, max_uses=6)
        if not updated:
            return {"outcome_tag": "OUTFIT_NOT_FOUND", "state": self.snapshot()}
        self._award_skill(actor_id, "craft_art", 4.0, soft_grouped=False)
        self.bump_rev()
        return {"outcome_tag": "OUTFIT_MENDED_HEIRLOOM", "good": updated, "state": self.snapshot()}

    def play_bonfire_jam_beat(
        self,
        actor_id: str = "mira",
        instrument_id: Optional[str] = None,
        note_glyph: str = "RESONANCE",
        face_spec: Optional[dict[str, int]] = None,
        is_trickster_clunker: bool = False,
    ) -> dict[str, Any]:
        """Play a live instrument beat together around the Full Moon Shamanic Bonfire."""
        self.tick += 1
        self.full_moon_active = True
        self.sing_bar += 1
        actor = self.actors[actor_id]
        if instrument_id and instrument_id in INSTRUMENTS_BY_ID:
            actor.instrument = instrument_id
        if face_spec:
            actor.face_spec = dict(face_spec)

        inst_info = INSTRUMENTS_BY_ID[actor.instrument]
        replies: list[dict[str, Any]] = []
        comedy = False

        if is_trickster_clunker or note_glyph == "CLOWN":
            self.actors["zor"].phase += 1.85
            self.kuramoto_r = self._compute_kuramoto_r()
            self.core_bridge.seat6_audit(
                "bonfire_trickster_syncopation",
                "zor",
                evidence={"instrument": actor.instrument, "tick": self.tick},
            )
            kael = self.actors["kael"]
            kael.face_spec = {"eye": 5, "brow": 3, "mouth": 2, "accent": 1}
            replies.append(self._emit_npc_reply(
                "kael", actor_id, ["SIDE_EYE", "RESONANCE", "CLOWN"], "AURA_SKIN", kael.face_spec, "BONFIRE_OFFBEAT_CLUNKER"
            ))
            comedy = True
            outcome = "BONFIRE_TRICKSTER_SYNCOPATION"
        else:
            # Count distinct instruments active in the bonfire circle for ensemble harmony bonus
            active_instruments = {a.instrument for a in self.actors.values()}
            ensemble_diversity = 0.05 * len(active_instruments)
            upgrade_bonus = 0.10 if (inst_info.get("upgrade_item") and self.satchel.get(inst_info["upgrade_item"], 0) > 0) else 0.0
            hearth_bonus = 0.10 * (self.props["campfire"].level - 1)
            k_gain = 0.42 + inst_info["coupling_bonus"] + ensemble_diversity + upgrade_bonus + hearth_bonus

            mean_phase = math.atan2(
                sum(math.sin(a.phase) for a in self.actors.values()),
                sum(math.cos(a.phase) for a in self.actors.values()),
            )
            for a in self.actors.values():
                a.phase += k_gain * math.sin(mean_phase - a.phase)
                a.thermal = max(0.1, a.thermal - 0.12)
                a.vitality = min(1.0, a.vitality + 0.10)
            self.core_bridge.sync_actors(self.actors)
            self.kuramoto_r = self._compute_kuramoto_r()
            self._award_skill(actor_id, "music_lore", 5.5, soft_grouped=True)
            self.store.shift_ecology("hearth", +0.06, self.tick)

            # Companion chimes in with their own instrument
            partner_id = ["lina", "kael", "zor"][self.sing_bar % 3]
            partner = self.actors[partner_id]
            partner.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3}
            replies.append(self._emit_npc_reply(
                partner_id, actor_id, ["RESONANCE", "PHASE_BRAID", note_glyph], "SANCTUARY_SHELL",
                partner.face_spec, f"ENSEMBLE_{partner.instrument.upper()}"
            ))

            if self.kuramoto_r >= 0.85:
                # Resolve ECHO_GRIEF knots in the Triad Singing Circle!
                grief_healed = self.store.resolve_disharmony_knot("lina")
                # Braid active Ikaro with worn outfit pattern (or river shimmer) into a new Hybrid Creole Ikaro!
                cur_ik = self.store.get_custom_glyph(self.active_ikaro_id) if self.active_ikaro_id else None
                pat_b_id = actor.worn_outfit_pattern or self.active_outfit_pattern_id
                pat_b = self.store.get_custom_glyph(pat_b_id) if pat_b_id else None
                pix_a = cur_ik["pixels"] if cur_ik else [0] * 256
                pix_b = pat_b["pixels"] if pat_b else [6 if (i % 19 == 0) else 0 for i in range(256)]
                hybrid = self.store.braid_hybrid_ikaro(
                    pixels_a=pix_a,
                    pixels_b=pix_b,
                    label=f"Moon Braid D{self.day}",
                    author_id=actor_id,
                    created_tick=self.tick,
                    origin_tribe_id=self.biome.lower(),
                    parent_hash=cur_ik["content_hash"] if cur_ik else "",
                )
                self.active_ikaro_id = hybrid["custom_id"]
                stone = self.store.carve_petroglyph(
                    kind="ANTHEM",
                    title=f"Full Moon {inst_info['name']} Anthem",
                    glyph_sig=["FALLOW", "RESONANCE", note_glyph],
                    season_stamp=f"D{self.day} {self.season}",
                    tick=self.tick,
                    instruments_used=sorted(active_instruments),
                )
                self.store.upsert_motif(
                    motif_id=stone["stone_id"],
                    label=stone["title"],
                    origin_tick=self.tick,
                    glyph_sig=stone["glyph_sig"],
                    norm_kind="ANTHEM",
                    salience=1.0,
                )
                outcome = "BONFIRE_ANTHEM_HEALED_GRIEF" if grief_healed else "FULL_MOON_BONFIRE_ANTHEM"
                comedy = True
            else:
                outcome = f"BONFIRE_JAM_{actor.instrument.upper()}"

        self.store.record_event({
            "tick": self.tick, "speaker_id": actor_id, "target_id": "campfire",
            "location_tag": f"{self.biome}:BONFIRE_CIRCLE",
            "speaker_state": {"instrument": actor.instrument, "kuramoto_r": round(self.kuramoto_r, 3), "bar": self.sing_bar},
            "witness_ids": self._witnesses_all(), "pose_id": "PLAY_INSTRUMENT",
            "face_spec": actor.face_spec, "membrane_kind": "SANCTUARY_SHELL",
            "glyph_seq": ["RESONANCE", note_glyph], "outcome_tag": outcome,
            "jepa_surprise": 0.78 if comedy else 0.42,
        })
        self.bump_rev()
        return {
            "outcome_tag": outcome,
            "instrument": actor.instrument,
            "kuramoto_r": round(self.kuramoto_r, 3),
            "comedy_highlight": comedy,
            "jepa_surprise": 0.78 if comedy else 0.42,
            "npc_replies": replies,
            "state": self.snapshot(),
        }

    def toggle_spirit_sight(self, active: Optional[bool] = None, consume_tea: bool = False) -> dict[str, Any]:
        self.tick += 1
        self.spirit_sight_active = (not self.spirit_sight_active) if active is None else bool(active)
        if self.spirit_sight_active:
            if consume_tea and self.satchel.get("calm_tea", 0) > 0:
                self._take_item("calm_tea", 1)
            self.dream_omen = list(SEASON_OMENS[self.season])
            self._award_skill("mira", "music_lore", 4.0, soft_grouped=False)
            outcome = "ENTERED_SPIRIT_SIGHT_OMEN"
        else:
            outcome = "RETURNED_TO_WAKING_CLEARING"
        self.bump_rev()
        return {
            "spirit_sight_active": self.spirit_sight_active,
            "dream_omen": list(self.dream_omen),
            "outcome_tag": outcome,
            "state": self.snapshot(),
        }

    def interact_wildlife(self, wildlife_id: str, face_spec: Optional[dict[str, int]] = None, offer_item: Optional[str] = None) -> dict[str, Any]:
        self.tick += 1
        guide = next((w for w in self.wildlife if w["id"] == wildlife_id), None)
        if not guide:
            raise ValueError(f"Unknown wildlife guide: {wildlife_id}")
        face = face_spec or self.actors["mira"].face_spec
        self.actors["mira"].face_spec = dict(face)
        comedy = False

        if face.get("brow") in (2, 5) or face.get("eye") == 5:
            guide["mood"] = "SPOOKED"
            outcome = f"WILDLIFE_{wildlife_id.upper()}_SPOOKED"
            comedy = True
        elif offer_item and self.satchel.get(offer_item, 0) > 0:
            self._take_item(offer_item, 1)
            guide["mood"] = "BLESSED"
            self.core_bridge.award_kula("mira", 1.0)
            self.core_bridge.sync_kula_actors(self.actors)
            self.store.shift_ecology("woods" if wildlife_id in ("crow", "stag") else "river", +0.18, self.tick)
            self._add_item("herb" if wildlife_id == "stag" else "clay", 1)
            outcome = f"WILDLIFE_{wildlife_id.upper()}_KULA_GIFT"
        elif face.get("eye") in (1, 3):  # Warm or Fallow calm face
            guide["mood"] = "FRIENDLY"
            self.store.shift_ecology("woods", +0.12, self.tick)
            self.actors["mira"].vitality = min(1.0, self.actors["mira"].vitality + 0.15)
            outcome = f"WILDLIFE_{wildlife_id.upper()}_CALM_BLESSING"
        else:
            guide["mood"] = "CURIOUS"
            outcome = f"WILDLIFE_{wildlife_id.upper()}_WATCHES"

        self.store.record_event({
            "tick": self.tick, "speaker_id": "mira", "target_id": wildlife_id,
            "location_tag": f"{self.biome}:EDGE", "speaker_state": {"wildlife_mood": guide["mood"]},
            "witness_ids": self._witnesses_all(), "pose_id": "GESTURE",
            "face_spec": face, "membrane_kind": "AURA_SKIN",
            "glyph_seq": ["SUMMON", "KULA"] if guide["mood"] == "BLESSED" else ["WITNESS"],
            "outcome_tag": outcome, "jepa_surprise": 0.65 if comedy else 0.45,
        })
        self.bump_rev()
        return {"wildlife": guide, "outcome_tag": outcome, "comedy_highlight": comedy, "state": self.snapshot()}

    def run_ambient_heartbeat(self) -> dict[str, Any]:
        """Autonomous NPC Utility Loop: companions follow active shamanic norms, ecology, & needs."""
        self.banter_cursor += 1
        woods = self.store.ensure_ecology_domain("woods")
        river = self.store.ensure_ecology_domain("river")
        fallow_woods = self.store.is_norm_active("FALLOW_WOODS")
        fallow_river = self.store.is_norm_active("FALLOW_RIVER")
        hearth_sharing = self.store.is_norm_active("HEARTH_SHARING")
        renewable_craft = self.store.is_norm_active("RENEWABLE_CRAFT")

        # Rotate which autonomous NPC takes a utility action (skip human-claimed seats)
        candidates = [cid for cid in ("kael", "lina", "zor") if cid not in self.connected_seats]
        if not candidates:
            candidates = ["lina"]
        actor_id = candidates[self.banter_cursor % len(candidates)]
        act = self.actors[actor_id]

        # 1. Kael: obeys FALLOW_WOODS taboo (guards trail & heals herd_stock), or warns if woods strained
        if actor_id == "kael":
            if fallow_woods or woods["mood"] in ("WARY", "COLLAPSED"):
                act.x, act.y = 0.22, 0.78
                self.store.shift_herd_stock("woods", +0.05, self.tick)
                act.face_spec = {"eye": 0, "brow": 0, "mouth": 0, "accent": 0}
                ev = self._emit_npc_reply("kael", "mira", ["TRACK", "FALLOW", "HOLD"], "ROOT_BARRIER", act.face_spec, "NPC_OBEYED_FALLOW_WOODS")
            elif act.thermal >= 0.70:
                act.x, act.y = 0.62, 0.46
                act.thermal = max(0.2, act.thermal - 0.12)
                act.face_spec = {"eye": 5, "brow": 0, "mouth": 5, "accent": 1}
                ev = self._emit_npc_reply("kael", "mira", ["HEAT", "THIS_IS_FINE"], "AURA_SKIN", act.face_spec, "NPC_KAEL_COOLING")
            else:
                act.x = round(max(0.20, min(0.72, act.x + 0.03)), 3)
                act.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 0}
                ev = self._emit_npc_reply("kael", "lina", ["HEARTH", "SALUTE"], "AURA_SKIN", act.face_spec, "NPC_KAEL_PATROL")

        # 2. Lina: obeys HEARTH_SHARING / RENEWABLE_CRAFT / FALLOW_RIVER norms
        elif actor_id == "lina":
            if hearth_sharing:
                act.x, act.y = 0.42, 0.58
                for a in self.actors.values():
                    a.vitality = min(1.0, a.vitality + 0.05)
                act.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
                ev = self._emit_npc_reply("lina", "mira", ["HEARTH", "MEAL", "UMBILICAL"], "AURA_SKIN", act.face_spec, "NPC_OBEYED_HEARTH_SHARING")
            elif renewable_craft:
                act.x, act.y = 0.22, 0.36
                self.props["berry_bush"].charges = min(self.props["berry_bush"].max_charges, self.props["berry_bush"].charges + 1)
                act.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3}
                ev = self._emit_npc_reply("lina", "mira", ["SPROUT", "FLOW", "CRAFT"], "AURA_SKIN", act.face_spec, "NPC_OBEYED_RENEWABLE_CRAFT")
            elif fallow_river or river["mood"] in ("WARY", "SILENT"):
                act.x, act.y = 0.76, 0.52
                self.store.shift_ecology("river", +0.08, self.tick)
                act.face_spec = {"eye": 3, "brow": 0, "mouth": 0, "accent": 6}
                ev = self._emit_npc_reply("lina", "mira", ["FLOW", "FALLOW", "RESONANCE"], "SANCTUARY_SHELL", act.face_spec, "NPC_OBEYED_FALLOW_RIVER")
            else:
                act.x = round(max(0.18, min(0.68, act.x - 0.03)), 3)
                act.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
                ev = self._emit_npc_reply("lina", "mira", ["SPROUT", "FLOW"], "DASHED_SHELL", act.face_spec, "NPC_LINA_TENDING")

        # 3. Zor (Sacred Clown): tests unlocked stew pots or teases the camp
        else:
            unlocked_food = next(
                (w for w in self.store.list_world_items(biome=self.biome) if not w["locked"] and w["recipe_id"] in EDIBLE_ITEMS and w["owner_id"] != "zor"),
                None,
            )
            if unlocked_food and self.banter_cursor % 2 == 0:
                act.x, act.y = unlocked_food["x"], unlocked_food["y"]
                act.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
                ev = self._emit_npc_reply("zor", unlocked_food["owner_id"], ["SIDE_EYE", "MEAL", "TRICKSTER"], "AURA_SKIN", act.face_spec, "NPC_ZOR_EYES_UNLOCKED_STEW")
            else:
                act.x = round(max(0.24, min(0.74, act.x + (0.03 if self.banter_cursor % 2 == 0 else -0.03))), 3)
                act.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
                ev = self._emit_npc_reply("zor", "kael", ["TRICKSTER", "RESONANCE", "CLOWN"], "AURA_SKIN", act.face_spec, "NPC_ZOR_JEST")

        self.core_bridge.sync_actors(self.actors)
        self.bump_rev()
        return {"banter": ev, "state": self.snapshot()}

    def run_winter_fools_tribunal(self) -> dict[str, Any]:
        """Annual Sacred Clown Tribunal: replay highest-surprise blunder, pardon grudges, carve Petroglyph."""
        self.tick += 1
        recent = self.store.query_recent(limit=40)
        top_blunder = max(recent, key=lambda e: float(e.get("jepa_surprise") or 0.0), default=None)
        blunder_tag = top_blunder["outcome_tag"] if top_blunder else "CAMPFIRE_LAUGHS"
        blunder_sig = (top_blunder["glyph_seq"][:3] if top_blunder and top_blunder.get("glyph_seq") else ["MEAL", "HEARTH", "CLOWN"])

        # Reset stale grudges & notoriety through communal laughter
        self.store.adjust_notoriety("mira", -10)
        self.store.set_zone_lockout("neighbor_hearth", "mira", False)
        self.store.resolve_disharmony_knot("zor")

        stone = self.store.carve_petroglyph(
            kind="TRIBUNAL",
            title=f"Fool's Tribunal: {blunder_tag}",
            glyph_sig=blunder_sig,
            season_stamp=f"D{self.day} {self.season}",
            tick=self.tick,
            instruments_used=[a.instrument for a in self.actors.values()],
        )
        zor = self.actors["zor"]
        zor.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
        rep = self._emit_npc_reply(
            "zor", "mira", ["TRICKSTER", "CLOWN", "TRIBAL_PACT"], "SANCTUARY_SHELL", zor.face_spec, "FOOLS_TRIBUNAL_PARDON"
        )
        self.core_bridge.seat6_audit(
            "fools_tribunal_pardon",
            "zor",
            evidence={"blunder_tag": blunder_tag, "tick": self.tick},
        )
        self.bump_rev()
        return {
            "petroglyph": stone,
            "outcome_tag": "WINTER_FOOLS_TRIBUNAL_CARVED",
            "comedy_highlight": True,
            "npc_replies": [rep],
            "state": self.snapshot(),
        }

    def start_cold_hearth_intro(self) -> dict[str, Any]:
        """Wordless 3-tap guided onboarding: cold fire, timber, shivering companion."""
        self.cold_hearth_stage = 1
        self.actors["lina"].face_spec = {"eye": 4, "brow": 1, "mouth": 3, "accent": 1}
        rep = self._emit_npc_reply(
            "lina", "mira", ["HEARTH", "PLEA"], "DASHED_SHELL", self.actors["lina"].face_spec, "COLD_HEARTH_SHIVER"
        )
        return {"cold_hearth_stage": self.cold_hearth_stage, "npc_replies": [rep], "outcome_tag": "COLD_HEARTH_BEGINS", "state": self.snapshot()}

    # ------------------------------------------------------------------
    # Persistent world_items & Hearth Keeper Trade Mat (preserved from v4)
    # ------------------------------------------------------------------
    def place_item_in_world(self, actor_id: str, recipe_id: str, locked: bool = False, x: Optional[float] = None, y: Optional[float] = None) -> dict[str, Any]:
        self.tick += 1
        ok, taken_fresh = self._take_item(recipe_id, 1, prefer_freshest=False)
        if not ok:
            raise ValueError(f"Item '{recipe_id}' not in satchel")
        actor = self.actors[actor_id]
        px = x if x is not None else min(0.75, max(0.15, actor.x + 0.08))
        py = y if y is not None else min(0.84, max(0.20, actor.y + 0.05))
        recipe = self.recipes.get(recipe_id, {})
        uses = int(recipe.get("max_uses", 2))
        mark_id = self.active_mark_id if recipe.get("stampable") else None
        item = self.store.place_world_item(
            biome=self.biome, x=px, y=py, recipe_id=recipe_id, owner_id=actor_id,
            locked=locked, mark_custom_id=mark_id, uses_left=uses, freshness=taken_fresh, created_tick=self.tick,
        )
        outcome = f"PLACED_{recipe_id.upper()}_" + ("LOCKED" if locked else "OPEN")
        self.store.record_event({
            "tick": self.tick, "speaker_id": actor_id, "target_id": item["item_id"],
            "location_tag": f"{self.biome}:TILE", "speaker_state": {"biome": self.biome, "freshness": taken_fresh},
            "witness_ids": self._witnesses_all(), "pose_id": "PLACE",
            "face_spec": actor.face_spec,
            "membrane_kind": "ROOT_BARRIER" if locked else "AURA_SKIN",
            "glyph_seq": ["HOLD" if locked else "GIVE", "WORLD_PIN"],
            "outcome_tag": outcome, "jepa_surprise": 0.25,
        })
        self.bump_rev()
        return {"item": item, "outcome_tag": outcome, "state": self.snapshot()}

    def interact_world_item(self, actor_id: str, item_id: str, action: str = "pickup", stealth: bool = False) -> dict[str, Any]:
        self.tick += 1
        item = self.store.get_world_item(item_id)
        if not item:
            raise ValueError(f"World item '{item_id}' not found")
        actor = self.actors[actor_id]

        if action == "toggle_lock":
            updated = self.store.toggle_world_item_lock(item_id, actor_id)
            if not updated:
                return {"outcome_tag": "ONLY_OWNER_CAN_LOCK", "comedy_highlight": False, "npc_replies": [], "state": self.snapshot()}
            tag = "ITEM_LOCKED_ROOT_BARRIER" if updated["locked"] else "ITEM_UNLOCKED_AURA"
            return {"item": updated, "outcome_tag": tag, "comedy_highlight": False, "npc_replies": [], "state": self.snapshot()}

        if item["owner_id"] != actor_id and item["locked"]:
            return {"item": item, "outcome_tag": "LOCKED_BY_ROOT_BARRIER", "comedy_highlight": False, "npc_replies": [], "state": self.snapshot()}

        npc_replies: list[dict[str, Any]] = []
        comedy = False
        if item["owner_id"] != actor_id:
            consumed = self.store.consume_or_remove_world_item(item_id, remove_all=(action == "pickup"))
            if action == "pickup":
                self._add_item(item["recipe_id"], 1, freshness=item["freshness"] if item["freshness"] != 0 else -1)
            else:
                actor.vitality = min(1.0, actor.vitality + 0.25)

            witnesses = self._witnesses_all(stealth=stealth)
            if len(witnesses) > 1:
                self.store.adjust_notoriety(actor_id, +1)
                self.store.set_zone_lockout("neighbor_hearth", actor_id, True)
                owner = self.actors.get(item["owner_id"], self.actors["kael"])
                owner.face_spec = {"eye": 4, "brow": 3, "mouth": 4, "accent": 4}
                comedy = True
                npc_replies.append(self._emit_npc_reply(
                    owner.actor_id, actor_id, ["SIDE_EYE", "MEAL", "RED_FLAG"], "ROOT_BARRIER", owner.face_spec, "CAUGHT_STEW_SWIPE"
                ))
                outcome = "SWIPED_UNLOCKED_WITNESSED"
            else:
                outcome = "SWIPED_UNLOCKED_UNSEEN"
            self.store.record_event({
                "tick": self.tick, "speaker_id": actor_id, "target_id": item["owner_id"],
                "location_tag": f"{self.biome}:TILE", "speaker_state": {"stealth": stealth},
                "witness_ids": witnesses, "pose_id": "SNEAK" if stealth else "GRAB",
                "face_spec": actor.face_spec, "membrane_kind": "AURA_SKIN",
                "glyph_seq": ["HIDE", "TAKE"] if stealth else ["TAKE", "MEAL"],
                "outcome_tag": outcome, "jepa_surprise": 0.85 if comedy else 0.45,
            })
            self.bump_rev(); return {"item": consumed, "outcome_tag": outcome, "comedy_highlight": comedy, "npc_replies": npc_replies, "state": self.snapshot()}

        consumed = self.store.consume_or_remove_world_item(item_id, remove_all=(action == "pickup"))
        if action == "pickup":
            self._add_item(item["recipe_id"], 1, freshness=item["freshness"] if item["freshness"] != 0 else -1)
            outcome = f"PICKED_UP_{item['recipe_id'].upper()}"
        else:
            if item["recipe_id"] == "spoiled_food":
                actor.vitality = max(0.1, actor.vitality - 0.15)
                actor.face_spec = {"eye": 4, "brow": 1, "mouth": 3, "accent": 5}
                return {"item": consumed, "outcome_tag": "ATE_SPOILED_WRECKED", "comedy_highlight": True, "npc_replies": [], "state": self.snapshot()}
            actor.vitality = min(1.0, actor.vitality + 0.25)
            outcome = f"USED_{item['recipe_id'].upper()}"
        self.bump_rev(); return {"item": consumed, "outcome_tag": outcome, "comedy_highlight": False, "npc_replies": [], "state": self.snapshot()}

    def post_hearth_keeper_offer(self, seller_id: str, offer_recipe_id: str, want_item: str, want_qty: int = 2) -> dict[str, Any]:
        self.tick += 1
        ok, _ = self._take_item(offer_recipe_id, 1, prefer_freshest=True)
        if not ok:
            raise ValueError(f"Cannot list '{offer_recipe_id}': not in satchel")
        goods = self.store.list_crafted_goods(owner_id=seller_id)
        matching_good = next((g for g in goods if g["recipe_id"] == offer_recipe_id), None)
        mark_id = matching_good["mark_custom_id"] if matching_good else self.active_mark_id
        offer = self.store.post_trade_offer(
            seller_id=seller_id, keeper_id="lina", biome="HOME_HEARTH",
            offer_recipe_id=offer_recipe_id, want_item=want_item, want_qty=want_qty,
            mark_custom_id=mark_id, created_tick=self.tick,
        )
        self.bump_rev()
        return {"offer": offer, "outcome_tag": "LISTED_ON_TRADE_MAT", "state": self.snapshot()}

    def simulate_overnight_visitors(self) -> dict[str, Any]:
        self.tick += 1
        visitor_beats: list[dict[str, Any]] = []
        dock = self.store.get_camp_zone("dock_trade")
        open_offers = self.store.list_trade_offers(status="OPEN")

        if dock and dock["access_tier"] == "OWNER":
            ev = self._emit_npc_reply(
                "kael", "mira", ["BOAT", "THRESHOLD", "NEGATE"], "ROOT_BARRIER",
                {"eye": 4, "brow": 3, "mouth": 2, "accent": 1}, "VISITOR_DOCK_CLOSED"
            )
            visitor_beats.append(ev)
            return {"outcome_tag": "DOCK_SEALED_NO_VISITORS", "visitor_beats": visitor_beats, "state": self.snapshot()}

        if open_offers:
            offer = open_offers[0]
            guest_glyphs = ["PLEA", "KULA", "SUMMON"] if offer["mark_custom_id"] else ["TRIBAL_PACT", "BARTER", "SALUTE"]
            filled = self.store.fill_trade_offer(offer["offer_id"], buyer_id="river_guest_nora", guestbook_glyphs=guest_glyphs)
            self._add_item(offer["want_item"], offer["want_qty"])
            self.store.transfer_crafted_good(offer["offer_recipe_id"], offer["seller_id"], "river_guest_nora", self.tick)
            self._award_skill(offer["seller_id"], "craft_art", 6.0, soft_grouped=False)
            ev = self._emit_npc_reply(
                "lina", "mira", guest_glyphs, "SANCTUARY_SHELL",
                {"eye": 1, "brow": 0, "mouth": 1, "accent": 3},
                f"OVERNIGHT_SALE_{offer['offer_recipe_id'].upper()}",
            )
            visitor_beats.append(ev)
            self.bump_rev(); return {"outcome_tag": "OVERNIGHT_TRADE_FILLED", "filled_offer": filled, "visitor_beats": visitor_beats, "comedy_highlight": True, "state": self.snapshot()}

        ev = self._emit_npc_reply(
            "lina", "mira", ["BOAT", "HEARTH", "RESONANCE"], "SANCTUARY_SHELL",
            {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}, "OVERNIGHT_HEARTH_GUEST",
        )
        visitor_beats.append(ev)
        self.bump_rev(); return {"outcome_tag": "OVERNIGHT_VISITOR_GUESTBOOK", "visitor_beats": visitor_beats, "comedy_highlight": False, "state": self.snapshot()}

    # ------------------------------------------------------------------
    # World Clock: Demurrage, Communal Feast, Ecology Fallow Regen & Social Storage Payback
    # ------------------------------------------------------------------
    def advance_cycle(self) -> dict[str, Any]:
        self.tick += 1
        self.day += 1
        self.season_idx = (self.season_idx + 1) % len(self.seasons)
        ev_code, ev_banner = ROAMING_EVENTS_BY_SEASON[self.season]
        self.active_roaming_event = ev_code
        self.active_roaming_banner = ev_banner
        self.dream_omen = list(SEASON_OMENS[self.season])
        decay = self.core_bridge.perishable_demurrage(
            self.season, SEASON_DECAY[self.season]
        )
        self.core_bridge.apply_kula_demurrage()
        self.core_bridge.sync_kula_actors(self.actors)

        notes: list[str] = [f"Day {self.day} ({self.season})"]
        npc_replies: list[dict[str, Any]] = []
        comedy = False

        # Natural fallow recovery for animistic domains
        for dom_id in ("hearth", "river", "soil", "woods"):
            self.store.shift_ecology(dom_id, +0.08, self.tick)
            r_rate = 0.55 if (dom_id == "woods" and self.store.is_norm_active("FALLOW_WOODS")) else 0.35
            self.store.logistic_regen_herd_stock(dom_id, r=r_rate)

        # 1. Communal Hearth Feast for Mira's UNLOCKED fresh food
        for w in self.store.list_world_items(biome="HOME_HEARTH"):
            if w["owner_id"] == "mira" and not w["locked"] and w["recipe_id"] in EDIBLE_ITEMS and w["freshness"] > 0:
                self.store.consume_or_remove_world_item(w["item_id"], remove_all=False)
                for cid in ("kael", "zor", "lina"):
                    c = self.actors[cid]
                    c.vitality = min(1.0, c.vitality + 0.20)
                    c.thermal = max(0.1, c.thermal - 0.10)
                    self.actors["mira"].trust[cid] = min(1.0, self.actors["mira"].trust.get(cid, 0.5) + 0.12)
                    self.store.add_reciprocity_credit("mira", cid, 1.5, self.tick)
                lina = self.actors["lina"]
                lina.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
                npc_replies.append(self._emit_npc_reply(
                    "lina", "mira", ["MEAL", "UMBILICAL", "RESONANCE"], "AURA_SKIN", lina.face_spec, "COMMUNAL_HEARTH_FEAST"
                ))
                notes.append("Communal Hearth Feast fed everyone (+Social Storage credit)!")

        # 2. Age perishable world_items (Locked hoards rot into stink-cloud comedy!)
        for w in self.store.list_world_items():
            if w["freshness"] > 0 and decay > 0:
                aged, just_spoiled = self.store.age_world_item(w["item_id"], decay)
                if just_spoiled and aged and aged["locked"]:
                    comedy = True
                    self.store.upsert_motif(
                        motif_id="motif_hoarder_stink", label="Rotten Locked Stash",
                        origin_tick=self.tick, glyph_sig=["SIDE_EYE", "FISH", "TOXIN", "CLOWN"],
                        norm_kind="INSIDE_JOKE", salience=0.92,
                    )
                    zor = self.actors["zor"]
                    zor.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
                    npc_replies.append(self._emit_npc_reply(
                        "zor", w["owner_id"], ["SIDE_EYE", "FISH", "TOXIN", "CLOWN"], "AURA_SKIN", zor.face_spec, "HOARD_ROTTED_STINK_COMEDY"
                    ))
                    notes.append(f"Locked {w['recipe_id']} rotted into a stink cloud (Zor is roasting you)!")

        # 3. Age satchel perishable lots
        spoil_report = self.store.age_satchel_lots("mira", decay)
        self._sync_satchel_cache()
        self.core_bridge.record_perishable_decay(
            self.season, decay, spoil_report
        )
        self.core_bridge.sync_actors(self.actors)
        if spoil_report["spoiled_total"] > 0:
            notes.append(f"{spoil_report['spoiled_total']} fresh item(s) spoiled into compostable ☠!")

        # 4. Seasonal ecology & roaming events
        if self.season == "SPRING":
            self.props["berry_bush"].charges = self.props["berry_bush"].max_charges
            self.props["herb_patch"].charges = self.props["herb_patch"].max_charges
            self.store.register_custom_glyph(
                label=f"River Song D{self.day}", author_id="storyteller_canoe",
                created_tick=self.tick, base_anchors=["BOAT", "RESONANCE"],
                pixels=[6 if (i % 17 == 0) else 0 for i in range(256)],
                meaning_hint="Upriver travelling canoe motif", kind="SLANG",
            )
            notes.append("Storyteller Canoe shared upriver slang!")
        elif self.season == "SUMMER":
            for w in self.store.list_world_items(biome="HOME_HEARTH"):
                if w["recipe_id"] == "berry_stew" and not w["locked"]:
                    self.store.consume_or_remove_world_item(w["item_id"], remove_all=True)
                    self.store.upsert_motif("motif_dry_spell_smoke", "Smoked Out Stew", self.tick, ["HEAT", "MEAL", "CLOWN"])
                    notes.append("Dry Spell smoked an unlocked stew by the hearth!")
                    comedy = True
        elif self.season == "AUTUMN":
            self.props["woodpile"].charges = self.props["woodpile"].max_charges
            notes.append("Salmon Run boosted river fishing!")
        elif self.season == "WINTER":
            for act in self.actors.values():
                act.thermal = max(0.1, act.thermal - 0.1)
            notes.append("Winter Cold Storage preserved fresh food! Fool's Tribunal ready!")

        if self.props["berry_bush"].enriched and not self.props["herb_patch"].enriched:
            self.props["herb_patch"].enriched = True
            self.props["herb_patch"].charges = self.props["herb_patch"].max_charges
            notes.append("Biochar soil richness spread to Herb Patch!")

        # 5. Hard-Times Social Storage Payback
        edible_count = sum(self.satchel.get(k, 0) for k in EDIBLE_ITEMS)
        mira = self.actors["mira"]
        if mira.vitality <= 0.45 or edible_count == 0:
            for rec in self.store.list_reciprocity_credits(creditor_id="mira"):
                debtor_id = rec["debtor_id"]
                if rec["credit"] >= 1.5 and mira.trust.get(debtor_id, 0.0) >= 0.70:
                    self.store.spend_reciprocity_credit("mira", debtor_id, 1.5, self.tick)
                    gift_item = "smoked_fish" if self.season == "WINTER" else "berry_stew"
                    self._add_item(gift_item, 1)
                    mira.vitality = min(1.0, mira.vitality + 0.25)
                    helper = self.actors[debtor_id]
                    helper.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
                    npc_replies.append(self._emit_npc_reply(
                        debtor_id, "mira", ["GIVE", "MEAL", "UMBILICAL"], "AURA_SKIN", helper.face_spec, "SOCIAL_STORAGE_PAYBACK"
                    ))
                    notes.append(f"{helper.name} repaid your generosity with fresh {gift_item}!")
                    break

        self.store.record_event({
            "tick": self.tick, "speaker_id": "mira", "target_id": self.season,
            "location_tag": f"{self.biome}:CLOCK",
            "speaker_state": {"day": self.day, "season": self.season, "spoiled": spoil_report["spoiled_total"]},
            "witness_ids": self._witnesses_all(), "pose_id": "CYCLE",
            "face_spec": mira.face_spec, "membrane_kind": "AURA_SKIN",
            "glyph_seq": ["CYCLE", "FALLOW"], "outcome_tag": f"SEASON_{self.season}_{ev_code}",
            "jepa_surprise": 0.75 if comedy else 0.35,
        })
        self.bump_rev()
        return {
            "day": self.day, "season": self.season, "roaming_event": ev_code,
            "spoil_report": spoil_report, "notes": notes, "npc_replies": npc_replies,
            "comedy_highlight": comedy, "outcome_tag": f"SEASON_{self.season}", "state": self.snapshot(),
        }

    # ------------------------------------------------------------------
    # Unified Glyphlang Turn Handler (v5 — adds Spirit-Sight, Ritual Healing, Animistic Ecology)
    # ------------------------------------------------------------------
    def _compute_kuramoto_r(self) -> float:
        return self.core_bridge.compute_kuramoto_r(self.actors)

    def handle_utterance(
        self,
        speaker_id: str,
        glyph_seq: list[str],
        membrane_kind: Optional[str] = None,
        face_spec: Optional[dict[str, int]] = None,
        pose_id: str = "GESTURE",
        target_id: Optional[str] = None,
        pin_prop: Optional[str] = None,
        items_used: Optional[list[str]] = None,
        compose_ms: int = 0,
        predictive_hit: bool = False,
        backspace_count: int = 0,
        is_flare: bool = False,
    ) -> dict[str, Any]:
        self.tick += 1
        speaker = self.actors[speaker_id]
        face = face_spec or dict(speaker.face_spec)
        speaker.face_spec = dict(face)
        speaker.pose_id = pose_id
        membrane_kind = _derive_membrane_kind(pose_id, membrane_kind)
        embodied_tone = _classify_embodied_tone(pose_id, face)
        is_flare = bool(is_flare)

        items_used = list(items_used or [])
        soft_grouped = self._is_soft_grouped(speaker_id, membrane_kind)
        outcome_tag = "SPOKE"
        comedy_highlight = False
        jepa_surprise = 0.15
        npc_replies: list[dict[str, Any]] = []

        # 0a. Spirit-Sight Trance (`(* 🌙 + ✨ *)`)
        if membrane_kind == "SANCTUARY_SHELL" and "SUMMON" in glyph_seq and "FALLOW" in glyph_seq:
            tr = self.toggle_spirit_sight(active=True, consume_tea=("calm_tea" in items_used))
            return {
                "event_id": self.store.next_event_id(speaker_id),
                "tick": self.tick, "outcome_tag": tr["outcome_tag"],
                "soft_grouped": soft_grouped, "comedy_highlight": False,
                "jepa_surprise": 0.55, "npc_replies": [], "state": tr["state"],
                "membrane_kind": membrane_kind, "pose_id": pose_id,
                "embodied_tone": embodied_tone, "is_flare": is_flare,
                "witness_ids": self._witnesses_all(flare=is_flare),
            }

        # 0b. Ritual Healing of Disharmony Knots (e.g. Kael HUBRIS_BURNOUT via `{ }` + calm_tea)
        if target_id in self.actors and self.store.get_disharmony_knot(target_id):
            knot = self.store.get_disharmony_knot(target_id)
            if knot and knot["knot_kind"] == "HUBRIS_BURNOUT" and membrane_kind == "OSMOTIC_VEIL" and (
                "calm_tea" in items_used or "MEND" in glyph_seq
            ):
                if "calm_tea" in items_used:
                    self._take_item("calm_tea", 1)
                self.store.resolve_disharmony_knot(target_id)
                t_act = self.actors[target_id]
                t_act.thermal = 0.25
                t_act.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
                speaker.trust[target_id] = min(1.0, speaker.trust.get(target_id, 0.5) + 0.25)
                npc_replies.append(self._emit_npc_reply(
                    target_id, speaker_id, ["SOUL_BUD", "BREATH", "UMBILICAL"], "AURA_SKIN", t_act.face_spec, "RITUAL_HEALED_BURNOUT"
                ))
                outcome_tag = "RITUAL_HEALED_HUBRIS_BURNOUT"
                comedy_highlight = True
                jepa_surprise = 0.78

        # 0c. Osmotic Veil Apology / Conflict Repair (`MEND` + `KULA`)
        if outcome_tag == "SPOKE" and "MEND" in glyph_seq and "KULA" in glyph_seq:
            self.store.adjust_notoriety(speaker_id, -2)
            self.store.set_zone_lockout("neighbor_hearth", speaker_id, False)
            outcome_tag = "APOLOGY_ACCEPTED_LOCKOUT_CLEARED"
            jepa_surprise = 0.62
            kael = self.actors["kael"]
            kael.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
            npc_replies.append(self._emit_npc_reply(
                "kael", speaker_id, ["TRIBAL_PACT", "MEND", "SALUTE"], "AURA_SKIN", kael.face_spec, "FORGIVEN"
            ))

        # 1. Full Moon Bonfire Singing Circle (delegates to ensemble beat!)
        elif outcome_tag == "SPOKE" and (
            (membrane_kind == "SANCTUARY_SHELL" and ("RESONANCE" in glyph_seq or "FALLOW" in glyph_seq))
            or (self.full_moon_active and ("RESONANCE" in glyph_seq or "CLOWN" in glyph_seq or "PUNCTURE" in glyph_seq))
        ):
            jam = self.play_bonfire_jam_beat(
                actor_id=speaker_id,
                note_glyph=glyph_seq[0] if glyph_seq else "RESONANCE",
                face_spec=face,
                is_trickster_clunker=("CLOWN" in glyph_seq or "PUNCTURE" in glyph_seq),
            )
            return {
                "event_id": self.store.next_event_id(speaker_id),
                "tick": self.tick, "outcome_tag": jam["outcome_tag"],
                "soft_grouped": True, "comedy_highlight": jam["comedy_highlight"],
                "jepa_surprise": 0.75 if jam["comedy_highlight"] else 0.45,
                "npc_replies": jam["npc_replies"], "state": jam["state"],
                "membrane_kind": membrane_kind, "pose_id": pose_id,
                "embodied_tone": embodied_tone, "is_flare": is_flare,
                "witness_ids": self._witnesses_all(flare=is_flare),
            }

        # 2. Boating Between 4 Scarce Biomes
        elif outcome_tag == "SPOKE" and ("BOAT" in glyph_seq or pin_prop == "canoe_dock") and not any(v in glyph_seq for v in ("CRAFT", "GIVE", "BARTER")):
            next_idx = (self.biomes.index(self.biome) + 1) % len(self.biomes)
            target_biome = self.biomes[next_idx]
            neighbor_zone = self.store.get_camp_zone("neighbor_hearth")
            if target_biome == "NEIGHBOR_CAMP" and neighbor_zone and speaker_id in neighbor_zone["locked_out_actors"]:
                outcome_tag = "BOUNCED_BY_OSMOTIC_VEIL_LOCKOUT"
                comedy_highlight = True
                jepa_surprise = 0.80
                kael = self.actors["kael"]
                kael.face_spec = {"eye": 4, "brow": 3, "mouth": 4, "accent": 4}
                npc_replies.append(self._emit_npc_reply(
                    "kael", speaker_id, ["RED_FLAG", "MEND", "KULA"], "OSMOTIC_VEIL", kael.face_spec, "APOLOGIZE_FIRST"
                ))
            else:
                self.biome = target_biome
                if self.biome == "CLAY_ISLAND":
                    self.props["clay_bank"].charges = self.props["clay_bank"].max_charges
                elif self.biome == "CEDAR_MARSH":
                    self.props["herb_patch"].charges = self.props["herb_patch"].max_charges
                    self.props["woodpile"].charges = self.props["woodpile"].max_charges
                self._award_skill(speaker_id, "rivercraft", 6.0, soft_grouped)
                outcome_tag = f"PADDLED_TO_{self.biome}"
                jepa_surprise = 0.42
                lina = self.actors["lina"]
                lina.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3}
                npc_replies.append(self._emit_npc_reply(
                    "lina", speaker_id, ["BOAT", "FLOW", "SALUTE"], "AURA_SKIN", lina.face_spec, f"ARRIVED_{self.biome}"
                ))

        # 3. Fishing (Respects Animistic River Spirit mood!)
        elif outcome_tag == "SPOKE" and ("FISH" in glyph_seq or (pin_prop == "stream" and "PHASE_BRAID" in glyph_seq)) and not any(v in glyph_seq for v in ("CRAFT", "GIVE", "BARTER")) and target_id not in self.actors:
            river = self.store.ensure_ecology_domain("river")
            if river["mood"] == "SILENT":
                outcome_tag = "RIVER_SPIRIT_SILENT_NEEDS_REST"
                jepa_surprise = 0.65
            else:
                qty = 1
                if membrane_kind == "DASHED_SHELL" or self.biome == "CLAY_ISLAND":
                    qty += 1
                if self.active_roaming_event == "SALMON_RUN":
                    qty += 1
                self._add_item("fish", qty)
                self.store.shift_ecology("river", -0.14, self.tick)
                self._award_skill(speaker_id, "rivercraft", 5.0, soft_grouped)
                outcome_tag = "COOP_FISH_HAUL" if qty > 1 else "CAUGHT_FISH"
                jepa_surprise = 0.35

        # 4. Trapping (Respects Animistic Woods Spirit mood!)
        elif outcome_tag == "SPOKE" and "TRAP" in glyph_seq and not any(v in glyph_seq for v in ("GIVE", "BARTER")):
            woods = self.store.ensure_ecology_domain("woods")
            trail = self.props["forest_trail"]
            if woods["mood"] in ("SILENT", "COLLAPSED") and not trail.trap_armed:
                outcome_tag = "WOODS_COLLAPSED_NO_WILDLIFE"
                comedy_highlight = True
                jepa_surprise = 0.80
            elif not trail.trap_armed:
                self._take_item("berry", 1)
                trail.trap_armed = True
                trail.trap_ready_tick = self.tick + 1
                self.store.shift_ecology("woods", -0.16, self.tick)
                self.store.shift_herd_stock("woods", -0.18, self.tick)
                self._award_skill(speaker_id, "hunting_trapping", 4.0, soft_grouped)
                outcome_tag = "SNARE_SET"
            else:
                trail.trap_armed = False
                if "CLOWN" in glyph_seq or face.get("brow") == 4:
                    outcome_tag = "ZOR_STEPPED_IN_SNARE"
                    comedy_highlight = True
                    jepa_surprise = 0.88
                    zor = self.actors["zor"]
                    zor.face_spec = {"eye": 5, "brow": 1, "mouth": 3, "accent": 5}
                    npc_replies.append(self._emit_npc_reply(
                        "zor", speaker_id, ["TRAP", "PUNCTURE", "THIS_IS_FINE"], "AURA_SKIN", zor.face_spec, "SNARE_MISHAP"
                    ))
                else:
                    qty = 2 if self.biome == "CEDAR_MARSH" else 1
                    self._add_item("pelt", qty)
                    self._award_skill(speaker_id, "hunting_trapping", 6.0, soft_grouped)
                    outcome_tag = "SNARE_CAUGHT_PELT"

        # 5. Hunting
        elif outcome_tag == "SPOKE" and ("TRACK" in glyph_seq or "HIDE" in glyph_seq or "THREAT" in glyph_seq) and (pin_prop == "forest_trail" or "TRACK" in glyph_seq):
            if face.get("eye") == 5 or "PUNCTURE" in glyph_seq:
                outcome_tag = "HUNT_SPOOKED_COMEDY"
                comedy_highlight = True
                jepa_surprise = 0.76
                kael = self.actors["kael"]
                kael.face_spec = {"eye": 4, "brow": 3, "mouth": 2, "accent": 1}
                npc_replies.append(self._emit_npc_reply(
                    "kael", speaker_id, ["SIDE_EYE", "THREAT", "CLOWN"], "AURA_SKIN", kael.face_spec, "SPOOKED_GAME"
                ))
            else:
                woods = self.store.ensure_ecology_domain("woods")
                if woods["mood"] in ("SILENT", "COLLAPSED"):
                    outcome_tag = "WOODS_COLLAPSED_NO_GAME"
                    comedy_highlight = True
                    jepa_surprise = 0.82
                else:
                    qty = 2 if (membrane_kind == "DASHED_SHELL" or self.biome == "CEDAR_MARSH") else 1
                    self._add_item("hide", qty)
                    self._add_item("meat", qty)
                    self.store.shift_ecology("woods", -0.15, self.tick)
                    st = self.store.shift_herd_stock("woods", -0.18 * qty, self.tick)
                    self._award_skill(speaker_id, "hunting_trapping", 6.0, soft_grouped)
                    if st["mood"] == "COLLAPSED":
                        outcome_tag = "OVERPOACHED_WOODS_COLLAPSED"
                        comedy_highlight = True
                        jepa_surprise = 0.94
                    elif self.store.is_norm_active("FALLOW_WOODS"):
                        outcome_tag = "TABOO_BROKEN_ZOR_HYPOCRISY_ROAST"
                        comedy_highlight = True
                        jepa_surprise = 0.90
                        zor = self.actors["zor"]
                        zor.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
                        npc_replies.append(self._emit_npc_reply(
                            "zor", speaker_id, ["SIDE_EYE", "TRICKSTER", "CLOWN", "RED_FLAG"], "AURA_SKIN", zor.face_spec, "SHAMAN_BROKE_OWN_TABOO"
                        ))
                    else:
                        outcome_tag = "COOP_HUNT_SUCCESS" if qty > 1 else "HUNT_SUCCESS"

        # 6. Bartering
        elif outcome_tag == "SPOKE" and "BARTER" in glyph_seq:
            outcome_tag, comedy_highlight, jepa_surprise, barter_reply = self._resolve_barter(
                speaker, target_id or "kael", items_used, face, soft_grouped
            )
            if barter_reply:
                npc_replies.append(barter_reply)

        # 7. Shelter & Hearth Upgrades
        elif outcome_tag == "SPOKE" and "CRAFT" in glyph_seq and (pin_prop in ("tent", "campfire") and ("ENCLAVE" in glyph_seq or ("HEARTH" in glyph_seq and not items_used))):
            target_prop = self.props["tent"] if ("ENCLAVE" in glyph_seq or pin_prop == "tent") else self.props["campfire"]
            if self.satchel.get("wood", 0) >= 1 and target_prop.level < 3:
                self._take_item("wood", 1)
                target_prop.level += 1
                self.store.shift_ecology("hearth", +0.18, self.tick)
                self._award_skill(speaker_id, "kiln_hearth", 7.0, soft_grouped)
                outcome_tag = f"UPGRADED_{target_prop.prop_id.upper()}_LV{target_prop.level}"
                if self.cold_hearth_stage == 2:
                    self.cold_hearth_stage = 3
                jepa_surprise = 0.55
            else:
                outcome_tag = "UPGRADE_NEEDS_WOOD_OR_MAX"

        # 8. Environmental Gathering, Gardening, Composting & Animistic Offerings
        elif outcome_tag == "SPOKE" and "TAKE" in glyph_seq and pin_prop in self.props:
            prop = self.props[pin_prop]
            if pin_prop == "stream":
                self._add_item("water", 1)
                self._award_skill(speaker_id, "rivercraft", 3.0, soft_grouped)
                outcome_tag = "GATHERED_WATER"
            elif prop.charges > 0:
                prop.charges -= 1
                item_map = {"berry_bush": "berry", "herb_patch": "herb", "woodpile": "wood", "clay_bank": "clay"}
                gained = item_map.get(pin_prop)
                if gained:
                    qty = 2 if (prop.enriched or (pin_prop == "clay_bank" and self.biome == "CLAY_ISLAND")) else 1
                    self._add_item(gained, qty)
                    if gained in ("berry", "herb"):
                        self._add_item("fiber", 1)
                        self.store.shift_ecology("soil", -0.08, self.tick)
                    if self.cold_hearth_stage == 1 and gained == "wood":
                        self.cold_hearth_stage = 2
                    self._award_skill(speaker_id, "botany" if gained in ("berry", "herb") else "craft_art", 4.0, soft_grouped)
                    outcome_tag = f"HARVESTED_{gained.upper()}"
            else:
                outcome_tag = "PROP_DEPLETED"
                jepa_surprise = 0.45

        elif outcome_tag == "SPOKE" and ("GIVE" in glyph_seq or "FLOW" in glyph_seq) and pin_prop in ("berry_bush", "herb_patch", "stream", "forest_trail"):
            if pin_prop == "stream":
                self.store.shift_ecology("river", +0.22, self.tick)
                outcome_tag = "RIVER_SPIRIT_THANKED"
            elif pin_prop == "forest_trail":
                self.store.shift_ecology("woods", +0.22, self.tick)
                outcome_tag = "WOODS_SPIRIT_THANKED"
            else:
                prop = self.props[pin_prop]
                if "biochar" in items_used and self.satchel.get("biochar", 0) > 0:
                    self._take_item("biochar", 1)
                    prop.enriched = True
                    prop.charges = min(prop.max_charges + 1, prop.charges + 3)
                    self.store.shift_ecology("soil", +0.28, self.tick)
                    self._award_skill(speaker_id, "botany", 8.0, soft_grouped)
                    outcome_tag = "TERRA_PRETA_SUPER_BLOOM"
                    jepa_surprise = 0.65
                elif ("spoiled_food" in items_used or "TOXIN" in glyph_seq) and self.satchel.get("spoiled_food", 0) > 0:
                    self._take_item("spoiled_food", 1)
                    prop.charges = min(prop.max_charges, prop.charges + 1)
                    self.store.shift_ecology("soil", +0.14, self.tick)
                    self._award_skill(speaker_id, "botany", 3.0, soft_grouped)
                    outcome_tag = "COMPOSTED_SPOILED_FOOD"
                    jepa_surprise = 0.30
                elif self.satchel.get("water", 0) > 0:
                    self._take_item("water", 1)
                    prop.charges = min(prop.max_charges, prop.charges + 2)
                    self.store.shift_ecology("soil", +0.16, self.tick)
                    self._award_skill(speaker_id, "botany", 5.0, soft_grouped)
                    outcome_tag = "TENDED_BLOOM"

        # 9. Unified Crafting (including all 4 new craftable tribal instruments!)
        elif outcome_tag == "SPOKE" and "CRAFT" in glyph_seq:
            outcome_tag, comedy_highlight, jepa_surprise, craft_reply = self._resolve_craft(
                speaker, glyph_seq, membrane_kind, face, pin_prop, items_used, soft_grouped
            )
            if craft_reply:
                npc_replies.append(craft_reply)

        # 10. Social Storage Sharing
        elif outcome_tag == "SPOKE" and "GIVE" in glyph_seq and (target_id in self.actors or any(i in EDIBLE_ITEMS or i == "spoiled_food" for i in items_used)):
            recipient_id = target_id if target_id in self.actors else "kael"
            outcome_tag, comedy_highlight, jepa_surprise, share_reply = self._resolve_social_share(
                speaker, recipient_id, glyph_seq, items_used, soft_grouped
            )
            if self.cold_hearth_stage == 3:
                self.cold_hearth_stage = 0
            if share_reply:
                npc_replies.append(share_reply)

        # 11. Hoard Callout & Fallow Recovery
        elif outcome_tag == "SPOKE" and "RED_FLAG" in glyph_seq:
            outcome_tag = "HOARD_CALLOUT"
            comedy_highlight = True
            jepa_surprise = 0.78
            zor = self.actors["zor"]
            zor.face_spec = {"eye": 5, "brow": 1, "mouth": 4, "accent": 1}
            npc_replies.append(self._emit_npc_reply(
                "zor", speaker_id, ["KULA", "THIS_IS_FINE"], "DASHED_SHELL", zor.face_spec, "CAUGHT_NERVOUS"
            ))

        elif outcome_tag == "SPOKE" and "FALLOW" in glyph_seq and membrane_kind == "ROOT_BARRIER":
            if pin_prop == "forest_trail":
                self.store.set_tribal_norm("FALLOW_WOODS", "Woods Fallow Taboo", set_by=speaker_id, active=True, tick=self.tick)
                outcome_tag = "NORM_FALLOW_WOODS_SET"
            elif pin_prop == "stream":
                self.store.set_tribal_norm("FALLOW_RIVER", "River Rest Taboo", set_by=speaker_id, active=True, tick=self.tick)
                outcome_tag = "NORM_FALLOW_RIVER_SET"
            else:
                bonus = 0.1 * (self.props["tent"].level - 1)
                speaker.vitality = min(1.0, speaker.vitality + 0.30 + bonus)
                speaker.thermal = max(0.1, speaker.thermal - 0.35 - bonus)
                for dom in ("hearth", "river", "soil", "woods"):
                    self.store.shift_ecology(dom, +0.10, self.tick)
                outcome_tag = "FALLOW_RECOVERY"

        if "THIS_IS_FINE" in glyph_seq and speaker.thermal >= 0.75:
            comedy_highlight = True
            jepa_surprise = max(jepa_surprise, 0.82)

        if embodied_tone["jepa_surprise_bonus"] > 0.0:
            jepa_surprise = min(
                0.99, round(jepa_surprise + embodied_tone["jepa_surprise_bonus"], 3)
            )

        witness_ids = self._witnesses_all(flare=is_flare)
        flare_wildlife = self._flare_wildlife_witnesses() if is_flare else []
        spooked_wildlife: list[str] = []
        plea_nudges: list[str] = []
        if is_flare:
            if embodied_tone["alarm"]:
                for guide in self.wildlife:
                    if guide.get("biome") == self.biome:
                        guide["mood"] = "SPOOKED"
                        spooked_wildlife.append(str(guide["id"]))
            if (
                embodied_tone["plea"]
                or embodied_tone["reluctant_warning"]
                or "PLEA" in glyph_seq
            ):
                high_reciprocity = {
                    str(rec["debtor_id"])
                    for rec in self.store.list_reciprocity_credits(creditor_id=speaker_id)
                    if float(rec.get("credit", 0.0)) >= FLARE_PLEA_NUDGE_CREDIT
                }
                if not high_reciprocity:
                    high_reciprocity = {
                        aid
                        for aid, trust in speaker.trust.items()
                        if aid in self.actors
                        and aid != speaker_id
                        and float(trust) >= FLARE_PLEA_NUDGE_TRUST
                    }
                for aid in sorted(high_reciprocity):
                    npc = self.actors.get(aid)
                    if npc is None:
                        continue
                    if any(
                        rep.get("outcome_tag") == "FLARE_PLEA_ANSWERED"
                        and rep.get("speaker_id") == aid
                        for rep in npc_replies
                    ):
                        continue
                    if self._plea_nudge_already_emitted(speaker_id, aid):
                        continue
                    npc.face_spec = {"eye": 2, "brow": 1, "mouth": 2, "accent": 1}
                    npc_replies.append(self._emit_npc_reply(
                        aid, speaker_id, ["PLEA", "KULA", "HEARTH"], "DASHED_SHELL",
                        npc.face_spec, "FLARE_PLEA_ANSWERED",
                    ))
                    plea_nudges.append(aid)

        self.core_bridge.sync_actors(self.actors)
        self.core_bridge.sync_kula_actors(self.actors)
        if outcome_tag == "TABOO_BROKEN_ZOR_HYPOCRISY_ROAST":
            self.core_bridge.seat6_audit(
                "hypocrisy_roast",
                speaker_id,
                evidence={"pin_prop": pin_prop, "glyph_seq": list(glyph_seq)},
            )
        elif outcome_tag == "HOARD_CALLOUT":
            self.core_bridge.seat6_audit(
                "hoard_callout",
                target_id or speaker_id,
                evidence={"pin_prop": pin_prop, "glyph_seq": list(glyph_seq)},
            )
        pair_trust = speaker.trust.get(target_id) if target_id else None
        event_id = self.store.record_event({
            "tick": self.tick, "speaker_id": speaker_id, "target_id": target_id or pin_prop,
            "location_tag": f"{self.biome}:{(pin_prop or 'CLEARING').upper()}",
            "speaker_state": {
                "vitality": round(speaker.vitality, 2), "thermal": round(speaker.thermal, 2),
                "season": self.season, "soft_grouped": soft_grouped, "kuramoto_r": round(self.kuramoto_r, 2),
                "fallow_locked": speaker.fallow_locked, "kula": round(self.core_bridge.kula_balance(speaker_id), 4),
                "embodied_tone": embodied_tone["tone"], "face_tone": embodied_tone["face_tone"],
                "is_flare": is_flare, "flare_witness_wildlife": flare_wildlife,
                "spooked_wildlife": spooked_wildlife, "plea_nudges": plea_nudges,
            },
            "pair_trust": pair_trust, "witness_ids": witness_ids,
            "active_motifs": [m["motif_id"] for m in self.store.list_motifs()[:3]],
            "pose_id": pose_id, "face_spec": face, "membrane_kind": membrane_kind,
            "glyph_seq": glyph_seq, "compose_ms": compose_ms, "predictive_hit": predictive_hit,
            "backspace_count": backspace_count, "outcome_tag": outcome_tag,
            "jepa_surprise": round(jepa_surprise, 3),
        })
        self.bump_rev()
        return {
            "event_id": event_id, "tick": self.tick, "outcome_tag": outcome_tag,
            "soft_grouped": soft_grouped, "comedy_highlight": comedy_highlight,
            "jepa_surprise": round(jepa_surprise, 3), "npc_replies": npc_replies,
            "state": self.snapshot(),
            "membrane_kind": membrane_kind, "pose_id": pose_id,
            "embodied_tone": embodied_tone, "is_flare": is_flare,
            "witness_ids": witness_ids,
        }

    def _resolve_social_share(self, speaker: ActorState, recipient_id: str, glyph_seq: list[str], items_used: list[str], soft_grouped: bool) -> tuple[str, bool, float, Optional[dict[str, Any]]]:
        target = self.actors[recipient_id]
        if "spoiled_food" in items_used and self.satchel.get("spoiled_food", 0) > 0:
            self._take_item("spoiled_food", 1)
            target.face_spec = {"eye": 4, "brow": 1, "mouth": 3, "accent": 5}
            speaker.trust[recipient_id] = max(0.0, speaker.trust.get(recipient_id, 0.5) - 0.08)
            rep = self._emit_npc_reply(recipient_id, speaker.actor_id, ["TOXIN", "CLOWN", "SIDE_EYE"], "ROOT_BARRIER", target.face_spec, "EWW_SPOILED_PRANK")
            return "COMEDY_SPOILED_OFFERING", True, 0.86, rep

        gift_item = next((it for it in items_used if self.satchel.get(it, 0) > 0), None)
        if not gift_item and any(g in glyph_seq for g in ("MEAL", "FISH", "SPROUT", "KULA")):
            gift_item = next((it for it in ("berry_stew", "fish", "meat", "berry", "smoked_fish") if self.satchel.get(it, 0) > 0), None)

        if gift_item:
            ok, taken_fresh = self._take_item(gift_item, 1, prefer_freshest=True)
            if ok:
                max_life = SHELF_LIFE.get(gift_item, -1)
                target.vitality = min(1.0, target.vitality + 0.30)
                if max_life > 0 and taken_fresh >= max_life:
                    speaker.trust[recipient_id] = min(1.0, speaker.trust.get(recipient_id, 0.5) + 0.24)
                    self.store.add_reciprocity_credit(speaker.actor_id, recipient_id, 2.0, self.tick)
                    target.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3}
                    rep = self._emit_npc_reply(recipient_id, speaker.actor_id, ["UMBILICAL", "KULA", "VITALITY"], "AURA_SKIN", target.face_spec, "THANKFUL_SOCIAL_STORAGE")
                    return "SHARED_FRESH_SURPLUS_SOCIAL_STORAGE", False, 0.55, rep
                if max_life > 1 and taken_fresh == 1:
                    speaker.trust[recipient_id] = min(1.0, speaker.trust.get(recipient_id, 0.5) + 0.16)
                    self.store.add_reciprocity_credit(speaker.actor_id, recipient_id, 1.25, self.tick)
                    target.face_spec = {"eye": 5, "brow": 0, "mouth": 1, "accent": 1}
                    rep = self._emit_npc_reply(recipient_id, speaker.actor_id, ["PUNCTURE", "MEAL", "SALUTE"], "AURA_SKIN", target.face_spec, "HURRY_ATE_BEFORE_SPOIL")
                    return "HURRY_SHARE_BEFORE_SPOIL", True, 0.65, rep

        target.vitality = min(1.0, target.vitality + 0.20)
        speaker.trust[recipient_id] = min(1.0, speaker.trust.get(recipient_id, 0.5) + 0.12)
        self.store.add_reciprocity_credit(speaker.actor_id, recipient_id, 0.75, self.tick)
        target.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
        rep = self._emit_npc_reply(recipient_id, speaker.actor_id, ["VITALITY", "RESONANCE"], "AURA_SKIN", target.face_spec, "GRATEFUL_REPLY")
        return "GIFT_SHARED", False, 0.30, rep

    def _resolve_barter(self, speaker: ActorState, partner_id: str, items_used: list[str], face: dict[str, int], soft_grouped: bool) -> tuple[str, bool, float, Optional[dict[str, Any]]]:
        partner = self.actors.get(partner_id, self.actors["kael"])
        offer = next((it for it in items_used if self.satchel.get(it, 0) > 0), None)
        if not offer:
            offer = next((it for it in ("dyed_cloak", "woven_tunic", "ceremonial_sash", "fur_parka", "kula_vessel", "tribal_drum", "cedar_flute", "smoked_fish", "pelt", "berry") if self.satchel.get(it, 0) > 0), None)
        if not offer:
            return "BARTER_NO_ITEM", False, 0.25, None

        transferred = self.store.transfer_crafted_good(offer, speaker.actor_id, partner.actor_id, self.tick)
        has_art_mark = bool(transferred and transferred.get("mark_custom_id"))
        if transferred and transferred.get("ecology_grade") == "POACHED":
            self.store.adjust_notoriety(speaker.actor_id, +1)
            partner.face_spec = {"eye": 4, "brow": 3, "mouth": 4, "accent": 4}
            rep = self._emit_npc_reply(
                partner.actor_id, speaker.actor_id, ["SIDE_EYE", "TOXIN", "RED_FLAG"],
                "ROOT_BARRIER", partner.face_spec, "BARTER_POACHED_STIGMA"
            )
            return "BARTER_POACHED_OUTFIT_REJECTED", True, 0.88, rep
        if offer == "berry" and face.get("brow") == 4:
            partner.face_spec = {"eye": 4, "brow": 3, "mouth": 2, "accent": 0}
            rep = self._emit_npc_reply(partner.actor_id, speaker.actor_id, ["SIDE_EYE", "BARTER", "NEGATE"], "ROOT_BARRIER", partner.face_spec, "BARTER_REJECTED")
            return "BARTER_COMEDIC_REJECT", True, 0.74, rep

        self._take_item(offer, 1, prefer_freshest=True)
        reward = "clay" if offer in ("smoked_fish", "pelt") else ("herb" if offer == "berry" else "fish")
        reward_qty = 3 if has_art_mark else 2
        self._add_item(reward, reward_qty)
        speaker.trust[partner.actor_id] = min(1.0, speaker.trust.get(partner.actor_id, 0.5) + (0.20 if has_art_mark else 0.10))
        self._award_skill(speaker.actor_id, "craft_art", 5.0 if has_art_mark else 3.0, soft_grouped)

        partner.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3 if has_art_mark else 2}
        rep = self._emit_npc_reply(
            partner.actor_id, speaker.actor_id, ["TRIBAL_PACT", "KULA", "SUMMON" if has_art_mark else "SALUTE"],
            "AURA_SKIN", partner.face_spec, "ART_BARTER_ACCEPTED" if has_art_mark else "BARTER_ACCEPTED"
        )
        return ("BARTER_ART_MARK_DEAL" if has_art_mark else "BARTER_DEAL_SEALED"), has_art_mark, (0.68 if has_art_mark else 0.38), rep

    def _resolve_craft(self, speaker: ActorState, glyph_seq: list[str], membrane_kind: str, face: dict[str, int], pin_prop: Optional[str], items_used: list[str], soft_grouped: bool) -> tuple[str, bool, float, Optional[dict[str, Any]]]:
        glyph_hints = {
            "MEAL": "berry_stew", "FISH": "smoked_fish", "MEND": "herbal_salve",
            "KULA": "kula_vessel", "RESONANCE": "tribal_drum", "BOAT": "dugout_canoe",
            "HEARTH": "biochar", "BREATH": "cedar_flute", "PHASE_BRAID": "gourd_rattle",
            "SUMMON": "shell_chimes", "SPROUT": "woven_tunic", "ENCLAVE": "fur_parka",
        }
        candidates: list[tuple[int, dict[str, Any]]] = []
        used_set = set(items_used)

        for recipe in self.recipes.values():
            if recipe["station"] and pin_prop != recipe["station"] and "HEARTH" not in glyph_seq:
                continue
            needed: dict[str, int] = {}
            for inp in recipe["inputs"]:
                needed[inp] = needed.get(inp, 0) + 1
            if not all(self.satchel.get(k, 0) >= v for k, v in needed.items()):
                continue

            req_set = set(needed.keys())
            score = 0
            if used_set:
                if used_set == req_set:
                    score += 100
                elif used_set.issubset(req_set):
                    score += 50 + len(used_set) * 10 - len(req_set)
                elif used_set & req_set:
                    score += 10
                else:
                    continue
            for g in glyph_seq:
                if glyph_hints.get(g) == recipe["id"]:
                    score += 30
            candidates.append((score, recipe))

        candidates.sort(key=lambda pair: pair[0], reverse=True)
        matched = candidates[0][1] if candidates else None
        if not matched:
            return "CRAFT_MISSING_INGREDIENTS", False, 0.35, None

        for inp in matched["inputs"]:
            self._take_item(inp, 1, prefer_freshest=False)

        is_chaotic = (
            matched["id"] == "berry_stew"
            and ("CLOWN" in glyph_seq or face.get("eye") in (4, 5) or face.get("brow") == 4)
        )
        if is_chaotic:
            self._add_item("burnt_stew", 1)
            self.store.upsert_motif(
                motif_id="motif_burnt_stew", label="Burnt Stew Incident",
                origin_tick=self.tick, glyph_sig=["MEAL", "HEARTH", "CLOWN"],
                norm_kind="INSIDE_JOKE", salience=0.95,
            )
            zor = self.actors["zor"]
            zor.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
            reply = self._emit_npc_reply("zor", speaker.actor_id, ["MEAL", "HEARTH", "CLOWN"], "AURA_SKIN", zor.face_spec, "LAUGH_BURNT_STEW")
            return "CHAOTIC_CRAFT_BURNT_STEW", True, 0.92, reply

        out_id = matched["id"]
        self._add_item(out_id, 1)
        skill_key = matched.get("skill", "craft_art")
        skill_rec = self._award_skill(speaker.actor_id, skill_key, 7.0, soft_grouped)
        skill_bonus = round(1.0 + (skill_rec["skills"][skill_key] / 200.0), 2)

        mark_id = (self.active_outfit_pattern_id if matched.get("wearable") else self.active_mark_id) if matched.get("stampable") else None
        ecology_grade = "NORMAL"
        if matched.get("wearable"):
            if matched.get("sustainable"):
                ecology_grade = "STEWARD"
            else:
                woods_mood = self.store.ensure_ecology_domain("woods")["mood"]
                ecology_grade = "POACHED" if woods_mood in ("WARY", "COLLAPSED", "SILENT") else "NORMAL"
            speaker.worn_outfit_id = out_id
            speaker.worn_outfit_pattern = mark_id

        if matched.get("stampable"):
            self.store.record_crafted_good(
                recipe_id=out_id, maker_id=speaker.actor_id, created_tick=self.tick,
                mark_custom_id=mark_id, quality=round(skill_bonus + (0.25 if mark_id else 0.0), 2),
                ecology_grade=ecology_grade, uses_left=int(matched.get("max_uses", 6)),
            )

        if membrane_kind == "DASHED_SHELL":
            lina = self.actors["lina"]
            lina.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3}
            reply = self._emit_npc_reply("lina", speaker.actor_id, ["CRAFT", "RESONANCE", "SALUTE"], "AURA_SKIN", lina.face_spec, "COOP_CRAFT_HELP")
            return f"COOP_CRAFTED_{out_id.upper()}", False, 0.50, reply

        return f"CRAFTED_{out_id.upper()}" + ("_STAMPED" if mark_id else ""), False, 0.32, None

    def _emit_npc_reply(self, speaker_id: str, target_id: str, glyph_seq: list[str], membrane_kind: str, face_spec: dict[str, int], outcome_tag: str) -> dict[str, Any]:
        ev = {
            "tick": self.tick, "speaker_id": speaker_id, "target_id": target_id,
            "location_tag": self.biome,
            "speaker_state": {"vitality": round(self.actors[speaker_id].vitality, 2), "thermal": round(self.actors[speaker_id].thermal, 2), "season": self.season},
            "witness_ids": self._witnesses_all(), "pose_id": "REACT",
            "face_spec": face_spec, "membrane_kind": membrane_kind,
            "glyph_seq": glyph_seq, "outcome_tag": outcome_tag, "jepa_surprise": 0.4,
        }
        ev["event_id"] = self.store.record_event(ev)
        return ev
