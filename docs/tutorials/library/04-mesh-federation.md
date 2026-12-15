# 04 — Bioregional mesh federation and anti-contagion

**What you will build:** three settlements that form a coalition, each with its
own triad, its own sealed frames, and its own local decision. Then one of them is
driven to its floors and we prove the only claim that matters: **nothing
propagates.**

**Time:** twenty minutes. **File:** [`run_tutorial_4.py`](../../../examples/tutorials/run_tutorial_4.py).

```bash
python examples/tutorials/run_tutorial_4.py
```

## Why a mesh is not a DAG

A DAG is *one* authority solving *one* graph under *one* clock. A mesh has none of
that: separate owners, separate machines, no shared memory, and a network that
may drop anything.

So the mesh makes a different bet. Each node:

- holds its own triad and answers only for it;
- broadcasts what it is willing to share, in a **sealed frame**;
- decides **locally** what to do about each neighbour, using two numbers: its own
  `h` and the neighbour's.

No node can write to another node's state. That is not a policy — it is the shape
of the API. `receive()` returns a `Decision` and mutates nothing but the
receiver's own valves.

## Step 1 — three settlements, one gateway

```python
from glyphlang.federation.mesh import InMemoryTransport, MeshGateway, MeshNode
from glyphlang.presets import get_preset

nodes = [
    MeshNode("estuary", get_preset("neighborhood")),
    MeshNode("valley", get_preset("lab")),
    MeshNode("highland", get_preset("watershed")),
]
gateway = MeshGateway(nodes, transport=InMemoryTransport())
```

```text
estuary   h = -1.385215
valley    h = -1.434370
highland  h = -1.331221
region_h: -1.43437 | safe: False
```

`region_h` is the **minimum** over nodes, exactly like `h_dag` in a DAG: the
coalition is as safe as its weakest member. Here it is negative, because the
shipped presets are shocked scenarios — a coalition in trouble is the case where
the compact has to do actual work, so it is the right case to teach.

## Step 2 — the compact, as a pure function

Before any networking, look at `decide()`. It takes the local `h`, the
neighbour's `h`, and whether the node is already islanded. Nothing else. No mesh,
no clock, no history.

```text
DONOR_FLOOR 0.120 | ISLAND_FLOOR 0.055 | RECOVER_FLOOR 0.080
local 0.30 neighbour 0.20 islanded=False -> hold  -       flux=0.000  neighbour above target
local 0.30 neighbour 0.03 islanded=False -> aid   form_6  flux=0.050  neighbour h 0.0300 < target 0.050; clamped to 0.0500 by budget and safety floor
local 0.06 neighbour 0.30 islanded=False -> hold  -       flux=0.000  neighbour above target
local 0.06 neighbour 0.03 islanded=False -> hold  -       flux=0.000  neighbour in breach but local h 0.0600 < donor floor 0.120
local 0.06 neighbour 0.30 islanded=True  -> pinch form_8  flux=0.000  islanded until h >= 0.080
local 0.09 neighbour 0.30 islanded=True  -> hold  -       flux=0.000  recovered above 0.080
```

Six rows, and the whole ethic of the system is in them:

| threshold | value | what it buys |
|---|---|---|
| `DONOR_FLOOR` | `0.12` | you may only help from genuine surplus (rows 2 and 4) |
| `ISLAND_FLOOR` | `0.055` | at or below this you seal: no donating, no receiving |
| `RECOVER_FLOOR` | `0.08` | hysteresis — a sealed node reopens at `0.08`, not at `0.05` |
| budget | `0.05` | even a willing donor may move at most this much per tick |

**The non-sacrifice compact is row 4**: at `h = 0.06` with a neighbour at `0.03`,
the answer is `hold`. A node that is nearly drowning does not drown itself for a
neighbour, and it says so in a reason string you can audit. Row 2 is the other
half: at `0.30` a node *does* help, and its aid is clamped to the budget so that
helping cannot become self-harm.

Path-dependence is deliberate: an islanded node at `0.06` stays sealed (row 5)
even though a never-islanded node at `0.06` would merely hold. Flapping valves
are worse than slow ones.

## Step 3 — broadcast and let every node judge

```text
frames sealed and sent: 3
  valley    <- estuary   pinch ['local h -1.4344 <= 0.055']
  highland  <- estuary   pinch ['local h -1.3312 <= 0.055']
  estuary   <- valley    pinch ['local h -1.3852 <= 0.055']
  highland  <- valley    pinch ['islanded until h >= 0.080']
  estuary   <- highland  pinch ['islanded until h >= 0.080']
  valley    <- highland  pinch ['islanded until h >= 0.080']
```

