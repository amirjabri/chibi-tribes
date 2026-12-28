# UPBGE HD-2D pelican studio

A 2D pixel-art pelican riding a bicycle through a 3D diorama, wired to the
`edu_commons` harness so the game streams telemetry into the KIPU graph and the
local model answers with one bounded director action (4B on a 5500 MiB+ GPU,
1.5B–3B Q4_K_M on CPU / integrated graphics).

UPBGE 0.50 / Blender 5.0 bundles Python 3.11 and cannot `pip install` anything,
so everything here is stdlib + `bpy`/`bge`/`blf`/`mathutils` + `edu_sdk`.

## Three terminals

`manifest.yaml` picks the llama-server tier for the host: `gpu_vulkan` /
`gpu_cuda` require 5500 MiB free VRAM, everything else — including Intel
integrated graphics such as the HD 4000 — falls back to `cpu_fallback`
(`-ngl 0`, `-c 4096`, no flash attention, and empty `GGML_VK_VISIBLE_DEVICES` /
`CUDA_VISIBLE_DEVICES` so no GPU device is opened). Print the plan for this
machine with `python -m edu_commons.llama_launcher` (add `--json` for machine
output), or launch llama-server straight from it with `--model ... --run`.

### One-time setup for Intel / CPU fallback

```bash
sudo apt install llama.cpp-tools          # provides llama-server (CPU backend)
mkdir -p "$HOME/edu-packs/models"
[ -f "$HOME/edu-packs/models/qwen2.5-1.5b-instruct-q4_k_m.gguf" ] || \
  curl -L -o "$HOME/edu-packs/models/qwen2.5-1.5b-instruct-q4_k_m.gguf" \
    "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf"
```

### Three terminals

```bash
# 1. local LLM (2 slots: coach + director) — Intel / CPU fallback
GGML_VK_VISIBLE_DEVICES= CUDA_VISIBLE_DEVICES= llama-server \
  -m "$HOME/edu-packs/models/qwen2.5-1.5b-instruct-q4_k_m.gguf" \
  --host 127.0.0.1 --port 8080 -ngl 0 -c 4096 -np 2 -ctk q8_0 -ctv q8_0

# 1b. equivalent, manifest-driven launcher (no hand-copied flags)
PYTHONPATH=apps/edu-commons/src:. python -m edu_commons.llama_launcher \
  --model "$HOME/edu-packs/models/qwen2.5-1.5b-instruct-q4_k_m.gguf" --run

# 2. the harness API (loopback only)
PYTHONPATH=apps/edu-commons/src:. python -m edu_commons.server_mount

# 3. build (if needed) and open the demo
UPBGE_BIN="$HOME/opt/upbge/blender" apps/edu-commons/upbge_studio/run_pelican_demo.sh
```

On a Vega 64 / CUDA card (>= 5.5 GB free VRAM) the probe selects the GPU tier
instead: `-ngl 99 -fa on -c 8192 --device Vulkan0` (plus
`RADV_PERFTEST=nogttspill` on AMD) with a 4B Q4_K_M model.

Hover the 3D viewport and press **P**: `D`/`→` pedal, `A`/`←` brake, `SPACE`
hop, `E` ask the Harbor Director now, `F` gentle glide. `P` starts with
`HD2DCamera` active (`jump_in_game_cam`), the pelican rides along `distance_m`
with the camera following, and the sprite's `PelicanUV` frame cycles with
`pedal_phase`.

Preview render (headless, no display needed):

```bash
LIBGL_ALWAYS_SOFTWARE=1 "$HOME/opt/upbge/blender" --background \
  apps/edu-commons/upbge_studio/assets/pelican_hd2d.blend \
  --python apps/edu-commons/upbge_studio/render_pelican_clip.py
# -> apps/edu-commons/upbge_studio/assets/pelican_hd2d_preview.mp4
```

`run_pelican_demo.sh --build-only` just rebuilds `assets/pelican_hd2d.blend`.
Without the harness (or without llama-server) the game still runs: `edu_sdk`
falls back to a deterministic offline director, and the server answers
`OFFLINE_FALLBACK` with canned lines.

UPBGE 0.50 requires OpenGL 4.3 or newer, but Intel HD 4000 (Ivy Bridge) tops
out at OpenGL 4.2 on Mesa. `run_pelican_demo.sh` therefore checks
`glxinfo -B` and exports `LIBGL_ALWAYS_SOFTWARE=1` (Mesa llvmpipe, OpenGL 4.6)
when hardware GL is too old; force the fallback with `UPBGE_SOFTWARE_GL=1`,
disable the check with `UPBGE_SOFTWARE_GL=0`. Software GL is slow on a 2-core
laptop, so expect a low frame rate — the physics, KIPU telemetry and director
roundturn still run normally.

The game → harness bridge times out after `2.5 s` (`edu_sdk.DEFAULT_TIMEOUT_S`).
If `:8080` is backed by a slower model or a dev bridge, raise it with the
`timeout_s` component arg or `EDU_GAME_TIMEOUT_S=6`.

**Software GL performance:** llvmpipe renders EEVEE on the CPU, so single-digit
FPS is expected on a 2-core laptop. When `run_pelican_demo.sh` selects llvmpipe
it automatically enables lite graphics: the window opens at `800x450`
(`--window-geometry 0 0 800 450`) and `pelican_component.py` turns camera DoF
and EEVEE shadows off at play start (`[pelican] lite graphics: DoF off,
shadows off`). The saved `.blend` still has the full f/1.8 bokeh for GPU hosts;
`EDU_LITE_GRAPHICS=0` disables lite mode and `UPBGE_WINDOW_GEOMETRY="0 0 1024 576"`
overrides the window geometry.

## Files

| File | What it does |
| --- | --- |
| `pelican_sprite_gen.py` | pure-stdlib PNG encoder + the 4-frame 256x64 sprite sheet |
| `build_pelican_hd2d.py` | headless scene builder → `assets/pelican_hd2d.blend` |
| `pelican_component.py` | `PelicanSimState` (pure Python, unit-tested) + the `bge`/`blf` adapter + `PelicanTelemetryComponent` |
| `attach_pelican_component.py` | interactive one-click component register |
| `run_pelican_demo.sh` | build-if-missing + launch with `PYTHONPATH`/`EDU_SERVER_URL` + llvmpipe GL fallback below OpenGL 4.3 |
| `render_pelican_clip.py` | drives `PelicanSimState` over a 4 s ride and renders an MP4 preview headlessly (Blender's built-in FFmpeg, `media_type="VIDEO"`) |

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
