"""Canonical URP v2 ontology: Al-Mizan / Dao octave + controversy scenarios.

This module is pure data (no NumPy, no torch, no pydantic) so that it can be
imported by the FastAPI server, the extractors, the HSO packet builder and the
unit tests without pulling in the scientific stack.  ``frontend/app.js`` mirrors
these tables exactly; any change here must be mirrored there or the standalone
dashboard will drift from the backend.

Two things live here:

``BASINS``
    The eight macro-basins of the octave.  Each vertex fuses a Quranic
    macro-basin with a Daoist phase/trigram, a polarity regime (Batin/Yin vs
    Zahir/Yang), a Solfeggio carrier label (symbolic, not medical) and a role
    description used by the lens renderers.

``SCENARIOS``
    Three controversy testbeds (``watershed``, ``soil``, ``energy``).  Every
    scenario exposes the *same* six causal node ids (``storm``, ``concrete``,
    ``bioswale``, ``marsh``, ``roots``, ``city``) so that the topological
    grammar is stable across domains while the physics, equations, ownership
    and sub-node decomposition change.

Ownership convention
--------------------
``A``       Person A / ecological + community priority (amber ``#f59e0b``)
``B``       Person B / engineering priority (cyan ``#38bdf8``)
``SHARED``  the Mizan bridge (emerald ``#2dd4bf``)

Node basins 3 (Al-Wahy: attention/routing) and 8 (Al-Ma'ad: loss/return) are
deliberately left unoccupied by the six spoken nodes: they are the basins that
LLM-excavated *latent bridge* nodes are routed into.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

OCTAVE_SIZE = 8

#: Ownership palette (spec section 3).
OWNER_COLORS: Dict[str, str] = {
    "A": "#f59e0b",
    "B": "#38bdf8",
    "SHARED": "#2dd4bf",
}

#: Node-kind palette.
KIND_COLORS: Dict[str, str] = {
    "spoken": "#e4edf7",
    "latent": "#818cf8",
}

#: Solfeggio carriers per octave vertex, Hann window over 174..852 Hz.
_SOLFEGGIO: Tuple[int, ...] = (174, 285, 396, 432, 528, 639, 741, 852)


@dataclass(frozen=True)
class Basin:
    """One vertex of the Al-Mizan / Dao octave."""

    index: int
    arabic: str
    dao: str
    trigram: str
    lines: Tuple[int, int, int]
    polarity: str          # "cool" | "warm"
    regime: str            # "Batin/Yin" | "Zahir/Yang"
    color: str
    color_deep: str
    solfeggio_hz: int
    role: str
    emoji: str
    glyph: str

    @property
    def phase(self) -> float:
        """Angular position on the octagon, radians from 12 o'clock."""
        return -math.pi / 2.0 + (self.index - 1) * (2.0 * math.pi / OCTAVE_SIZE)

    @property
    def node_id(self) -> str:
        return f"node_{self.index}"

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "node_id": self.node_id,
            "arabic": self.arabic,
            "dao": self.dao,
            "trigram": self.trigram,
            "lines": list(self.lines),
            "polarity": self.polarity,
            "regime": self.regime,
            "color": self.color,
            "color_deep": self.color_deep,
            "solfeggio_hz": self.solfeggio_hz,
            "role": self.role,
            "emoji": self.emoji,
            "glyph": self.glyph,
            "phase": self.phase,
        }