Two rules are visible here:

1. **Every node judges every other node.** Six deliveries, not three — `poll()`
   fans each frame out to all nodes except its sender.
2. **A decision names its measurement.** The first three say *"my own `h` is below
   the island floor"*; the last three say *"I am already sealed and have not
   recovered"*. Both are `pinch`, but they are different facts, and an operator
   needs to be able to tell them apart.

## Step 4 — the regional gate

```python
isolated = gateway.isolate_breached()
```

```text
isolated: ['estuary', 'valley', 'highland']
region_h: -1.43437 | safe: False
```

`isolate_breached` closes the valves of any node at or below `ISLAND_FLOOR`. In
this shocked coalition that is all three. Note what it does **not** do: it does
not lower `h`, retract `safe`, or invent a regional repair. `region_h` is
unchanged to the last digit. Isolation is a statement about couplings, not about
the barrier.

## Step 5 — the anti-contagion proof

Now the experiment. Fresh coalition, one node driven to its floors:

```text
collapsed estuary: h -1.385215 -> -1.667857
  valley    h -1.434370 -> -1.434370  stocks identical: True
  highland  h -1.331221 -> -1.331221  stocks identical: True
decisions that answered the collapse with aid: 0
estuary islanded: True | its valves: {'valley': False, 'highland': False}
```

Read the four lines in order:

1. The victim really did collapse: `h` fell by `0.28`.
2. Its neighbours' `h` did not move — not by one unit in the sixth decimal.
3. Their **stocks** are identical, not merely close. `True` is an equality check
   on the rounded stock dicts, not a tolerance.
4. Zero decisions answered the collapse with aid.

This is not luck or clamping. It is structural: `receive()` parses a frame,
computes a `Decision`, and writes to `self.islanded` and `self.valves`. There is
no code path from a neighbour's frame to a neighbour's stock. A collapse can
close a valve; it cannot empty a reservoir.

> The one caveat worth stating: frames are **not** authenticated by a secret. The
> digest in an envelope detects corruption and casual tampering in transit; it is
> not a signature and does not stop a hostile sender who can compute digests.
> Authority does not travel in frames, which is why that limitation is survivable.

## Step 6 — sealed frames

```text
sealed frame keys: ['digest', 'payload', 'sender', 'v']
digest: b62d24661659c3cdd89ce58e548f21eb ...
open_frame(frame): {'node': 'valley', 'h': 0.3}
tampered frame -> EnvelopeError: frame digest mismatch: the payload was modified in transit
```

Every frame is `{"v", "sender", "payload", "digest"}` with a canonical-JSON
digest. `open_frame` recomputes it and raises `EnvelopeError` on mismatch, and
`MeshGateway.poll()` **drops** such frames silently rather than crashing the
coalition — one misbehaving relay must not take down a region.

## Step 7 — what a real deployment swaps out

| in this script | in production | unchanged |
|---|---|---|
| `InMemoryTransport` | `HTTPTransport(url)` | `MeshNode`, `decide`, envelopes |
| `gateway.poll()` in a loop | a scheduler or the telemetry routes | `poll()` semantics |
| `state()` printed | `state()` rendered by a dashboard | the JSON shape |

The transport is a two-method protocol (`send`, `drain`). Anything that can move
a dict can carry a coalition — which is also why a hostile relay can only *lose*
frames, never forge authority.

## Pitfalls

- **Do not read a neighbour's `h` as a promise.** It is a number in a frame that
  may be seconds old. Every decision is therefore conservative: aid is clamped by
  your own margin, not by the neighbour's optimism.
- **Do not clear `islanded` by hand.** Call `reopen()`; it exists so that
  `RECOVER_FLOOR` hysteresis is not bypassed. A hand-cleared flag flaps.
- **Do not treat `region_h` as a control signal for the region.** Each node
  decides alone. A central authority making per-node decisions recreates the
  single point of failure the mesh exists to remove.
- **Do not add a "trusted peer" flag.** The compact works because it needs no
  trust: the worst a lying peer can do is make you *more* conservative.

## What you can do now

You can run a coalition of independently-owned nodes, show that a collapse stops
at the node where it happened, and audit every decision back to two numbers.

**Next:** go back to [01 — your first DAG](../library/01-first-dag.md) if you skipped the
substrate, or read [03 — safely gating an LLM proposer](../library/03-llm-firewall.md) for
the gate that guards each node's plans. **Also relevant:** the
[architecture note](../../ARCHITECTURE.md) for where the federation ring sits, and
the [field guide](../../glyphlang.md) for the operator table.
