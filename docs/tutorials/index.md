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