BASINS: Tuple[Basin, ...] = (
    Basin(
        1, "Al-Ghayb", "Xuan", "\u2635", (0, 1, 0), "cool", "Batin/Yin",
        "#38bdf8", "#0F172A", 174,
        "Unmanifest latent space, deep aquifer reserves, baseline potential.",
        "\U0001F4A7", "\u2248",
    ),
    Basin(
        2, "Al-Khalq", "Wuming", "\u2636", (0, 0, 1), "warm", "Zahir/Yang",
        "#f8fafc", "#E2E8F0", 285,
        "Primary differentiation, structural thresholds, bedrock limits.",
        "\u26F0", "\u25B3",
    ),
    Basin(
        3, "Al-Wahy", "Qi", "\u2633", (1, 0, 0), "cool", "Batin/Yin",
        "#10b981", "#059669", 396,
        "Attention routing, mycorrhizal signalling, cross-network feedback.",
        "\u26A1", "\u269C",
    ),
    Basin(
        4, "Al-Mizan", "Ziran", "\u2634", (0, 1, 1), "cool", "Batin/Yin",
        "#2dd4bf", "#0D9488", 432,
        "Self-organising equilibrium of engineering safety and ecology.",
        "\u2696", "\u262F",
    ),
    Basin(
        5, "Al-Nur", "Ming", "\u2632", (1, 0, 1), "warm", "Zahir/Yang",
        "#f59e0b", "#D97706", 528,
        "High-dimensional telemetry illumination and metric visibility.",
        "\U0001F4A1", "\u2736",
    ),
    Basin(
        6, "Al-Rahmah", "Ci", "\u2637", (0, 0, 0), "warm", "Zahir/Yang",
        "#d97706", "#B45309", 639,
        "Nurturing feed-forward gestation, humic soil web, wetland retention.",
        "\U0001F331", "\u2740",
    ),
    Basin(
        7, "Al-Ihsan", "Wuwei", "\u2631", (1, 1, 0), "warm", "Zahir/Yang",
        "#f43f5e", "#E11D48", 741,
        "Corrective boundary alert raised when the barrier is violated.",
        "\u26A0", "\u25B3",
    ),
    Basin(
        8, "Al-Ma'ad", "Fu", "\u2630", (1, 1, 1), "cool", "Batin/Yin",
        "#818cf8", "#1E3A8A", 852,
        "Loss backpropagation, recursive convergence, seasonal return.",
        "\U0001F504", "\u21BB",
    ),
)

BASIN_NAMES: Tuple[str, ...] = tuple(b.arabic for b in BASINS)
SOLFEGGIO_HZ: Tuple[int, ...] = tuple(b.solfeggio_hz for b in BASINS)


def get_basin(index: int) -> Basin:
    """Return a basin by 1-based index, wrapping modulo eight."""
    idx = int(index)
    if idx < 1 or idx > OCTAVE_SIZE:
        idx = ((idx - 1) % OCTAVE_SIZE) + 1
    return BASINS[idx - 1]


def basin_by_name(name: str) -> Optional[Basin]:
    """Case-insensitive lookup by Arabic or Dao name."""
    key = str(name).strip().casefold()
    for basin in BASINS:
        if key in (basin.arabic.casefold(), basin.dao.casefold()):
            return basin
    return None


# ---------------------------------------------------------------------------
# Scenario data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SubNode:
    """One fractal child inside a macro node (revealed by click-to-zoom)."""

    id: str
    label: str
    equation: str
    weight: float = 1.0 / 3.0

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "equation": self.equation,
            "weight": round(self.weight, 6),
        }


@dataclass(frozen=True)
class ScenarioNode:
    """One of the six causal macro nodes of a scenario."""

    id: str
    label: str
    short: str                 # toddler-lens sensory phrase
    emoji: str                 # toddler-lens symbol
    owner: str                 # "A" | "B" | "SHARED"
    role: str                  # ecological | engineering | extraction | shared | threshold
    basin_index: int           # 1..8
    capacity: float            # baseline 0..100 gauge value
    equation: str              # governing equation shown by the expert lens
    description: str
    sub_nodes: Tuple[SubNode, ...]

    @property
    def kind(self) -> str:
        return "spoken"

    @property
    def basin(self) -> Basin:
        return get_basin(self.basin_index)

    @property
    def owner_color(self) -> str:
        return OWNER_COLORS.get(self.owner, OWNER_COLORS["SHARED"])

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "short": self.short,
            "emoji": self.emoji,
            "owner": self.owner,
            "role": self.role,
            "kind": self.kind,
            "basin_index": self.basin_index,
            "basin": self.basin.to_dict(),
            "capacity": round(float(self.capacity), 4),
            "equation": self.equation,
            "description": self.description,
            "owner_color": self.owner_color,
            "sub_nodes": [s.to_dict() for s in self.sub_nodes],
        }


