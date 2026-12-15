# glyphlang — a deterministic veto between an untrusted planner and a conserved graph

[![Tests](https://img.shields.io/badge/tests-stdlib%20unittest-brightgreen)](#verification)
[![Core deps](https://img.shields.io/badge/core%20deps-pydantic%20%2B%20numpy-blue)](#the-four-layers)
[![Verify latency](https://img.shields.io/badge/verify-1.5%20ms%20p50%20(triad%2C%204%20ticks)-orange)](#what-it-costs)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](#license)

`glyphlang` sits between a **proposer** that may be wrong (an LLM, a local model,
a heuristic, a human's saved plan) and a **graph of conserved resources**. The
proposer suggests structural changes; a deterministic engine decides whether they
are allowed to exist. A plan is accepted only if it keeps every vessel inside
`[0.05, 0.98]`, moves no more than the per-tick coupling budget, conserves stock
exactly (catalyst creation declared, not smuggled), and drives the barrier
`h_dag = min_k h_k` monotonically to at least `0.05`.

## What this is not

Read this before the badges convince you otherwise:

* **Not a continuous-time CBF certificate.** There is no Lie-derivative or Nagumo
  condition here. The check is discrete forward invariance: over the proposed
  transition sequence, `h_dag` is non-decreasing and ends above target.
* **Not a physical model.** `h` is a deterministic function of authored glyph
  valences and stock. It is monotone in stock (`dh/dstock > 0`, asserted
  analytically and by central difference), which is what makes stock actuation
  meaningful — but it is an authored prior, not a measurement.
* **Not a plant driver.** There is no Modbus, no LoRa, no serial. There is a
  `Transport` protocol (`send`/`drain`), an in-memory transport for tests and an
  HTTP transport built on `urllib`. Writing a plant adapter is real work.
* **Not dependency-free.** The kernel uses pydantic (models) and numpy (the
  40-vector operators). It is *small*, not *stdlib-only*.

## Quickstart (verified)

```bash
git clone <this repo> && cd cybernetic_harness
pip install -e .                       # pydantic + numpy, declared in pyproject
python -m backend.glyphlang.compiler examples/bioregion_mesh.json
```

Actual output on this machine:

```text
topology bioregion_mesh  nodes=3 edges=3 sensors=2
  boundary         PASS
  congruence       PASS
  vector_choice    PASS
  telemetry        PASS
  sanctions        PASS
  pareto_gate      PASS
  regional_barrier PASS
  anti_contagion   PASS
  h_series         [-1.589286, -1.576421, -0.99927, -0.253072, 0.052519]
```

What that run means, measured rather than asserted:

| quantity | value |
|---|---|
| initial regional barrier (the shocked node is the minimum) | `h = -1.589286` |
| barrier after four ticks | `h = +0.052519` (target `0.05`) |
| monotone? | yes, every tick ≥ the previous |
| pinched conduit `valley → highland` (`form_8`, weight 1.0) | `flux = 0.0` on every tick |
| aid `estuary → highland` / `→ valley` | `0.025` each (the `0.05` budget split 0.5/0.5) |
| conservation | `created 0.008039 == Δstock 0.008039` |

## Python API (verified)

```python
import asyncio
from glyphlang import TopologyCompiler, audit_topology, run_dag_trace

compiled = TopologyCompiler.from_file("examples/bioregion_mesh.json").compile()
report = audit_topology(compiled)                 # dict: {"ok": bool, "checks": {...}}
assert report["ok"], report["checks"]

packet = asyncio.run(compiled.bridge.ingest_frame({"aquifer_head": 85.0}))
print(packet["stocks"]["A"], packet["cbf_hx"])    # affine map, then clamp

trace = run_dag_trace(compiled.dag, steps=4)      # DAGTrace dataclass
assert trace.safe and trace.monotone
assert trace.h_series[-1] >= 0.05
```

The spec schema is explicit — these are the exact keys the compiler reads:

```json
{
  "schema": 1,
  "kind": "dag",
  "key": "bioregion_mesh",
  "spec": {
    "title": "Three-valley coalition",
    "nodes": [
      { "id": "estuary", "preset": "neighborhood" },
      { "id": "valley", "preset": "lab" },
      { "id": "highland", "preset": "watershed",
        "override": { "A": { "stock": 0.05 }, "B": { "stock": 0.30 } } }
    ],
    "edges": [
      { "id": "aid_valley", "src_node": "estuary", "dst_node": "valley",
        "form": "form_6", "weight": 0.5 },
      { "id": "aid_highland", "src_node": "estuary", "dst_node": "highland",
        "form": "form_6", "weight": 0.5 },
      { "id": "throttle_highland", "src_node": "valley", "dst_node": "highland",
        "form": "form_8", "weight": 1.0 }
    ],
    "sensors": [
      { "signal": "aquifer_head", "vessel": "A", "min_raw": 0.0, "max_raw": 100.0 }
    ]
  }
}
```

Server (studio + SSE stream): `python -m backend --serve`, then
`http://127.0.0.1:8765/` for the canvas and
`/api/glyph/telemetry/stream` for Server-Sent Events.


## The proposer gate

The "untrusted planner" is a real interface, not a box in a diagram:

```python
from glyphlang import PlanProposer, DeterministicReflexProposer, verify_and_select

class MyPlanner:                      # anything with this method conforms
    def propose(self, dag, target_h=0.05, resolver=None):
        return [{"label": "my idea", "edge_forms": {"aid_highland": "form_6"}}]

selection = verify_and_select(dag, DeterministicReflexProposer().propose(dag))
selection["ok"]                      # False means: nothing offered was legal
selection["selected"]["label"]       # the survivor with the highest final h
selection["results"]                 # one row per candidate, with the veto reason
```

A candidate is a plain dict, so a planner never has to import a class:

| key | meaning |
|---|---|
| `label` | optional name, echoed in `results` |
| `edge_forms` | `{edge_id: operator_key}` — re-tune couplings without rebuilding the graph |
| `plans_by_node` | optional intra-node `StepPlan` sequences |
| `dag` | optional whole-graph proposal (a different `GlyphDAG`) |
| `steps` / `target` | optional overrides for the trace |

`verify_and_select` accepts a candidate only if **all** of these hold:
`trace.safe`, `trace.monotone`, and every source's *realized* flux ≤
`COUPLING_BUDGET` (recomputed from the frames, so a bug in the coupling code
cannot slip a plan through). Among survivors the highest final `h` wins.

Measured on the shocked coalition: the reflex proposer offers
`throttle-ailing-drains` (all three edges pinched, because all three nodes are
below target) and `canonical`; both are safe, and the selector picks the throttle
at `h_final = 0.054977` over the as-authored `0.052519`.

Vetoes are explicit and testable — `[{"dag": <floors-pinned graph>}]`,
`[{"edge_forms": {"ghost": "form_8"}}]`, `[{"edge_forms": {"e1": "form_99"}}]`
and `[]` all return `ok: False` with a reason, and never raise.

## The four layers

| Layer | Module | Dependencies | Purpose |
|---|---|---|---|
| 1 · invariant kernel | `radical_grammar`, `operators`, `dag` | **pydantic, numpy** | bounded vessels, 40-vector operators, Kirchhoff couplings, `run_dag_trace` |
| 2 · compiler + proposer gate | `compiler`, `proposer`, `cot`, `governor` | inherits Layer 1 | spec → validated graph; untrusted candidates → veto or selection |
| 3 · telemetry + federation | `telemetry`, `federation/*` | inherits Layer 1; **adds nothing** (stdlib `urllib`/`asyncio`) | affine sensor map, integrity-digest frames, islanding |
| 4 · studio + SSE | `routes`, `frontend/studio` | `fastapi`, `uvicorn` (**optional extra**) | canvas, SSE stream, self-test |

Lower layers never import from higher ones: the kernel has no knowledge of
telemetry, federation or a web server.

## Under the hood

**Triads.** Every node is three bounded vessels — `A` (source/potential), `M`
(mediator/throughput), `B` (sink/dissipation) — with stock in `[0.05, 0.98]`. The
floor prevents division-by-zero starvation; the ceiling prevents saturation.

**Operators.** A coupling or transition is one of five discrete keys; the model
chooses a symbol, never an equation:

| key | `pipe_op` | effect on a coupling |
|---|---|---|
| `form_3` | `raw` | full request admitted, unmodulated |
| `form_5` | `sieve` | admitted in proportion to the receiver's synergy |
| `form_6` | `reciprocity` | full request, and the only operator that may **create** stock (declared, `conserves = False`) |
| `form_8` | `pinch` | `edge_factor = 0.0` — the valve is closed |
| `form_10` | `sieve` | as `form_5` with a different valence prior |

**The regional barrier.** For every node, `h_k` is the weakest margin of its
normalised `A`/`B` scores against the joint threshold `θ = 0.65`; the region is
the weakest link, `h_dag = min_k h_k ≥ 0.05`. `Δstock` must equal the declared
catalyst creation to `1e-9`.

**Anti-contagion (Layer 3).** `policy.decide` is a pure function with three
thresholds: a donor at `h ≥ 0.12` may aid with `form_6` clamped to
`min(request, 0.05, h − 0.055)`; a node at `h ≤ 0.055` pins `form_8` and islands;
an islanded node stays sealed until `h ≥ 0.08` (hysteresis, so a flapping valve
cannot chatter). Frames are integrity-digested with SHA-256 over canonical JSON,
which catches relay corruption and naive tampering — peer *authentication* is the
seam where an HMAC or the existing HSO token chain plugs in. The invariant the
tests assert is that when one node collapses, its neighbours' barriers **do not
move at all** (`Δ == 0` within `1e-9`): zero cascade.



## Verification

```bash
python -m unittest discover -s tests                             # the whole gate
python -m backend.glyphlang.compiler examples/bioregion_mesh.json # exit 0 when 8/8 pass
git grep -c fillText frontend/studio/engine.js                    # 2 (canvas mute invariant)
```

The eight Ostrom principles are eight *mechanisms* with eight *assertions* — the
check names below are the keys `audit_topology` returns:

| # | principle | mechanism | measured assertion |
|---|---|---|---|
| 1 | clearly defined boundaries | `STOCK_MIN/MAX`, `clamp_stock` | every vessel in every frame stays inside `[0.05, 0.98]` |
| 2 | congruence with local conditions | `DAGNode.override`, `expand_node` | per-node stock overrides survive expansion intact |
| 3 | collective choice as explicit vectors | `WAZN_OPERATOR_CHAIN`, `project_slots` | every configured operator projects to finite, non-negative 40-vector norms |
| 4 | monitoring / accountable monitors | `TelemetryBridge`, `map_to_stock` | the affine map hits `0.05`/`0.98` at the range ends and clamps drift beyond them |
| 5 | graduated sanctions | `form_8` in `run_dag_trace` | a pinched edge carries `flux = 0.0` on every tick |
| 6 | conflict resolution | `verify_and_select` | unfundable, malformed and over-budget candidates are vetoed; survivors ranked by final `h` |
| 7 | regional barrier | `h_dag = min_k h_k` | `h_series` monotone, ending `+0.052519 ≥ 0.05` |
| 8 | nested enterprises | `federation.mesh`, `COUPLING_BUDGET` | a collapse islands the node and its neighbours' `h` moves by `Δ == 0` (1e-9) |

An honest caveat on the mapping: principles 2 and 3 are *structural* checks
(overrides validate; operators project). They show the machinery exists; they are
not evidence of actual collective choice by a community.

### What it costs (measured, 4-core laptop, idle)

| path | p50 | p95 |
|---|---|---|
| `run_trace` — 1 triad, 4 steps | **1.49 ms** | 1.80 ms |
| `run_dag_trace` — 3 nodes, 4 ticks | 20.4 ms | 46.0 ms |
| `evaluate_triad_physics` — one node | 0.135 ms | 0.171 ms |
| `margin_report` — the cheap control path | **0.019 ms** | 0.019 ms |

That is ≈1.7 ms per node-tick for a full verified trace, and ~19 µs for the
single-node margin a tight control loop should call. The `< 2 ms` figure applies
to a single triad's four-step trace, not to a federated coalition.

## Limitations

* **No continuous-time certificate.** Discrete forward invariance only.
* **`h` is an authored prior**, monotone in stock but not a physical model.
* **No plant drivers, no authenticated peers.** A digest detects tampering; it
  does not prove who sent a frame.
* **`COUPLING_BUDGET = 0.05` is a design constant**, chosen by measurement (0.10
  trips the barrier at the default target); it is not derived from your plant's
  time constants.
* **The shipped presets are conflict scenarios** and sit below the barrier at
  rest (`h ≈ −1.3`). A healthy coalition needs per-node overrides or a calmer
  preset; "safe out of the box" is not a claim this library makes.
* **Federation transport is in-memory and HTTP.** A serial/LoRa adapter is an
  interface to implement, not code that exists here.

## License

MIT — see [`LICENSE`](../LICENSE).

