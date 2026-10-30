# URP Cyber-Harness

A modular Python + HTML5/JavaScript implementation of the **Universal Resonance
Protocol (URP)** cyber-harness: a residual-stream → macro-basin projector, a
checksum-sealed Holographic State Object (HSO), a three-level Personal
Holographic Filter, a non-convex consensus/CBF loop, and a live canvas dashboard
with a causal meme-glyph, a phase-space manifold, and a click-to-zoom Rub el
Hizb dependency tree.

![URP cyber-harness dashboard](frontend/preview.png)

> The Al-Mīzān / Dào octave and Solfeggio frequencies are treated as a symbolic
> resonance vocabulary in this system. They are not a medical device or a
> scientific claim about health.

---

## Project layout

```
cybernetic_harness/
├── backend/
│   ├── __init__.py        # public package exports
│   ├── __main__.py        # CLI: human trace / JSON / --serve
│   ├── basins.py          # 8-basin ontology + deterministic orthonormal anchors
│   ├── harness.py         # URPHarness: torch.nn.Module (or NumPy fallback)
│   ├── hso.py             # roots, fractal DAG, tree navigation, ethology, HSO codec
│   ├── filter.py          # Personal Holographic Filter H_u (3 zoom levels)
│   ├── safety.py          # non-convex union CBF + proposal projection
│   ├── consensus.py       # nonlinear coupling solver + linear-path comparison
│   ├── render.py          # palette/geometry/audio bindings (safe vs violation)
│   ├── pipeline.py        # end-to-end evaluation shared by CLI + server
│   └── server.py          # zero-dependency HTTP + static dashboard server
├── frontend/
│   ├── index.html         # self-contained dashboard (Canvas 2D, Web Audio)
│   └── preview.png        # rendered reference screenshot
├── tests/
│   └── test_backend.py    # 30 unit/integration tests (stdlib unittest)
├── requirements.txt
└── README.md
```

The pre-existing `logos_engine.py` and `main.py` are unrelated to this
implementation and are left untouched.

---

## The Al-Mīzān / Dào octave

Eight macro-basins form a fixed, orthonormal reference frame. Each vertex fuses
an Islamic ethical axis with a Daoist virtue and owns a Solfeggio carrier label.

| # | Basin | Arabic | Chinese | Virtue | Carrier |
|---|-------|--------|---------|--------|---------|
| 0 | ADL | عدل | 義 | Justice | 396 Hz |
| 1 | RAḤMA | رحمة | 仁 | Mercy | 528 Hz |
| 2 | ḤIKMA | حكمة | 智 | Wisdom | 852 Hz |
| 3 | AMĀNA | أمانة | 信 | Trust | 741 Hz |
| 4 | ṢABR | صبر | 德 | Patience | 417 Hz |
| 5 | ĪTHĀR | إيثار | 禮 | Altruism | 639 Hz |
| 6 | WÚWÉI | 无为 | 道 | Effortless action | 174 Hz |
| 7 | MĪZĀN | ميزان | 和 | Balance | 963 Hz |

### Harness mathematics

For a residual stream `x_l ∈ R^d`:

1. `x̂ = x_l / ||x_l||`
2. `h = normalize(W_h x̂)` (the harness adapter `W_h`, identity by default in the demo)
3. `s_i = cos(h, a_i)` for the eight orthonormal anchors `a_i`
4. `p = softmax(s / τ + prior)` with `τ = 0.09` shared by backend and dashboard
5. coherence `= max p`, entropy `= -Σ p log p`, carrier `= Σ p_i f_i`

`backend.harness.URPHarness` is a real `torch.nn.Module` when PyTorch is
installed (buffers for anchors/prior/frequencies, a trainable `nn.Linear`
adapter). Without PyTorch it transparently falls back to an API-identical NumPy
implementation, so every feature remains available. `harness_backend()` reports
which path is active.

---

## Holographic State Object (HSO)

`backend/hso.py` implements the portable state packet:

* **Topological roots** — persistent activation maxima with a deterministic
  16-hex signature, basin index, phase and persistence.
* **Fractal dependency graph** — a generational DAG with cycle rejection,
  topological ordering, generation zoom, leaf weights, and a log-scaling
  fractal-dimension proxy. Navigation helpers expose `children`, `siblings`,
  `path`, `breadcrumbs`, `subtree`, node-centred `zoom_node`, and a recursive
  `nested_tree` payload for the Rub el Hizb panel.