@dataclass(frozen=True)
class CausalEdge:
    """A directed causal link between two macro nodes."""

    source: str
    target: str
    kind: str                  # "synergy" | "conflict" | "flow"
    polarity: float            # +1 regenerative .. -1 destructive
    transfer: str = "linear"   # "linear" | "logarithmic" | "tipping"
    lag_years: float = 1.0
    threshold: Optional[float] = None
    gain: float = 1.0
    width: float = 4.0         # sigmoid steepness for "tipping" transfers

    @property
    def id(self) -> str:
        return f"{self.source}->{self.target}"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source": self.source,
            "target": self.target,
            "kind": self.kind,
            "polarity": round(float(self.polarity), 4),
            "transfer": self.transfer,
            "lag_years": round(float(self.lag_years), 3),
            "threshold": None if self.threshold is None else round(float(self.threshold), 3),
            "gain": round(float(self.gain), 4),
            "width": round(float(self.width), 3),
            "provenance": "canon",
        }


@dataclass(frozen=True)
class Scenario:
    """A complete controversy testbed."""

    key: str
    title: str
    subtitle: str
    participant_a: str
    participant_b: str
    u1_label: str
    u2_label: str
    u3_label: str
    particle_a: str            # canonical opening statement for Person A
    particle_b: str            # canonical opening statement for Person B
    nodes: Tuple[ScenarioNode, ...]
    edges: Tuple[CausalEdge, ...]
    latent_lexicon: Tuple[Tuple[str, str, int], ...] = field(default_factory=tuple)

    def node(self, node_id: str) -> ScenarioNode:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(f"unknown node {node_id!r} in scenario {self.key!r}")

    def node_ids(self) -> Tuple[str, ...]:
        return tuple(n.id for n in self.nodes)

    def edges_from(self, node_id: str) -> Tuple[CausalEdge, ...]:
        return tuple(e for e in self.edges if e.source == node_id)

    def edges_into(self, node_id: str) -> Tuple[CausalEdge, ...]:
        return tuple(e for e in self.edges if e.target == node_id)

    def residual_degree(self, node_id: str) -> float:
        """Sum of |polarity| over incident edges (causal centrality)."""
        total = 0.0
        for edge in self.edges:
            if edge.source == node_id or edge.target == node_id:
                total += abs(edge.polarity)
        return total

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "title": self.title,
            "subtitle": self.subtitle,
            "participants": {"A": self.participant_a, "B": self.participant_b},
            "controls": {"u1": self.u1_label, "u2": self.u2_label, "u3": self.u3_label},
            "statements": {"A": self.particle_a, "B": self.particle_b},
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "latent_lexicon": [
                {"label": label, "basin_index": basin, "cue": cue}
                for label, cue, basin in self.latent_lexicon
            ],
        }


# ---------------------------------------------------------------------------
# Scenario 1 - Watershed management
# ---------------------------------------------------------------------------

