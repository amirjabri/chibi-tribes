# 06 — Author your own motif

**Goal:** create a scenario of your own from the fixed 24-glyph alphabet and save
it as a file you can version.

A "meme" here is a **structural motif**: titles, four slot glyphs per vessel,
stock levels, three organ rules per vessel, and the child lattice. The alphabet
itself is deliberately not extensible — that is what keeps the 40×40 basis, the
barrier thresholds and the model's vocabulary contract stable.

## 1. Fork something

1. Open <http://127.0.0.1:8765/>.
2. In panel **1 · Scenario**, pick a preset you are happy to start from.
3. Scroll to **8 · Compose**, set *Key* to `my_motif` and *Title* to something
   human, and press **Fork**.

The status line should read `forked to my_motif`, and the preset list now shows
`... (custom)`. Built-ins are read-only, so this is the only way to edit one.

## 2. Change it

Each vessel row has four glyph pickers and a stock field:

* the pickers only offer legal keys for that slot — you cannot invent a glyph;
* stock is bounded `0.05 … 0.98`;
* the organ rules and children are carried over from the fork untouched.

Press **Save**. You should see `saved presets/my_motif.json`.

## 3. The same thing over HTTP

```bash
curl -s -X POST http://127.0.0.1:8765/api/glyph/presets/neighborhood/fork \
  -H 'Content-Type: application/json' -d '{"key": "cli_motif"}' \
| python -c "import json,sys; d=json.load(sys.stdin); print(d['key'], d['source'], d['validation'])"

curl -s -X POST http://127.0.0.1:8765/api/glyph/trace \
  -H 'Content-Type: application/json' -d '{"preset": "cli_motif"}' \
| python -c "import json,sys; t=json.load(sys.stdin)['trace']; print([round(s['h'],3) for s in t['steps']])"
```

A fresh motif traces the same way any built-in does, because the engine — not
the author — computes the numbers.

## 4. What is refused

| attempt | response |
|---|---|
| key `neighborhood` | `422 … is a built-in preset; fork it instead` |
| key `../escape` | `422` slug violation |
| unknown glyph key | `422 invalid triad: …` |
| two organs on a vessel | `422 … organs …` |
| stock outside bounds | `422` (pydantic) |

That last one is the point: an authored motif cannot smuggle in a number the
engine disagrees with.

Next: [07 — fork and share a preset](07-fork-and-share-a-preset.md).