* **Ethological parameters** — Kindchenschema roundness `κ`, Solfeggio carrier,
  warmth, gaze lock, prosody, oxytocin and caregiving proxies, plus derived
  `caretaking_index`, `rapport_index` and neoteny class.
* **Render bindings** — the sealed packet now carries palette temperature,
  roundness/spikiness, interval ratio, waveform, BPM and gain from
  `backend/render.py`.
* **Control Barrier verification** — `h(x) ≥ 0` telemetry. `AffineBarrier`,
  `EllipsoidBarrier` and the non-convex `UnionBarrier` return a point
  certificate and, for boxes, **unsat** (proven safe), **sat** with a witness,
  or **unknown** (neither established).

HSOs serialise to canonical JSON, seal with SHA-256, and travel as base64url
tokens:

```python
from backend.pipeline import URPPipeline
from backend.hso import HolographicStateObject

pipeline = URPPipeline(d_model=128)
data = pipeline.evaluate(0.62, 0.55, 0.48, include_token=True)

token = data["hso_token"]
restored = HolographicStateObject.decode(token)   # verifies the checksum
print(restored.summary()["barrier"]["smt_status"])  # unsat at the point
```

Tampering with even one probability makes `decode()` raise
`HSO checksum mismatch`.

---

## Non-convex consensus geometry

A single convex ellipse cannot demonstrate a failing linear compromise: the
segment between any two safe points remains safe. The dashboard therefore uses
a **union of two overlapping ellipsoid lobes**:

```text
lobe L: center (0.30, 0.55)      lobe R: center (0.70, 0.55)
h_union(x) = max(h_L(x), h_R(x)) >= 0
h_lobe(x)  = 1 - ((x-cx)/rx)^2 - ((y-cy)/ry)^2
rx = 0.18 + 0.08*u3,  ry = 0.16 + 0.08*u3
```

The union is connected but non-convex. Slider mapping:

```text
proposal A = (0.22 + 0.16*u1, 0.64 + 0.10*u3)
proposal B = (0.78 - 0.16*u2, 0.64 + 0.10*u3)
consensus target C = (0.50, 0.55)
```

At the default parameters both proposals are safe (`h_A ≈ 0.51`, `h_B ≈ 0.51`),
but the straight linear compromise has `min h ≈ -0.32`. The nonlinear coupling
integrator

```text
da/dt = k(C-a) + c(u3)(b-a) + barrier_repulsion(a)
db/dt = k(C-b) + c(u3)(a-b) + barrier_repulsion(b)
```

with `k=1.2`, `c=0.6+3.0u3`, RK4 `dt=0.02`, and projection after every step
reaches `C` in **177 steps** for the default inputs while keeping
`min h ≥ 0.089`. At `u3=0` the lobes disconnect, the target is unsafe, and the
solver correctly reports “no consensus”. This is the visual and mathematical
core of Panel B.

`backend/safety.py` also exposes `UnionBarrier.project()`, a minimal radial
projection onto the nearest lobe, used by the integrator and available to any
proposal-validation loop.

---

## Personal Holographic Filter (H_u)

`backend/filter.py` maps a state through three cognitive zoom levels:

| Level | κ | Output | Behaviour |
|-------|---|--------|-----------|
| Toddler | 0.90 | 4 channels | Circular Hann smoothing, semantic pooling (justice-trust / mercy-altruism / wisdom-balance / patience-wuwei), neotenic care bias |
| Archetype | 0.58 | 8 channels | Full macro-basin distribution with mild rounding |
| Expert | 0.16 | `d_model` | Near-lossless residual geometry plus basin-conditioned bias |

Every result reports fidelity, detail retention, measured Kindchenschema
roundness and carrier frequency. Expert fidelity is always ≥ toddler fidelity
in the test suite.

---

## Quick start

The repository already contains a `venv/`; recreate it if needed.

```bash
cd /home/aj/projects/cybernetic_harness

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 1) Human-readable telemetry trace
python -m backend

# 2) Full JSON payload
python -m backend --json --u1 0.62 --u2 0.55 --u3 0.48

# 3) HSO base64url token
python -m backend --json --token | python -c "import json,sys; print(json.load(sys.stdin)['hso_token'])"

# 4) Dashboard + telemetry API
python -m backend --serve
# open http://127.0.0.1:8765/
```

