"""Tier 3 Simulation Adapter for Chibi Tribes.

Decouples the Chibi Tribes game & UI from core Tier 0/1 `shamanic_engine`.
If `shamanic_engine` is importable in the parent harness, hooks can delegate
homeostatic/Kula invariants to it; otherwise runs a clean deterministic
standalone clearing simulation (3 NPCs, satchel crafting, environmental tending,
and comedy highlight detection).
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Mapping, Optional

from .comm_store import CommStore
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


def _clamp01(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    if not math.isfinite(number):
        number = float(default)
    return max(0.0, min(1.0, number))


def _ensure_local_core_paths() -> None:
    root = Path(__file__).resolve().parents[2]
    for candidate in (root, root / "apps" / "edu-commons" / "src"):
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.append(str(candidate))


class _FallbackFallowThresholds:
    """Standalone copy of the core FALLOW hysteresis defaults."""

    enter_reserves = 0.30
    enter_heat = 0.75
    release_reserves = 0.72
    release_heat = 0.35


class _StandaloneKulaLedger:
    """Deterministic local Kula ledger used only when edu_commons is absent."""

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
        actual = round(max(0.0, min(float(amount), self.balances[sender])), 4)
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
    _ensure_local_core_paths()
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


@dataclass
class ActorState:
    actor_id: str
    name: str
    role: str
    x: float
    y: float
    vitality: float = 0.80
    thermal: float = 0.25
    kula: float = 1.0
    pose_id: str = "IDLE"
    face_spec: dict[str, int] = field(
        default_factory=lambda: {"eye": 0, "brow": 0, "mouth": 0, "accent": 0}
    )
    trust: dict[str, float] = field(default_factory=dict)
    fallow_locked: bool = False


@dataclass
class PropState:
    prop_id: str
    label: str
    emoji: str
    charges: int
    max_charges: int
    enriched: bool = False


class CoreEngineBridge:
    """Tier 3 seam to optional local core FALLOW/KIPU/KULA/Seat-6 systems."""

    def __init__(
        self,
        actors: Optional[Mapping[str, ActorState]] = None,
        *,
        prefer_core: bool = True,
    ) -> None:
        self.actors: dict[str, ActorState] = dict(actors or {})
        self._symbols = _load_core_symbols(prefer_core)
        self.components = list(self._symbols.get("components") or [])
        self.backend = str(self._symbols.get("backend") or "standalone")
        self.uses_core = bool(self.components)
        self.thresholds = self._resolve_thresholds()
        self.fallow_locked: dict[str, bool] = {
            actor_id: False for actor_id in self.actors
        }
        self.kula_ledger = self._build_kula_ledger()
        self.kipu_reducers = self._build_kipu_reducers()
        self.glyph_bus = self._build_glyph_bus()
        self.vitals: dict[str, dict[str, Any]] = {}
        self.last_kula_transfer: Optional[dict[str, Any]] = None
        self.last_seat6_decree: Optional[dict[str, Any]] = None
        self.seat6_punctures = 0
        if self.actors:
            self.attach_actors(self.actors)

    def _resolve_thresholds(self) -> Any:
        hearth_cls = self._symbols.get("HearthConfig")
        if hearth_cls is not None:
            try:
                return hearth_cls().thresholds
            except Exception:
                pass
        fallow_cls = self._symbols.get("FallowThresholds")
        if fallow_cls is not None:
            try:
                return fallow_cls()
            except Exception:
                pass
        return _FallbackFallowThresholds()

    def _kula_balances(self) -> dict[str, float]:
        balances = {actor: 0.0 for actor in CORE_KULA_ACTORS}
        if self.actors:
            for actor_id, actor in self.actors.items():
                core_name = CHIBI_TO_CORE_KULA.get(actor_id)
                if core_name:
                    balances[core_name] = round(max(0.0, float(actor.kula)), 4)
        else:
            for actor in ("player", "harbor_keeper", "tide_weaver", "seat6_trickster"):
                balances[actor] = 3.0
        circulating_total = sum(balances.values())
        if circulating_total > TOTAL_KULA:
            scale = TOTAL_KULA / circulating_total
            for actor in balances:
                if actor != KULA_WORLD_COMMONS:
                    balances[actor] = round(balances[actor] * scale, 4)
            balances[KULA_WORLD_COMMONS] = 0.0
        else:
            balances[KULA_WORLD_COMMONS] = round(
                TOTAL_KULA - sum(balances.values()), 4
            )
        return balances

    def _build_kula_ledger(self) -> Any:
        balances = self._kula_balances()
        ledger_cls = self._symbols.get("KulaLedger")
        if ledger_cls is not None:
            try:
                return ledger_cls(balances=balances)
            except Exception:
                pass
        return _StandaloneKulaLedger(balances=balances)

    def _build_kipu_reducers(self) -> dict[str, Any]:
        reducer_cls = self._symbols.get("EduKipuReducer")
        if reducer_cls is None or not self.actors:
            return {}
        reducers: dict[str, Any] = {}
        for actor_id, actor in self.actors.items():
            try:
                reducers[actor_id] = reducer_cls(
                    initial_nodes={
                        "desk": 0.5,
                        "thermal_core": _clamp01(actor.thermal),
                        "solar_plant": _clamp01(actor.vitality),
                        "lora_radio": _clamp01(actor.thermal),
                        "memory_jar": _clamp01(actor.vitality),
                    }
                )
            except Exception:
                return {}
        return reducers

    def _build_glyph_bus(self) -> Any:
        bus_cls = self._symbols.get("GlyphBus")
        if bus_cls is None:
            return None
        try:
            return bus_cls()
        except Exception:
            return None

    def attach_actors(self, actors: Mapping[str, ActorState]) -> None:
        self.actors = dict(actors)
        self.fallow_locked = {
            actor_id: bool(self.fallow_locked.get(actor_id, False))
            for actor_id in self.actors
        }
        if not self.vitals:
            self.vitals = {}
        for actor in self.actors.values():
            self.sync_actor(actor)
        self.sync_kula_to_actors()

    def sync_actor(self, actor: ActorState) -> dict[str, Any]:
        """Reconcile one actor's vitals/FALLOW state with the core bridge."""
        actor_id = actor.actor_id
        reserves = _clamp01(actor.vitality)
        heat = _clamp01(actor.thermal)
        posture = "NOMINAL"
        if actor_id in self.kipu_reducers:
            reducer = self.kipu_reducers[actor_id]
            reducer.nodes["solar_plant"] = reserves
            reducer.nodes["memory_jar"] = reserves
            reducer.nodes["thermal_core"] = heat
            reducer.nodes["lora_radio"] = heat
            event_cls = self._symbols.get("EduEvent")
            if event_cls is not None:
                try:
                    outcome = reducer.apply(
                        event_cls(
                            kind="idle",
                            magnitude=0.0,
                            peer_count=max(1, len(self.actors)),
                        )
                    )
                    posture = str(outcome.posture)
                    reserves = _clamp01(outcome.reserves)
                    heat = _clamp01(outcome.heat)
                except Exception:
                    posture = str(getattr(reducer, "posture", "NOMINAL"))
            else:
                posture = str(getattr(reducer, "posture", "NOMINAL"))
            locked = posture == "FALLOW_LOCK"
        else:
            thresholds = self.thresholds
            locked = bool(self.fallow_locked.get(actor_id, False))
            if locked:
                if (
                    reserves >= float(thresholds.release_reserves)
                    and heat <= float(thresholds.release_heat)
                ):
                    locked = False
            elif (
                reserves <= float(thresholds.enter_reserves)
                or heat >= float(thresholds.enter_heat)
            ):
                locked = True
            posture = "FALLOW_LOCK" if locked else "NOMINAL"
        self.fallow_locked[actor_id] = locked
        actor.fallow_locked = locked
        self.vitals[actor_id] = {
            "heat": round(heat, 4),
            "posture": posture,
            "reserves": round(reserves, 4),
        }
        return dict(self.vitals[actor_id])

    def set_actor_vitals(
        self,
        actor_id: str,
        *,
        vitality: Optional[float] = None,
        thermal: Optional[float] = None,
    ) -> dict[str, Any]:
        actor = self.actors.get(actor_id)
        if actor is None:
            raise KeyError("unknown actor %r" % (actor_id,))
        if vitality is not None:
            actor.vitality = _clamp01(vitality)
        if thermal is not None:
            actor.thermal = _clamp01(thermal)
        return self.sync_actor(actor)

    def sync_kula_to_actors(self) -> None:
        balances = getattr(self.kula_ledger, "balances", {})
        for actor_id, actor in self.actors.items():
            core_name = CHIBI_TO_CORE_KULA.get(actor_id)
            if core_name and core_name in balances:
                actor.kula = round(float(balances[core_name]), 4)

    def transfer_kula(
        self, sender_id: str, target_id: str, amount: float = 0.5
    ) -> float:
        sender_core = CHIBI_TO_CORE_KULA.get(sender_id) or (
            sender_id if sender_id in CORE_KULA_ACTORS else None
        )
        target_core = CHIBI_TO_CORE_KULA.get(target_id) or (
            target_id if target_id in CORE_KULA_ACTORS else None
        )
        if sender_core is None or target_core is None:
            return 0.0
        try:
            actual = float(
                self.kula_ledger.transfer(sender_core, target_core, float(amount))
            )
        except Exception:
            return 0.0
        demurrage: list[dict[str, Any]] = []
        apply_demurrage = getattr(self.kula_ledger, "apply_demurrage", None)
        if callable(apply_demurrage):
            try:
                demurrage = list(apply_demurrage())
            except Exception:
                demurrage = []
        self.sync_kula_to_actors()
        self.last_kula_transfer = {
            "amount": round(actual, 4),
            "core_from": sender_core,
            "core_to": target_core,
            "demurrage_events": len(demurrage),
            "from": sender_id,
            "to": target_id,
        }
        return actual

    def kula_total(self) -> float:
        total_fn = getattr(self.kula_ledger, "total", None)
        if callable(total_fn):
            try:
                return round(float(total_fn()), 4)
            except Exception:
                pass
        return round(
            sum(float(value) for value in self.kula_ledger.balances.values()), 4
        )

    def kula_snapshot(self) -> dict[str, Any]:
        snapshot_fn = getattr(self.kula_ledger, "snapshot", None)
        if callable(snapshot_fn):
            try:
                return dict(snapshot_fn())
            except Exception:
                pass
        return {
            "balances": {
                actor: round(float(value), 4)
                for actor, value in self.kula_ledger.balances.items()
            },
            "total": self.kula_total(),
        }

    def seat6_puncture(
        self,
        subject_id: str = "zor",
        *,
        cause: str = "hoard_callout",
        witness_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run the Seat-6 trickster puncture hook through core GlyphBus if present."""
        subject = self.actors.get(subject_id)
        core_target = CHIBI_TO_CORE_KULA.get(subject_id, "player")
        params = {"coupling": -0.65, "intensity": 0.85, "kula_delta": 0.0}
        scope = str(
            (self._symbols.get("GLYPH_SCOPES") or {}).get(
                "SEAT6_DAMP", "world.phase"
            )
        )
        decree_dict: Optional[dict[str, Any]] = None
        decree_cls = self._symbols.get("GlyphDecree")
        verify = self._symbols.get("verify_glyph_decree")
        if decree_cls is not None and verify is not None and self.glyph_bus is not None:
            try:
                raw = decree_cls(
                    seq=0,
                    glyph="SEAT6_DAMP",
                    issuer="seat6_trickster",
                    target=core_target,
                    scope=scope,
                    params=dict(params),
                    shamanic_role="SEAT6_AUDIT",
                    cbf_proof="PASS",
                    cbf_reason="",
                    legacy_action="TRICKSTER_BUMP",
                )
                kipu_state = {
                    "fallow_locked": bool(subject.fallow_locked)
                    if subject is not None
                    else False,
                    "heat": float(subject.thermal) if subject is not None else 0.0,
                    "posture": (
                        "FALLOW_LOCK" if subject and subject.fallow_locked else "NOMINAL"
                    ),
                    "reserves": float(subject.vitality)
                    if subject is not None
                    else 0.0,
                }
                issuer_balance = float(
                    self.kula_ledger.balances.get("seat6_trickster", 0.0)
                )
                verified = verify(raw, kipu_state, issuer_balance)
                stored = self.glyph_bus.publish(verified)
                to_dict = getattr(stored, "to_dict", None)
                decree_dict = (
                    dict(to_dict()) if callable(to_dict) else dict(verified.to_dict())
                )
            except Exception:
                decree_dict = None
        if decree_dict is None:
            decree_dict = {
                "cbf_proof": "PASS",
                "cbf_reason": "",
                "glyph": "SEAT6_DAMP",
                "issuer": "seat6_trickster",
                "legacy_action": "TRICKSTER_BUMP",
                "params": dict(params),
                "scope": scope,
                "seq": self.seat6_punctures + 1,
                "shamanic_role": "SEAT6_AUDIT",
                "target": core_target,
            }
        self.seat6_punctures += 1
        self.last_seat6_decree = dict(decree_dict)
        if subject is not None:
            subject.thermal = _clamp01(subject.thermal + 0.05)
            self.sync_actor(subject)
        return dict(decree_dict)

    def snapshot(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "components": sorted(set(self.components)),
            "fallow_locked": {
                actor_id: bool(self.fallow_locked.get(actor_id, False))
                for actor_id in sorted(self.actors)
            },
            "kula": self.kula_snapshot(),
            "kula_total": self.kula_total(),
            "last_kula_transfer": (
                dict(self.last_kula_transfer)
                if isinstance(self.last_kula_transfer, dict)
                else None
            ),
            "last_seat6_decree": (
                dict(self.last_seat6_decree)
                if isinstance(self.last_seat6_decree, dict)
                else None
            ),
            "seat6_punctures": int(self.seat6_punctures),
            "uses_core": bool(self.uses_core),
            "vitals": {
                actor_id: dict(values)
                for actor_id, values in sorted(self.vitals.items())
            },
        }


class ChibiTribesSim:
    """Deterministic single-clearing simulation with unified Glyphlang + Crafting + Tending."""

    def __init__(
        self,
        store: Optional[CommStore] = None,
        *,
        core_bridge: Optional[CoreEngineBridge] = None,
        enable_core: bool = True,
    ):
        self.store = store or CommStore(":memory:")
        self.tick = 0
        self.satchel: dict[str, int] = {"berry": 2, "herb": 1, "water": 2, "wood": 1, "clay": 1}
        self.actors: dict[str, ActorState] = {
            "mira": ActorState("mira", "Mira", "Shaman", 0.34, 0.56, vitality=0.78, thermal=0.30, kula=2,
                               trust={"kael": 0.65, "zor": 0.40, "lina": 0.80}),
            "kael": ActorState("kael", "Kael", "Guardian", 0.66, 0.48, vitality=0.70, thermal=0.62, kula=1,
                               trust={"mira": 0.65, "zor": 0.35, "lina": 0.70}),
            "zor": ActorState("zor", "Zor", "Trickster", 0.76, 0.68, vitality=0.85, thermal=0.35, kula=3,
                              trust={"mira": 0.40, "kael": 0.35, "lina": 0.50}),
            "lina": ActorState("lina", "Lina", "Forager", 0.22, 0.72, vitality=0.45, thermal=0.22, kula=1,
                               trust={"mira": 0.80, "kael": 0.70, "zor": 0.50}),
        }
        self.props: dict[str, PropState] = {
            "berry_bush": PropState("berry_bush", "Berry Bush", "🍓", charges=2, max_charges=3),
            "herb_patch": PropState("herb_patch", "Herb Patch", "🌿", charges=2, max_charges=3),
            "stream": PropState("stream", "Stream", "💧", charges=99, max_charges=99),
            "campfire": PropState("campfire", "Campfire", "🔥", charges=5, max_charges=5),
            "woodpile": PropState("woodpile", "Woodpile", "🪵", charges=3, max_charges=4),
            "clay_bank": PropState("clay_bank", "Clay Bank", "🧱", charges=2, max_charges=3),
            "tent": PropState("tent", "Tent", "⛺", charges=99, max_charges=99),
        }
        self.recipes = {r["id"]: r for r in MANIFEST["recipes"]}
        self.core_bridge = core_bridge or CoreEngineBridge(
            self.actors, prefer_core=enable_core
        )
        if core_bridge is not None:
            self.core_bridge.attach_actors(self.actors)

    def set_actor_vitals(
        self,
        actor_id: str,
        *,
        vitality: Optional[float] = None,
        thermal: Optional[float] = None,
    ) -> dict[str, Any]:
        """Update actor vitals and run them through the core FALLOW bridge."""
        return self.core_bridge.set_actor_vitals(
            actor_id, vitality=vitality, thermal=thermal
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "satchel": dict(self.satchel),
            "actors": {k: asdict(v) for k, v in self.actors.items()},
            "props": {k: asdict(v) for k, v in self.props.items()},
            "motifs": self.store.list_motifs(),
            "custom_glyphs": self.store.list_custom_glyphs(),
            "core_engine": self.core_bridge.snapshot(),
        }

    def _witnesses_all(self) -> list[str]:
        return list(self.actors.keys())

    def handle_utterance(
        self,
        speaker_id: str,
        glyph_seq: list[str],
        membrane_kind: str = "AURA_SKIN",
        face_spec: Optional[dict[str, int]] = None,
        pose_id: str = "GESTURE",
        target_id: Optional[str] = None,
        pin_prop: Optional[str] = None,
        items_used: Optional[list[str]] = None,
        compose_ms: int = 0,
        predictive_hit: bool = False,
        backspace_count: int = 0,
    ) -> dict[str, Any]:
        """Process a unified Glyphlang + Environment + Crafting turn deterministically."""
        self.tick += 1
        speaker = self.actors[speaker_id]
        face = face_spec or dict(speaker.face_spec)
        speaker.face_spec = dict(face)
        speaker.pose_id = pose_id

        items_used = list(items_used or [])
        outcome_tag = "SPOKE"
        comedy_highlight = False
        jepa_surprise = 0.15
        npc_replies: list[dict[str, Any]] = []

        # 1. Environmental Tending & Gathering
        if "TAKE" in glyph_seq and pin_prop in self.props:
            prop = self.props[pin_prop]
            if pin_prop == "stream":
                self.satchel["water"] = self.satchel.get("water", 0) + 1
                outcome_tag = "GATHERED_WATER"
            elif prop.charges > 0:
                prop.charges -= 1
                item_map = {"berry_bush": "berry", "herb_patch": "herb", "woodpile": "wood", "clay_bank": "clay"}
                gained = item_map.get(pin_prop)
                if gained:
                    qty = 2 if prop.enriched else 1
                    self.satchel[gained] = self.satchel.get(gained, 0) + qty
                    outcome_tag = f"HARVESTED_{gained.upper()}"
            else:
                outcome_tag = "PROP_DEPLETED"
                jepa_surprise = 0.45

        elif ("GIVE" in glyph_seq or "FLOW" in glyph_seq) and pin_prop in ("berry_bush", "herb_patch"):
            prop = self.props[pin_prop]
            if "biochar" in items_used and self.satchel.get("biochar", 0) > 0:
                self.satchel["biochar"] -= 1
                prop.enriched = True
                prop.charges = min(prop.max_charges + 1, prop.charges + 3)
                outcome_tag = "TERRA_PRETA_SUPER_BLOOM"
                jepa_surprise = 0.65
            elif self.satchel.get("water", 0) > 0:
                self.satchel["water"] -= 1
                prop.charges = min(prop.max_charges, prop.charges + 2)
                outcome_tag = "TENDED_BLOOM"

        # 2. Unified Crafting (Solo, Co-op via < >, or Chaotic Blunder)
        elif "CRAFT" in glyph_seq:
            outcome_tag, comedy_highlight, jepa_surprise, craft_reply = self._resolve_craft(
                speaker, glyph_seq, membrane_kind, face, pin_prop, items_used
            )
            if craft_reply:
                npc_replies.append(craft_reply)

        # 3. Social Kula / Care / Accusation Beats
        elif "RED_FLAG" in glyph_seq or "SUS" in glyph_seq:
            outcome_tag = "HOARD_CALLOUT"
            comedy_highlight = True
            jepa_surprise = 0.78
            zor = self.actors["zor"]
            zor.face_spec = {"eye": 5, "brow": 1, "mouth": 4, "accent": 1}
            zor.pose_id = "JUMP_BACK"
            self.core_bridge.seat6_puncture(
                target_id or "zor",
                cause="hoard_callout",
                witness_id=speaker_id,
            )
            npc_replies.append(self._emit_npc_reply(
                "zor", speaker_id, ["KULA", "THIS_IS_FINE"], "DASHED_SHELL", zor.face_spec, "CAUGHT_NERVOUS"
            ))

        elif "GIVE" in glyph_seq and target_id in self.actors:
            target = self.actors[target_id]
            target.vitality = min(1.0, target.vitality + 0.25)
            speaker.trust[target_id] = min(1.0, speaker.trust.get(target_id, 0.5) + 0.12)
            outcome_tag = "GIFT_SHARED"
            self.core_bridge.transfer_kula(speaker_id, target_id, 0.5)
            target.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 2}
            npc_replies.append(self._emit_npc_reply(
                target_id, speaker_id, ["VITALITY", "RESONANCE"], "AURA_SKIN", target.face_spec, "GRATEFUL_REPLY"
            ))

        elif "FALLOW" in glyph_seq and membrane_kind == "ROOT_BARRIER":
            speaker.vitality = min(1.0, speaker.vitality + 0.30)
            speaker.thermal = max(0.1, speaker.thermal - 0.35)
            outcome_tag = "FALLOW_RECOVERY"

        # Detect channel dissonance comedy (e.g., THIS_IS_FINE while overheated)
        if "THIS_IS_FINE" in glyph_seq and speaker.thermal >= 0.75:
            comedy_highlight = True
            jepa_surprise = max(jepa_surprise, 0.82)

        self.core_bridge.sync_actor(speaker)
        if target_id in self.actors and target_id != speaker_id:
            self.core_bridge.sync_actor(self.actors[target_id])
        self.core_bridge.sync_kula_to_actors()

        pair_trust = speaker.trust.get(target_id) if target_id else None
        event_id = self.store.record_event({
            "tick": self.tick,
            "speaker_id": speaker_id,
            "target_id": target_id or pin_prop,
            "location_tag": (pin_prop or "CLEARING").upper(),
            "speaker_state": {
                "fallow_locked": bool(speaker.fallow_locked),
                "vitality": round(speaker.vitality, 2),
                "thermal": round(speaker.thermal, 2),
                "kula": speaker.kula,
            },
            "pair_trust": pair_trust,
            "witness_ids": self._witnesses_all(),
            "active_motifs": [m["motif_id"] for m in self.store.list_motifs()[:3]],
            "pose_id": pose_id,
            "face_spec": face,
            "membrane_kind": membrane_kind,
            "glyph_seq": glyph_seq,
            "compose_ms": compose_ms,
            "predictive_hit": predictive_hit,
            "backspace_count": backspace_count,
            "outcome_tag": outcome_tag,
            "jepa_surprise": round(jepa_surprise, 3),
        })

        return {
            "event_id": event_id,
            "tick": self.tick,
            "outcome_tag": outcome_tag,
            "comedy_highlight": comedy_highlight,
            "jepa_surprise": round(jepa_surprise, 3),
            "npc_replies": npc_replies,
            "state": self.snapshot(),
        }

    def _resolve_craft(
        self,
        speaker: ActorState,
        glyph_seq: list[str],
        membrane_kind: str,
        face: dict[str, int],
        pin_prop: Optional[str],
        items_used: list[str],
    ) -> tuple[str, bool, float, Optional[dict[str, Any]]]:
        matched = None
        for recipe in self.recipes.values():
            if recipe["station"] and pin_prop != recipe["station"] and "HEARTH" not in glyph_seq:
                continue
            if all(self.satchel.get(inp, 0) > 0 for inp in recipe["inputs"]):
                if not items_used or any(i in recipe["inputs"] for i in items_used):
                    matched = recipe
                    break

        if not matched:
            return "CRAFT_MISSING_INGREDIENTS", False, 0.35, None

        for inp in matched["inputs"]:
            self.satchel[inp] -= 1

        # Chaotic Craft trigger: Berry Stew while Melting/Shock/Smug or with CLOWN
        is_chaotic = (
            matched["id"] == "berry_stew"
            and ("CLOWN" in glyph_seq or face.get("eye") in (4, 5) or face.get("brow") == 4)
        )
        if is_chaotic:
            self.satchel["burnt_stew"] = self.satchel.get("burnt_stew", 0) + 1
            self.store.upsert_motif(
                motif_id="motif_burnt_stew",
                label="Burnt Stew Incident",
                origin_tick=self.tick,
                glyph_sig=["MEAL", "HEARTH", "CLOWN"],
                norm_kind="INSIDE_JOKE",
                salience=0.95,
            )
            zor = self.actors["zor"]
            zor.face_spec = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
            reply = self._emit_npc_reply(
                "zor", speaker.actor_id, ["MEAL", "HEARTH", "CLOWN"], "AURA_SKIN", zor.face_spec, "LAUGH_BURNT_STEW"
            )
            return "CHAOTIC_CRAFT_BURNT_STEW", True, 0.92, reply

        out_id = matched["id"]
        self.satchel[out_id] = self.satchel.get(out_id, 0) + 1
        if membrane_kind == "DASHED_SHELL":
            lina = self.actors["lina"]
            lina.face_spec = {"eye": 1, "brow": 0, "mouth": 1, "accent": 3}
            reply = self._emit_npc_reply(
                "lina", speaker.actor_id, ["CRAFT", "RESONANCE", "SALUTE"], "AURA_SKIN", lina.face_spec, "COOP_CRAFT_HELP"
            )
            return f"COOP_CRAFTED_{out_id.upper()}", False, 0.50, reply

        return f"CRAFTED_{out_id.upper()}", False, 0.30, None

    def _emit_npc_reply(
        self,
        speaker_id: str,
        target_id: str,
        glyph_seq: list[str],
        membrane_kind: str,
        face_spec: dict[str, int],
        outcome_tag: str,
    ) -> dict[str, Any]:
        ev = {
            "tick": self.tick,
            "speaker_id": speaker_id,
            "target_id": target_id,
            "location_tag": "CLEARING",
            "speaker_state": {
                "vitality": round(self.actors[speaker_id].vitality, 2),
                "thermal": round(self.actors[speaker_id].thermal, 2),
            },
            "witness_ids": self._witnesses_all(),
            "pose_id": "REACT",
            "face_spec": face_spec,
            "membrane_kind": membrane_kind,
            "glyph_seq": glyph_seq,
            "outcome_tag": outcome_tag,
            "jepa_surprise": 0.4,
        }
        ev["event_id"] = self.store.record_event(ev)
        return ev
