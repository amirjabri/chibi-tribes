"""Coupled node dynamics for the URP harness (spec section 5, upgrade 5).

The causal edges are not decorative: each edge carries a *delay line* whose
state relaxes toward the source node's stock with time constant ``lag_years``,
and the edge's transfer curve converts that delayed signal into a shift of the
target node's equilibrium.  Three transfer families are supported:

``linear``       ``y = polarity * s/100``
``logarithmic``  ``y = polarity * ln(1 + 9 s/100) / ln(10)``   (saturating)
``tipping``      ``y = polarity * sigma((s - centre) / width)`` where the centre
                 is ``threshold + band`` while the edge is un-tipped and
                 ``threshold - band`` once the event latch has fired

Node dynamics are therefore ``dS_i/dt = (T_i(u, delayed edges) - S_i) / NODE_TAU``
and every edge is integrated alongside the nodes, so ``lag_years`` is a genuine
temporal delay.  Tipping edges use event-driven hysteresis: they latch when the
delayed signal reaches ``threshold`` and release only when it falls to
``threshold - HYSTERESIS_BAND``.  The latch is sampled between RK4 steps, so the
ODE stays continuous on every interval.  Ghost branches re-integrate from the
final state under two counterfactual policies, which is what lets the dashboard
draw "what happens next" cones instead of asserting a single future.

Calibration used by the shipped scenarios (watershed, the narrative testbed):

* concrete gauge ``= 57.669 + 0.196 u2`` for ``u2 <= 60``  -> ``68.45`` at 55
* the marsh edge tips at ``concrete >= 70``  -> ``u2 ~= 61..63``
* the edge releases at ``concrete <= 68``    -> ``u2 <= 52.7``
* ``roots`` shares the threshold but has ``lag_years = 3`` vs ``2`` for marsh,
  so roots tip roughly one year later than marsh.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .octave_topology import CausalEdge, Scenario
from .state_engine import COLLAPSE_SPIKE_VALUE, clamp, node_value

#: Width of the latch band in gauge units; release happens this far below the tip.
HYSTERESIS_BAND = 2.0
#: Default sigmoid steepness when an edge does not specify one.
DEFAULT_WIDTH = 4.0
#: Gauge units contributed per unit of normalised edge output.
EDGE_TARGET_SCALE = 5.0
#: Timescale (years) of a node's relaxation toward its effective target.
NODE_TAU = 3.0
#: Bars the dashboard paints as "critical" when crossed.
CRITICAL_LEVEL = 60.0
#: Bars the dashboard paints as "Mizan floor".
MIZAN_FLOOR = 75.0
#: Minimum time constant so a zero lag cannot divide by zero.
MIN_LAG = 0.25

TRANSFER_KINDS: Tuple[str, ...] = ("linear", "logarithmic", "tipping")

NODE_PREFIX = "node:"
EDGE_PREFIX = "edge:"


def sigmoid(z: float) -> float:
    """Numerically stable logistic."""
    if z >= 0.0:
        e = math.exp(-min(z, 60.0))
        return 1.0 / (1.0 + e)
    e = math.exp(max(z, -60.0))
    return e / (1.0 + e)


def transfer(kind: str, polarity: float, source: float,
             threshold: Optional[float], width: float = DEFAULT_WIDTH,
             latched: bool = False) -> float:
    """Evaluate one edge transfer curve at ``source`` (0..100 gauge units)."""
    s = clamp(source, 0.0, 100.0)
    if kind == "logarithmic":
        return polarity * math.log1p(9.0 * s / 100.0) / math.log(10.0)
    if kind == "tipping":
        thr = 50.0 if threshold is None else float(threshold)
        centre = thr - HYSTERESIS_BAND if latched else thr + HYSTERESIS_BAND
        return polarity * sigmoid((s - centre) / max(0.25, float(width)))
    return polarity * s / 100.0


def transfer_curve(kind: str, polarity: float, threshold: Optional[float],
                   width: float = DEFAULT_WIDTH, samples: int = 21) -> List[List[float]]:
    """Polyline ``[[s, y], ...]`` for the edge badge tooltip."""
    return [
        [round(s, 2), round(transfer(kind, polarity, s, threshold, width), 4)]
        for s in (i * 100.0 / (samples - 1) for i in range(samples))
    ]


@dataclass
class Latch:
    """Hysteresis state for one tipping edge."""

    edge_id: str
    threshold: float
    width: float
    lag_years: float = 1.0
    on: bool = False
    crossings: List[Dict[str, object]] = field(default_factory=list)

    @property
    def release_level(self) -> float:
        return float(self.threshold) - HYSTERESIS_BAND

    def update(self, delayed: float, time: float) -> Optional[str]:
        """Advance the latch and return ``"tipped"``/``"released"``/``None``."""
        if not self.on and delayed >= self.threshold:
            self.on = True
            self.crossings.append({"time": round(time, 3), "state": "tipped"})
            return "tipped"
        if self.on and delayed <= self.release_level:
            self.on = False
            self.crossings.append({"time": round(time, 3), "state": "released"})
            return "released"
        return None

    def to_dict(self) -> dict:
        return {
            "edge": self.edge_id,
            "threshold": round(float(self.threshold), 3),
            "release_level": round(self.release_level, 3),
            "band": HYSTERESIS_BAND,
            "width": round(float(self.width), 3),
            "lag_years": round(float(self.lag_years), 3),
            "on": bool(self.on),
            "crossings": list(self.crossings),
        }


def build_latches(scenario: Scenario) -> Dict[str, Latch]:
    """Create one latch per tipping edge in the scenario."""
    latches: Dict[str, Latch] = {}
    for edge in scenario.edges:
        if edge.transfer == "tipping":
            thr = 50.0 if edge.threshold is None else float(edge.threshold)
            latches[edge.id] = Latch(edge.id, thr, float(edge.width),
                                     float(edge.lag_years))
    return latches


# ---------------------------------------------------------------------------
# Joint (node, delay-line) state
# ---------------------------------------------------------------------------


def initial_state(scenario: Scenario) -> Dict[str, float]:
    """Seed nodes at their scenario baseline and edge delay lines at the source."""
    state: Dict[str, float] = {
        NODE_PREFIX + n.id: clamp(n.capacity, 0.0, 100.0) for n in scenario.nodes
    }
    for edge in scenario.edges:
        source = state.get(NODE_PREFIX + edge.source, 0.0)
        state[EDGE_PREFIX + edge.id] = clamp(source, 0.0, 100.0)
    return state


def split_state(scenario: Scenario, state: Dict[str, float]
                ) -> Tuple[Dict[str, float], Dict[str, float]]:
    """Split a combined state into ``(nodes, delay_lines)``."""
    nodes = {n.id: state[NODE_PREFIX + n.id] for n in scenario.nodes if NODE_PREFIX + n.id in state}
    delays = {e.id: state[EDGE_PREFIX + e.id] for e in scenario.edges
              if EDGE_PREFIX + e.id in state}
    return nodes, delays


def edge_effect(scenario: Scenario, delays: Dict[str, float],
                latches: Dict[str, Latch]) -> Dict[str, float]:
    """Normalised output of every edge, evaluated on its delayed signal."""
    effects: Dict[str, float] = {}
    for edge in scenario.edges:
        latch = latches.get(edge.id)
        effects[edge.id] = transfer(
            edge.transfer, edge.polarity, delays.get(edge.id, 0.0),
            edge.threshold, edge.width, latched=bool(latch and latch.on),
        )
    return effects


def effective_targets(scenario: Scenario, u1: float, u2: float, u3: float,
                      delays: Dict[str, float], latches: Dict[str, Latch]
                      ) -> Dict[str, float]:
    """Per-node equilibrium: own driven target plus delayed causal edge shifts."""
    targets = {n.id: node_value(n, u1, u2, u3) for n in scenario.nodes}
    effects = edge_effect(scenario, delays, latches)
    for edge in scenario.edges:
        targets[edge.target] += float(edge.gain) * EDGE_TARGET_SCALE * effects[edge.id]
    return targets


def derivatives(scenario: Scenario, state: Dict[str, float], u1: float, u2: float,
                u3: float, latches: Dict[str, Latch]) -> Dict[str, float]:
    """``d(state)/dt`` for the combined node + delay-line vector."""
    _, delays = split_state(scenario, state)
    targets = effective_targets(scenario, u1, u2, u3, delays, latches)
    rates: Dict[str, float] = {}
    for node in scenario.nodes:
        key = NODE_PREFIX + node.id
        rates[key] = (clamp(targets[node.id], 0.0, 100.0) - state[key]) / NODE_TAU
    for edge in scenario.edges:
        key = EDGE_PREFIX + edge.id
        source = state.get(NODE_PREFIX + edge.source, 0.0)
        lag = max(MIN_LAG, float(edge.lag_years))
        rates[key] = (source - state.get(key, source)) / lag
    return rates


def _advance(state: Dict[str, float], slopes: Dict[str, float], scale: float
             ) -> Dict[str, float]:
    return {k: clamp(state[k] + scale * slopes[k], 0.0, 100.0) for k in state}


def rk4_step(scenario: Scenario, state: Dict[str, float], u1: float, u2: float,
             u3: float, latches: Dict[str, Latch], dt: float) -> Dict[str, float]:
    """One classical RK4 step over the joint (node, delay-line) state."""
    k1 = derivatives(scenario, state, u1, u2, u3, latches)
    k2 = derivatives(scenario, _advance(state, k1, dt / 2.0), u1, u2, u3, latches)
    k3 = derivatives(scenario, _advance(state, k2, dt / 2.0), u1, u2, u3, latches)
    k4 = derivatives(scenario, _advance(state, k3, dt), u1, u2, u3, latches)
    return {
        k: clamp(state[k] + (dt / 6.0) * (k1[k] + 2 * k2[k] + 2 * k3[k] + k4[k]), 0.0, 100.0)
        for k in state
    }


# ---------------------------------------------------------------------------
# Threshold crossing detection
# ---------------------------------------------------------------------------


def _interpolate_time(times: Sequence[float], values: Sequence[float], target: float) -> float:
    """Linear crossing time between two samples (used for event markers)."""
    for i in range(1, len(values)):
        lo, hi = values[i - 1], values[i]
        if (lo - target) * (hi - target) <= 0.0 and lo != hi:
            span = hi - lo
            frac = 0.0 if span == 0.0 else (target - lo) / span
            return round(float(times[i - 1] + frac * (times[i] - times[i - 1])), 3)
    return round(float(times[-1]), 3)


def _record_crossings(times: List[float], values: List[float],
                      levels: Sequence[float] = (CRITICAL_LEVEL, MIZAN_FLOOR)
                      ) -> List[Dict[str, object]]:
    """Every downward crossing of ``levels`` plus the final direction."""
    crossings: List[Dict[str, object]] = []
    for level in levels:
        for i in range(1, len(values)):
            prev, cur = values[i - 1], values[i]
            if prev > level >= cur:
                crossings.append({
                    "level": round(float(level), 3),
                    "time": _interpolate_time(times, values, float(level)),
                    "direction": "down",
                })
            elif prev < level <= cur:
                crossings.append({
                    "level": round(float(level), 3),
                    "time": _interpolate_time(times, values, float(level)),
                    "direction": "up",
                })
    return crossings


# ---------------------------------------------------------------------------
# Simulation driver
# ---------------------------------------------------------------------------


def _clamp_inputs(u1: float, u2: float, u3: float) -> Tuple[float, float, float]:
    return (clamp(u1, 0.0, 100.0), clamp(u2, 0.0, 100.0), clamp(u3, 0.0, 100.0))


def _normalise_dt(dt: float, years: float) -> float:
    """Validate and snap ``dt`` so ``years/dt`` is an integer number of steps."""
    step = clamp(float(dt), 0.01, 2.0)
    steps = max(1, int(round(float(years) / step)))
    return float(years) / steps


def _run(scenario: Scenario, state: Dict[str, float], u1: float, u2: float, u3: float,
         years: float, dt: float, latches: Dict[str, Latch]
         ) -> Tuple[List[float], Dict[str, List[float]], List[Dict[str, object]]]:
    """Integrate from ``state`` and return ``(times, histories, events)``."""
    times: List[float] = [0.0]
    histories: Dict[str, List[float]] = {
        n.id: [state[NODE_PREFIX + n.id]] for n in scenario.nodes
    }
    events: List[Dict[str, object]] = []
    steps = max(1, int(round(float(years) / dt)))
    for step in range(1, steps + 1):
        t = round(step * dt, 6)
        state = rk4_step(scenario, state, u1, u2, u3, latches, dt)
        times.append(t)
        for node in scenario.nodes:
            histories[node.id].append(state[NODE_PREFIX + node.id])
        for edge in scenario.edges:
            latch = latches.get(edge.id)
            if latch is None:
                continue
            delayed = state[EDGE_PREFIX + edge.id]
            transition = latch.update(delayed, t)
            if transition is not None:
                events.append({
                    "edge": edge.id,
                    "time": t,
                    "state": transition,
                    "kind": edge.kind,
                    "threshold": round(latch.threshold, 3),
                    "delayed_source": round(delayed, 3),
                })
    return times, histories, events


@dataclass
class Trajectory:
    """One node's integrated path plus its threshold crossings."""

    node_id: str
    label: str
    owner: str
    series: List[float]
    thresholds_crossed: List[Dict[str, object]] = field(default_factory=list)
    final: float = 0.0

    @property
    def peak(self) -> float:
        return max(self.series) if self.series else 0.0

    @property
    def trough(self) -> float:
        return min(self.series) if self.series else 0.0

    def value_at(self, times: Sequence[float], target: float) -> float:
        """Linear interpolation of the series at ``target`` years."""
        if not self.series:
            return 0.0
        if target <= times[0]:
            return round(float(self.series[0]), 3)
        for i in range(1, len(times)):
            if times[i] >= target:
                span = times[i] - times[i - 1]
                frac = 0.0 if span <= 0.0 else (target - times[i - 1]) / span
                return round(float(self.series[i - 1] + frac * (self.series[i] - self.series[i - 1])), 3)
        return round(float(self.series[-1]), 3)

    def to_dict(self, times: Sequence[float]) -> dict:
        stride = max(1, len(self.series) // 26)
        sampled = [
            [round(float(times[i]), 3), round(float(v), 3)]
            for i, v in enumerate(self.series) if i % stride == 0 or i == len(self.series) - 1
        ]
        return {
            "node_id": self.node_id,
            "label": self.label,
            "owner": self.owner,
            "points": sampled,
            "start": round(float(self.series[0]), 3),
            "end": round(float(self.final), 3),
            "peak": round(float(self.peak), 3),
            "trough": round(float(self.trough), 3),
            "thresholds_crossed": self.thresholds_crossed,
            "critical": bool(self.final < CRITICAL_LEVEL),
        }


def simulate(
    scenario: Scenario,
    u1: float,
    u2: float,
    u3: float,
    years: float = 25.0,
    dt: float = 0.1,
    ghosts: bool = True,
    ghost_years: float = 20.0,
    ghost_marks: Sequence[float] = (5.0, 20.0),
) -> dict:
    """Integrate the scenario from its baseline under a fixed control policy."""
    u1c, u2c, u3c = _clamp_inputs(u1, u2, u3)
    years = clamp(float(years), 1.0, 100.0)
    step = _normalise_dt(dt, years)
    latches = build_latches(scenario)
    state = initial_state(scenario)
    times, histories, events = _run(scenario, state, u1c, u2c, u3c, years, step, latches)

    trajectories: List[Trajectory] = []
    for node in scenario.nodes:
        series = histories[node.id]
        trajectories.append(Trajectory(
            node_id=node.id,
            label=node.label,
            owner=node.owner,
            series=series,
            thresholds_crossed=_record_crossings(times, series),
            final=series[-1],
        ))

    final_state = {n.id: round(float(histories[n.id][-1]), 3) for n in scenario.nodes}
    result: dict = {
        "scenario": scenario.key,
        "title": scenario.title,
        "inputs": {"u1": u1c, "u2": u2c, "u3": u3c},
        "years": years,
        "dt": round(step, 6),
        "steps": len(times) - 1,
        "targets": {
            n.id: round(float(node_value(n, u1c, u2c, u3c)), 3) for n in scenario.nodes
        },
        "final_state": final_state,
        "critical_nodes": [n for n, v in final_state.items() if v < CRITICAL_LEVEL],
        "trajectories": [t.to_dict(times) for t in trajectories],
        "latches": [latches[e.id].to_dict() for e in scenario.edges if e.id in latches],
        "events": events,
        "transfer_curves": [
            {
                "edge": e.id,
                "kind": e.transfer,
                "polarity": round(float(e.polarity), 4),
                "gain": round(float(e.gain), 4),
                "lag_years": round(float(e.lag_years), 3),
                "threshold": e.threshold,
                "width": round(float(e.width), 3),
                "curve": transfer_curve(e.transfer, e.polarity, e.threshold, e.width),
            }
            for e in scenario.edges
        ],
    }
    if ghosts:
        result["ghosts"] = ghost_branches(
            scenario, u1c, u2c, u3c, ghost_years, step, ghost_marks, histories)
    return result


def ghost_branches(
    scenario: Scenario,
    u1: float,
    u2: float,
    u3: float,
    ghost_years: float = 20.0,
    dt: float = 0.5,
    marks: Sequence[float] = (5.0, 20.0),
    histories: Optional[Dict[str, List[float]]] = None,
) -> Dict[str, object]:
    """Counterfactual continuations from the *current* state.

    ``policy_a`` ramps the regeneration controls up and extraction down;
    ``policy_b`` does the opposite.  Both re-integrate from ``histories``' final
    values so the cone starts where the solid trajectory ended.
    """
    years = clamp(float(ghost_years), 1.0, 100.0)
    step = _normalise_dt(dt, years)
    seed = {NODE_PREFIX + n.id: clamp(n.capacity, 0.0, 100.0) for n in scenario.nodes}
    if histories:
        for node in scenario.nodes:
            seed[NODE_PREFIX + node.id] = clamp(float(histories[node.id][-1]), 0.0, 100.0)
    for edge in scenario.edges:
        seed[EDGE_PREFIX + edge.id] = clamp(
            seed.get(NODE_PREFIX + edge.source, 0.0), 0.0, 100.0)

    policies = {
        "policy_a": (
            "Regenerative ramp: u1 +20, u2 -20, u3 +20",
            _clamp_inputs(u1 + 20.0, u2 - 20.0, u3 + 20.0),
        ),
        "policy_b": (
            "Extraction ramp: u1 -20, u2 +20, u3 -20",
            _clamp_inputs(u1 - 20.0, u2 + 20.0, u3 - 20.0),
        ),
    }

    branches: Dict[str, object] = {}
    for key, (label, (a, b, c)) in policies.items():
        latches = build_latches(scenario)
        times, branch_histories, _ = _run(
            scenario, dict(seed), a, b, c, years, step, latches)
        branch: Dict[str, object] = {
            "label": label,
            "inputs": {"u1": a, "u2": b, "u3": c},
            "years": years,
            "final_state": {
                n.id: round(float(branch_histories[n.id][-1]), 3) for n in scenario.nodes
            },
            "marks": {},
            "latches": [latches[e.id].to_dict() for e in scenario.edges if e.id in latches],
        }
        for node in scenario.nodes:
            series = branch_histories[node.id]
            traj = Trajectory(node.id, node.label, node.owner, series, final=series[-1])
            branch["marks"][node.id] = {
                "series": [traj.value_at(times, m) for m in marks],
                "end": round(float(series[-1]), 3),
            }
        branches[key] = branch
    return branches


# ---------------------------------------------------------------------------
# Tipping-point diagnostics (the "u2 ~= 61-63" / "u2 <= 52.7" claim)
# ---------------------------------------------------------------------------


def _target_gauge(scenario: Scenario, node_id: str, u1: float, u2: float, u3: float) -> float:
    return clamp(node_value(scenario.node(node_id), u1, u2, u3), 0.0, 100.0)


def tipping_input(
    scenario: Scenario,
    edge_id_value: str,
    u1: float = 62.0,
    u3: float = 48.0,
    lo: float = 0.0,
    hi: float = 100.0,
    tol: float = 1e-4,
) -> Optional[float]:
    """Solve for the ``u2`` at which a tipping edge's source reaches threshold.

    The search is a bisection on the *steady-state* source gauge, so it reports
    the operating point where the edge latches, independent of integration
    error.  Returns ``None`` when the source cannot reach the threshold within
    ``[lo, hi]``.
    """
    latch = build_latches(scenario).get(edge_id_value)
    if latch is None:
        return None
    source = edge_id_value.split("->")[0]

    def gap(u2: float) -> float:
        return _target_gauge(scenario, source, u1, u2, u3) - latch.threshold

    if gap(lo) >= 0.0:
        return round(float(lo), 3)
    if gap(hi) < 0.0:
        return None
    a, b = float(lo), float(hi)
    for _ in range(200):
        mid = (a + b) / 2.0
        if gap(mid) >= 0.0:
            b = mid
        else:
            a = mid
        if abs(b - a) < tol:
            break
    return round(float(b), 3)


def release_input(
    scenario: Scenario,
    edge_id_value: str,
    u1: float = 62.0,
    u3: float = 48.0,
    lo: float = 0.0,
    hi: float = 100.0,
    tol: float = 1e-4,
) -> Optional[float]:
    """Solve for the ``u2`` at which a latched edge falls to its release level."""
    latch = build_latches(scenario).get(edge_id_value)
    if latch is None:
        return None
    source = edge_id_value.split("->")[0]
    level = latch.release_level

    def gap(u2: float) -> float:
        return _target_gauge(scenario, source, u1, u2, u3) - level

    if gap(lo) >= 0.0:
        return round(float(lo), 3)
    if gap(hi) < 0.0:
        return None
    a, b = float(lo), float(hi)
    for _ in range(200):
        mid = (a + b) / 2.0
        if gap(mid) >= 0.0:
            b = mid
        else:
            a = mid
        if abs(b - a) < tol:
            break
    return round(float(b), 3)


def tipping_report(scenario: Scenario, u1: float = 62.0, u3: float = 48.0) -> dict:
    """Machine-readable summary of every tipping edge's hysteresis window."""
    latches = build_latches(scenario)
    rows: List[dict] = []
    for edge in scenario.edges:
        latch = latches.get(edge.id)
        if latch is None:
            continue
        tip = tipping_input(scenario, edge.id, u1, u3)
        rel = release_input(scenario, edge.id, u1, u3)
        rows.append({
            "edge": edge.id,
            "source": edge.source,
            "target": edge.target,
            "kind": edge.kind,
            "threshold": round(latch.threshold, 3),
            "release_level": round(latch.release_level, 3),
            "band": HYSTERESIS_BAND,
            "lag_years": round(float(edge.lag_years), 3),
            "tip_u2": tip,
            "release_u2": rel,
            "hysteresis_width_u2": None if tip is None or rel is None else round(tip - rel, 3),
            "source_at_u2_62": round(_target_gauge(scenario, edge.source, u1, 62.0, u3), 3),
            "source_at_u2_53": round(_target_gauge(scenario, edge.source, u1, 53.0, u3), 3),
        })
    return {
        "scenario": scenario.key,
        "u1": u1,
        "u3": u3,
        "edges": rows,
        "band": HYSTERESIS_BAND,
        "edge_target_scale": EDGE_TARGET_SCALE,
    }
