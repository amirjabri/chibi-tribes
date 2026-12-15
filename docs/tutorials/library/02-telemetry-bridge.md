# 02 — Wiring physical sensors to the telemetry bridge

**What you will build:** a live binding from two industrial signals — bar of
pressure, volts of battery — into the vessels of one triad, and the packet the
bridge emits to every subscriber, which is exactly what the backend fans out over
Server-Sent Events.

**Time:** fifteen minutes. **File:** [`run_tutorial_2.py`](../../../examples/tutorials/run_tutorial_2.py).

```bash
python examples/tutorials/run_tutorial_2.py
```

No API key, no server, no network. The subscriber queue stands in for the SSE
client so the script is deterministic and offline; the last sections show the
HTTP routes that do the same thing.

## The problem the bridge solves

Sensors do not speak in `[0.05, 0.98]`. A pressure transducer reports `85`; a
battery shunt reports `12.4 V`. The engine speaks in normalized stock, one number
per vessel, bounded. Something has to translate — and it has to do so in a way
that cannot be talked into lying.

`TelemetryBridge` is that something. It is deliberately small:

| responsibility | not its responsibility |
|---|---|
| mapping raw signals into vessel stock | deciding whether the plant is safe |
| keeping exactly **one** triad in sync | federating several nodes (that is `MeshNode`) |
| fanning one packet out to subscribers | retrying, buffering, or ordering across processes |

One bridge owns one triad. If you need a coalition, you need a mesh — lesson 04.

## Step 1 — build a bridge

```python
from glyphlang.presets import get_preset
from glyphlang.telemetry import TelemetryBridge

bridge = TelemetryBridge(get_preset("lab"), preset_key="lab")
```

```text
preset:       lab
stocks:       {'A': 0.24, 'M': 0.85, 'B': 0.34}
```

`preset_key` is carried for reporting only; the bridge never needs it to work.
The triad's stocks are the starting point, and every ingest overwrites only the
vessels you bound.

## Step 2 — bind raw signals to vessels

```python
bridge.bind_channel("pressure_bar", "A", 0.0, 100.0)   # 0..100 bar  -> A
bridge.bind_channel("battery_v", "B", 10.0, 15.0)      # 10..15 V    -> B
```

```text
{'signal': 'battery_v', 'vessel': 'B', 'min_val': 10.0, 'max_val': 15.0}
{'signal': 'pressure_bar', 'vessel': 'A', 'min_val': 0.0, 'max_val': 100.0}
```

Four fields, and each one is load-bearing:

- **`signal`** — the key the sensor frame will use. This is your contract with
  the field: get it wrong and the frame is silently ignored (see the pitfalls).
- **`vessel`** — `A`, `M` or `B`. A node-qualified `"microgrid.A"` is accepted
  and the prefix dropped, because a bridge owns a single triad; the prefix is for
  the federation layer.
- **`min_val` / `max_val`** — the *physical* range of the transducer, not of the
  model. `0..100 bar` and `10..15 V` are real instrument ranges.

## Step 3 — the affine map

The map is a straight line from the instrument's range onto the stock range:

> `stock = 0.05 + (value - min_val) / (max_val - min_val) × 0.93`

```text
stock range: [0.05, 0.98], span 0.93
     0.0 bar -> stock 0.0500
    50.0 bar -> stock 0.5150
    85.0 bar -> stock 0.8405
   100.0 bar -> stock 0.9800
and back:  stock 0.8405 -> 85.00 bar
           stock 0.9800 -> 15.00 volts
```

Two properties matter more than the arithmetic:

1. **It is invertible.** `stock_to_channel` recovers the engineering unit, which
   is what a dashboard needs to render "85 bar" rather than "0.8405".
2. **It saturates instead of extrapolating.** No pressure reading produces a
   stock outside `[0.05, 0.98]`, because the stock space *is* the model's legal
   range. A sensor that reports nonsense cannot push the model outside its bounds.

## Step 4 — ingest a frame, get a packet

```python
queue = bridge.subscribe()
packet = await bridge.ingest_frame({"pressure_bar": 85.0, "battery_v": 12.4})
```

```text
subscribers: 1
  type         telemetry
  seq          1
  preset       lab
  channels     ['battery_v', 'pressure_bar']
  stocks       {'A': 0.8405, 'M': 0.85, 'B': 0.4964}
  cbf_hx       -1.097857
  binding      B
  safe         False
  total_stock  2.1869
  operator     form_8 pinch
```

Read the packet as three layers:

- **what arrived** — `channels` and the resulting `stocks`. `A` is `0.8405`
  (85 bar) and `B` is `0.4964`; `M` was not bound this tick, so it kept its value.
- **what the model says about it** — `cbf_hx`, `binding`, `safe`. The bridge does
  not judge; it *reports*. Here `h = -1.097857` with `B` binding, so
  `safe: False`: the plant is in breach at these readings. That is the whole
  value of the bridge — it tells you the truth about the plant you actually have.
- **what a UI needs** — `operator`, `scores`, `block_norms`, `harmony`,
  `corridor`, `slot_vectors`, `at`. One packet is everything a view renders,
  which is why the studio can be a thin client.

`seq` increments once per ingest. It is the only ordering guarantee, and it is
enough: a subscriber that sees `seq` skip a number knows it lost a frame, and
frames are full snapshots rather than deltas, so the next one is as good as the
one it missed.

## Step 5 — fan-out

```text
queue received the packet: True
subscribers after get:     1
history rows kept:         1
```

`subscribe()` returns an `asyncio.Queue`, and `ingest_frame` `put_nowait`s the
same object to every queue. Two consequences worth knowing:

- A **stalled consumer cannot block ingestion**: `put_nowait` drops rather than
  waits, because a slow dashboard must never stall a plant's telemetry.
- The **history ring** keeps the last `HISTORY_LIMIT` *normalized* frames (raw
  engineering values are not retained), which is what `/telemetry/state` serves
  for audit.

## Step 6 — out-of-range input is clamped, never trusted

```text
500 bar -> stock A = 0.98 (ceiling 0.98)
0 volts -> stock B = 0.05 (floor 0.05)
```

A 500-bar reading on a 100-bar transducer is a broken sensor, not a superhuman
plant. It clamps: the vessel saturates at the ceiling and the model stays
well-formed. Compare this with *rejecting* the frame — rejecting loses the fact
that a sensor is failing, while clamping preserves the event and its direction.

## Step 7 — what a dashboard reads

```text
state keys: ['bindings', 'history', 'history_count', 'latest', 'preset', 'seq', 'subscribers']
latest stocks: {'A': 0.98, 'M': 0.85, 'B': 0.05}
bindings:   {'battery_v': 'B', 'pressure_bar': 'A'}
history rows: 3 | last normalized frame: {'battery_v': 0.05}
```

## Over HTTP and SSE

The same objects sit behind four routes on the glyph router (prefix
`/api/glyph`):

| route | does | wraps |
|---|---|---|
| `POST /telemetry/push` | ingest a sensor frame | `ingest_frame` |
| `POST /telemetry/bind` | replace bindings | `rebind` |
| `GET /telemetry/state` | operator view | `get_state` |
| `GET /telemetry/stream` | **Server-Sent Events** | `subscribe` + `publish` |

A browser needs no library:

```js
const stream = new EventSource("/api/glyph/telemetry/stream");
stream.onmessage = (event) => {
  const packet = JSON.parse(event.data);   // exactly the dict printed above
  render(packet.stocks, packet.cbf_hx, packet.safe);
};
```

The SSE route emits `data: <json>\n\n` per packet with `Cache-Control: no-cache`
and `X-Accel-Buffering: no`, so an intermediate proxy cannot silently buffer your
plant. It also starts the autonomous governor, but only if `URP_GOVERNOR=1` is
set — otherwise it is inert.

## Pitfalls

- **A typo in a signal name is silent.** `ingest_frame` skips unknown keys; it
  does not raise. Log the keys you receive against `channel_table()` in staging,
  or you will debug a dashboard that "works but never updates".
- **Bindings are per-bridge, not per-node.** In a coalition, bind per `MeshNode`
  and aggregate in the gateway.
- **`M` is not a sensor target by accident.** It is the mediator; binding a raw
  signal to `M` overwrites the mediator with field data. Do it only when the field
  measurement really is the mediator's stock.
- **Do not compute `h` yourself.** `cbf_hx` in the packet comes from the same
  `MizanBarrier` the verifier uses; a second implementation will drift.

## What you can do now

You can take a real instrument, map it into the model's legal range, and stream a
certified packet to any number of consumers without giving a single one of them
the ability to write to the plant.

**Next:** [03 — Safely gating an LLM proposer](../library/03-llm-firewall.md) puts a model
in front of these numbers and shows the gate that stops it. **Also relevant:**
[01 — your first DAG](../library/01-first-dag.md) for the spec format that declares
`sensors`, and the [field guide](../../glyphlang.md) for the packet schema.