WATERSHED = Scenario(
    key="watershed",
    title="Watershed Conflict",
    subtitle="Marsh aquifer vitality vs. storm-surge flood protection",
    participant_a="Eastern marsh aquifer & grandmother wild-rice roots",
    participant_b="Storm-surge flood protection & culvert headroom",
    u1_label="Bio-swale / marsh retention",
    u2_label="Concrete diversion / extraction",
    u3_label="Terraced biochar matrix",
    particle_a="The river breathes through the marsh; grandmother's wild rice is starving.",
    particle_b="We need culvert headroom for the 1.15x storm or the east district floods.",
    nodes=(
        ScenarioNode(
            "storm", "Storm Surge", "big rain arriving", "\U0001F327",
            "B", "threshold", 2, 78.0,
            "Q_in(t) = 1.15 Q_base",
            "Peak inflow the watershed must absorb before culverts overtop.",
            (SubNode("peak_discharge", "Peak discharge", "Q_peak = C i A", 0.40),
             SubNode("return_period", "Return period", "T_r = 100 yr", 0.30),
             SubNode("culvert_headroom", "Culvert headroom", "h_flood = Q_safe - Q_peak", 0.30)),
        ),
        ScenarioNode(
            "concrete", "Concrete Diversion", "hard walls pushing water fast", "\U0001F3D7",
            "B", "extraction", 7, 64.0,
            "v_peak = (1/n) R^(2/3) S^(1/2), n = 0.013",
            "Lined channels move the surge quickly but starve the floodplain.",
            (SubNode("manning_n", "Manning roughness", "n = 0.013", 0.40),
             SubNode("shear_stress", "Bed shear stress", "tau_0 = rho g R S", 0.30),
             SubNode("scour", "Downstream scour", "dz/dt = k (tau_0 - tau_c)", 0.30)),
        ),
        ScenarioNode(
            "bioswale", "Bio-Swale Matrix", "spongy green ditches drinking rain", "\U0001F33F",
            "SHARED", "shared", 4, 55.0,
            "dS/dt = I_swale - E_loss",
            "Infiltration trench + biochar: the shared bridge that recharges storage.",
            (SubNode("storage", "Swale storage", "S_max = 0.18 m", 0.40),
             SubNode("infiltration", "Infiltration rate", "I = K_s (1 + psi dh/dz)", 0.30),
             SubNode("evaporation", "Evaporative loss", "E_loss = k_E ET_0", 0.30)),
        ),
        ScenarioNode(
            "marsh", "Marsh Aquifer", "wet lungs of the valley", "\U0001F4A7",
            "A", "ecological", 1, 71.0,
            "Delta Q_peak = -0.18 Q_peak; S_y = 0.25",
            "Peat aquifer absorbing surges and holding the dry-season water table.",
            (SubNode("specific_yield", "Specific yield", "S_y = 0.25", 0.35),
             SubNode("drawdown", "Drawdown", "s = Q / (4 pi T) W(u)", 0.35),
             SubNode("redox", "Peat redox potential", "Eh = +180 mV", 0.30)),
        ),
        ScenarioNode(
            "roots", "Wild-Rice Roots", "grandmother's roots drinking deep", "\U0001F33E",
            "A", "ecological", 6, 66.0,
            "z < z_crit => root-zone anoxia",
            "Capillary fringe contact that keeps the root mat alive.",
            (SubNode("capillary", "Capillary fringe", "z_crit = 0.62 m", 0.35),
             SubNode("phosphorus", "Mycorrhizal P exchange", "J_P = D dC/dz", 0.35),
             SubNode("sediment", "Sediment trapping", "dM/dt = c Q_s", 0.30)),
        ),
        ScenarioNode(
            "city", "Culvert Headroom", "safe streets in the storm", "\U0001F309",
            "B", "engineering", 5, 83.0,
            "h_flood = Q_safe - Q_peak >= 0",
            "Telemetry on freeboard: the engineering constraint the city is liable for.",
            (SubNode("freeboard", "Flood freeboard", "h_flood >= 0", 0.40),
             SubNode("sensor", "Stage sensor latency", "dt = 5 min", 0.30),
             SubNode("warning", "Warning lead time", "t_w = 45 min", 0.30)),
        ),
    ),
    edges=(
        CausalEdge("storm", "concrete", "flow", 0.0, "linear", 0.5, None, 1.0),
        CausalEdge("storm", "marsh", "flow", 0.0, "linear", 0.5, None, 0.9),
        CausalEdge("concrete", "marsh", "conflict", -0.92, "tipping", 2.0, 70.0, 1.0),
        CausalEdge("concrete", "roots", "conflict", -0.78, "tipping", 3.0, 70.0, 0.9),
        CausalEdge("bioswale", "marsh", "synergy", 0.86, "logarithmic", 1.5, None, 1.0),
        CausalEdge("bioswale", "roots", "synergy", 0.64, "logarithmic", 2.0, None, 0.8),
        CausalEdge("roots", "marsh", "synergy", 0.58, "linear", 4.0, None, 0.7),
        CausalEdge("marsh", "city", "synergy", 0.72, "logarithmic", 1.0, None, 0.95),
    ),
    latent_lexicon=(
        ("Peat specific yield", "S_y = 0.25", 3),
        ("Manning roughness", "n = 0.019 restored channel", 3),
        ("Hyporheic exchange flux", "q_h = K_h dH/dx", 8),
        ("Sediment trapping efficiency", "TE = 1 - C_out/C_in", 8),
        ("Anaerobic peat redox", "Eh < -100 mV", 3),
        ("Peak discharge damping", "Delta Q_peak = -18%", 3),
    ),
)


