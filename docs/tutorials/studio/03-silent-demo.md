# 03 — The silent demo

**Goal:** watch a conflict resolve with no readable prose on screen.

![Silent demo: three fluid vessels resolving from fracture to safe, all text suppressed](../../silent_demo.png)

## Run it

Open <http://127.0.0.1:8765/?demo=1>, or press **Run silent demo** in the footer.

What happens, in order:

1. the preset switches to `cognitive_watershed_collapse`;
2. every prose surface is hidden — header, composer, chain panel, footer and even
   the panel head/foot (`body.demo-silent`);
3. the canvas text gate is muted, so vessel titles and the `h` readout are never
   drawn (which is why they are absent, not missing);
4. the deterministic four-step chain runs at one step per 1.4 s, and the vessels
   fill while the beam crosses from red to gold.

## What to look for

| moment | what changes |
|---|---|
| start | three vessels low, spiky outlines, gold beam sitting *unsafe* |
| step 2 | outlines soften, the outer vessels take stock from the mediator |
| step 3 | the pipes thin to membranes; the beam starts lifting |
| step 4 | `h` passes `+0.05`; the beam is gold and the triangle green |

The barrier series for this run is `−1.456 → −0.828 → −0.102 → +0.055`.

## Exit

Press **Esc** or the faint ✕ in the bottom-right corner. Mute state, preset and
panel layout are restored exactly as they were.

## Why this is verifiable, not just aesthetic

The demo performs no client-side arithmetic. Each step the canvas receives a
telemetry packet computed by `run_trace` on the server, and the engine only
draws it. With the demo page loaded headlessly, the build reports:

```text
body class = demo-silent   text: muted   muted: yes
h +0.055                   suppressed text draws: 88   console errors: 0
```

Next: [04 — ask the model](04-ask-the-model.md).
