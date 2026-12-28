# UPBGE HD-2D pelican studio

A 2D pixel-art pelican riding a bicycle through a 3D diorama, wired to the
`edu_commons` harness so the game streams telemetry into the KIPU graph and the
local 4B model answers with one bounded director action.

UPBGE 0.50 / Blender 5.0 bundles Python 3.11 and cannot `pip install` anything,
so everything here is stdlib + `bpy`/`bge`/`blf`/`mathutils` + `edu_sdk`.

## Three terminals

```bash
# 1. Vega 64 local LLM (2 slots: coach + director)
RADV_PERFTEST=nogttspill llama-server \
  -m /var/lib/edu-packs/models/<your-4b-q4_k_m>.gguf \
  --host 127.0.0.1 --port 8080 -ngl 99 -fa on -c 8192 -np 2 -ctk q8_0 -ctv q8_0

# 2. the harness API (loopback only)
PYTHONPATH=apps/edu-commons/src:. python -m edu_commons.server_mount

# 3. build (if needed) and open the demo
UPBGE_BIN="$HOME/opt/upbge/blender" apps/edu-commons/upbge_studio/run_pelican_demo.sh
```

Hover the 3D viewport and press **P**: `D`/`→` pedal, `A`/`←` brake, `SPACE`
hop, `E` ask the Harbor Director now, `F` gentle glide.

`run_pelican_demo.sh --build-only` just rebuilds `assets/pelican_hd2d.blend`.
Without the harness (or without llama-server) the game still runs: `edu_sdk`
falls back to a deterministic offline director, and the server answers
`OFFLINE_FALLBACK` with canned lines.

## Files

| File | What it does |
| --- | --- |
| `pelican_sprite_gen.py` | pure-stdlib PNG encoder + the 4-frame 256x64 sprite sheet |
| `build_pelican_hd2d.py` | headless scene builder → `assets/pelican_hd2d.blend` |
| `pelican_component.py` | `PelicanSimState` (pure Python, unit-tested) + the `bge`/`blf` adapter + `PelicanTelemetryComponent` |
| `attach_pelican_component.py` | interactive one-click component register |
| `run_pelican_demo.sh` | build-if-missing + launch with `PYTHONPATH`/`EDU_SERVER_URL` |

## Why the attach step is interactive

Probing the installed UPBGE 0.50.1 build (`--background`) showed that every
`bpy.ops.logic.*` operator — `python_component_register`, `sensor_add`,
`controller_add` — **segfaults** without a UI context, and
`bpy.ops.wm.read_factory_settings` crashes while re-registering `bge_netlogic`.
The headless builder therefore removes datablocks directly, embeds
`pelican_component.py` as a text datablock and stores
`edu_component` / `edu_component_args` custom properties on `PelicanRider`;
`attach_pelican_component.py` performs the register in interactive UPBGE and
prints the manual fallback if the operator refuses.

## Controls map → telemetry

| Key | Event | KIPU effect |
| --- | --- | --- |
| `D` for 3 s straight | `game.overpedal` | `tinker_step` → heat up, reserves down |
| `SPACE` | `game.jump` | `tinker_step` (magnitude 0.6) |
| `F` | `game.rest` | `idle` → cool down |
| every 2 s | `game.telemetry` + one director turn | context only |

Director actions: `CHEER`, `TAILWIND`, `GUST`, `FISH_DROP`, `TRICKSTER_BUMP`,
`FALLOW_BREEZE` (one enum token + one line ≤ 140 chars).