# ---------------------------------------------------------------------------
# Scenario 2 - Urban terra preta soil
# ---------------------------------------------------------------------------

SOIL = Scenario(
    key="soil",
    title="Urban Micro-Farm Soil",
    subtitle="Humic worm web vs. agronomic yield and drought retention",
    participant_a="Humic worm web & mycorrhizal hyphae networks",
    participant_b="Crop yield, CEC and drought retention targets",
    u1_label="Worm compost / humus cover",
    u2_label="Synthetic NPK salts",
    u3_label="Charged terra preta biochar",
    particle_a="The soil is alive: the worms and fungal threads are the harvest.",
    particle_b="We need 450 cmol/kg CEC and a 4x water-holding margin or the crop fails.",
    nodes=(
        ScenarioNode(
            "storm", "Rainfall Erosion Pulse", "hard rain on bare dirt", "\U0001F327",
            "B", "threshold", 2, 74.0,
            "EI = R K LS",
            "Erosivity that strips topsoil when cover is absent.",
            (SubNode("erosivity", "Rainfall erosivity", "R = 320 MJ mm/ha h", 0.40),
             SubNode("slope", "Slope factor", "LS = 2.1", 0.30),
             SubNode("cover", "Cover factor", "C = 0.12", 0.30)),
        ),
        ScenarioNode(
            "concrete", "Synthetic NPK Salts", "fast green boost, salty residue", "\U0001F9EA",
            "B", "extraction", 7, 61.0,
            "EC_sat = 4.0 dS/m",
            "Soluble salts raise yield briefly and then sterilise the soil web.",
            (SubNode("salinity", "Saturated paste EC", "EC_sat = 4.0 dS/m", 0.40),
             SubNode("osmotic", "Osmotic potential", "psi_o = -0.036 EC", 0.30),
             SubNode("leaching", "Nitrate leaching", "L_N = D dC/dz - q C", 0.30)),
        ),
        ScenarioNode(
            "bioswale", "Charged Biochar Matrix", "black sponge holding water and charge", "\U0001F311",
            "SHARED", "shared", 4, 52.0,
            "CEC = 450 cmol/kg; C:N = 18:1",
            "Terra preta that binds nutrients and holds four times its mass in water.",
            (SubNode("cec", "Cation exchange", "CEC = 450 cmol/kg", 0.40),
             SubNode("water_holding", "Water holding", "WHC = 4x mass", 0.30),
             SubNode("carbon", "Recalcitrant carbon", "MRT > 1000 yr", 0.30)),
        ),
        ScenarioNode(
            "marsh", "Humic Water Table", "dark wet sponge under the beds", "\U0001F4A7",
            "A", "ecological", 1, 68.0,
            "theta_fc = 0.34 m3/m3",
            "Field-capacity reservoir kept alive by organic matter.",
            (SubNode("field_capacity", "Field capacity", "theta_fc = 0.34", 0.35),
             SubNode("aggregate", "Aggregate stability", "MWD = 1.8 mm", 0.35),
             SubNode("microbial", "Microbial biomass", "C_mic = 780 mg/kg", 0.30)),
        ),
        ScenarioNode(
            "roots", "Mycorrhizal Hyphae Web", "white threads feeding every root", "\U0001F33E",
            "A", "ecological", 6, 63.0,
            "J_nutrient = D grad C_hyphae",
            "Fungal networks delivering phosphorus beyond the root depletion zone.",
            (SubNode("hyphae", "Hyphal length", "L_h = 42 m/g", 0.35),
             SubNode("phosphorus", "Phosphorus flux", "J_P = D dC/dx", 0.35),
             SubNode("carbon_cost", "Carbon cost", "C_plant = 4% NPP", 0.30)),
        ),
        ScenarioNode(
            "city", "Agronomic Yield Monitor", "counting the harvest", "\U0001F4CA",
            "B", "engineering", 5, 81.0,
            "Y = f(N,P,K,theta) 0.92",
            "Yield telemetry and the CEC contract the co-op signed.",
            (SubNode("yield", "Yield", "Y = 6.4 t/ha", 0.40),
             SubNode("cec_contract", "CEC contract", "CEC >= 450", 0.30),
             SubNode("drought", "Drought reserve", "theta_wp margin", 0.30)),
        ),
    ),
    edges=(
        CausalEdge("storm", "concrete", "flow", 0.0, "linear", 0.3, None, 0.8),
        CausalEdge("storm", "marsh", "flow", 0.0, "linear", 0.3, None, 1.0),
        CausalEdge("concrete", "marsh", "conflict", -0.88, "tipping", 2.0, 70.0, 1.0),
        CausalEdge("concrete", "roots", "conflict", -0.74, "tipping", 3.0, 68.0, 0.9),
        CausalEdge("bioswale", "roots", "synergy", 0.84, "logarithmic", 2.0, None, 1.0),
        CausalEdge("bioswale", "marsh", "synergy", 0.80, "logarithmic", 1.5, None, 0.95),
        CausalEdge("roots", "marsh", "synergy", 0.66, "linear", 3.0, None, 0.75),
        CausalEdge("marsh", "city", "synergy", 0.62, "logarithmic", 1.0, None, 0.9),
    ),
    latent_lexicon=(
        ("Cation exchange capacity", "CEC = 450 cmol/kg", 3),
        ("Hyphal nutrient flux", "J = D grad C", 3),
        ("Osmotic shock threshold", "psi_o < -0.15 MPa", 8),
        ("Aggregate stability index", "MWD = 1.8 mm", 8),
        ("Biochar water holding", "WHC = 4x mass", 3),
        ("Nitrate leaching front", "v = q/theta", 3),
    ),
)


