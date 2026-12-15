# 03 — Safely gating an LLM proposer

**What you will build:** a firewall between a language model and a physical plant.
An untrusted proposer submits eight plans for a coalition in crisis; each one is
certified or vetoed on measured evidence, and the deterministic fallback takes
over when the model has nothing left to offer.

**Time:** twenty minutes. **File:** [`run_tutorial_3.py`](../../../examples/tutorials/run_tutorial_3.py).
**Plant:** [`bioregion_mesh.json`](../../../examples/bioregion_mesh.json).

```bash
python examples/tutorials/run_tutorial_3.py
```

The script needs **no API key**: the "model" is a scripted list of plans, so the
results are reproducible. Everything it prints is real output of this repository.

## The architecture, in one sentence

> The proposer is untrusted and may be arbitrarily creative. The verifier is
> trusted, deterministic, and may only say yes or no.

That split is the whole design, and it is asymmetric on purpose. A model may
choose *symbols* — which `wazn` operator a pipe uses, which plan a node follows,
which target to aim for — but it never produces a number that reaches the plant.
The engine scores whatever it is given and certifies it or refuses it.

| who | may | may not |
|---|---|---|
| proposer (LLM, heuristic, human) | emit candidates | trace, score, certify, actuate |
| `verify_and_select` | veto, rank, return the strongest survivor | be skipped |
| `run_dag_trace` | refuse a plan | be convinced by prose |

The consequence is strong: **a hallucination cannot express itself as an unsafe
actuation.** The worst a broken model can do is waste a few microseconds.

## Step 1 — the plant

```python
from glyphlang.compiler import TopologyCompiler
from glyphlang.dag import run_dag_trace

dag = TopologyCompiler.from_file("examples/bioregion_mesh.json").compile().dag
```

```text
nodes:    ['estuary', 'valley', 'highland']
edges:    ['aid_valley', 'aid_highland', 'throttle_highland']
baseline: safe | h_series: [-1.5893, -1.5764, -0.9993, -0.2531, 0.0525]
operator vocabulary: ['form_10', 'form_3', 'form_5', 'form_6', 'form_8']
```

Three valleys, three pipes, and a baseline that already recovers on its own: the
engine needs no help to reach `h = 0.0525`. That is the honest starting point. A
proposer is not there to rescue a graph that works; it is there to find a better
or necessary repair — and to be refused when it cannot.

Note the operator vocabulary: **five forms.** Not ten, not "any Arabic form the
model remembers". A proposer that invents `form_9` is caught by name before a
single tick is simulated.

## Step 2 — the untrusted proposer

`PlanProposer` is a protocol, and this is all of it:

```python
class PlanProposer(Protocol):
    def propose(
        self,
        dag: GlyphDAG,
        target_h: float = TARGET_H,
        resolver: Optional[Any] = None,
    ) -> List[Candidate]: ...
```

Anything with that method is a proposer. A `Candidate` is a mapping with any of:
`label`, `edge_forms`, `plans_by_node`, `dag`, `steps`, `target`. The scripted
stand-in for a model returns eight:

```text
  open-the-throttle    keys=['edge_forms', 'label']
  slam-every-valve     keys=['edge_forms', 'label']
  invent-form-IX       keys=['edge_forms', 'label']
  invent-an-edge       keys=['edge_forms', 'label']
  drain-the-donor      keys=['dag', 'label']
  not-even-a-graph     keys=['dag', 'label']
  ambitious-target     keys=['label', 'steps', 'target']
  impatient-one-tick   keys=['label', 'steps']
```

Two are repairs, one is a joke, and five are the failure modes you should expect
from a stochastic system: an invented operator, an invented edge, a whole graph
that drains the donor, a non-graph, and a plan that cannot finish in time.

## Step 3 — verify and select

```python
from glyphlang.proposer import verify_and_select

selection = verify_and_select(dag, llm.propose(dag))
```

```text
ACCEPT open-the-throttle    -- certified --
        realised source flux: {'estuary': 0.05, 'valley': 0.05}  (budget 0.050)
ACCEPT slam-every-valve     -- certified --
        realised source flux: {'estuary': 0.0, 'valley': 0.0}  (budget 0.050)
VETO   invent-form-IX       candidate uses unknown operator 'form_9' on aid_valley
VETO   invent-an-edge       candidate names unknown edge 'carry_water_from_mars'
VETO   drain-the-donor      final h_dag -0.349564 does not reach target 0.050; unsafe at the final tick: estuary
VETO   not-even-a-graph     candidate dag must be a GlyphDAG
VETO   ambitious-target     tick 6: h_dag -0.238111 is below tick 5 (-0.194485); tick 7: h_dag -0.299555 is below tick 6 (-0.238111); final h_dag +0.193994 does not reach target 0.400
VETO   impatient-one-tick   final h_dag -0.974270 does not reach target 0.050; unsafe at the final tick: estuary, highland, valley

selection ok: True
selected:     slam-every-valve
h at the end: 0.054977
```