### PyTorch mode

PyTorch is optional and never required by the dashboard or API:

```bash
pip install "torch>=2.2"
python -m backend --json | head
# "backend": "torch"
```

With torch installed, `URPHarness` is an `nn.Module` whose adapter can be
trained on residual-stream probes. The rest of the stack (HSO, filter, CBF,
server) is unchanged. Force the NumPy path for reproducibility or CI:

```bash
URP_DISABLE_TORCH=1 python -m backend --json | head
# "backend": "numpy"
```

### Standalone dashboard

`frontend/index.html` is fully self-contained — no build step, CDN or npm. Open
it directly:

```bash
xdg-open frontend/index.html
```

It runs the same closed-form model locally, so sliders and animations work with
no backend. Click **Gate Telemetry** (or leave the 800 ms auto-sync on) to bind
to `http://127.0.0.1:8765`; the HSO checksum, graph size and box CBF proof then
come from the Python stack. CORS is open, so `file://` pages can call the API.

---

## Dashboard guide

**Panel A — Causal Meme-Glyph**

* Eight liquid-fill gauges show the relative basin health (percentage shown on
  hover and in the pinned detail strip).
* Ring edges alternate smooth **sine** and jagged **sawtooth** causal waves;
  opposite chords and spokes carry lower-amplitude flow.
* Hover a basin for a tooltip; click to pin it. The central 道 / DÀO sigil
  anchors the octave.

**Panel B — Phase-Space Manifold**

* Axes are **Autonomy priority** (`u₁`-driven) and **Harmony priority**
  (`u₂`-driven). Diamonds `A` and `B` are the two stakeholder proposals.
* The safe set is a **union of two overlapping lobes** (`h(x)=0`). The overlap
  is the Mīzān consensus corridor; `u₃` (trust) widens the lobes.
* The red dashed path is the **linear compromise**; red × marks every sampled
  point with `h < 0`.
* The amber/blue curves are the **nonlinear coupling trajectories** flowing to
  the consensus star `C`. Both are projected onto the safe set every step.
* `P` is the slider-state probe. The trail records recent motion; hovering
  reports local `h(x)`.
* Readouts show joint `h(x)`, SMT status, solver convergence and
  **linear / nonlinear minimum h**.

**Panel C — Rub el Hizb Fractal Tree**

* Two rotated squares form the Rub el Hizb octagram; the eight basin roots sit
  on its points.
* Click any node to recursively zoom: focus at center, direct children in the
  first ring, grandchildren in the second. `↑ Octave` returns to the root.
* Breadcrumb and inspector show the path, id, depth, activation, basin,
  children, and — at tensor leaves — residual norm, entropy, coherence,
  carrier, `κ`, barrier margin and the eight-channel vector bars.
* The backend exposes the same tree at depth 4 (89 nodes) via `/api/tree`.

**Ethological morphing and resonance**

* As the selected state becomes unsafe, nodes smoothly morph from rounded
  gauges into spiky warning polygons and shift toward the warning palette.
* **Enable Resonance** (Web Audio, user gesture required) plays the
  Solfeggio carrier plus a second voice: perfect fifth (`3:2`, sine) when
  consensus is safe, tritone (`√2`, triangle) and a faster tremolo when it is
  not. Mute is always available.

**Controls**

* `u₁` Person A priority (autonomy ↔ justice) → ADL / AMĀNA
* `u₂` Person B priority (harmony ↔ mercy) → RAḤMA / ĪTHĀR
* `u₃` Coupling / trust → AMĀNA and the consensus lobe aperture
* Zoom lenses (Toddler / Archetype / Expert) select the filter level and render
  bindings attached to the HSO.
* `Gate Telemetry` forces a backend round-trip; `Reset` restores baseline
  priors.

---

