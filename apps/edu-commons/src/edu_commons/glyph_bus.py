"""Glyphlang decree bus: typed, bounded organism interventions (pure stdlib).

Every tribal organism speaks Glyphlang: a small opcode table with a one-to-one
mapping onto the six existing Pelican director actions, so UPBGE responds to a
verified decree immediately with zero scene changes. Each decree passes a
deterministic barrier verifier (Fallow invariant, unknown-opcode rejection,
parameter clamps, Kula no-overdraft, thermal CBF) before it is appended to a
bounded 8-slot ring buffer that all organisms observe.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Mapping

from core.harness.charter import require

#: Glyphlang -> Pelican legacy action (1-to-1 onto the bounded enum).
GLYPH_TO_LEGACY_ACTION: dict[str, str] = {
    "FLOW_TAILWIND": "TAILWIND",
    "CROSSWIND_GUST": "GUST",
    "TIDE_DROP": "FISH_DROP",
    "SEAT6_DAMP": "TRICKSTER_BUMP",
    "FALLOW_HUSH": "FALLOW_BREEZE",
    "KULA_OFFER": "CHEER",
    "KULA_CIRCULATE": "FISH_DROP",
    "KINTSUGI_MEND": "CHEER",
    "PACE_CHEER": "CHEER",
}

#: Glyphlang -> world scope.
GLYPH_SCOPES: dict[str, str] = {
    "FLOW_TAILWIND": "world.wind",
    "CROSSWIND_GUST": "world.wind",
    "TIDE_DROP": "world.kula",
    "SEAT6_DAMP": "world.phase",
    "FALLOW_HUSH": "world.hush",
    "KULA_OFFER": "world.kula",
    "KULA_CIRCULATE": "world.kula",
    "KINTSUGI_MEND": "world.phase",
    "PACE_CHEER": "world.wind",
}

#: Canonical opcode order.
GLYPH_OPCODES: tuple[str, ...] = tuple(GLYPH_TO_LEGACY_ACTION)

#: Legacy -> default Glyphlang opcode (role/state refinements in helper below).
LEGACY_ACTION_TO_GLYPH: dict[str, str] = {
    "TAILWIND": "FLOW_TAILWIND",
    "GUST": "CROSSWIND_GUST",
    "FISH_DROP": "TIDE_DROP",
    "TRICKSTER_BUMP": "SEAT6_DAMP",
    "FALLOW_BREEZE": "FALLOW_HUSH",
    "CHEER": "PACE_CHEER",
}

ORGANISM_IDS = ("harbor_keeper", "tide_weaver", "seat6_trickster")
SHAMANIC_ROLES = ("STEWARD", "BROKER", "SEAT6_AUDIT", "FALLOW_GUARD")
CBF_PROOFS = ("PASS", "CLAMPED", "REJECTED")
PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "coupling": (-0.75, 0.75),
    "kula_delta": (0.0, 1.5),
    "intensity": (0.0, 1.0),
}
DEFAULT_PARAMS: dict[str, float] = {
    "coupling": 0.0,
    "kula_delta": 0.0,
    "intensity": 0.5,
}
MAX_RING = 8
THERMAL_CBF_HEAT = 0.70


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def glyph_for_legacy_action(
    action: str,
    *,
    organism_id: str = "",
    role: str = "",
    seat6_audit_active: bool = False,
) -> str:
    """Map a legacy Pelican action onto a role-sensitive Glyphlang opcode."""
    name = str(action or "").strip().upper()
    role_name = str(role or "").strip().upper()
    if name == "FALLOW_BREEZE":
        return "FALLOW_HUSH"
    if name == "TAILWIND":
        return "FLOW_TAILWIND"
    if name == "GUST":
        return "CROSSWIND_GUST"
    if name == "TRICKSTER_BUMP":
        return "SEAT6_DAMP"
    if name == "FISH_DROP":
        if role_name == "BROKER" or organism_id == "tide_weaver":
            return "KULA_CIRCULATE"
        return "TIDE_DROP"
    if name == "CHEER":
        if role_name == "SEAT6_AUDIT" or organism_id == "seat6_trickster":
            return "KINTSUGI_MEND"
        if role_name == "BROKER" or organism_id == "tide_weaver":
            return "KULA_OFFER"
        return "PACE_CHEER"
    return LEGACY_ACTION_TO_GLYPH.get(name, "PACE_CHEER")


@dataclass(frozen=True)
class GlyphDecree:
    """One typed, bounded organism intervention on the shared world bus."""

    seq: int = 0
    glyph: str = ""
    issuer: str = ""
    target: str = "player"
    scope: str = "world.wind"
    params: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_PARAMS))
    shamanic_role: str = "STEWARD"
    cbf_proof: str = "PASS"
    cbf_reason: str = ""
    legacy_action: str = ""
    issuer_pos: tuple[float, float] | None = None
    heard_by: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        raw_params = self.params if isinstance(self.params, Mapping) else {}
        result: dict[str, Any] = {
            "cbf_proof": str(self.cbf_proof),
            "cbf_reason": str(self.cbf_reason),
            "glyph": str(self.glyph),
            "issuer": str(self.issuer),
            "legacy_action": str(self.legacy_action),
            "params": {
                "coupling": round(
                    _as_float(raw_params.get("coupling", 0.0), 0.0), 4
                ),
                "intensity": round(
                    _as_float(raw_params.get("intensity", 0.5), 0.5), 4
                ),
                "kula_delta": round(
                    _as_float(raw_params.get("kula_delta", 0.0), 0.0), 4
                ),
            },
            "scope": str(self.scope),
            "seq": int(self.seq),
            "shamanic_role": str(self.shamanic_role),
            "target": str(self.target),
        }
        if self.issuer_pos is not None:
            result["issuer_pos"] = [
                round(_as_float(self.issuer_pos[0], 0.0), 4),
                round(_as_float(self.issuer_pos[1], 0.0), 4),
            ]
            result["heard_by"] = [str(oid) for oid in self.heard_by]
        elif self.heard_by:
            result["heard_by"] = [str(oid) for oid in self.heard_by]
        return result


def _kipu_values(kipu_state: Any) -> tuple[bool, float]:
    """Read ``(fallow_locked, heat)`` from a reducer, snapshot or mapping."""
    if kipu_state is None:
        return False, 0.5
    if hasattr(kipu_state, "to_cybernetic_graph_snapshot"):
        kipu_state = kipu_state.to_cybernetic_graph_snapshot()
    if isinstance(kipu_state, Mapping):
        posture = str(kipu_state.get("posture", "")).upper()
        fallow = bool(kipu_state.get("fallow_locked", False)) or posture == "FALLOW_LOCK"
        heat = _clamp(_as_float(kipu_state.get("heat", 0.5), 0.5), 0.0, 1.0)
        return fallow, heat
    posture = str(getattr(kipu_state, "posture", "")).upper()
    fallow = posture == "FALLOW_LOCK"
    if hasattr(kipu_state, "heat"):
        heat = _as_float(getattr(kipu_state, "heat"), 0.5)
    elif hasattr(kipu_state, "scalar"):
        try:
            heat = _as_float(kipu_state.scalar("heat"), 0.5)
        except Exception:
            heat = 0.5
    else:
        heat = 0.5
    return fallow, _clamp(heat, 0.0, 1.0)


def verify_glyph_decree(
    decree: GlyphDecree,
    kipu_state: Any,
    issuer_kula_balance: float,
    *,
    handoff_distance: float | None = None,
    max_handoff_radius: float = 3.5,
) -> GlyphDecree:
    """Apply the deterministic Glyphlang barrier rules to one decree."""
    require(isinstance(decree, GlyphDecree), "decree must be a GlyphDecree")
    fallow_locked, heat = _kipu_values(kipu_state)
    if fallow_locked:
        return GlyphDecree(
            seq=decree.seq,
            glyph="FALLOW_HUSH",
            issuer=decree.issuer,
            target=decree.target,
            scope=GLYPH_SCOPES["FALLOW_HUSH"],
            params={"coupling": 0.0, "kula_delta": 0.0, "intensity": 0.3},
            shamanic_role="FALLOW_GUARD",
            cbf_proof="CLAMPED",
            cbf_reason="fallow_locked forces FALLOW_HUSH",
            legacy_action=GLYPH_TO_LEGACY_ACTION["FALLOW_HUSH"],
            issuer_pos=decree.issuer_pos,
            heard_by=list(decree.heard_by),
        )

    raw_params = decree.params if isinstance(decree.params, Mapping) else {}
    coupling_raw = _as_float(raw_params.get("coupling", 0.0), 0.0)
    kula_raw = _as_float(raw_params.get("kula_delta", 0.0), 0.0)
    intensity_raw = _as_float(raw_params.get("intensity", 0.5), 0.5)

    glyph = str(decree.glyph or "")
    proof = "PASS"
    clamped = False
    reason = ""
    if glyph not in GLYPH_TO_LEGACY_ACTION:
        glyph = "PACE_CHEER"
        proof = "REJECTED"
        reason = "unknown_glyph"

    coupling = _clamp(coupling_raw, *PARAM_BOUNDS["coupling"])
    intensity = _clamp(intensity_raw, *PARAM_BOUNDS["intensity"])
    if coupling != coupling_raw or intensity != intensity_raw:
        clamped = True
        if not reason:
            reason = "parameter_clamped"

    balance = max(0.0, _as_float(issuer_kula_balance, 0.0))
    clamped_kula = max(
        0.0, min(kula_raw, balance, PARAM_BOUNDS["kula_delta"][1])
    )
    kula = clamped_kula
    if kula_raw != clamped_kula:
        clamped = True
        reason = (
            "kula_negative_clamped"
            if kula_raw < 0.0
            else "kula_overdraft_prevented"
        )

    if (
        proof != "REJECTED"
        and handoff_distance is not None
        and str(decree.target) != "world_commons"
        and kula > 0.0
        and _as_float(handoff_distance, 0.0)
        > _as_float(max_handoff_radius, 3.5)
    ):
        kula = 0.0
        clamped = True
        reason = "kula_out_of_handoff_range"

    if heat >= THERMAL_CBF_HEAT and glyph == "FLOW_TAILWIND":
        glyph = "CROSSWIND_GUST"
        clamped = True
        reason = "thermal_cbf_blocked_tailwind"

    if proof != "REJECTED" and clamped:
        proof = "CLAMPED"
    return GlyphDecree(
        seq=decree.seq,
        glyph=glyph,
        issuer=decree.issuer,
        target=decree.target,
        scope=GLYPH_SCOPES[glyph],
        params={
            "coupling": round(coupling, 4),
            "intensity": round(intensity, 4),
            "kula_delta": round(kula, 4),
        },
        shamanic_role=decree.shamanic_role,
        cbf_proof=proof,
        cbf_reason=reason,
        legacy_action=GLYPH_TO_LEGACY_ACTION[glyph],
        issuer_pos=decree.issuer_pos,
        heard_by=list(decree.heard_by),
    )


class GlyphBus:
    """Bounded ring buffer of the last ``max_len`` verified decrees."""

    def __init__(self, max_len: int = MAX_RING) -> None:
        self.max_len = max(1, int(max_len))
        self._decrees: list[GlyphDecree] = []
        self._seq = 0

    def publish(self, decree: GlyphDecree) -> GlyphDecree:
        require(isinstance(decree, GlyphDecree), "bus accepts GlyphDecree only")
        self._seq += 1
        stored = replace(decree, seq=self._seq)
        self._decrees.append(stored)
        if len(self._decrees) > self.max_len:
            del self._decrees[: -self.max_len]
        return stored

    def recent(self, n: int = 4) -> list[GlyphDecree]:
        if n <= 0:
            return []
        return list(self._decrees[-int(n):])

    def recent_dicts(self, n: int = 4) -> list[dict[str, Any]]:
        return [decree.to_dict() for decree in self.recent(n)]

    def last_peer_decree(self, exclude_issuer: str) -> GlyphDecree | None:
        for decree in reversed(self._decrees):
            if decree.issuer != exclude_issuer:
                return decree
        return None

    def reset(self) -> None:
        self._decrees.clear()
        self._seq = 0

    def __len__(self) -> int:
        return len(self._decrees)


__all__ = [
    "CBF_PROOFS",
    "DEFAULT_PARAMS",
    "GLYPH_OPCODES",
    "GLYPH_SCOPES",
    "GLYPH_TO_LEGACY_ACTION",
    "GlyphBus",
    "GlyphDecree",
    "LEGACY_ACTION_TO_GLYPH",
    "MAX_RING",
    "ORGANISM_IDS",
    "PARAM_BOUNDS",
    "SHAMANIC_ROLES",
    "glyph_for_legacy_action",
    "verify_glyph_decree",
]
