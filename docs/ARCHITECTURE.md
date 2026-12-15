# Architecture

How the harness and the `glyphlang` kernel are put together, how data moves through
them, and where each invariant is actually enforced. Every claim here is backed by a
file you can open and a test you can run; when the two disagree, the test wins.

- [1. Two products in one tree](#1-two-products-in-one-tree)
- [2. Directory map](#2-directory-map)
- [3. The four rings](#3-the-four-rings)
- [4. End-to-end data flows](#4-end-to-end-data-flows)
- [5. Where the invariants live](#5-where-the-invariants-live)
- [6. Testing](#6-testing)
- [7. Configuration](#7-configuration)
- [8. Enabling advanced features](#8-enabling-advanced-features)
- [9. Gotchas](#9-gotchas)
- [10. Quick reference](#10-quick-reference)

---

## 1. Two products in one tree

| | what it is | entry points |
|---|---|---|
| **The harness** | a neuro-symbolic dashboard: a model proposes *symbols*, a deterministic engine scores them, a canvas renders only verified telemetry | `python -m backend --serve` -> `/` (studio), `/chat` (mediation) |
| **The `glyphlang` library** | the same engine packaged as an installable control-barrier kernel plus compiler, proposer gate and telemetry/federation adapters | `pip install -e .`, `import glyphlang`, `python -m glyphlang.compiler` |

### Vocabulary

The tree has two eras of names; this is the map between them.

| older name (retained on `/legacy`) | current name |
|---|---|
| URP / Lexigram / HSO packet | `glyphlang` / Triad / Holon |
| octave basins, Solfeggio carrier | the 8 octave anchors of the 40-vector frame |
| CBF `h(x)` over `u1/u2/u3` | `MizanBarrier` over normalised `A`/`B` slots |
| `/api/octave`, `/api/telemetry`, `/api/v1/*` | `/api/glyph/*` |

The radical-algebra studio supersedes the v2.0-Lexigram dashboard. The older
surface still exists (`backend/legacy/hso.py`, `backend/safety.py`, `/legacy`) with its
own tests; it is not described here. `backend/legacy/server_legacy.py` is the previous
transport, and the original `CLINE_SPEC.md` is kept only as a historical
document, not as a requirement.

## 2. Directory map

```
glyphlang/               THE LIBRARY  (section 3)
  radical_grammar.py     alphabet, Holon, Triad, stock in [0.05, 0.98]
  operators.py           40-vector embed, WAZN operator chains
  barriers.py            EllipsoidBarrier, UnionBarrier, certificates
  octave_frame.py        the orthonormal 8-vertex octave frame
  config.py              LLMSettings: reads env/.env once, never logs the key
  physics_verifier.py    scores, MizanBarrier, transfer, conservation
  dag.py                 GlyphDAG, COUPLING_BUDGET, run_dag_trace
  cot.py                 StepPlan, run_trace, TARGET_H
  compiler.py            spec -> validated (GlyphDAG, TelemetryBridge) + Ostrom card
  proposer.py            PlanProposer protocol, reflex proposer, verify_and_select
  governor.py            opt-in breach -> verified repair
  llm_plan.py            untrusted model access, parse + repair loop
  presets.py, store.py   built-ins vs user JSON
  serialize.py           canonical text mirror of a triad
  telemetry.py           sensor range -> stock, fan-out, SSE (stdlib)
  federation/            envelope.py, policy.py, mesh.py (stdlib)
  routes.py              /api/glyph/* (mounted by backend/server.py)
backend/                 THE HARNESS
  __main__.py            CLI: telemetry printout, --json, --serve  <- the entry point
  server.py              FastAPI app assembly + run(); includes the routers below
  static_routes.py       /, /chat, /legacy, JS/CSS, /preview.png
  legacy_routes.py       /api/* and /api/v1/* (the older URP API)
  harness_state.py       chain ring buffer, v1 pipeline, shared helpers
  settings.py            re-export of glyphlang/config.py (LLMSettings, key masking)
  safety.py              re-export of glyphlang/barriers.py (UnionBarrier)
  rosetta_harvester.py   state promotion / replay harness (harness tooling, not kernel)
  mediation/             conversation dashboard and its LLM schema
  legacy/                the v1/v2 URP half (octave, consensus, HSO): hso.py, hso_packet.py,
                         octave_topology.py, state_engine.py, cyber_harness.py, pipeline.py,
                         harness.py, basins.py, consensus.py, filter.py, dynamics.py,
                         jacobian.py, graph_metrics.py, latent_extractor.py, render.py,
                         schemas.py, server_legacy.py - imported lazily, off the default path
frontend/
  studio/                index.html, studio.js, engine.js, studio.css   <- the canvas
  index.html, app.js, style.css, selftest.*   the older v2 dashboard, served at /chat
  legacy/index_v1.html   the v1 single-file dashboard, served at /legacy
presets/                 runtime USER store (empty in git; URP_PRESET_DIR overrides)
examples/                shipped sample topologies (bioregion_mesh.json, smart_grid/, tutorials/)
demo/                    runnable evidence: tour.py, common/ guards, smart_grid/ scenarios + dashboard
tests/                   19 modules (+ tests/js/harness.html)
tools/                   make_selftest_reference.py, sync_frontend_mirror.py
experiments/ablate.py    LLM-vs-deterministic ablation study
docs/                    glyphlang.md, ARCHITECTURE.md (this file), tutorials/, shots/, history/
pyproject.toml           the glyphlang distribution and its extras
```

## 3. The four rings

```
L4  surfaces      backend/server.py, glyphlang/routes.py, frontend/studio/*, tools/
     |  depends on
L3  adapters      glyphlang/telemetry.py            sensor range -> stock, fan-out, SSE
                  glyphlang/federation/envelope.py  integrity-digested frames
                  glyphlang/federation/policy.py    aid / pinch / island (pure function)
                  glyphlang/federation/mesh.py      MeshNode owns ONE Triad; gateway = region gate
     |  depends on
L2  orchestration glyphlang/compiler.py    spec -> validated (GlyphDAG, TelemetryBridge)
                  glyphlang/proposer.py    PlanProposer protocol, reflex proposer, verify_and_select
                  glyphlang/governor.py    opt-in breach -> verified repair
                  glyphlang/llm_plan.py    untrusted model access, parse + repair loop
                  glyphlang/presets.py, store.py    built-ins vs user JSON
     |  depends on
L1  kernel        glyphlang/radical_grammar.py  alphabet, Holon, Triad, stock in [0.05, 0.98]
                  glyphlang/operators.py        40-vector embed, WAZN operator chains
                  glyphlang/barriers.py         EllipsoidBarrier, UnionBarrier, certificates
                  glyphlang/octave_frame.py     the orthonormal 8-vertex frame
                  glyphlang/physics_verifier.py scores, MizanBarrier, transfer, conservation
                  glyphlang/dag.py              GlyphDAG, COUPLING_BUDGET = 0.05, run_dag_trace
                  glyphlang/cot.py              StepPlan, run_trace, TARGET_H = 0.05
```

A layer may import only from below it. Two checks that run in a second:

```bash
# L1 has no web dependency
grep -rn "fastapi\|starlette" glyphlang/*.py | grep -v routes.py   # empty
# L3 adds no third-party dependency (urllib + asyncio only)
grep -n "^import\|^from" glyphlang/telemetry.py glyphlang/federation/*.py
```

## 4. End-to-end data flows

### A - a single triad: propose, then verify

```
llm_plan.propose_plan(prompt, triad)   async, untrusted; falls back to plan_steps()
      -> PlanResult(plans=[StepPlan(form, slots, draw)], source, warnings)
cot.run_trace(triad, plans=...)        deterministic: slots -> transfer -> top-up -> evaluate
      -> evaluate_triad_physics()       scores, cbf{margins, smt_status}, h, torque, operator
      -> CotTrace(steps, safe, issues)  the verdict; issues name the failing inequality
```

The proposer never emits a number: `parse_plan` rejects any reply that states scores.

### B - a graph: compile, trace, gate

```
examples/bioregion_mesh.json
  -> compiler.compile_topology()   clamp overrides -> model_validate -> validate_dag; bind sensors
  -> (GlyphDAG, TelemetryBridge)
  -> dag.run_dag_trace()           per tick: intra-node steps -> _apply_couplings -> snapshot
       DAGFrame: nodes{}, flows[{edge, flux, requested, pinched, blocked}], edge_flux{}, h_dag
  -> proposer.verify_and_select()  safe AND monotone AND realized flux <= COUPLING_BUDGET
                                   survivors ranked by final h
```

### C - the canvas

```
studio.js boot -> GET /api/glyph/presets/{key} -> Engine.setPreset() -> requestAnimationFrame
engine.frame(): camera transform -> drawWheel/drawPipe/drawVessel/drawBeam -> text() gate
                LOD = lodWeights(camera.scale / fitScale)   continuous alpha, never booleans
```

`engine.js` contains exactly two `fillText` call sites: the atlas rasteriser and the
`text()` gate. Everything else on the canvas is a sprite blit or a vector path, which
is what makes mute mode provable rather than aspirational.

### D - telemetry to canvas

```
sensor -> POST /api/glyph/telemetry/push {signal: value}
   -> TelemetryBridge.ingest_frame: map_to_stock(value, min_raw, max_raw), clamp [0.05, 0.98]
      -> triad.with_stocks() -> evaluate_triad_physics() -> packet = stocks + full report
      -> publish() to queue subscribers (put_nowait; a stalled queue is dropped)
   -> GET /api/glyph/telemetry/stream   (SSE: retry 3000, 15 s keepalive, unsubscribe in finally)
   -> studio.js EventSource -> Engine.setStocks() + setStepPhysics() -> beam tilts, vessels fill
```

### E - federation (per-node Triads; this is why bridges live here)

```
MeshNode.broadcast() -> envelope.seal_frame(SHA-256 over canonical JSON) -> Transport.send
MeshGateway.poll()   -> every other node: open_frame (verify) -> policy.decide(local_h, neighbour_h)
     h >= 0.12 -> aid form_6, clamped to min(request, 0.05, h - 0.055)
     h <= 0.055 -> pinch form_8 and island until h >= 0.08   (hysteresis)
region gate: h_region = min_k h_k
invariant:   a collapse leaves the neighbours' h unchanged (delta == 0 within 1e-9)
```

### F - the governor (off unless asked)

```
URP_GOVERNOR=1 -> subscribes to the bridge -> packet with cbf_hx < 0.05
   -> plan (deterministic unless URP_GOVERNOR_ALLOW_LLM=1 and a key exists)
   -> run_trace gate -> publishes {"type":"repair", steps, verified, issues}
   -> URP_GOVERNOR_APPLY=1 also feeds the verified steps back through the channel inverse
   bounded by a 5 s cooldown and 20 resolutions per process
```

## 5. Where the invariants live

| invariant | enforced in | asserted by |
|---|---|---|
| stock stays in `[0.05, 0.98]` | `radical_grammar.STOCK_MIN/MAX`, `Holon.stock` field bounds, `clamp_stock`, `Triad.with_stocks` | `test_glyphlang`, `test_ostrom_invariants` (boundary) |
| conservation (catalyst declared) | `physics_verifier.transfer` + `run_dag_trace` comparing `delta` to `created_total` at 1e-9 | `test_glyphlang`, `test_glyphlang_dag` |
| per-tick coupling budget | `dag._apply_couplings` (`COUPLING_BUDGET = 0.05`, clamped by floors) and `proposer.verify_and_select` recomputing it from realized flux | `test_glyphlang_dag`, `test_proposer` |
| barrier recovery | `physics_verifier.MizanBarrier`, `run_dag_trace` monotonicity + final target | `test_glyphlang_cot`, `test_ostrom_invariants` |
| legal operators only | `DAGEdge._legal_form`, `compiler` (`validate_dag`), `proposer._check_operator_keys` | `test_glyphlang_dag`, `test_ostrom_invariants`, `test_proposer` |
| overrides are validated, not trusted | `dag.expand_node` re-validating through `Triad.model_validate` | `test_glyphlang_dag`, `test_ostrom_invariants` (congruence) |
| frames cannot be tampered in transit | `federation.envelope.seal_frame/open_frame` (SHA-256 over canonical JSON) | `test_federation` |
| no cascade | `federation.policy.decide` + `MeshGateway.isolate_breached` | `test_federation` (`delta == 0` within 1e-9) |
| the model never states a verdict | `llm_plan.parse_plan` (`_reject_scores`) | `test_glyphlang_routes`, `test_perf` (keyless path) |
| the canvas cannot draw words when muted | `engine.text()` gate; exactly 2 `fillText` sites | `test_studio_pointer` (browser), `test_packaging` (static) |
| tests never dirty the repo | `store.preset_dir()` honouring `URP_PRESET_DIR` | `test_store` |
| docs do not rot | link/image checker over `README.md` and `docs/` | `test_docs` |

## 6. Testing

### Tier 0 - the whole gate (about 3 s, hermetic)

```bash
python -m unittest discover -s tests      # the whole gate
```

Hermetic means: no network (the keyless tests poison `httpx.AsyncClient`), no writes
outside a temp dir (`test_store` asserts `presets/` ships empty), and no browser
requirement.

| file | what it protects |
|---|---|
| `test_glyphlang.py` | 24-glyph alphabet, 5 wazn operators, scores, conservation, barrier monotonicity |
| `test_glyphlang_cot.py` | the 4-step chain, monotone `h`, the repair loop |
| `test_glyphlang_dag.py` | split/merge conservation, cycle refusal, `edge_flux`, canvas static guards |
| `test_glyphlang_routes.py` | every HTTP route including 422/404 paths, fork/import/export |
| `test_glyphlang_telemetry.py` | affine map, binding-axis `h`, fan-out/drop, SSE generator, governor truth table |
| `test_ostrom_invariants.py` | the eight-principle card plus compiler refusals |
| `test_federation.py` | envelope tamper refusal, policy hysteresis, islanding, zero cascade |
| `test_proposer.py` | reflex recovery; unfundable, ghost-edge, unknown-operator and empty vetoes |
| `test_packaging.py` | `import glyphlang` is the same objects; the declared dependency floor |
| `test_studio_pointer.py` | headless Chromium: drag, wire snap, radial picker, deep-link zoom (skips without a browser) |
| `test_store.py` | user presets round-trip; the repo ships no user files |
| `test_docs.py` | every doc link/image resolves and the README lists every kernel module |
| `test_tutorials.py` | every quoted tutorial output is verbatim script output |
| `test_tour.py` | every line quoted in `docs/TOUR.md` is really printed by `demo/tour.py` |
| `test_layering.py` | the four rings, checked on the imports themselves |
| `test_smart_grid_scenarios.py` | the four `demo/smart_grid/` verdicts and guard maths |
| `test_perf.py` | wall-clock gates (see below) |
| `test_backend.py`, `test_rosetta.py` | the v1/v2 half and the rosetta harvester |

### Tier 1 - one module

```bash
python -m unittest tests.test_federation -v
```

### Tier 2 - the perf gate

`test_perf.py` asserts p95 <= 5 ms for trace, physics and the 40x40 sweep. Wall-clock
assertions fail spuriously on a loaded machine; skip them deliberately rather than
trusting a red build:

```bash
URP_SKIP_PERF=1 python -m unittest discover -s tests
```

### Tier 3 - the browser harness

Needs `chromium`, `chromium-browser` or `google-chrome`. The harness launches it with
`--disable-crash-reporter --disable-breakpad` in its own session and kills the process
group on timeout, so an interrupted run cannot orphan a crash handler. Without a
browser the 13 canvas tests skip.

### Tier 4 - the invariant card

```bash
python -m glyphlang.compiler examples/bioregion_mesh.json   # exit 0 => 8/8
```

### Tier 5 - live API

```bash
python -m backend --serve &
curl -s localhost:8765/api/glyph/presets | head -c 200
curl -s -X POST localhost:8765/api/glyph/trace -H 'Content-Type: application/json' \
     -d '{"preset":"neighborhood"}' | head -c 300
curl -s -X POST localhost:8765/api/glyph/dags/trace -H 'Content-Type: application/json' \
     -d '{"key":"watershed_split_merge"}' | head -c 300
```

### Tier 6 - in-browser self-test

Open `/?selftest=1`: it renders the 1x/4x/16x ladder muted, posts to
`/api/glyph/selftest-report`, and the server asserts `zooms == [1, 4, 16]`, zero leaked
`fillText`, gate exercised, and p95 within the 6 ms budget.

## 7. Configuration

### Environment (`glyphlang/config.py`, re-exported as `backend/settings.py`; `.env` is supported and never logged)

| variable | default | effect |
|---|---|---|
| `OPENROUTER_API_KEY` / `URP_LLM_API_KEY` | - | presence of either makes the planner *configured*; absent means the deterministic fallback |
| `URP_LLM_MODEL` | `deepseek/deepseek-chat` | model id |
| `URP_LLM_BASE_URL` | OpenRouter | point at DeepSeek, a proxy, or a local gateway |
| `URP_LLM_TIMEOUT` | `90` | seconds |
| `URP_LLM_THINKING` | off | request the reasoning channel |
| `URP_LLM_EFFORT` | `high` | `low`, `high` or `max` |
| `URP_DISABLE_TORCH` | off | skip optional torch paths |
| `URP_PRESET_DIR` | `presets/` | the user store; point it at a temp dir in tests |
| `URP_GOVERNOR` | `0` | `1` lets the autonomous loop exist at all |
| `URP_GOVERNOR_ALLOW_LLM` | `0` | `1` (with a key) lets it call the model |
| `URP_GOVERNOR_APPLY` | `0` | `1` feeds verified steps back through the channel inverse |
| `URP_SKIP_PERF` | - | skip wall-clock assertions (tests only) |

### URL parameters (studio)

| parameter | meaning |
|---|---|
| `?z=4` or `?z=16` | fit-relative zoom ladder: 1 = framed, 4 = 1.35x, 16 = 2.4x |
| `?focus=A.M` | drill into the holon lattice before rendering |
| `?dag=watershed_split_merge` | open a graph instead of a triad |
| `?dagz=0.28` | forced absolute camera scale, for reproducible macro/dot screenshots |
| `?demo=1` | silent demo: every word suppressed, the chain plays itself |
| `?selftest=1` | run the browser self-test and post the report |

### Files

`presets/` is your data (`schema: 1`, `kind: preset|dag`); `examples/` holds shipped
samples; `pyproject.toml` declares the core (`pydantic`, `numpy`) and the optional
`[studio]` extra (`fastapi`, `uvicorn`, `httpx`).

## 8. Enabling advanced features

**1 - the LLM planner.** Put a key in `.env` (mode 600), then ask for it explicitly:

```bash
curl -s -X POST localhost:8765/api/glyph/trace -H 'Content-Type: application/json' \
  -d '{"preset":"watershed","use_llm":true,"prompt":"groundwater vs irrigation entitlement"}'
```

The reply carries `plan.source` (`llm` or `deterministic`), `attempts`, `warnings` and
filtered provenance. With no key the same call succeeds and says `deterministic`.

**2 - telemetry.** Bind once, then push frames:

```bash
curl -s -X POST localhost:8765/api/glyph/telemetry/bind -H 'Content-Type: application/json' \
  -d '{"preset":"watershed","channels":[{"signal":"aquifer_head","vessel":"A","min_val":0,"max_val":100}]}'
curl -s -X POST localhost:8765/api/glyph/telemetry/push -H 'Content-Type: application/json' \
  -d '{"aquifer_head":85}'
curl -N localhost:8765/api/glyph/telemetry/stream        # watch frames arrive
curl -s localhost:8765/api/glyph/telemetry/state | python -m json.tool
```

**3 - the governor.** Opt in, then start it explicitly (or let the first SSE subscriber do it):

```bash
URP_GOVERNOR=1 python -m backend --serve
curl -s -X POST localhost:8765/api/glyph/telemetry/governor \
  -H 'Content-Type: application/json' -d '{"enabled":true}'
```

Bounded by design: 5 s cooldown, 20 resolutions, deterministic unless
`URP_GOVERNOR_ALLOW_LLM=1`, and it publishes a `{"type":"repair"}` event rather than
rewriting sensor state unless `URP_GOVERNOR_APPLY=1`.

**4 - federation, in process (no hardware needed).**

```python
from glyphlang.federation import InMemoryTransport, MeshGateway, MeshNode
from glyphlang.presets import get_preset

transport = InMemoryTransport()
nodes = [MeshNode("highland", get_preset("watershed"), transport),
         MeshNode("valley", get_preset("lab"), transport),
         MeshNode("estuary", get_preset("neighborhood"), transport)]
gateway = MeshGateway(nodes, transport)
gateway.broadcast()          # sealed frames out
gateway.poll()               # verified frames in, policy decisions applied
gateway.isolate_breached()   # pinch + island whoever is failing
gateway.state()              # region_h, per-node h, valves
```

Swap `InMemoryTransport` for `HTTPTransport(url)` for appliances; a serial or LoRa
adapter only has to implement `send` and `drain`.

**5 - graph authoring.** Panel 9: add nodes, drag cards (magnetic guides), drag from a
card's right port to wire a pipe (snaps within 28 px, refuses cycles), click a pipe
badge for the radial Wazn picker, select a node for the override inspector, press `0`
to fit. By API: `POST /api/glyph/dags` then `POST /api/glyph/dags/trace`.

**6 - compiler and card.** `TopologyCompiler.from_file(spec).compile()` then
`audit_topology()`; the CLI is `python -m glyphlang.compiler <spec>`, exiting 1
if any invariant fails.

**7 - demos and the tour.** `python demo/tour.py` runs the headless five-minute
tour (see `docs/TOUR.md`); `/?demo=1` is the silent run and `/?selftest=1` the
measured one.

**8 - ablation.**

```bash
python -m experiments.ablate --presets watershed,lab --prompt "resolve this conflict" --json
python -m experiments.ablate --adversarial      # tries to break the parser
```

**9 - packaging.** `pip install -e .` for the kernel, `pip install -e .[studio]` for the
server and canvas; the console script is `glyph-verify`.

## 9. Gotchas

* **Port 8765 may already be held** by an old server; `python -m backend --serve` then
  fails with `address already in use`. Check with `ss -ltnp | grep 8765`.
* **Presets are conflict scenarios** and sit below the barrier at rest (`h ~ -1.3`).
  A healthy coalition needs per-node overrides; "safe out of the box" is not a claim.
* **`presets/` is runtime state.** That is why the sample topology lives in `examples/`
  and why `test_store` asserts the directory ships empty.
* **No browser means 13 silent skips.** Install Chromium if you want the canvas certain.
* **Perf gates are wall-clock.** Use `URP_SKIP_PERF=1` on a loaded machine instead of
  trusting a red build.
* **`fillText == 2` in `engine.js` is load-bearing.** Any new canvas layer must be a
  sprite or a path; two tests assert the count.
* `backend/legacy/server_legacy.py` is history and is not on a live path; the original
  specification is superseded and kept for provenance only.

## 10. Quick reference

```bash
# run everything
python -m unittest discover -s tests
# run one module
python -m unittest tests.test_proposer -v
# skip the wall-clock gates
URP_SKIP_PERF=1 python -m unittest discover -s tests
# the invariant card (exit 0 = 8/8)
python -m glyphlang.compiler examples/bioregion_mesh.json
# serve the studio and the API
python -m backend --serve
# a one-shot telemetry printout, or the full JSON payload
python -m backend
python -m backend --json
# the canvas mute invariant
git grep -c fillText frontend/studio/engine.js
```
