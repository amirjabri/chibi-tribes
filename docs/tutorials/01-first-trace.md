# 01 — Your first verified trace

**Goal:** get a four-step chain out of the engine and read its barrier series.

## 1. Start the server

```bash
python -m backend --serve
```

Open <http://127.0.0.1:8765/>. The studio should report `connected` and a red
`h -1.385` pill: the default scenario starts *unsafe* on purpose.

## 2. Ask for a trace

```bash
curl -s -X POST http://127.0.0.1:8765/api/glyph/trace \
  -H 'Content-Type: application/json' \
  -d '{"preset": "cognitive_watershed_collapse"}' \
| python -c "import json,sys; t=json.load(sys.stdin)['trace']; print([round(s['h'],3) for s in t['steps']])"
```

Expected:

```text
[-1.456, -0.828, -0.102, 0.055]
```

That line is the whole design in four numbers:

* the first value is **negative** — the starting state is in fracture;
* the series is **strictly increasing** — every step must improve the barrier,
  not merely end well;
* the last value is **at least 0.05** — the target margin (`TARGET_H`), not bare
  zero.

## 3. See what each step did

```bash
curl -s -X POST http://127.0.0.1:8765/api/glyph/trace \
  -H 'Content-Type: application/json' \
  -d '{"preset": "cognitive_watershed_collapse"}' \
| python -c "
import json,sys
t = json.load(sys.stdin)['trace']
for s in t['steps']:
    print(s['index'], s['form'], s['action'], 'h=%.3f' % s['h'], 'stock=%.4f' % s['total_stock'])
"
```

You should see the documented operator order: `form_8` pinch, `form_5` and
`form_10` sieve, then `form_6` reciprocity plus catalyst.

## 4. Repeat it in the browser

Press **Run 4-step trace** in panel 1. The step list fills in; clicking a row
replays that step on the canvas, and the fluid levels and beam move with it.

## Checkpoint

* `trace.issues` is empty,
* `trace.monotone` is `true`,
* `trace.steps[-1].safe` is `true`.

Next: [02 — read the canvas](02-read-the-canvas.md).
