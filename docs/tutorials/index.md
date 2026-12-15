# Tutorials

Short, hands-on lessons. Every command is copy-pasteable, and every number quoted
here is the number this repository actually produces — if you see something
different, the tutorial is stale, so please open an issue.

## Studio track: the browser

Eight lessons that drive the studio canvas, the silent demo, the preset composer
and the graph editor.

| lesson | what you will be able to do |
|---|---|
| [01 — first trace](studio/01-first-trace.md) | boot the studio and read a verified four-step chain |
| [02 — read the canvas](studio/02-read-the-canvas.md) | read vessels, pipes, the balance beam and the mute counter |
| [03 — silent demo](studio/03-silent-demo.md) | run the mode where every word on screen is suppressed |
| [04 — ask the model](studio/04-ask-the-model.md) | configure a provider and watch the verifier accept or reject a plan |
| [05 — run the ablation](studio/05-run-the-ablation.md) | reproduce the schema-only versus verifier-gate table |
| [06 — author a preset](studio/06-author-a-preset.md) | fork a scenario and change its slots, stock and title |
| [07 — fork and share](studio/07-fork-and-share-a-preset.md) | move a motif between machines as a reviewable JSON file |
| [08 — compose a DAG](studio/08-compose-a-dag.md) | view and build a split/merge graph, driven by `min_k h_k` |

## Library track: glyphlang without the studio

The eight lessons above drive the studio. These four are pure Python — no
browser, no server, no API key — and each ships a runnable script in
`examples/tutorials/`. Start here if you are integrating glyphlang into your own
code rather than looking at it.

The lessons live in two subdirectories: `studio/` drives the browser, `library/`
is pure Python. They number independently and never shadow each other.

| lesson | what you will be able to do | script |
|---|---|---|
| [01 — your first DAG](library/01-first-dag.md) | compile a two-node conserved-flow spec and read its barrier series and conservation ledger | [`run_tutorial_1.py`](../../examples/tutorials/run_tutorial_1.py) |
| [02 — telemetry bridge](library/02-telemetry-bridge.md) | affine-map bar and volts into vessels and stream certified packets over SSE | [`run_tutorial_2.py`](../../examples/tutorials/run_tutorial_2.py) |
| [03 — the LLM firewall](library/03-llm-firewall.md) | gate an untrusted proposer, then fall back to the deterministic reflex | [`run_tutorial_3.py`](../../examples/tutorials/run_tutorial_3.py) |
| [04 — mesh federation](library/04-mesh-federation.md) | run a coalition that isolates a collapsing node with zero cascade | [`run_tutorial_4.py`](../../examples/tutorials/run_tutorial_4.py) |

```bash
python examples/tutorials/run_tutorial_1.py    # then 2, 3, 4
```

## Before you start

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
python -m backend --serve           # http://127.0.0.1:8765/
```

You do **not** need an API key for lessons 01, 02, 03 or 05: the deterministic
plan is the default, and the ablation skips its model arm when no key is set.

## The one idea behind all of it

A language model may choose *symbols* — a `wazn` form, glyph keys, and how much
stock to draw from the mediator. It may not produce a single number. The engine
scores the result, certifies `h(x) = min((A-θ)/(1-θ), (B-θ)/(1-θ))`, checks that
`Σstock` moved rather than appeared, and refuses the chain if either check fails.

Everything else here is a consequence of that split.
