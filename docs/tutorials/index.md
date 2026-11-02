# Tutorials

Short, hands-on lessons. Every command is copy-pasteable, and every number quoted
here is the number this repository actually produces — if you see something
different, the tutorial is stale, so please open an issue.

| lesson | what you will be able to do |
|---|---|
| [01 — first trace](01-first-trace.md) | boot the studio and read a verified four-step chain |
| [02 — read the canvas](02-read-the-canvas.md) | read vessels, pipes, the balance beam and the mute counter |
| [03 — silent demo](03-silent-demo.md) | run the mode where every word on screen is suppressed |
| [04 — ask the model](04-ask-the-model.md) | configure a provider and watch the verifier accept or reject a plan |
| [05 — run the ablation](05-run-the-ablation.md) | reproduce the schema-only versus verifier-gate table |
| [06 — author a preset](06-author-a-preset.md) | fork a scenario and change its slots, stock and title |
| [07 — fork and share](07-fork-and-share-a-preset.md) | move a motif between machines as a reviewable JSON file |
| [08 — compose a DAG](08-compose-a-dag.md) | view and build a split/merge graph, driven by `min_k h_k` |

## Deep-dive track: the library without the studio

The eight lessons above drive the studio. These four are pure Python — no
browser, no server, no API key — and each ships a runnable script in
`examples/tutorials/`. Start here if you are integrating glyphlang into your own
code rather than looking at it.

The two tracks number independently: `01-first-trace.md` is a studio lesson,
`01_first_dag.md` is the library lesson. Different files, different audiences.

| lesson | what you will be able to do | script |
|---|---|---|
| [01 — your first DAG](01_first_dag.md) | compile a two-node conserved-flow spec and read its barrier series and conservation ledger | [`run_tutorial_1.py`](../../examples/tutorials/run_tutorial_1.py) |
| [02 — telemetry bridge](02_telemetry_bridge.md) | affine-map bar and volts into vessels and stream certified packets over SSE | [`run_tutorial_2.py`](../../examples/tutorials/run_tutorial_2.py) |
| [03 — the LLM firewall](03_llm_firewall.md) | gate an untrusted proposer, then fall back to the deterministic reflex | [`run_tutorial_3.py`](../../examples/tutorials/run_tutorial_3.py) |
| [04 — mesh federation](04_mesh_federation.md) | run a coalition that isolates a collapsing node with zero cascade | [`run_tutorial_4.py`](../../examples/tutorials/run_tutorial_4.py) |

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