Every row is a verdict with a *reason string*, and every reason names the
measurement: an operator, an edge, a tick number, a final `h`. There is no
"rejected for safety reasons" anywhere in this library.

Read the accepted rows too. `open-the-throttle` moved `0.05` from each source —
exactly the coupling budget, so it was legal but maximal. And the winner was
`slam-every-valve`, which moved **nothing at all**.

## Step 4 — three different walls

The vetoes are not one mechanism. They are three, in increasing cost:

1. **The schema wall** — `invent-form-IX`, `invent-an-edge`, `not-even-a-graph`.
   Checked before any simulation: does the candidate name real edges, real
   operators, a real `GlyphDAG`? A hallucination dies here for the price of a
   dictionary lookup.
2. **The physics wall** — `drain-the-donor`. The plan *does* trace; the trace
   fails. Pinning the estuary to its floors leaves the graph unable to reach
   `h ≥ 0.05`, and the reason says so, then names the nodes unsafe at the final
   tick.
3. **The budget wall** — the trace is clean but a source's realized flux exceeds
   `COUPLING_BUDGET = 0.05` in a tick. The gate **recomputes this from the
   frames** rather than trusting the coupling code, so a bug in the engine cannot
   hide a breach from the gate.

A candidate must pass all three. `ambitious-target` shows how a *reasonable* plan
fails: a target of `0.4` is unreachable in twelve ticks, the series dips twice on
the way, and the veto reports both facts with tick numbers.

## Step 5 — a safety gate is not an optimality gate

`slam-every-valve` closed every valve, moved zero stock, and won. That is not a
bug:

- The plan is **legal** — the coalition recovers regardless — so the gate accepts
  it. The gate's job is to reject what is unsafe, never what is unambitious.
- Ranking happens **after** certification: among survivors the highest final `h`
  wins, and ties keep proposal order. Both survivors ended at `0.054977`, so the
  first one proposed was selected.

If you want *quality* selection, that is a ranking policy on top — not something
to smuggle into the safety check. Mixing the two is how projects end up with a
verifier that can be argued with.

## Step 6 — the zero-model fallback

```python
from glyphlang.proposer import DeterministicReflexProposer

fallback = verify_and_select(dag, DeterministicReflexProposer().propose(dag))
```

```text
reflex candidates: ['throttle-ailing-drains', 'canonical']
reflex selection:  throttle-ailing-drains
reflex h:          0.054977
```

`DeterministicReflexProposer` needs no model, no socket, and no API key. It
applies four local rules — pinch the drains of a breaching node, aid a breaching
node from a source at or above `DONOR_FLOOR`, combine, and always append the
as-authored graph as `canonical` — and it passes the same gate as any model.

Keep it wired in permanently, not as a "degraded mode". It is the floor: when the
provider is down, when the key expires, when the model returns nothing parseable,
this proposer still submits legal plans and the gate still evaluates them.

## Step 7 — the contract

- `verify_and_select` **never raises** on a malformed candidate. Unknown edges,
  invented operators, non-graphs, non-numeric `steps`/`target`, traces that
  throw — all become vetoes with reasons.
- Exceptions from **your own `dag`** do propagate. A broken input is a bug in
  your code; a broken proposal is just Tuesday.
- `run_dag_trace` **re-validates everything** the proposer touched. There is no
  fast path, no "trusted candidate" flag, and no way to pre-certify a plan.
- The result is `{"ok", "selected", "results"}` where `selected` is `None`
  whenever `ok` is `False`. Never read `selected["label"]` without checking
  `ok` — an empty candidate list is a legitimate veto.

## Pitfalls

- **Do not let a model write numbers.** `"target": 0.4` was vetoed here, but the
  safe design is that a target is a policy decision made outside the model.
- **Do not prompt-engineer around a veto.** A veto is a measurement, not an
  opinion. If a plan is refused, either the plan is wrong or the plant is — find
  out which.
- **Do not run the proposer in-process if it is a model.** The gate protects the
  plant from bad *plans*; process isolation protects you from bad *code*.
- **Do not drop `canonical`.** The as-authored graph is the only candidate whose
  safety you already understand. It belongs in every list.

## What you can do now

You can put a stochastic planner in front of a physical system and keep the
system's guarantees intact — because the guarantee never depended on the planner.

**Next:** [04 — Bioregional mesh federation](../library/04-mesh-federation.md) scales the same
idea across independent nodes that share neither a clock nor a trust domain.
**Also relevant:** [04 — ask the model](../studio/04-ask-the-model.md) for wiring a real
provider, and [05 — run the ablation](../studio/05-run-the-ablation.md) for the measured
schema-only versus verifier-gate comparison.
