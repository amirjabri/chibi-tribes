"""The 24-glyph radical alphabet, 5-slot Holon schema and wazn operators.

Everything here is data plus validation.  No arithmetic that decides a verdict
lives in this module — that is :mod:`backend.glyphlang.physics_verifier`.

Normalisation
-------------
The design language was authored on a +/-40 valence scale.  Every glyph stores
its valence in ``[-1, 1]`` (``authored / 40``) and keeps the authored integer in
``authored`` so the mapping is auditable rather than lost.  Stock is a fraction
of vessel capacity bounded to ``[STOCK_MIN, STOCK_MAX]``.

Why the bounds are 0.05..0.98
-----------------------------
A vessel is never empty (5% residual) and never brimming (2% headroom), which
keeps the barrier away from the degenerate extremes where a projection has no
interior to push toward.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Authoring scale of the original design (valences written as +/-40).
AUTHORED_SCALE = 40.0
#: Vessel capacity bounds as fractions of total capacity.
STOCK_MIN = 0.05
STOCK_MAX = 0.98
STOCK_SPAN = STOCK_MAX - STOCK_MIN
#: Recursive depth of the fractal lattice (1x, 4x, 16x).
MAX_DEPTH = 2
#: Slots that make up one Holon term.
SLOTS: Tuple[str, ...] = ("crown", "wall", "affect", "base")


def normalise(valence: float) -> float:
    """Map a normalised valence ``[-1, 1]`` onto ``[0, 1]``."""
    return (float(valence) + 1.0) / 2.0


def normalise_stock(stock: float) -> float:
    """Map a stock fraction onto ``[0, 1]`` using the vessel bounds."""
    return (float(stock) - STOCK_MIN) / STOCK_SPAN


def clamp_stock(stock: float) -> float:
    return max(STOCK_MIN, min(STOCK_MAX, float(stock)))


@dataclass(frozen=True)
class Glyph:
    """One visual radical: a pictogram with a measured prior."""

    key: str
    pictogram: str
    label: str
    valence: float
    authored: int

    @property
    def normalised(self) -> float:
        return normalise(self.valence)

    @property
    def negative(self) -> bool:
        return self.valence < 0.0


def _g(key: str, pictogram: str, label: str, authored: int) -> Glyph:
    return Glyph(
        key=key,
        pictogram=pictogram,
        label=label,
        valence=round(authored / AUTHORED_SCALE, 6),
        authored=int(authored),
    )


#: The 24-glyph starter alphabet: 9 crowns + 5 walls + 6 affects + 4 bases.
RADICALS: Dict[str, Tuple[Glyph, ...]] = {
    "crown": (
        _g("crush_time", "\U0001F9F1\u23F3", "Time / load crush", -40),
        _g("noise_cars", "\U0001F697\U0001F50A", "Noise and spillover", -38),
        _g("storm_surge", "\u26C8\uFE0F\U0001F30A", "Storm surge", -35),
        _g("ban_lock", "\U0001F6AB\U0001F512", "Rigid ban", -35),
        _g("audit_risk", "\u26A0\uFE0F\U0001F3B2", "Audit risk", -35),
        _g("sun_rain", "\u2600\uFE0F\U0001F347", "Sun and harvest", 35),
        _g("hybrid_shield", "\U0001F319\U0001F6E1", "Quiet shield", 36),
        _g("ai_boost", "\U0001F916\u26A1", "AI co-pilot", 38),
        _g("iso_lock", "\u2705\U0001F512", "Verified QA lock", 40),
    ),
    "wall": (
        _g("spiky", "\u2734\uFE0F", "Form VIII spiky threat", -25),
        _g("smooth", "\u25EF", "Form I smooth safe cell", 20),
        _g("pulse", "\u25CE", "Form II intensive pulse", 22),
        _g("vortex", "\U0001F300", "Form V self-buffer vortex", 28),
        _g("crystal", "\u2B21", "Mif'al catalyst hexagon", 32),
    ),
    "affect": (
        _g("dizzy", "\U0001F635\u200D\U0001F4AB", "Burnout", -32),
        _g("angry", "\U0001F620", "Invaded / angry", -30),
        _g("sweating", "\U0001F630", "Strained", -25),
        _g("thriving", "\U0001F60A", "Thriving", 30),
        _g("calm", "\U0001F60C", "Protected / calm", 28),
        _g("inspired", "\U0001F929", "Synergy joy", 35),
    ),
    "base": (
        _g("cracked", "\u26A1\U0001F3DA", "Foundation scour", -30),
        _g("leak", "\U0001F4A7\u2B07", "Resource leak", -25),
        _g("fulcrum", "\u2696\uFE0F\u2728", "Balanced anchor", 26),
        _g("sponge", "\U0001F331\U0001F9FD", "Absorbing sponge", 28),
    ),
}

#: Flat lookup, convenient for the atlas and for validation.
GLYPHS: Dict[str, Glyph] = {
    glyph.key: glyph for group in RADICALS.values() for glyph in group
}

#: Every pictogram the sprite atlas must contain (asserted in P6).
ATLAS_KEYS: Tuple[str, ...] = tuple(GLYPHS)


@dataclass(frozen=True)
class WaznOperator:
    """An Arabic *wazn* form used as a conduit operator."""

    key: str
    form: str
    arabic: str
    pictogram: str
    label: str
    bonus: float
    authored: int
    pipe_op: str
    conserves: bool = True

    @property
    def normalised(self) -> float:
        return normalise(self.bonus)


#: The five conduit operators.  ``form_6`` is the only one that creates stock:
#: a catalyst converts conflict into resource, and must declare its yield.
WAZN: Dict[str, WaznOperator] = {
    "form_8": WaznOperator(
        "form_8", "VIII", "Ifta'ala", "\u2550\u2557\U0001F4A5\u2554\u2550\u2550",
        "Pinched bottleneck", round(-25 / AUTHORED_SCALE, 6), -25, "pinch",
    ),
    "form_3": WaznOperator(
        "form_3", "III", "Fa'ala", "\u2550\u2550\U0001F534\U0001F7E2\u2550\u2550\u25BA",
        "Unfiltered spillover", round(-20 / AUTHORED_SCALE, 6), -20, "raw",
    ),
    "form_5": WaznOperator(
        "form_5", "V", "Tafa''ala", "\U0001F300\U0001F331",
        "Self-buffering vortex", round(18 / AUTHORED_SCALE, 6), 18, "sieve",
    ),
    "form_10": WaznOperator(
        "form_10", "X", "Istaf'ala", "\u2561\U0001F6E1\u255E",
        "Selective sieve membrane", round(26 / AUTHORED_SCALE, 6), 26, "sieve",
    ),
    "form_6": WaznOperator(
        "form_6", "VI", "Tafa'ala", "\u21C4",
        "Mutual reciprocity + catalyst", round(34 / AUTHORED_SCALE, 6), 34,
        "reciprocity", conserves=False,
    ),
}

TRIAD_KEYS: Tuple[str, str, str] = ("A", "M", "B")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Organ(Strict):
    """One nested sub-mechanism revealed at the 4x / 16x fractal zoom."""

    icon: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=80)
    rule: str = Field(min_length=1, max_length=160)
    value: float = Field(0.0, ge=0.0, le=1.0)

    @field_validator("rule")
    @classmethod
    def _quantified(cls, value: str) -> str:
        # A 16x rule must carry a measurable threshold, not an adjective.
        if not any(ch.isdigit() for ch in value):
            raise ValueError("organ rule must contain a quantitative threshold")
        return value


class Holon(Strict):
    """One 5-slot vessel: the unit of the visual language."""

    id: str = Field(pattern="^[AMB]$")
    title: str = Field(min_length=1, max_length=120)
    color: str = Field(pattern="^#[0-9a-fA-F]{6}$")
    subject: str = Field(min_length=1, max_length=16)
    crown: str
    wall: str
    affect: str
    base: str
    stock: float = Field(0.5, ge=STOCK_MIN, le=STOCK_MAX)
    organs: List[Organ] = Field(default_factory=list, max_length=3)
    micro: List[str] = Field(default_factory=list, max_length=3)
    children: Optional["Triad"] = None
    provenance: str = Field("authored", pattern="^(authored|derived|llm)$")

    @field_validator("crown")
    @classmethod
    def _crown_known(cls, value: str) -> str:
        if value not in {g.key for g in RADICALS["crown"]}:
            raise ValueError(f"unknown crown radical {value!r}")
        return value

    @field_validator("wall")
    @classmethod
    def _wall_known(cls, value: str) -> str:
        if value not in {g.key for g in RADICALS["wall"]}:
            raise ValueError(f"unknown wall radical {value!r}")
        return value

    @field_validator("affect")
    @classmethod
    def _affect_known(cls, value: str) -> str:
        if value not in {g.key for g in RADICALS["affect"]}:
            raise ValueError(f"unknown affect radical {value!r}")
        return value

    @field_validator("base")
    @classmethod
    def _base_known(cls, value: str) -> str:
        if value not in {g.key for g in RADICALS["base"]}:
            raise ValueError(f"unknown base radical {value!r}")
        return value

    @field_validator("organs")
    @classmethod
    def _organ_count(cls, value: List[Organ]) -> List[Organ]:
        if value and len(value) != 3:
            raise ValueError("a holon has either 0 or exactly 3 organs")
        return value

    @model_validator(mode="after")
    def _leaf_shape(self) -> "Holon":
        # Leaves (depth 2) carry micro-math rules instead of organs.
        if self.children is None and not self.organs and not self.micro:
            raise ValueError("a leaf holon must carry micro rules or organs")
        return self

    # -- accessors -------------------------------------------------------
    def glyph(self, slot: str) -> Glyph:
        return GLYPHS[getattr(self, slot)]

    def valence_sum(self) -> float:
        """Mean normalised valence of the four valence-bearing slots."""
        return sum(self.glyph(slot).normalised for slot in SLOTS) / len(SLOTS)


class Triad(Strict):
    """The three-vessel unit: Party A, the Mizan bridge M, Party B."""

    wazn: str = "form_10"
    holons: Dict[str, Holon] = Field(default_factory=dict)

    @field_validator("wazn")
    @classmethod
    def _wazn_known(cls, value: str) -> str:
        if value not in WAZN:
            raise ValueError(f"unknown wazn operator {value!r}")
        return value

    @model_validator(mode="after")
    def _three_vessels(self) -> "Triad":
        if tuple(sorted(self.holons)) != tuple(sorted(TRIAD_KEYS)):
            raise ValueError("a triad must contain exactly the holons A, M and B")
        for key, holon in self.holons.items():
            if holon.id != key:
                raise ValueError(f"holon under key {key!r} declares id {holon.id!r}")
        return self

    # -- accessors -------------------------------------------------------
    @property
    def operator(self) -> WaznOperator:
        return WAZN[self.wazn]

    def stocks(self) -> Dict[str, float]:
        return {key: holon.stock for key, holon in self.holons.items()}

    def total_stock(self) -> float:
        return sum(self.stocks().values())

    def with_stocks(self, stocks: Dict[str, float]) -> "Triad":
        holons = {
            key: holon.model_copy(update={"stock": clamp_stock(stocks.get(key, holon.stock))})
            for key, holon in self.holons.items()
        }
        return self.model_copy(update={"holons": holons})


Triad.model_rebuild()
Holon.model_rebuild()


# ---------------------------------------------------------------------------
# Traversal and validation
# ---------------------------------------------------------------------------


def iter_holons(triad: Triad, depth: int = 0) -> List[Tuple[int, str, Holon]]:
    """Yield ``(depth, key, holon)`` for every vessel in the fractal lattice."""
    rows: List[Tuple[int, str, Holon]] = []
    for key in TRIAD_KEYS:
        holon = triad.holons[key]
        rows.append((depth, key, holon))
        if holon.children is not None:
            rows.extend(iter_holons(holon.children, depth + 1))
    return rows


def count_holons(triad: Triad) -> int:
    return len(iter_holons(triad))


def total_stock(triad: Triad, include_children: bool = False) -> float:
    """Sum of vessel stocks at this level, or over the whole lattice."""
    if include_children:
        return sum(holon.stock for _, _, holon in iter_holons(triad))
    return triad.total_stock()


def validate_triad(triad: Triad, depth: int = 0) -> List[str]:
    """Structural problems, as human-readable strings (empty means valid)."""
    issues: List[str] = []
    if depth > MAX_DEPTH:
        issues.append(f"depth {depth} exceeds MAX_DEPTH {MAX_DEPTH}")
    if triad.wazn not in WAZN:
        issues.append(f"unknown wazn {triad.wazn!r}")
    for key in TRIAD_KEYS:
        holon = triad.holons.get(key)
        if holon is None:
            issues.append(f"missing holon {key}")
            continue
        if not STOCK_MIN <= holon.stock <= STOCK_MAX:
            issues.append(f"{key}: stock {holon.stock} outside [{STOCK_MIN}, {STOCK_MAX}]")
        for slot in SLOTS:
            if getattr(holon, slot) not in GLYPHS:
                issues.append(f"{key}: unknown {slot} radical")
        if holon.children is not None:
            if depth >= MAX_DEPTH:
                issues.append(f"{key}: children present at max depth {depth}")
            else:
                issues.extend(
                    f"{key}/{item}" for item in validate_triad(holon.children, depth + 1)
                )
        elif not holon.micro and not holon.organs:
            issues.append(f"{key}: leaf has neither organs nor micro rules")
        if holon.organs:
            for organ in holon.organs:
                if not any(ch.isdigit() for ch in organ.rule):
                    issues.append(f"{key}: organ {organ.name!r} has no threshold")
    return issues


def triad_digest(triad: Triad) -> str:
    """Stable hash of the whole lattice, used by tests and the seal."""
    import hashlib
    import json

    payload = json.dumps(
        triad.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
