# Smart-grid scenarios

Four runnable demonstrations of the same idea in four different places: **a
decision is only allowed to touch hardware after something deterministic has
checked it.**

They need no Home Assistant, no hardware, no network, no API key and no database.
Each runs in about a second on the project venv.

```bash
python demo/smart_grid/run_all_scenarios.py            # all four, summary table
python demo/smart_grid/scenarios/guard_100a_panel.py   # one at a time, full detail

python -m unittest tests.test_smart_grid_scenarios -v   # 36 tests
```

```
PASS  100 A panel breaker guard      116.75 A peak -> 80.00 A certified, EV 14.00 A (duty 23.33 %)
PASS  allostatic solar islanding     certified at SOC 0.6941 after 13 attempt(s); worst point -1.090284 (+0.209639 vs reactive)
PASS  multi-suite LoRa mesh          2 frames / 380 bytes, 2 decisions, 0 cascade, radio cut survived
PASS  HVAC thermal guardrail         no plan exceeds 0.05/tick, comfort held, certified: harsh_full_on, staged_ramp
```

Every number in this file is printed by those commands, and
`tests/test_smart_grid_scenarios.py` asserts them — so a behaviour change fails
the suite instead of quietly making this page wrong.

## Seeing it, two ways

**1. Offline HTML dashboard (no server, animated).**

```bash
python demo/smart_grid/visualise.py --open
```

Writes `demo/smart_grid/out/smart_grid_dashboard.html` — one self-contained file,
~24 KB, no CDN and no build step. It embeds the JSON the scenarios measured and
draws it with inline SVG: a panel gauge that turns red past 80 A, the barrier
series per tick, the planner's SOC search, the LoRa coalition, and the four flux
profiles against the budget line. Press **play** to step the tick cursor and watch
the numbers move.

Because it is a view of the same `run()` dictionaries the tests assert on, the
page cannot show anything the engine did not produce. `DashboardTests` checks that
statically: the payload parses, every `DATA.<tab>.<field>` the script reads exists
in it, and every helper it calls is defined.

**2. The studio canvas (interactive, live server).**

```bash
python -m backend --serve &                       # http://127.0.0.1:8765/
python demo/smart_grid/push_to_studio.py panel_100a
# open http://127.0.0.1:8765/?dag=panel_100a
```

`push_to_studio.py` POSTs the demo graph through the public API
(`POST /api/glyph/dags`, then `POST /api/glyph/dags/trace`) and prints the URL.
The studio then renders it as a canvas you can drag and zoom, with a frame stepper
over the trace it just computed. The `h_series` it loads is the same one the CLI
prints:

```
graph   : panel_100a (2 nodes, 1 edges)
stored  : POST /dags -> 201
trace   : 5 frames, h_series [-1.085436, -1.023992, -0.413816, 0.423819, 0.482406]
open    : http://127.0.0.1:8765/?dag=panel_100a
```

Choices: `panel_100a`, `solar` (reactive), `allostatic` (certified), `hvac`. Ask
for a bad plan and the studio *shows the refusal*, because the server answers 422
with the trace issues rather than an image of a happy graph:

```
$ python demo/smart_grid/push_to_studio.py hvac --steps 8
trace   : REFUSED (422) steps=8
          tick 7: h_dag +0.511352 is below tick 6 (+0.572796)
          tick 8: h_dag +0.449908 is below tick 7 (+0.511352)
```


## What each scenario answers

| scenario | the question it answers | the measured answer |
|---|---|---|
| **1. 100 A panel guard** | can the house charge the car without tripping the breaker? | 116.75 A peak → **exactly 80.00 A** certified, EV throttled to 14.0 A / 23.33 % duty, water heater shed |
| **2. allostatic solar islanding** | is it cheaper to react at 20 %, or decide before the peak? | pre-charging raises the **worst point of the night** by 0.209639 and ends it 0.314074 higher in the bank |
| **3. multi-suite LoRa mesh** | can two buildings cooperate over a radio with no control wire? | 2 sealed frames / 380 bytes, the compact refuses to sacrifice the donor, **0 cascade** when the suite collapses, and the mesh survives total radio loss |
| **4. HVAC thermal guardrail** | can load-shedding avoid short-cycling the compressor? | no plan can exceed **0.05 per tick**; a harsh ask and a staged ask produce the identical flux profile, and a binary shutdown moves exactly 0 |

## 1. The 100 A panel breaker guard

`demo/smart_grid/scenarios/guard_100a_panel.py` · 4 acts

A CT clamp does not speak in vessels. The adapter maps it onto the panel's
headroom vessel and **inverts** it, because a full vessel means an idle panel:

```
A = clamp(0.98 - I / 256.0, 0.05, 0.98)
```

