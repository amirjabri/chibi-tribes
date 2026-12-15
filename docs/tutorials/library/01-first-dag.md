# 01 — Your first conserved-flow DAG

**What you will build:** a two-node graph — a solar array charging a battery
buffer — compiled from a JSON spec, traced for four ticks, and read down to its
conservation ledger.

**Time:** ten minutes. **Files:** [`solar_battery.json`](../../../examples/tutorials/solar_battery.json),
[`run_tutorial_1.py`](../../../examples/tutorials/run_tutorial_1.py).

```bash
python examples/tutorials/run_tutorial_1.py
```

Every number below is that command's output, on this repository. If yours
differs, the tutorial is stale — please open an issue.

## The three objects, and nothing else

Before the first line of code, fix these three names. Everything in glyphlang is
built from them.

| object | what it is | where it lives |
|---|---|---|
| **triad** | one decision unit: three vessels `A`, `M`, `B` | `radical_grammar.Triad` |
| **node** | a triad plus a preset name and optional overrides | `dag.DAGNode` |
| **edge** | a labelled pipe from one vessel of one node to a vessel of another | `dag.DAGEdge` |

A **DAG** is nodes plus edges. That is the whole model.

### The vessels

Every triad has exactly three, and they are not interchangeable:

- **`A`** — the first party (here: supply capacity).
- **`M`** — the *mizan* mediator: it holds the balance and may move stock, but it
  cannot vote.
- **`B`** — the second party (here: demand capacity).

Each vessel holds a *stock*, a number in `[0.05, 0.98]`. The bounds are not
cosmetic: `0.05` is the floor a vessel may never underflow (an empty vessel is a
ruined one, so the model stops *before* zero), and `0.98` is the ceiling a
vessel may never exceed. `clamp_stock` enforces both, and the pydantic field on
`Holon.stock` refuses out-of-range values before any physics runs:

```python
clamp_stock(0.00) = 0.05
clamp_stock(0.50) = 0.50
clamp_stock(1.70) = 0.98
```

### The barrier

The safety score of a triad is a single number `h`. It is the minimum of the two
normalized margins, so *the weaker party decides*:

> `h = min( (A - θ) / (1 - θ), (B - θ) / (1 - θ) )` with `θ = 0.65`

`h ≥ 0.05` means safe. `h < 0.05` means the triad is in breach and the engine
will say so, with the binding axis named.

## Step 1 — compile a spec

A spec is JSON. Write it once, keep it in version control, and let the compiler
validate it — never hand-build a `GlyphDAG` in application code.

The spec below is `examples/tutorials/solar_battery.json`, abridged:

```json
{
  "kind": "topology",
  "spec": {
    "key": "solar_battery",
    "title": "Solar array feeding a battery buffer",
    "nodes": [
      { "id": "solar",   "preset": "watershed", "pos": [0.25, 0.5] },
      { "id": "battery", "preset": "lab",       "pos": [0.75, 0.5] }
    ],
    "edges": [
      { "id": "charge", "src_node": "solar", "dst_node": "battery",
        "form": "form_5", "weight": 0.4 }
    ],
    "sensors": [
      { "signal": "solar_irradiance", "vessel": "solar.A",   "min_raw": 0,  "max_raw": 1200 },
      { "signal": "battery_voltage",  "vessel": "battery.A", "min_raw": 10, "max_raw": 15 }
    ]
  }
}
```

`preset` names a shipped triad template; `sensors` are ignored here and used in
[lesson 02](../library/02-telemetry-bridge.md). Compile it:

```python
from glyphlang.compiler import TopologyCompiler

compiled = TopologyCompiler.from_file("examples/tutorials/solar_battery.json").compile()
```

```text
key:      solar_battery
title:    Solar array feeding a battery buffer
nodes:    ['solar', 'battery']
edges:    ['charge']
sensors:  [('solar_irradiance', 'A', 0, 1200), ('battery_voltage', 'A', 10, 15)]
issues:   none -- the graph passed validate_dag()
```

`CompiledTopology` hands back four things: `dag`, `bridge` (a telemetry bridge
bound to the first node), `sensors`, and `issues` (the list `validate_dag`
filled). A graph with a dangling edge never gets this far:

```text
CompileError: edge charge: unknown dst_node 'coal_bunker'
```

**Compile-time failure is the cheapest failure you will ever get.** There is no
`try` around the physics later that is worth more than a `CompileError` now.

## Step 2 — look inside a node

