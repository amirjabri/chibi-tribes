# URP cyber-harness

> **Library reference:** the installable `glyphlang` control-barrier engine
> (compiler, proposer gate, telemetry bridge, federation) is documented in
> [docs/glyphlang.md](docs/glyphlang.md).
>
> **Architecture map:** the four rings, the six data flows and where every
> invariant is enforced are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

A neuro-symbolic harness in which a language model **proposes symbols** and a
deterministic engine **decides**, then renders the decision as a live canvas.

> A model chooses pictogram glyphs and Arabic *wazn* operators. It never emits a
> number. A Python engine scores the result, certifies a Control Barrier
> `h(x) = min((A-θ)/(1-θ), (B-θ)/(1-θ))`, checks stock conservation, and either
> accepts the chain or hands the failing inequality back for one repair attempt.
> The browser canvas draws only verified telemetry — including a mode where every
> word on screen is suppressed.

![Silent demo: three fluid vessels resolving from fracture to safe with all on-screen text suppressed](docs/silent_demo.png)

*`/?demo=1` — the barrier moves from `h = −1.456` to `h = +0.055`; no word is drawn.*

The radical-algebra compiler is the current surface. The earlier v1/v2
residual-stream / HSO dashboard still exists (`backend/legacy/hso.py`,
`backend/safety.py`, `/legacy`) with its own tests; it is not described here.
The vocabulary bridging the two eras is in
[ARCHITECTURE.md §1](docs/ARCHITECTURE.md#1-two-products-in-one-tree).

## Five-minute tour

`python demo/tour.py` runs the three headless demonstrations below, and
[`docs/TOUR.md`](docs/TOUR.md) quotes the output it verifies.

```bash
pip install -e .[studio]                  # or: pip install -r requirements.txt

python demo/tour.py                       # compiler card + smart-grid + first DAG
python -m backend --serve                 # studio + API on http://127.0.0.1:8765/
#   /            radical-algebra studio (canvas + panels)
#   /?demo=1     silent demo: every word suppressed, the chain plays itself
#   /?selftest=1 in-browser render self-test

python -m unittest discover -s tests      # the whole gate
```

---

## What runs today

| | |
|---|---|
| Tests | stdlib `unittest`, no pytest required (`python -m unittest discover -s tests`) |
| Presets | **4** authored scenarios, **39 holons** each (3 → 9 → 27 lattice) |
| Barrier | `h ≥ 0` gate with safety target `h ≥ 0.05`, evaluated per step |
| Conservation | `Σstock` invariant; only `form_6` may create, and must declare it |
| Operators | **40×40** analytic matrices (5 slot blocks × 8 octave anchors) |
| DAG algebra | split/merge couplings over a graph of triads; `h_dag = min_k h_k`, `Σstock` conserved |
| Frame budget | browser self-test asserts **p95 ≤ 6 ms** at 1× / 4× / 16× |
| LLM | JSON-mode planner, numeric fields barred, **1 repair retry**, deterministic fallback |

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

python -m backend           # human-readable telemetry trace
python -m backend --serve   # studio + API on http://127.0.0.1:8765/
```

| URL | What it is |
|---|---|
| `/` | radical-algebra studio (canvas + panels) |
| `/?demo=1` | **silent demo** — prose chrome hidden, canvas text muted |
| `/chat` | conversation dashboard |
| `/?selftest=1`, `/selftest.html` | in-browser render self-test |
| `/api/glyph/operators`, `/docs` | operator invariants, OpenAPI |
| `/legacy` | the v1 dashboard |

---

## Tutorials

Eight short, hands-on lessons in [`docs/tutorials/`](docs/tutorials/index.md):
your first trace, reading the canvas, the silent demo, asking the model,
reproducing the ablation, authoring a motif of your own, sharing it as JSON, and
composing a split/merge graph. Lessons 01, 02, 03, 05, 06, 07 and 08 need no API
key.

## Field demos

[`demo/smart_grid/`](demo/smart_grid/README.md) runs the same idea in four
concrete settings — a 100 A breaker guard, an allostatic solar island, a
multi-suite LoRa mesh and an HVAC comfort guardrail:

```bash
python demo/smart_grid/run_all_scenarios.py    # summary table, exit 1 on failure
python demo/smart_grid/visualise.py --open     # offline animated HTML dashboard
```

## Authoring

Panel **8 · Compose** forks a scenario and edits its glyph keys, stock and title
inside the fixed 24-glyph alphabet, then saves it to `presets/<key>.json` for
versioning. Built-ins are read-only, and every save is validated by the same
`Triad` models the engine uses — see [tutorial 06](docs/tutorials/studio/06-author-a-preset.md).

## Graphs

Panel **9 · Graph** wires several triads into a split/merge DAG and renders it in
world space — nodes by topological rank, coupling pipes as Bezier curves with
sprite operator badges, and the network barrier `h_dag = min_k h_k` on top. The
camera zooms `0.25×`…`16×` at the cursor, and `0` fits the graph and drops any
dragged offsets. Drag a card to move it: magnetic guides snap to the other rows
and columns, and the position is saved with the graph as `pos: [x, y]`. Drag
from a card's right port to wire a new `form_5` coupling — it snaps within
28 px of a legal target and refuses anything that would close a cycle — and
click a pipe badge to switch its operator from the radial Wazn menu.
`?dag=watershed_split_merge` deep-links straight to the built-in diamond, and
`?dagz=0.28` forces the macro (dot) view.

Level of detail is continuous everywhere. The triad is laid out in a fixed
`960 × 600` world that the camera frames, zoom is measured against that fit, and
each layer cross-fades over its own window instead of reappearing at a
threshold: the slot ring `1.05…1.35`, the root sprites fading down to 15 % over
`1.15…2.20`, the organ satellites `1.25…1.75`, and the authored organ/micro
**rules** `1.80…2.60`. A vessel becomes clickable for drill-down as soon as its
organs are visible.

![The graph view: four nodes, split and merge pipes, master h_dag](docs/shots/graph-macro.png)

A plan is accepted only when every branch and the merge sink clear `h >= 0.05`
simultaneously; one starved branch rejects the whole network. Each node can carry
**per-node slot overrides** (marked with a dotted accent on the card), pipes
thicken with their coupling weight and their particles speed up with the
delivered flow, and double-clicking a node drills into its server-expanded triad.
See [tutorial 08](docs/tutorials/studio/08-compose-a-dag.md).

## The silent demo

The claim is deliberately falsifiable, so it is enforced by the layout and
asserted by tests:

* every prose surface is hidden (`body.demo-silent` removes header, composer,
  chain-of-thought panel and footer);
* the canvas text gate is muted, so `fillText` is swallowed and counted
  (`#filltext-count`);
* the deterministic four-step chain walks the preset
  `cognitive_watershed_collapse` from `h = −1.456` to `h = +0.055`.

The story is told by three fluid levels and a balance beam that moves from
fracture to safe — nothing readable on screen except pictograms, percentages and
the exit affordance.

Measured from a headless run of `/?demo=1`: `body class = demo-silent`,
`text: muted`, `muted: yes`, `h +0.055`, 88 suppressed text draws, 4 steps,
0 console errors.

---

## Architecture

```text
scenario preset ──► planner (LLM, optional)
                        │  proposes: form + glyph keys + draw fraction
                        ▼
             parse_plan · BANNED_KEYS · extra="forbid"
                        │  rejects any model-supplied h / score / weight / stock
                        ▼
             run_trace (deterministic, authoritative)
                        │  per step: slots → score_holon → MizanBarrier
                        │            → transfer() → Σstock check
                        ▼
             accept · or one repair retry · or deterministic fallback
                        ▼
             canvas telemetry (fluids, pipes, beam, barrier)
```

The engine owns every number. A schema-valid but physically inert chain is
rejected — `experiments/ablate.py --adversarial` demonstrates it below.

### Grammar

* **24 glyphs** across four replaceable slots: `crown` (9), `wall` (5),
  `affect` (6), `base` (4). Every glyph carries an authored valence in
  `[-1, 1]`, normalised to `[0, 1]` before any arithmetic.
* **Five wazn operators**: `form_8` pinch, `form_3` raw, `form_5` sieve,
  `form_10` sieve, `form_6` reciprocity + catalyst.
* **Holon**: id, title, subject, four slots, stock, three quantified organ rules
  (each rule must contain a measurable threshold), and optional children to
  depth 2. Presets are authored at depths 0 and 1; depth 2 is derived by a
  documented rule so no depth-2 number is invented.

### Physics

* `score_holon` = weighted sum over normalised slots (`stock` 0.40, `crown`
  0.20, `base` 0.12, `affect` 0.10, `wazn` 0.10, `wall` 0.08; weights sum to 1).
* `MizanBarrier` returns a certificate: `h`, per-party margins, binding axis,
  `safe`, `smt_status`, and the SMT-style formula. `h ≥ 0` means both parties
  clear `θ = 0.65`.
* `corridor_certificate` answers the *union*-shaped question ("is there a
  comfortable corridor?") with the tested non-convex `UnionBarrier`.
* `transfer` implements pinch / raw / sieve / reciprocity flow. `Σstock` is
  conserved exactly; `form_6` is the only operator that creates, and it must
  declare `eta * negative_fraction * rate`. An unknown `pipe_op` raises rather
  than silently doing nothing.

### The 40×40 operator basis

Five slot blocks (`crown`, `wall`, `stock`, `affect`, `base`) × eight octave
anchors. The basis is block-diagonal and orthonormal, and each operator carries
the property it is named for, exposed at `/api/glyph/operators` and asserted in
tests:

| operator | property |
|---|---|
| `sieve_projector` | `P² = P`, `P = Pᵀ` (projector error < 1e-12) |
| `catalyst_rotation` | `RᵀR = I`, `R⁴ = I` |
| `vortex_contraction` | symmetric, spectral radius `0.94 < 1` |
| `reciprocity_coupling` | symmetric |

Honest scope note: the per-step gate is glyph-valency scoring, the barrier and
the conservation check. `operators.apply_chain` is exercised by the test suite,
not by the trace loop (see Roadmap). The five-block basis is why the design says
"5-slot" while the grammar exposes four replaceable slots plus a fixed subject
and a stock bucket.

---

## The LLM boundary

What the model may send — nothing else survives validation:

```json
{"steps": [{"form": "form_8", "name": "diagnose", "slots": {}, "draw": 0.0}]}
```

* exactly four steps; `form` must be one of the five keys;
* `slots` maps `A|M|B` to `crown|wall|affect|base` glyph keys from the supplied
  vocabulary;
* `draw` is a fraction of the mediator reservoir, `0.0 … 0.25`;
* any `h`, `score`, `cbf`, `weight`, `probability`, `stock_delta` or extra key is
  rejected before it is read.

Rejection is followed by **one** repair attempt carrying the failing inequality.
If that fails, the deterministic four-step plan is used and the response says
`source: "deterministic"` instead of pretending the model authored it.

### Providers and reasoning provenance

OpenRouter is the default (`deepseek/deepseek-chat`); DeepSeek direct is a config
change, not a code change:

```bash
URP_LLM_BASE_URL=https://api.deepseek.com
URP_LLM_MODEL=deepseek-flash
URP_LLM_API_KEY=sk-...          # or keep OPENROUTER_API_KEY
URP_LLM_THINKING=1              # opt-in: sends thinking + reasoning_effort
URP_LLM_EFFORT=low              # low | high | max
```

Thinking mode sends `thinking: {"type": "enabled"}` plus `reasoning_effort`,
omits `temperature` (the provider ignores it there), and captures
`reasoning_content` as **provenance**: character count, a 600-character preview,
and a SHA-256. The full trace is never returned and never parsed for numbers.

Status, stated precisely: the request shape and the reasoning capture are tested
against a local stub that replays a recorded envelope; the live end-to-end path
is validated against OpenRouter's non-thinking channel. The live DeepSeek
`reasoning_content` field has **not** been observed from this environment.

---

## Evidence: does the gate do anything?

`python -m experiments.ablate` asks the model once per preset and judges the same
raw reply twice: once by the schema alone (what a pipeline that treats "valid
JSON" as safety would accept) and once by `run_trace`.

| arm | presets | schema-only pipeline | verifier gate |
|---|---|---|---|
| model, normal prompt | 4 | pass **4/4** | accepted **4/4** |
| model, `--adversarial` (legal but inert steps) | 4 | pass **4/4** | **rejected 4/4** |
| deterministic plan | 4 | n/a | accepted **4/4** |

Rejections read like this (verbatim from a run):

```text
final h -0.783487 does not clear the barrier; target h 0.050 not reached
final h -0.660676 does not clear the barrier; target h 0.050 not reached
```

So the model can produce perfectly valid JSON, name only real glyphs, and still be
refused — because the barrier, not the schema, decides. That is the whole design.

Scope, honestly: one sample per preset, one provider, one model. It is a
smoke-level ablation, not a benchmark, and the numbers will drift with the model.

---

## What this is not

* **Not COCONUT.** Chain-of-continuous-thought replaces tokens with latent
  vectors fed back as hidden states. A provider's `reasoning_content` is text in a
  side channel; this repository treats it as provenance, never as a latent state.
* **Not a theorem prover.** Barrier certificates are computed exactly for this
  barrier (`min` of two affine margins) and for boxes via interval arithmetic;
  there is no Z3 dependency and no general SMT solver.
* **Not constrained decoding.** The model generates freely; output is validated
  afterwards and retried once. Constrained decoding (GBNF / JSON-schema
  grammars) would be strictly stronger and is not implemented.
* **Not a measured 60 FPS claim.** What is asserted is a **p95 ≤ 6 ms** per-frame
  budget at three zoom levels, judged server-side from the browser self-test.
* **Not evidence for "unspeakable reasoning".** Every state here is numerically
  speakable (`A 17.8 / B 14.0`, `h = −1.456`, `Σstock = 1.38`). What prose cannot
  hold is the *simultaneity* — five coupled constraints moving at once. That is
  the defensible claim, and it is falsifiable.
* **Not medical.** The Al-Mīzān / Dào octave and the Solfeggio labels are a
  symbolic vocabulary, not a health claim.

### Prior art this sits next to

| component | closest work |
|---|---|
| barrier/`h(x)` filtering a learned proposal | shielding (Alshiekh et al. 2018), CBF safety filters (Ames et al.) |
| LLM → symbolic structure → solver | Logic-LM, LINC, SatLM, PAL |
| forbidding illegal output | GBNF / Outlines / schema-constrained decoding |
| latent reasoning | COCONUT (Hao et al. 2024) |
| visual DSL | node-graph programming, glyph interfaces |

The novelty claimed here is the **combination and the interface**: a guarded
pictographic algebra with a barrier-gated repair loop and a mute-the-words
renderer. The components are not new, and saying so makes the rest credible.

---

## Project layout

```text
cybernetic_harness/
├── glyphlang/               # the installable kernel (pydantic + numpy)
│   ├── radical_grammar.py   # 24 glyphs, 5 wazn operators, Holon/Triad schemas
│   ├── physics_verifier.py  # scores, MizanBarrier, transfer, corridor
│   ├── operators.py         # 40×40 analytic operator matrices
│   ├── barriers.py          # EllipsoidBarrier, UnionBarrier, certificates
│   ├── octave_frame.py      # the orthonormal 8-vertex octave frame
│   ├── config.py            # LLMSettings: provider/model/timeout/thinking
│   ├── cot.py               # four-step trace + the acceptance gate
│   ├── dag.py               # split/merge graph, couplings, run_dag_trace
│   ├── compiler.py          # topology spec → validated graph + Ostrom card
│   ├── proposer.py          # untrusted-planner gate, verify_and_select
│   ├── governor.py          # opt-in breach → verified repair
│   ├── llm_plan.py          # planner: JSON contract, repair loop, provenance
│   ├── presets.py           # 4 authored scenarios (39 holons each)
│   ├── store.py             # user preset store (presets/ or URP_PRESET_DIR)
│   ├── routes.py            # /api/glyph/* facade (router + shared objects)
│   ├── api/                 # route split: presets, dags, selftest, telemetry
│   ├── serialize.py         # canonical text mirror of a triad
│   ├── telemetry.py         # sensor range → stock, fan-out, SSE
│   └── federation/          # envelope integrity, policy, mesh gateway
├── backend/                 # the harness: app assembly, routes, mediation, legacy
│   ├── server.py            # FastAPI app assembly and `run()`
│   ├── static_routes.py     # /, /chat, /legacy, JS/CSS, /preview.png
│   ├── legacy_routes.py     # /api/* and /api/v1/* (the older URP API)
│   ├── harness_state.py     # chain ring buffer, v1 pipeline, shared helpers
│   ├── settings.py          # re-export of glyphlang/config.py
│   ├── safety.py            # re-export of glyphlang/barriers.py
│   ├── rosetta_harvester.py # state promotion / replay harness
│   ├── mediation/           # conversation API and its LLM schema
│   └── legacy/              # v1/v2 residual-stream + barrier surface (still tested)
├── frontend/
│   ├── studio/{index.html,studio.js,engine.js,studio.css}   # current studio canvas
│   ├── index.html, app.js, selftest.*                        # older v2 dashboard (/chat)
│   └── legacy/index_v1.html                                  # v1 dashboard (/legacy)
├── demo/
│   ├── tour.py              # the five-minute tour (see docs/TOUR.md)
│   └── smart_grid/          # four runnable field scenarios + offline dashboard
├── examples/tutorials/      # runnable scripts behind the library tutorials
├── experiments/ablate.py    # the table above, reproducible
├── tools/                   # mirror/reference regenerators
├── docs/                    # ARCHITECTURE.md, glyphlang.md, tutorials/, history/
├── tests/                   # stdlib unittest suite
├── .github/workflows/tests.yml
├── requirements.txt
└── LICENSE                  # MIT
```

## API surface

| method | path | purpose |
|---|---|---|
| GET | `/api/glyph/grammar` | alphabet, operators, weights, target |
| GET | `/api/glyph/operators` | 40×40 invariants (projector/orthonormal/spectral) |
| GET | `/api/glyph/presets`, `/api/glyph/presets/{key}` | summaries / full preset + physics |
| POST | `/api/glyph/trace` | `{preset, target, use_llm, prompt}` → plan + trace + provenance |
| POST | `/api/glyph/drag` | interactive stock edit under conservation |
| POST/GET | `/api/glyph/selftest-report` | browser frame-budget beacon |
| GET | `/api/telemetry`, `/api/hso`, `/api/tree` | v1 compatibility payloads |

## Tests

```bash
python -m unittest discover -s tests -v      # the whole gate
python -m experiments.ablate                 # deterministic arm needs no key
```

The suite covers anchor orthonormality, closed-form parity between the NumPy and
torch harness paths, the barrier and corridor certificates, projection margins,
stock conservation with declared catalyst yield, DAG navigation, HSO round-trips
and tamper detection, the planner's schema/repair/fallback behaviour, thinking
request shape and reasoning provenance, the studio's text-gate invariants, the
silent demo, and p95 latency budgets.

CI runs the suite twice — once with `URP_DISABLE_TORCH=1` and once with torch —
plus the deterministic ablation. The latency gates use wall-clock measurements and
are load-sensitive: a busy machine can trip the 5 ms physics budget.

## Roadmap

1. Apply `operators.apply_chain` inside the trace loop so the 40×40 matrices gate
   each step rather than only being verified as operators.
2. Measure real frame timing in a composited browser and publish the distribution
   instead of citing the budget.
3. Run the ablation over multiple samples and models instead of one per preset.
4. Optional grammar-constrained decoding, which would make the repair loop
   mostly unnecessary.
5. Graph authoring is a single page: nodes and pipes can be added, run, saved and
   exported, but per-node slot overrides are not editable from the UI yet, and the
   macro canvas has no measured frame distribution — only the declared
   `FRAME_BUDGET_MACRO_MS = 12.0` alongside the strict 6 ms triad gate. Measured on
   the built-in diamond, a live model gets a graph plan accepted on the **repair
   retry**, not the first attempt (`attempts: 2`).

## Limitations

* The demo adapter is the identity map, so the JavaScript canvas mirrors the
  Python numbers exactly; a trained adapter would make the canvas a reference
  visualisation rather than a bit-exact mirror.
* SMT is interval arithmetic and exact `min` analysis, not a general solver.
* Server state (self-test reports, chain) is in-memory and single-node.
* Solfeggio carriers and the octave naming are symbolic; nothing here is medical.

## Security

API keys are read from the environment or `.env` (git-ignored), kept in memory,
and exposed only as `configured` plus a masked last-four. No route, log line or
error message echoes a key; the test suite asserts a key never appears in a
response.

## License

MIT — see `LICENSE`.