```
     I (A)   vessel A   guard    headroom
      0.00   0.980000   ok        +80.00
     20.00   0.901875   ok        +60.00
     72.00   0.698750   ok         +8.00
     80.00   0.667500   ok         +0.00
     80.01   0.667461   VETO       -0.01
     96.00   0.605000   VETO      -16.00
    116.75   0.523945   VETO      -36.75
```

**80.00 A is legal; 80.01 A is not.** That boundary is the demo's promise and it
is arithmetic on amps — nothing else in the demo can override it.

The winter dinner peak (stove 28 + dryer 24 + heat pump 14 + water heater 18.75 +
EV 32 = 116.75 A) goes to five plans, each judged by two independent layers:

```
VETO   keep_ev_full_32a        116.75 A  duty 53.33 %  panel 116.75 A exceeds the 80.0 A continuous limit by 36.75 A
        vetoed_by: panel_guard
VETO   shed_heat_pump_only     102.75 A  duty 53.33 %  panel 102.75 A exceeds the 80.0 A continuous limit by 22.75 A
        vetoed_by: panel_guard
VETO   boost_ev_to_40a         124.75 A  duty 66.67 %  panel 124.75 A exceeds the 80.0 A continuous limit by 44.75 A
        vetoed_by: panel_guard
ACCEPT shed_wh_throttle_ev_14a   80.00 A  duty 23.33 %  certified by both layers
ACCEPT shed_wh_and_ev           66.00 A  duty 10.00 %  certified by both layers
```

The certified plan lands **exactly** on the limit and keeps the car charging at a
23.33 % J1772 duty cycle (1 % of duty authorises 0.6 A, so 14 A ↔ 23.33 %).

Note what `shed_heat_pump_only` shows: shedding comfort does not save the panel —
it still draws 102.75 A. The guard is not interested in which appliance suffered.

## 2. Off-grid battery and solar islanding

`demo/smart_grid/scenarios/allostatic_solar_island.py` · 5 acts

The forecast is a **synthetic quantile surrogate** — three hand-written
`P10`/`P50`/`P90` kW curves. It is not TimesFM, and the output says so, because a
demo that needs model weights is not a demo you can run offline. The planner
consumes `P10` and never sees a model.

```
evening need : 3.43 kWh  ->  dusk SOC must be 0.4541
```

The reactive plan (wait for 30 %) is certified and ends at `h +0.057435`. The
allostatic plan at the forecast's own figure is **refused** — the most instructive
moment in the demo:

```
refused   dusk SOC 0.4541  end_h +0.148463  tick 4: h_dag +0.148463 is below tick 3 (+0.151320)
...
CERTIFIED dusk SOC 0.6941  end_h +0.443394  no issues
```

Twelve refusals later the planner finds `0.6941`. The barrier was settling back by
about 0.003 on the last tick, and monotonicity does not care that the arithmetic
looked fine. **The gap between the forecast's 0.4541 and the gate's 0.6941 is the
honest price of a monotone plan** — measured, not assumed.

```
worst point of the window : -1.090284  (gain vs reactive +0.209639)
end of window             : +0.443394  (gain vs reactive +0.385959)
battery at end            : 0.697949  (gain vs reactive +0.314074)
```

Allostasis is not about the average night. It is about the worst point.

## 3. Main house and garden suite over a LoRa mesh

`demo/smart_grid/scenarios/multisuite_lora_mesh.py` · 7 acts

The two buildings share a service drop and a transformer but no control wire.
`backend.glyphlang.federation` ships an in-memory and an HTTP transport; a radio is
a property of the installation, so this demo brings its own (`demo/common/lora.py`),
which counts **bytes on the air** and can be unplugged.

```
frames sealed and sent : 2
bytes on the air       : 380  (avg 190.0 per frame)
  garden_suite  <- main_house    pinch ['local h -1.6071 <= 0.055']
  main_house    <- garden_suite  pinch ['local h -1.4344 <= 0.055']
```

Then the compact, as a pure function of two numbers:

```
  local   neighbour  islanded  ->  action  form     flux    reason
   0.30       0.03   False     ->  aid     form_6   0.050   neighbour h 0.0300 < target 0.050; clamped to 0.0500 by budget and safety floor
   0.06       0.03   False     ->  hold    -        0.000   neighbour in breach but local h 0.0600< donor floor 0.120
   0.03       0.90   False     ->  pinch   form_8   0.000   local h 0.0300 <= 0.055
   0.06       0.30   True      ->  pinch   form_8   0.000   islanded until h >= 0.080
   0.09       0.30   True      ->  hold    -        0.000   recovered above 0.080
```

Row 2 is the **non-sacrifice compact**: at `h 0.06` with a neighbour at `0.03` the
answer is *hold*, not aid. Row 1 is the other half — at `0.30` a node does help,
clamped to the 0.05 tick budget so that helping cannot become self-harm.