```python
from glyphlang.dag import expand_node
from glyphlang.physics_verifier import margin_report
```

```text
solar    A=0.260 M=0.840 B=0.300  h=-1.331221 (binding A)
battery  A=0.240 M=0.850 B=0.340  h=-1.434370 (binding A)
edge charge: solar.B -> battery.A, form form_5, weight 0.40
```

Read that carefully, because it is the most important paragraph in this
tutorial: **both nodes are in breach before anything happens.** `h` is negative;
`A` is the binding axis in both, and `A` sits at `0.26` against a `0.65`
threshold. The shipped presets are *shocked scenarios* — crises to be repaired,
not models of a healthy plant. A graph that compiles is a well-formed question,
not a solved problem.

Note also which vessels the edge touches: `solar.B → battery.A`. Unless you
override them, the operator form chooses the vessels; `form_5` here reads `B` of
the source into `A` of the destination.

## Step 3 — trace four ticks

```python
from glyphlang.dag import run_dag_trace

trace = run_dag_trace(compiled.dag, steps=4)
```

```text
tick  h_dag
   0  -1.434370
   1  -1.427074
   2  -0.850691
   3  -0.087174
   4  +0.053018
safe:     True
monotone: True
target:   0.05
issues:   none
```

Three things to notice.

1. **`h_dag` is the minimum over nodes.** Tick 0 is `-1.434370`, which is the
   battery's `h`, not the solar array's `-1.331221`. A graph is as safe as its
   weakest node — always.
2. **`monotone` is a separate promise from `safe`.** `safe` says the final tick
   cleared the barrier; `monotone` says the series never went backwards on the
   way. A plan that dips before it recovers is still refused, because a dip below
   the floor is a failure that already happened.
3. **Uneventful recovery is the normal case.** Four ticks, no drama, no repair
   needed: the transfer step moves stock from `solar.B` into `battery.A`, and the
   weaker node's margin climbs with it.

## Step 4 — read the conservation ledger

This is the part that separates a simulation from a story. The engine tracks
whether stock *moved*, or merely *appeared*.

```text
total stock start: 2.830000
total stock end:   2.835359
delta:             +0.005359
catalyst created:  +0.005359
drift:             +0.000000001000  (tolerance 1e-6)
flux per edge:      {'charge': [0.0, 0.0059375, 0.0225, 0.04375, 0.04234375]}
```

The delta is **not zero** — and that is the correct result. `transfer()` is a
catalyst operator: it may *create* a small amount of stock, but it must declare
exactly how much. `run_dag_trace` recomputes the movement from the frames and
fails the run if `delta ≠ created` beyond `1e-6`. The books balance because
they are *checked*, not because nothing happened.

The flux series is the second half of the guarantee. Peak flux is `0.04375`,
against a per-tick coupling budget of `0.05`. Nothing is ever allowed to move
more than that in one tick, so a plan cannot be "safe on average" by moving a
whole reservoir at once.

| the invariant you just used | enforced by | refuses |
|---|---|---|
| vessels stay in `[0.05, 0.98]` | `Holon.stock` bounds, `clamp_stock` | pydantic `ValidationError` |
| no flow exceeds `0.05`/tick | `_apply_couplings`, `COUPLING_BUDGET` | trace `issues` |
| `Σstock` delta equals declared creation | `run_dag_trace` ledger | trace `issues` |
| `h` reaches the target and never dips | `MizanBarrier`, monotonicity check | `safe = False` |

## Pitfalls

- **`h_dag` is a minimum, not an average.** One breaching node sinks the whole
  graph no matter how healthy the others are. Optimizing the mean is a bug.
- **Do not "fix" a preset in place.** Use a node `override` (see lesson 03) or
  fork the preset (lesson 07); presets are shared template objects.
- **`steps=4` is not magic.** It is the default for the shipped scenarios; a
  harder shock needs more ticks, and the trace says so in `issues`.
- **`safe` on a trace is not a certificate about your plant.** It certifies the
  graph you gave it, under the model it has.

## What you can do now

You can compile a graph, read a triad, read a barrier series, and audit a
conservation ledger. That is the entire substrate; the rest is wiring.

**Next:** [02 — Wiring physical sensors to the telemetry bridge](../library/02-telemetry-bridge.md)
feeds these vessels from real signals. **Also relevant:** [08 — compose a DAG](../studio/08-compose-a-dag.md)
for split/merge topologies, and the [field guide](../../glyphlang.md) for the
operator table.
