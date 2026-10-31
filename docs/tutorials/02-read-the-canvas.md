# 02 — Reading the canvas

**Goal:** know what every mark on panel 4 means, and why some of them are numbers.

## The three vessels

![The studio at 1x: three vessels, pipes and the balance beam](../shots/canvas-1x.png)

At 16× the slot ring and organ satellites appear, and clicking a vessel descends
into its child triad:

![The studio drilled into vessel A at 16x](../shots/canvas-16x.png)

| vessel | role |
|---|---|
| **A** (left, amber) | one party — stock is drawn from the mediator into it |
| **M** (centre, emerald) | the mediator reservoir; it can shrink without breaking the barrier |
| **B** (right, cyan) | the other party |

* The **fill level** is that vessel's stock, from `STOCK_MIN` to `STOCK_MAX`.
* The **outline shape** is the `wall` glyph: spiky star, hexagon (`crystal`),
  lobed gear (`pulse`), swirl (`vortex`), or a circle (`smooth`).
* The **pictograms** are the holon's slots — crown above, wall and affect around
  the middle, base below, subject in the centre.
* The **percentage** under the fill is `score_holon`, in `[0, 100]`.

## The pipes and the beam

* Pipes between A↔M and M↔B carry the operator for the current step: a pinch
  notch (`form_8`), a dashed sieve membrane (`form_5`, `form_10`), or facing
  arcs (`form_6`). The moving dots are flow, not decoration.
* The **beam** tilts by `torque_display_deg`, which is a *picture* of the
  imbalance — it is labelled display-only in the physics code and is not used by
  any verdict.
* Gold beam plus a green triangle means `safe: true`. Grey beam plus a red
  triangle means the current state is in fracture.

## Two numbers that are not the barrier

* `Σstock` in the panel foot is the conserved total. It should not move except
  when `form_6` declares catalyst creation.
* The top-centre `h = …` is the barrier itself. That one *is* the verdict.

## The mute counter

The canvas is the only place the studio draws glyph text, and every draw goes
through one gate. The footer shows `text draws suppressed: N` — that counter is
the number of `fillText` attempts the gate swallowed. It is `16` in a normal page
load and climbs every frame while **Mute all words** is on.

## Try it

1. Drag vessel A upward. Stock moves out of M — never out of thin air.
2. Click a pipe to cycle the operator. The label and the pipe graphic change
   together, because both come from `wazn.pipe_op`.
3. Press **Run 4-step trace** and watch the beam cross from red to gold as `h`
   passes zero.

Next: [03 — silent demo](03-silent-demo.md).