## HTTP API

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Dashboard (`frontend/index.html`) |
| GET | `/api/health` | Liveness, d_model, torch availability |
| GET | `/api/telemetry?u1=&u2=&u3=&lens=` | Full pipeline payload |
| GET | `/api/hso?u1=&u2=&u3=&lens=` | Payload plus sealed base64url HSO token |
| GET | `/api/consensus?u1=&u2=&u3=&lens=` | Proposals, linear/nonlinear paths, margins |
| GET | `/api/tree?u1=&u2=&u3=` | Nested depth-4 fractal tree + graph summary |
| POST | `/api/verify` | `{"token": "..."}` → decode + validate HSO |

```bash
curl -s http://127.0.0.1:8765/api/health | python -m json.tool
curl -s "http://127.0.0.1:8765/api/telemetry?u1=0.62&u2=0.55&u3=0.48" | python -m json.tool
curl -s -X POST http://127.0.0.1:8765/api/verify \
  -H 'Content-Type: application/json' \
  -d "{\"token\":\"$(curl -s 'http://127.0.0.1:8765/api/hso?u1=0.6&u2=0.55&u3=0.5' | python -c 'import json,sys;print(json.load(sys.stdin)["hso_token"])')\"}"
```

The telemetry payload contains:

```text
session, backend, d_model, inputs
phase            joint h(x), safe/SMT, proposals, lobes, linear midpoint
projection       8 probabilities, coherence, entropy, resonance, solfeggio vector
filter           toddler / archetype / expert result objects
ethology         kappa, carrier, caretaking/rapport indices, valence, arousal
barrier          point certificate, box proof, union lobes, consensus target
consensus        proposals, linear path/h/violations, nonlinear trajectories, convergence
safety           projection decisions for A, B and the linear midpoint
render           active level palette/geometry/audio bindings
render_all       toddler / archetype / expert bindings
tree             recursive depth-4 graph with breadcrumbs and leaf metrology
graph            node/edge counts, generations, fractal dimension, acyclicity
hso              id, checksum, roots, graph, barrier, render, validity
```

---

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers anchor orthonormality/determinism, batched harness projections,
closed-form parity, all three filter levels, smoothing/roundness, DAG cycle
rejection and navigation, affine/ellipsoid/union barrier proofs, projection
margin restoration, consensus success/failure cases, render bindings, tree
payloads, HSO round-trips and tamper detection, and full pipeline integration.

Current result: **30 tests, all passing** (`OK`) on both the NumPy fallback
(`URP_DISABLE_TORCH=1`) and `torch 2.15.0+cpu`. The two backends produce
identical basin probabilities for the demo parameters, which is what allows the
dashboard's closed-form field to mirror the Python harness exactly.

---

## Design notes and limitations

* **Torch is optional.** The fallback is intentional so the system is runnable
  on a NumPy-only machine. Both paths share the same math and API. Set
  `URP_DISABLE_TORCH=1` to force the NumPy path.
* **SMT is interval arithmetic.** `AffineBarrier` and `EllipsoidBarrier` verify
  exactly over axis-aligned boxes; `UnionBarrier` uses exact per-lobe upper
  bounds plus a branch-and-bound witness search. There is no Z3 dependency.
  A non-convex box query can return **unknown** when neither a proof nor a
  witness is found; the UI surfaces that honestly.
* **The demo uses an identity adapter.** `URPPipeline(adapter_strength=0.0)`
  keeps the Python harness and the JavaScript dashboard numerically identical.
  Instantiate `URPHarness(adapter_strength=0.04)` (the default) for a
  non-trivial learned adapter; the dashboard then remains a closed-form
  reference visualization rather than a bit-exact mirror.
* **Point vs box CBF.** The dashboard headline shows the certificate at the
  slider point `P`. The telemetry strip shows the stronger box query over
  `[0,1]²`, which is `sat` at the corners because the safe union cannot contain
  the entire unit square. This is expected, not a bug.
* **Consensus geometry is deliberately non-convex.** A convex CBF would make
  the linear path trivially safe; the union of overlapping lobes is what makes
  the failure/success comparison meaningful. The default `u3=0.48` connects the
  lobes; low trust (`u3 ≤ ~0.2`) disconnects them and no consensus exists.
* **Audio is opt-in sonification.** Solfeggio values and the fifth/tritone
  intervals are symbolic mappings, not therapy. Browsers require a user gesture;
  the audio engine creates nothing until **Enable Resonance** is pressed.
* **No external frontend dependencies.** Canvas 2D, Web Audio, system fonts,
  plain CSS.