# ---------------------------------------------------------------------------
# Scenario 3 - 60 Hz grid resilience
# ---------------------------------------------------------------------------

ENERGY = Scenario(
    key="energy",
    title="Grid Resilience",
    subtitle="Neighbourhood microgrid equity vs. 60 Hz inertia and peak shaving",
    participant_a="Clean neighbourhood microgrid & peer-to-peer equity",
    participant_b="60 Hz frequency inertia & winter peak-load shaving",
    u1_label="Community solar / demand response",
    u2_label="Fossil peaker plants",
    u3_label="V2G inverter mesh",
    particle_a="The neighbourhood should own its electrons, not rent them from the peak.",
    particle_b="Inertia is non-negotiable: 60.0 Hz within 0.05 Hz or the feeders trip.",
    nodes=(
        ScenarioNode(
            "storm", "Winter Peak Load", "the cold evening everyone switches on", "\U0001F327",
            "B", "threshold", 2, 86.0,
            "L_peak(t) = 1.25 L_avg",
            "Evening peak that defines the reserve margin.",
            (SubNode("peak_ratio", "Peak ratio", "L_peak = 1.25 L_avg", 0.40),
             SubNode("ramp", "Ramp rate", "dL/dt = 8 MW/min", 0.30),
             SubNode("reserve", "Reserve margin", "M = 1.15", 0.30)),
        ),
        ScenarioNode(
            "concrete", "Fossil Peakers", "loud dirty generators at the edge", "\U0001F3ED",
            "B", "extraction", 7, 67.0,
            "P_peak = 240 MW; CO2 = 0.55 t/MWh",
            "Fast inertia at a carbon and equity price.",
            (SubNode("capacity", "Peaker capacity", "P = 240 MW", 0.40),
             SubNode("emissions", "Emissions intensity", "0.55 t/MWh", 0.30),
             SubNode("price", "Scarcity price", "p = 320 $/MWh", 0.30)),
        ),
        ScenarioNode(
            "bioswale", "V2G Inverter Mesh", "car batteries pouring power back", "\U0001F50C",
            "SHARED", "shared", 4, 57.0,
            "P_syn = K_p dw + K_d dw/dt",
            "Bidirectional storage that both sides can lean on.",
            (SubNode("droop", "Droop response", "P = K_p dw", 0.40),
             SubNode("charge", "State of charge", "SoC_min = 0.20", 0.30),
             SubNode("latency", "Inverter latency", "t_d = 40 ms", 0.30)),
        ),
        ScenarioNode(
            "marsh", "Neighbourhood Microgrid", "the block sharing its own sunshine", "\u2600",
            "A", "ecological", 1, 72.0,
            "SoC_min = 0.20; Gini_target <= 0.28",
            "Local generation and storage that keeps the block alive in an outage.",
            (SubNode("solar", "Solar yield", "P_pv = 4.2 kWp", 0.35),
             SubNode("islanding", "Islanding", "t_switch = 2 s", 0.35),
             SubNode("resilience", "Outage resilience", "t_backup = 26 h", 0.30)),
        ),
        ScenarioNode(
            "roots", "Peer-to-Peer Equity Web", "neighbours trading fair electrons", "\U0001F91D",
            "A", "ecological", 6, 64.0,
            "Gini_target <= 0.28",
            "Allocation rules that keep low-income households in the microgrid.",
            (SubNode("gini", "Energy Gini", "G <= 0.28", 0.35),
             SubNode("allocation", "Allocation rule", "x_i = w_i L_i", 0.35),
             SubNode("participation", "Participation", "64% of dwellings", 0.30)),
        ),
        ScenarioNode(
            "city", "60 Hz Inertia Telemetry", "the heartbeat of the grid", "\U0001F4E1",
            "B", "engineering", 5, 88.0,
            "||f - 60.0|| <= 0.05 Hz",
            "Frequency telemetry and the inertia the operator must guarantee.",
            (SubNode("frequency", "Frequency deviation", "df <= 0.05 Hz", 0.40),
             SubNode("inertia", "Synthetic inertia", "H = 3.2 s", 0.30),
             SubNode("rocof", "RoCoF", "df/dt <= 0.5 Hz/s", 0.30)),
        ),
    ),
    edges=(
        CausalEdge("storm", "concrete", "flow", 0.0, "linear", 0.2, None, 1.0),
        CausalEdge("storm", "marsh", "flow", 0.0, "linear", 0.2, None, 0.8),
        CausalEdge("concrete", "marsh", "conflict", -0.90, "tipping", 1.5, 70.0, 1.0),
        CausalEdge("concrete", "roots", "conflict", -0.82, "tipping", 2.5, 68.0, 0.95),
        CausalEdge("bioswale", "marsh", "synergy", 0.88, "logarithmic", 0.5, None, 1.0),
        CausalEdge("bioswale", "city", "synergy", 0.92, "logarithmic", 0.5, None, 1.0),
        CausalEdge("roots", "marsh", "synergy", 0.60, "linear", 3.0, None, 0.7),
        CausalEdge("marsh", "city", "synergy", 0.74, "logarithmic", 1.0, None, 0.9),
    ),
    latent_lexicon=(
        ("Synthetic inertia constant", "H = 3.2 s", 3),
        ("RoCoF limit", "df/dt <= 0.5 Hz/s", 3),
        ("Droop coefficient", "K_p = 4%", 8),
        ("Energy equity Gini", "G = 0.28", 8),
        ("Demand-response elasticity", "eps = -0.12", 3),
        ("Peaker emissions intensity", "0.55 t/MWh", 3),
    ),
)


