# 08 — Compose a DAG

**Goal:** view a multi-branch graph, move the camera, and build one of your own.

![The graph view: four nodes, split and merge pipes, master h_dag](../../shots/graph-macro.png)

## 1. Look at the built-in diamond

Open <http://127.0.0.1:8765/?dag=watershed_split_merge>.

Four nodes are laid out by topological rank:

```text
headwaters ──split──► agri_branch ──merge──┐
     └──────split──► urban_branch ──merge─┴──► estuary_sink
```

Each card carries the three vessels (A amber, M emerald, B cyan), its own `h`,
and a teal border once it is safe. The pipes carry the coupling operator as a
sprite badge, and the number at the top is the network barrier:

```text
h_dag = min over every node
```

That is the whole point of the graph: a plan is accepted only when **every**
branch and the merge sink clear `h >= 0.05` at the same time.

## 2. Move the camera

| input | effect |
|---|---|
| wheel | zoom at the cursor, `0.25×` … `16×` |
| drag on the canvas | pan |
| `0` | fit the whole graph |
| `Show` / `Fit` in panel 9 | load the selected graph / re-fit |
| `1×` / `4×` / `16×` | the triad view's level-of-detail ladder (unchanged) |

Zooming out is how you see the network; zooming in keeps the fluid levels
readable.

## 3. Build your own

Panel **9 · Graph**:

1. set *Key* and *Title*;
2. pick a preset and press **+ Node** (repeat for each triad);
3. choose source node, operator, destination node, weight, then **+ Pipe**;
4. press **Run graph** (deterministic) or **Run with model**;
5. **Export graph** downloads the draft JSON.

The draft is validated server-side before anything is drawn: cycles, unknown
endpoints, a source whose outgoing weights exceed `1.0`, and bad glyph names are
all refused with a `422` and the specific reason.

## 4. Two rules the canvas cannot show you

* **Coupling budget.** Each source vessel donates at most `0.05` stock per tick,
  split across its outgoing pipes by weight. A split therefore drains slowly by
  design: measured, a `0.05` donation keeps `h_dag` monotone at the default
  target while `0.10` trips the barrier.
* **Gate timing.** `h_dag` is compared at tick boundaries, not per individual
  flow. Step 1 of the canonical plan sets every node to `form_8`, which lowers
  `h` once; from tick 1 onward the series must be non-decreasing.

## 5. What the model does

`Run with model` sends the graph — node order, current glyphs, and which node
holds `min(h)` — and expects exactly four steps per node plus one operator per
pipe. On the built-in diamond a live model was **rejected on the first attempt**
and accepted on the repair retry:

```text
source: llm | attempts: 2
attempt 1 rejected: final h_dag -0.495843 does not reach target 0.050;
                    unsafe at the final tick: all four nodes
h_series: [-1.43437, -1.446659, -0.740246, +0.153648, +0.167819]
```

Without a key, or when both attempts fail, the deterministic graph plan runs and
`source` says `deterministic`.

## 6. Per-node overrides

Select a node in panel 9 and press **edit**: four glyph pickers appear for
vessels **A** and **B** plus an optional stock field. Choosing `— preset —`
clears that slot again, and the node shows a `custom` chip in the list.

![A node with a slot override: dotted accent, sparkline, form badge](../../shots/graph-override.png)

On the canvas an overridden node gets a **dotted inner accent**, so you can tell
a clean preset from an edited one at a glance. The card also carries the node's
own wazn form badge and five small bars: its 40-vector projected to block norms.

Overrides are ordinary `DAGNode.override` values —

```json
{"A": {"crown": "iso_lock", "affect": "inspired", "stock": 0.9}}
```

— re-validated through `Triad` on expansion, so an unknown glyph or an
out-of-range stock is a `422`, never a silent lie. The engine reads the expanded
triad from `GET /api/glyph/dags/{key}/nodes/{id}`; the browser never assembles one.

Double-click any node on the canvas to drill into it: the server expands the node
(preset + overrides) and hands back a full triad with its physics, which the
triad view then renders. `Show` in panel 9 returns to the graph.

Back to the [tutorial index](../index.md).
