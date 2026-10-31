"""Three authored recursive scenarios and the lattice builder.

Provenance discipline
---------------------
Depth 0 and depth 1 are **authored**: a human chose the slots, the stock level
and the three quantitative organ rules.  Depth 2 is **derived** by the documented
rule in :func:`derive_leaves`, which reuses the parent's organ rules verbatim as
``micro`` thresholds and inherits the parent's slot radicals.  No depth-2 number
is invented — fabrication dressed as physics is the failure mode this project
exists to avoid.

The zoom story maps directly onto the data:

* ``1x``  three vessels (A, M, B)
* ``4x``  each vessel's three organs (authored, quantitative)
* ``16x`` each organ's rule string (authored, the actual threshold)
* ``2x deeper`` the child triad, for the recursive demonstration
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from .radical_grammar import (
    MAX_DEPTH,
    STOCK_MAX,
    STOCK_MIN,
    Holon,
    Organ,
    Triad,
    clamp_stock,
)

TRIAD_KEYS: Tuple[str, str, str] = ("A", "M", "B")

#: Highest-valence crown; the derived mediator inherits it.
_RESOLUTION_CROWN = "iso_lock"


def _organ(spec: str) -> Organ:
    """``"icon|name|rule|value"`` -> :class:`Organ`."""
    parts = spec.split("|")
    if len(parts) != 4:
        raise ValueError(f"organ spec must have 4 fields: {spec!r}")
    icon, name, rule, value = parts
    return Organ(icon=icon.strip(), name=name.strip(), rule=rule.strip(), value=float(value))


def H(
    key: str,
    title: str,
    color: str,
    subject: str,
    slots: str,
    stock: float,
    organs: Sequence[str] = (),
    children: Optional[dict] = None,
    micro: Sequence[str] = (),
    provenance: str = "authored",
) -> dict:
    """Build one holon spec.  ``slots`` = ``"crown wall affect base"``."""
    crown, wall, affect, base = slots.split()
    return {
        "id": key,
        "title": title,
        "color": color,
        "subject": subject,
        "crown": crown,
        "wall": wall,
        "affect": affect,
        "base": base,
        "stock": clamp_stock(stock),
        "organs": [_organ(item) for item in organs],
        "micro": list(micro),
        "children": children,
        "provenance": provenance,
    }


def T(wazn: str, A: dict, M: dict, B: dict) -> dict:
    return {"wazn": wazn, "A": A, "M": M, "B": B}


SCENARIO_SPECS: Dict[str, dict] = {}

# ---------------------------------------------------------------------------
# Scenario 1 - neighbourhood: food forest and guest suite vs. quiet
# ---------------------------------------------------------------------------
SCENARIO_SPECS["neighborhood"] = dict(
    title="Backyard food forest and guest suite vs. neighbour quiet",
    triad=T(
        "form_8",
        A=H(
            "A", "Host homestead", "#f59e0b", "\U0001F3E1\U0001F331",
            "ban_lock spiky sweating leak", 0.32,
            ["\U0001F333|Fig and elderberry canopy|5 ft fence setback|0.84",
             "\U0001F9FD|Biochar rain trench|450 L/hr infiltration|0.90",
             "\U0001F511|Guest suite|1 driveway car maximum|0.88"],
            T("form_5",
              A=H("A", "Canopy geometry", "#f59e0b", "\U0001F333\U0001F4D0",
                   "ban_lock pulse sweating sponge", 0.41,
                   ["\U0001F4CF|Setback rule|canopy edge 5 ft from fence|0.86",
                    "\u2600\uFE0F|Solar access|neighbour keeps 4 hrs sun|0.78",
                    "\U0001F343|Fruit drop|catch basket 1.2 m wide|0.72"]),
              M=H("M", "Stepped canopy accord", "#10b981", "\u2702\uFE0F\U0001F333",
                   "sun_rain smooth calm fulcrum", 0.74,
                   ["\U0001F4C9|Step-back profile|3 tiers, 2 ft each|0.88",
                    "\U0001F381|Shared harvest|8 kg fruit per season|0.80",
                    "\U0001F6E0|Pruning cadence|every 90 days|0.82"]),
              B=H("B", "Neighbour light and litter", "#38bdf8", "\U0001F6CC\U0001F343",
                   "noise_cars smooth calm fulcrum", 0.69,
                   ["\U0001F343|Leaf capture|gutter mesh 6 mm|0.76",
                    "\U0001F4AA|Shade relief|under 25% fence shade|0.74",
                    "\U0001F91D|Notice window|14 days before work|0.79"])),
        ),
        M=H(
            "M", "Mizan mediator", "#10b981", "\u2699\uFE0F\U0001F91D",
            "hybrid_shield crystal calm fulcrum", 0.78,
            ["\U0001F507|Decibel sieve|under 55 dB after 22:00|0.95",
             "\U0001F17F|Driveway gate|0 street overflow|0.92",
             "\U0001F347|Shared harvest|1 basket per month|0.89"],
            T("form_10",
              A=H("A", "Acoustic membrane", "#10b981", "\U0001F507\U0001F4CA",
                   "hybrid_shield pulse calm sponge", 0.77,
                   ["\U0001F4CA|Quiet hours|22:00 until 07:00|0.93",
                    "\U0001F50A|Measured level|peak under 55 dB(A)|0.90",
                    "\U0001F4F2|Escalation path|reply within 30 min|0.85"]),
              M=H("M", "Written charter", "#10b981", "\U0001F4DC\u270D\uFE0F",
                   "iso_lock crystal inspired fulcrum", 0.83,
                   ["\U0001F4C4|Clause count|6 signed clauses|0.88",
                    "\U0001F501|Review cycle|every 90 days|0.91",
                    "\U0001F9FE|Receipts|1 shared log file|0.80"]),
              B=H("B", "Parking envelope", "#10b981", "\U0001F697\U0001F510",
                   "hybrid_shield smooth calm sponge", 0.75,
                   ["\U0001F697|Guest vehicles|1 at any time|0.94",
                    "\U0001F6E3|Street impact|0 curb hours used|0.90",
                    "\U0001F4F8|Arrival notice|1 h before arrival|0.72"])),
        ),
        B=H(
            "B", "Neighbour sanctuary", "#38bdf8", "\U0001F3D8\U0001F6CC",
            "noise_cars spiky angry cracked", 0.28,
            ["\U0001F6CC|Quiet bedroom|0 night awakenings|0.94",
             "\U0001F6E3|Clear curb|2 resident spaces open|0.90",
             "\U0001F9F1|Dry basement|0 storm seepage|0.92"],
            T("form_5",
              A=H("A", "Night noise exposure", "#38bdf8", "\U0001F319\U0001F50A",
                   "noise_cars pulse angry cracked", 0.36,
                   ["\U0001F634|Sleep continuity|under 2 wakes per night|0.90",
                    "\U0001F50A|Window level|under 45 dB indoors|0.86",
                    "\U0001F4C5|Late arrivals|0 after 23:00|0.88"]),
              M=H("M", "Buffer planting", "#10b981", "\U0001F33F\U0001F6E1",
                   "hybrid_shield smooth calm sponge", 0.71,
                   ["\U0001F33F|Hedge depth|1.5 m dense planting|0.82",
                    "\U0001F4CA|Attenuation|minus 8 dB at fence|0.79",
                    "\U0001F331|Maintenance|2 cuts per season|0.74"]),
              B=H("B", "Curb availability", "#38bdf8", "\U0001F697\U0001F17F",
                   "noise_cars smooth calm fulcrum", 0.66,
                   ["\U0001F17F|Open spaces|2 always free|0.88",
                    "\U0001F4CF|Turn radius|5.5 m clear|0.76",
                    "\U0001F9FE|Permit display|1 visible permit|0.71"])),
        ),
    ),
)

# ---------------------------------------------------------------------------
# Scenario 2 - lab: fibre analysts vs. QA and operations
# ---------------------------------------------------------------------------
SCENARIO_SPECS["lab"] = dict(
    title="Microscopy analyst burnout vs. QA audit safety",
    triad=T(
        "form_8",
        A=H(
            "A", "Microscopy analysts", "#f59e0b", "\U0001F52C\U0001F441",
            "crush_time spiky dizzy leak", 0.24,
            ["\U0001F3AF|ONNX fibre screener|recall at least 99.4%|0.94",
             "\U0001F5A8|PETG stage adapter|USD 12 printed mount|0.96",
             "\U0001F9E0|Analyst focus|minus 70% blank-field fatigue|0.91"],
            T("form_5",
              A=H("A", "Vision recall", "#f59e0b", "\U0001F3AF\U0001F9EE",
                   "crush_time pulse dizzy leak", 0.30,
                   ["\U0001F4CA|Confusion matrix|recall at least 0.994|0.92",
                    "\U0001F5BC|Image set|500 labelled slides|0.88",
                    "\u26A1|Inference budget|under 120 ms per slide|0.81"]),
              M=H("M", "Shadow parallel log", "#10b981", "\U0001F465\U0001F4DD",
                   "ai_boost smooth calm fulcrum", 0.79,
                   ["\U0001F4DD|Paired slides|500 analyst+AI pairs|0.90",
                    "\U0001F4CA|Divergence check|under 0.6% mismatch|0.87",
                    "\U0001F9FE|Audit trail|1 row per slide|0.84"]),
              B=H("B", "Analyst load", "#38bdf8", "\U0001F9D1\u200D\U0001F52C",
                   "crush_time smooth calm sponge", 0.63,
                   ["\u23F1|Review time|minus 60% per batch|0.86",
                    "\U0001F440|Eye breaks|1 per 45 min|0.79",
                    "\U0001F4C8|Throughput|22 layers per shift|0.83"])),
        ),
        M=H(
            "M", "Dual-key shadow QA bridge", "#10b981", "\U0001F6E1\u2696\uFE0F",
            "iso_lock crystal calm fulcrum", 0.85,
            ["\U0001F465|Shadow log|500 paired slides|0.95",
             "\u270D\uFE0F|Human sign-off|100% analyst certified|0.98",
             "\U0001F4CA|Confusion matrix export|1 ISO audit PDF|0.93"],
            T("form_10",
              A=H("A", "Regulatory mapping", "#10b981", "\U0001F4DC\U0001F50D",
                   "iso_lock pulse calm sponge", 0.82,
                   ["\U0001F4C4|Clause coverage|ISO 17025 clause 6|0.90",
                    "\U0001F9EA|Control slides|3 known positives|0.88",
                    "\U0001F4CA|Traceability|1 identifier per slide|0.85"]),
              M=H("M", "Statistical equivalence", "#10b981", "\U0001F4CA\u2696\uFE0F",
                   "iso_lock crystal inspired fulcrum", 0.87,
                   ["\U0001F4C9|Upper bound|false negatives under 0.1%|0.91",
                    "\U0001F4C8|Lower bound|recall above 99.4%|0.89",
                    "\U0001F4D1|Evidence file|1 signed dossier|0.86"]),
              B=H("B", "Operations envelope", "#10b981", "\U0001F3DB\U0001F4CB",
                   "iso_lock smooth calm fulcrum", 0.80,
                   ["\u23F1|Rush SLA|6 h per 22-layer batch|0.92",
                    "\U0001F4B0|OpEx delta|0 vendor lock-in cost|0.88",
                    "\U0001F501|Rollback|1 command revert|0.84"])),
        ),
        B=H(
            "B", "QA and operations", "#38bdf8", "\U0001F3DB\U0001F4CB",
            "audit_risk spiky angry cracked", 0.34,
            ["\U0001F6E1|Audit compliance|0.0% false negatives|0.99",
             "\u23F1|Rush SLA|22 layers on time|0.92",
             "\U0001F4B0|OpEx stability|0 vendor lock-in|0.90"],
            T("form_5",
              A=H("A", "Audit exposure", "#38bdf8", "\u26A0\uFE0F\U0001F4D1",
                   "audit_risk pulse angry cracked", 0.38,
                   ["\U0001F4CB|Findings|0 major findings|0.94",
                    "\U0001F4C4|Evidence pack|1 document per batch|0.90",
                    "\U0001F501|Re-audit window|within 90 days|0.82"]),
              M=H("M", "Dual-key control", "#10b981", "\U0001F510\U0001F465",
                   "iso_lock smooth calm fulcrum", 0.76,
                   ["\U0001F510|Two signatures|2 keys per report|0.91",
                    "\U0001F4DD|Checklist|12 mandatory checks|0.87",
                    "\U0001F4CA|Sampling|10% random re-count|0.83"]),
              B=H("B", "Throughput guarantee", "#38bdf8", "\u23F1\U0001F4C8",
                   "audit_risk smooth calm sponge", 0.68,
                   ["\u23F1|Turnaround|6 h from receipt|0.90",
                    "\U0001F4E6|Batch size|22 layers maximum|0.85",
                    "\U0001F6A6|Escalation|1 alert at 5 h|0.80"])),
        ),
    ),
)

# ---------------------------------------------------------------------------
# Scenario 3 - watershed: marsh wild rice vs. city flood channel
# ---------------------------------------------------------------------------
SCENARIO_SPECS["watershed"] = dict(
    title="Sacred marsh wild rice vs. city flood protection",
    triad=T(
        "form_3",
        A=H(
            "A", "Sacred marsh and rice", "#f59e0b", "\U0001F33E\U0001F4A7",
            "ban_lock spiky sweating leak", 0.26,
            ["\U0001F33E|Wild-rice rhizosphere|water table above -15 cm|0.89",
             "\U0001F41F|Spawning marsh|DO at least 7.0 mg/L|0.87",
             "\U0001F9FD|Peat humic sponge|4x surge retention|0.92"],
            T("form_5",
              A=H("A", "Hydrology", "#f59e0b", "\U0001F4A7\U0001F4C8",
                   "ban_lock pulse sweating leak", 0.31,
                   ["\U0001F4CF|Water table|-12 cm target|0.88",
                    "\U0001F30A|Retention|4x storm volume|0.86",
                    "\U0001F9EA|Peat redox|Eh above -100 mV|0.80"]),
              M=H("M", "Seasonal weir", "#10b981", "\U0001F6AA\U0001F4A7",
                   "sun_rain smooth calm sponge", 0.72,
                   ["\U0001F6AA|Weir gate|3 fixed heights|0.84",
                    "\U0001F4C5|Season window|5 months, May to September|0.81",
                    "\U0001F4CA|Monitoring|1 logger per 200 m|0.78"]),
              B=H("B", "Biotic community", "#38bdf8", "\U0001F41F\U0001F33F",
                   "ban_lock smooth calm fulcrum", 0.65,
                   ["\U0001F41F|Fish passage|1 ladder open|0.83",
                    "\U0001F9EC|Seed bank|30 native species|0.79",
                    "\U0001F4C8|Harvest|under 20% of stand|0.76"])),
        ),
        M=H(
            "M", "Terraced bio-swale and weir", "#10b981", "\U0001F331\U0001F30A",
            "sun_rain crystal calm sponge", 0.84,
            ["\U0001F9EA|Terraced biochar swale|minus 65% shear velocity|0.93",
             "\U0001F6AA|Smart overflow weir|hydrates marsh first, 0 loss|0.91",
             "\U0001F344|Mycorrhizal bank|0 riverbank scour|0.90"],
            T("form_10",
              A=H("A", "Infiltration chain", "#10b981", "\U0001F9EA\U0001F4A7",
                   "sun_rain pulse calm sponge", 0.81,
                   ["\U0001F4CF|Swale depth|0.6 m per terrace|0.89",
                    "\U0001F4A7|Infiltration|450 L/hr per 10 m|0.87",
                    "\U0001F33F|Vegetation|3 native bands|0.83"]),
              M=H("M", "Peak shaving contract", "#10b981", "\U0001F4C9\u2696\uFE0F",
                   "sun_rain crystal inspired fulcrum", 0.86,
                   ["\U0001F4C9|Peak shave|minus 22% runoff peak|0.92",
                    "\U0001F4C4|Agreement|1 signed covenant|0.88",
                    "\U0001F501|Review|1 review per flood season|0.85"]),
              B=H("B", "Culvert headroom", "#10b981", "\U0001F309\U0001F4CF",
                   "sun_rain smooth calm fulcrum", 0.79,
                   ["\U0001F309|Freeboard|0.4 m above peak|0.90",
                    "\U0001F4CA|Design storm|1.15x base flow|0.87",
                    "\U0001F6E0|Inspection|2 per year|0.82"])),
        ),
        B=H(
            "B", "City flood protection", "#38bdf8", "\U0001F3D8\U0001F309",
            "storm_surge spiky angry cracked", 0.30,
            ["\U0001F3D8|Dry city basements|peak shaved minus 22%|0.94",
             "\U0001F309|Culvert headroom|h_flood at least 0|0.91",
             "\U0001F4C9|Green CapEx saving|40% below concrete|0.88"],
            T("form_5",
              A=H("A", "Storm load", "#38bdf8", "\u26C8\U0001F30A",
                   "storm_surge pulse angry cracked", 0.34,
                   ["\U0001F327|Design storm|1.15x base flow|0.91",
                    "\U0001F4C8|Peak timing|within 6 h|0.86",
                    "\U0001F3D8|Basement risk|0 flooded units|0.89"]),
              M=H("M", "Conveyance upgrade", "#10b981", "\U0001F6E0\U0001F4A7",
                   "sun_rain smooth calm sponge", 0.73,
                   ["\U0001F6E0|Culvert area|plus 18% section|0.85",
                    "\U0001F4B0|Cost|minus 40% vs concrete|0.82",
                    "\U0001F4C5|Build window|2 dry seasons|0.79"]),
              B=H("B", "Public accountability", "#38bdf8", "\U0001F3DB\U0001F4CB",
                   "storm_surge smooth calm fulcrum", 0.67,
                   ["\U0001F4CB|Reporting|1 public dashboard|0.84",
                    "\U0001F4C4|Permits|0 unresolved appeals|0.81",
                    "\U0001F91D|Ward consent|60% sign-off|0.77"])),
        ),
    ),
)


# ---------------------------------------------------------------------------
# Lattice construction
# ---------------------------------------------------------------------------


def derive_leaves(parent: Holon, parent_key: str) -> Optional[Triad]:
    """Build the depth-2 leaf triad beneath ``parent`` (documented derivation).

    Rule, applied deterministically:

    * the child triad reuses the mediator's *resolving* operator (``form_6``,
      reciprocity), because a leaf is the resolved micro-mechanism;
    * each of the parent's three organ rules becomes that leaf's ``micro`` list,
      verbatim — no new threshold is invented;
    * slots are inherited from the parent so the pictogram stays legible, except
      the leaf mediator, which takes the highest-valence crown
      (``_RESOLUTION_CROWN``), ``crystal`` wall, ``calm`` affect and ``fulcrum``
      base;
    * stocks are the parent's stock with a documented +/-0.08 spread, clamped to
      the vessel bounds, so the leaf is never at a degenerate extreme.
    """
    if not parent.organs:
        return None
    rules = [organ.rule for organ in parent.organs]
    spread = (-0.08, 0.08, 0.0)

    def leaf(key: str, index: int, slots: str, stock: float) -> Holon:
        crown, wall, affect, base = slots.split()
        return Holon(
            id=key,
            title=f"{parent.title} / {parent.organs[index].name}",
            color=parent.color if key != "M" else "#10b981",
            subject=parent.organs[index].icon,
            crown=crown,
            wall=wall,
            affect=affect,
            base=base,
            stock=clamp_stock(stock),
            organs=[],
            micro=rules,
            children=None,
            provenance="derived",
        )

    triad = Triad(
        wazn="form_6",
        holons={
            "A": leaf("A", 0, f"{parent.crown} {parent.wall} {parent.affect} {parent.base}",
                      parent.stock + spread[0]),
            "M": leaf("M", 1, f"{_RESOLUTION_CROWN} crystal calm fulcrum",
                      parent.stock + spread[1]),
            "B": leaf("B", 2, f"{parent.crown} {parent.wall} {parent.affect} {parent.base}",
                      parent.stock + spread[2]),
        },
    )
    return triad


def build_triad(spec: dict) -> Triad:
    """Turn a nested spec into a validated :class:`Triad`, deriving depth 2."""
    holons: Dict[str, Holon] = {}
    for key in TRIAD_KEYS:
        entry = spec[key]
        children_spec = entry.get("children")
        children: Optional[Triad] = None
        if children_spec is not None:
            children = build_triad(children_spec)
        holon = Holon(**{**entry, "children": children})
        if holon.children is None and not holon.micro:
            derived = derive_leaves(holon, key)
            if derived is not None:
                holon = holon.model_copy(update={"children": derived})
        holons[key] = holon
    return Triad(wazn=spec["wazn"], holons=holons)


# ---------------------------------------------------------------------------
# Scenario 4 - cognitive watershed collapse: ecology, scarcity, burnout
# ---------------------------------------------------------------------------
SCENARIO_SPECS["cognitive_watershed_collapse"] = dict(
    title="Cognitive watershed collapse: aquifer, rationing and carer burnout at once",
    triad=T(
        "form_8",
        A=H(
            "A", "Upstream farms and aquifer", "#f59e0b", "🌾🛢",
            "storm_surge spiky sweating leak", 0.26,
            ["🌾|Irrigation quota|600 L/min cap per farm|0.74",
             "🛢|Aquifer recharge|under 0.8 m drawdown per year|0.68",
             "🐟|Return flow|at least 22% to the river|0.61"],
            T("form_5",
              A=H("A", "Irrigation schedule", "#f59e0b", "🕒🌾",
                   "ban_lock pulse sweating sponge", 0.33,
                   ["🕒|Night window|irrigate 22:00-05:00|0.80",
                    "📏|Meter accuracy|within 3% per season|0.76",
                    "🌱|Soil moisture|hold above 0.30 VWC|0.71"]),
              M=H("M", "Quota arbitration", "#10b981", "⚖️📊",
                   "hybrid_shield crystal calm fulcrum", 0.75,
                   ["⚖️|Tier split|60% base, 40% stretch|0.83",
                    "📊|Overdraft|0 unapproved overdraws|0.88",
                    "📨|Notice|1 alert per overdraft|0.79"]),
              B=H("B", "Domestic reserve", "#38bdf8", "🚰🏠",
                   "audit_risk pulse calm sponge", 0.30,
                   ["🚰|Standing supply|40 L/person/day minimum|0.92",
                    "🔧|Leak repair|under 48 h turnaround|0.85",
                    "🧾|Billing relief|1 deferral per quarter|0.70"])),
        ),
        M=H(
            "M", "Watershed trust bridge", "#10b981", "🌉🤝",
            "hybrid_shield crystal calm fulcrum", 0.72,
            ["📉|Allocation ledger|1 shared ledger, weekly sync|0.86",
             "🤝|Dispute window|send notice within 14 days|0.82",
             "🔁|Flow review|re-audit every 30 days|0.79"],
            T("form_10",
              A=H("A", "Water court", "#10b981", "📜⚖️",
                   "iso_lock crystal calm fulcrum", 0.70,
                   ["📜|Clause count|5 signed clauses|0.86",
                    "🕰|Hearing|under 20 days to hearing|0.81",
                    "📎|Evidence|1 shared evidence log|0.77"]),
              M=H("M", "Trust ledger", "#10b981", "🧮🔍",
                   "hybrid_shield crystal inspired fulcrum", 0.76,
                   ["🧮|Ledger entries|100% reconciled monthly|0.90",
                    "🔍|Audit|1 external audit per year|0.84",
                    "🔔|Transparency|publish 1 monthly report|0.80"]),
              B=H("B", "Carer relief", "#38bdf8", "🛏️☎️",
                   "sun_rain smooth calm sponge", 0.44,
                   ["🧑|Respite hours|12 h per carer per month|0.88",
                    "🛏️|Recovery beds|2 beds always open|0.74",
                    "☎️|Crisis line|answer within 2 min|0.91"])),
        ),
        B=H(
            "B", "Downstream village and carers", "#38bdf8", "🏘🏥",
            "crush_time spiky dizzy cracked", 0.24,
            ["🏥|Carer caseload|max 6 households per nurse|0.90",
             "💧|Domestic supply|at least 40 L/person/day|0.94",
             "🌳|Riparian buffer|keep 15 m vegetated margin|0.72"],
            T("form_5",
              A=H("A", "Riparian restoration", "#38bdf8", "🌿🐸",
                   "sun_rain vortex calm sponge", 0.36,
                   ["🌿|Buffer width|15 m vegetated margin|0.87",
                    "🐸|Species count|at least 6 indicator species|0.70",
                    "🌊|Peak attenuation|cut peak flow 18%|0.66"]),
              M=H("M", "Compensation pool", "#10b981", "💰📤",
                   "hybrid_shield crystal calm fulcrum", 0.69,
                   ["💰|Pool size|2% of water revenue|0.72",
                    "📤|Payout window|within 30 days|0.83",
                    "🧾|Claims|1 form per household|0.78"]),
              B=H("B", "Household rationing", "#38bdf8", "🚿🧯",
                   "crush_time spiky dizzy leak", 0.22,
                   ["🚿|Per-capita cap|80 L/person/day|0.84",
                    "🧯|Fire reserve|10% held back|0.86",
                    "📣|Notice|48 h before cuts|0.69"])),
        ),
    ),
)


#: The three shipped scenarios, built once at import.
PRESETS: Dict[str, Triad] = {
    key: build_triad(spec["triad"]) for key, spec in SCENARIO_SPECS.items()
}

SCENARIO_TITLES: Dict[str, str] = {
    key: spec["title"] for key, spec in SCENARIO_SPECS.items()
}


def get_preset(key: str) -> Triad:
    """Return a preset by key, or raise ``KeyError`` listing the valid keys."""
    if key not in PRESETS:
        raise KeyError(
            f"unknown preset {key!r}; expected one of {', '.join(sorted(PRESETS))}"
        )
    # Copy deeply so callers can mutate stock without poisoning the module cache.
    return PRESETS[key].model_copy(deep=True)


def deep_copy(triad: Triad) -> Triad:
    return triad.model_copy(deep=True)


__all__ = [
    "H",
    "PRESETS",
    "SCENARIO_SPECS",
    "SCENARIO_TITLES",
    "T",
    "TRIAD_KEYS",
    "build_triad",
    "deep_copy",
    "derive_leaves",
    "get_preset",
]
