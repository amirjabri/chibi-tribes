# 02 — Reading the canvas

**Goal:** know what every mark on panel 4 means, and why some of them are numbers.

## The three vessels

![The studio at 1x: three vessels, pipes and the balance beam](../../shots/canvas-1x.png)

At 16× the slot ring and organ satellites have faded in, and clicking a vessel
descends into its child triad:

![The studio drilled into vessel A at 16x](../../shots/canvas-16x.png)

### Level of detail is the zoom

There is no separate LOD switch and no layer that pops: detail follows the
camera as a continuous alpha weight, so the wheel and the `1× / 4× / 16×`
buttons agree.

The triad lives in a fixed `960 × 600` world and the camera frames it on load, so
zoom is measured *relative to that fit* (`1×` = framed, `4×` = 1.35, `16×` = 2.4):

| zoom (× fit) | what rises |
|---|---|
| 1.00 | three vessels, their slots and the conduit pipes |
| 1.05 → 1.35 | the four slot glyphs orbit each vessel, fading up |
| 1.15 → 2.20 | the root pictograms fade **down** to 15 % — the coat dissolves, the inside stays |
| 1.25 → 1.75 | each authored organ appears as a satellite |
| 1.80 → 2.60 | the organ's measured rule, and a depth-2 leaf's micro rules |
| 2.20 → 3.00 | the slot ring fades back out; the organs are the subject |

Nothing clips: the geometry is in world units, so zooming magnifies into the
vessels instead of pushing them off screen. The rules shown at deep zoom are the
authored thresholds (`450 L/hr infiltration`, `1 driveway car maximum`, …), not
invented prose: they are the same strings the server validates.

### Direct manipulation

| gesture | result |
|---|---|
| drag a vessel or organ | moves it in world coordinates; the beam and both pipes follow |
| shift-drag a vessel vertically | moves stock, the original gesture |
| click a vessel or organ (under 4 px of travel) | drill down once the organs are visible, else cycle the operator |
| drag a node card | moves it; magnetic guides snap to sibling columns and rows within 8 px |
| drag from a node's right port | rubber-band pipe; within 28 px of another node's left port it snaps, and releasing commits a `form_5` pipe at weight 0.5 |
| click a pipe badge | radial Wazn picker with the five legal forms, drawn as sprites |
| `0` (Fit) | drops the session offsets and frames the world again |

Node positions are saved with the graph as `pos: [x, y]`, so a dragged layout
reopens where you left it; vessel and organ offsets are session-only.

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
the number of `fillText` attempts the gate swallowed. It starts at a handful on
load and climbs every frame while **Mute all words** is on.  Deep zoom
suppresses more draws per frame, because the organ rules are text too.

## Try it

1. Drag vessel A somewhere else: it moves, and the beam tilts with it because
   the beam is drawn from the vessel positions.
2. Shift-drag vessel A upward. Stock moves out of M — never out of thin air.
3. Click a vessel to cycle the operator. The label and the pipe graphic change
   together, because both come from `wazn.pipe_op`; once the organs are
   visible a click drills down instead.
4. Press **0** to drop every offset and reframe the world.
5. Press **Run 4-step trace** and watch the beam cross from red to gold as `h`
   passes zero.

Next: [03 — silent demo](03-silent-demo.md).