# ---------------------------------------------------------------------------
# Registry + validation
# ---------------------------------------------------------------------------

SCENARIOS: Dict[str, Scenario] = {
    WATERSHED.key: WATERSHED,
    SOIL.key: SOIL,
    ENERGY.key: ENERGY,
}

SCENARIO_KEYS: Tuple[str, ...] = tuple(SCENARIOS)
DEFAULT_SCENARIO = WATERSHED.key


def get_scenario(key: Optional[str] = None) -> Scenario:
    """Look a scenario up by key, falling back to the default."""
    if key is None:
        return SCENARIOS[DEFAULT_SCENARIO]
    try:
        return SCENARIOS[str(key).strip().lower()]
    except KeyError as exc:
        raise KeyError(
            f"unknown scenario {key!r}; expected one of {', '.join(SCENARIO_KEYS)}"
        ) from exc


def validate_scenario(scenario: Scenario) -> List[str]:
    """Structural checks used by the tests and by ``/api/scenarios``."""
    issues: List[str] = []
    if len(scenario.nodes) != 6:
        issues.append(f"{scenario.key}: expected 6 nodes, got {len(scenario.nodes)}")
    ids = [n.id for n in scenario.nodes]
    if len(set(ids)) != len(ids):
        issues.append(f"{scenario.key}: duplicate node ids")
    if len(scenario.edges) != 8:
        issues.append(f"{scenario.key}: expected 8 edges, got {len(scenario.edges)}")
    for node in scenario.nodes:
        if node.owner not in OWNER_COLORS:
            issues.append(f"{scenario.key}/{node.id}: bad owner {node.owner!r}")
        if not 1 <= node.basin_index <= OCTAVE_SIZE:
            issues.append(f"{scenario.key}/{node.id}: basin out of range")
        if len(node.sub_nodes) != 3:
            issues.append(f"{scenario.key}/{node.id}: expected 3 sub-nodes")
    for edge in scenario.edges:
        if edge.source not in ids or edge.target not in ids:
            issues.append(
                f"{scenario.key}: edge {edge.source}->{edge.target} unknown endpoint"
            )
        if edge.kind not in ("synergy", "conflict", "flow"):
            issues.append(f"{scenario.key}: bad edge kind {edge.kind!r}")
        if not -1.0 <= edge.polarity <= 1.0:
            issues.append(f"{scenario.key}: polarity out of range")
    for label, _cue, basin in scenario.latent_lexicon:
        if not 1 <= basin <= OCTAVE_SIZE:
            issues.append(f"{scenario.key}: latent cue {label!r} has bad basin")
    return issues


def validate_all() -> List[str]:
    """Validate the octave and every registered scenario."""
    issues: List[str] = []
    if len(BASINS) != OCTAVE_SIZE:
        issues.append("octave must have eight basins")
    for basin in BASINS:
        if len(basin.lines) != 3 or any(v not in (0, 1) for v in basin.lines):
            issues.append(f"basin {basin.index}: invalid trigram lines")
    for scenario in SCENARIOS.values():
        issues.extend(validate_scenario(scenario))
    return issues
