"""Tier 3 Simulation Adapter for Chibi Tribes.

Decouples the Chibi Tribes game & UI from core Tier 0/1 `shamanic_engine`.
If `shamanic_engine` is importable in the parent harness, hooks can delegate
homeostatic/Kula invariants to it; otherwise runs a clean deterministic
standalone clearing simulation (3 NPCs, satchel crafting, environmental tending,
and comedy highlight detection).
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional

from .comm_store import CommStore
from .glyph_ir import MANIFEST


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


@dataclass
class PropState:
    prop_id: str
    label: str
    emoji: str
    charges: int
    max_charges: int
    enriched: bool = False


class ChibiTribesSim:
    """Deterministic single-clearing simulation with unified Glyphlang + Crafting + Tending."""

    def __init__(self, store: Optional[CommStore] = None):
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

    def snapshot(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "satchel": dict(self.satchel),
            "actors": {k: asdict(v) for k, v in self.actors.items()},
            "props": {k: asdict(v) for k, v in self.props.items()},
            "motifs": self.store.list_motifs(),
            "custom_glyphs": self.store.list_custom_glyphs(),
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
            npc_replies.append(self._emit_npc_reply(
                "zor", speaker_id, ["KULA", "THIS_IS_FINE"], "DASHED_SHELL", zor.face_spec, "CAUGHT_NERVOUS"
            ))

        elif "GIVE" in glyph_seq and target_id in self.actors:
            target = self.actors[target_id]
            target.vitality = min(1.0, target.vitality + 0.25)
            speaker.trust[target_id] = min(1.0, speaker.trust.get(target_id, 0.5) + 0.12)
            outcome_tag = "GIFT_SHARED"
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

        pair_trust = speaker.trust.get(target_id) if target_id else None
        event_id = self.store.record_event({
            "tick": self.tick,
            "speaker_id": speaker_id,
            "target_id": target_id or pin_prop,
            "location_tag": (pin_prop or "CLEARING").upper(),
            "speaker_state": {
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