The anti-contagion proof, and the radio going away:

```
garden_suite collapsed to its floors: h -1.667857
  main_house    h -1.434370 -> -1.434370   stocks identical: True
decisions that answered with aid : 0

poll returned  : 0 frames
frames dropped : 2 of 4 sent
nodes unchanged: True
```

No code path carries a neighbour's frame into a neighbour's triad: a frame can
close a valve, never move a stock. With the radio gone every node keeps governing
itself — which is why the reflex lives in the node and not in the network.

## 4. Heat-pump compressor protection

`demo/smart_grid/scenarios/hvac_thermal_guardrail.py` · 5 acts

```
coupling budget : 0.050 per tick
comfort floor   : 0.70 on vessel B
```

Four plans are traced. The finding is that a *harsh* plan has no expression:

```
CERTIFIED harsh_full_on            form_6  w=1.0 steps=4  flux [0.0, 0.05, 0.05, 0.05, 0.05]
CERTIFIED staged_ramp              form_6  w=0.4 steps=4  flux [0.0, 0.05, 0.05, 0.05, 0.05]
refused   staged_over_long_window  form_6  w=0.4 steps=8  tick 7: h_dag +0.511352 is below tick 6 (+0.572796)
refused   binary_shutdown          form_8  w=1.0 steps=6  flux [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
```

A weight-1.0 ask and a weight-0.4 ask produce **identical** measured flux, because
`_apply_couplings` clamps every coupling to 0.05 per tick. A binary shutdown moves
exactly zero. There is no plan anyone can write that slams the compressor, so
short-cycling is prevented by construction rather than by a rule somebody has to
remember. The over-long ramp is refused too: a ramp must be smooth **and** the
right length.

Comfort is a constraint, not a preference: no plan takes vessel `B` below the
floor, and there are zero flux-direction reversals across all four plans.

## The honesty table

Read this before showing the demos to an electrician.

| claim | what is actually true |
|---|---|
| "80 A maps to `h = 0.050`" | **No.** `h` is a weighted slot-vector margin (`crown/wall/stock/affect/base`), not `(A − 0.65)/0.35`. Measured: `A = 0.6675 → h = −0.909`, and even `A = B = 0.98 → h = −0.525`. The 80 A limit is enforced **exactly on amps** by the panel guard; `h` is reported beside it as a measured, secondary index |
| "Z3 / SMT verification" | **No Z3.** `MizanBarrier` reports `"solver": "exact-min"` — exact arithmetic with SMT-style labelling. Nothing here needs a solver |
| "TimesFM 3.0 forecasts" | a **synthetic** P10/P50/P90 surrogate, labelled in the output. No weights, no network |
| "the planner decides amounts" | it does not. The engine computes every moved quantity; a candidate proposes *symbols* (`form_*`, plans) and never amps |
| "LoRa-ready" | the transport protocol is two methods (`send`/`drain`), so a real SX1276 driver drops straight in — but a sealed frame here is ~190 bytes, which is large for LoRa. A production deployment sends a compact frame |
| "OESC compliant" | the 80 % continuous-load *practice* on a 100 A breaker is the demo's premise (80.0 A). This is an architecture demonstration, not a licensed electrical or utility load-flow study |

## Layout

```
demo/common/panel_guard.py              CT ↔ vessel A (÷256), the inclusive 80 A guard, J1772 duty
demo/common/lora.py                     LoRaTransport: bytes on the air, droppable link
demo/smart_grid/scenarios/              the four scenarios (each: run() -> dict, and main())
demo/smart_grid/run_all_scenarios.py    summary table, exit 1 if any scenario fails
demo/smart_grid/visualise.py            offline animated HTML dashboard (out/*.html)
demo/smart_grid/dashboard_page.py       the dashboard template (inline SVG, no CDN)
demo/smart_grid/push_to_studio.py       POST a scenario graph to the running studio
examples/smart_grid/                    authored graph presets for the studio
tests/test_smart_grid_scenarios.py      36 tests over run(), plus runner agreement
```

Each scenario exposes `run() -> dict`, so the tests and the runner assert on
measured values instead of scraping stdout. `main()` is the human view of the same
call, which is why the two can never disagree.

## Where this meets Home Assistant

`panel_guard.py` already speaks the payload Home Assistant would POST —
`stove_amps`, `dryer_amps`, `heat_pump_amps`, `water_heater_amps`, `ev_amps`,
`panel_l1_amps`, `panel_l2_amps`, `water_heater` — and answers with
`panel_amps` / `safe` / `vetoed_by` / `ev_duty` / `wh_relay`. The local webhook
bridge (`demo/homeassistant/`) imports this module verbatim, so the Home
Assistant integration and scenario 1 cannot drift apart.
