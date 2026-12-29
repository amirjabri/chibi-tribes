# Cybernetic Harness — Hard Repository Invariants

## 1. Pure-Stdlib Core & AST Linting
- `core/` MUST remain 100% pure Python stdlib (zero third-party imports).
- The following `apps/edu-commons` modules MUST remain 100% pure Python stdlib:
  - `src/edu_sdk.py`
  - `src/edu_commons/jepa_advisory.py`
  - `src/edu_commons/game_gateway.py`
  - `src/edu_commons/sim_archive.py`
  - `src/edu_commons/dream_cycle.py`
  - `src/edu_commons/glyph_bus.py`
  - `src/edu_commons/tribal_circle.py`
  - `benchmarks/emergence_lab.py`
- Register every new pure-stdlib module in `tools/ast_lint.py`.
- Note: `.git/info/exclude` ignores `tools/`. Always stage lint updates explicitly with `git add -f tools/ast_lint.py`.

## 2. Cybernetic Safety & Formal Boundaries (NEVER Weaken to Pass Tests)
- NEVER weaken Control Barrier Functions (CBFs), thermal cooling behavior, KIPU viability floors (`heat < 0.75`, `reserves > 0.30`), slew clamping (`<= 0.15`), or asymmetric Fallow hysteresis just to make a test or benchmark pass. Adjust the test scenario or stress harness instead.
- Fallow Short-Circuit: when `fallow_locked` is True, cortical LLM calls MUST be 0 and decrees MUST clamp to `FALLOW_BREEZE` / `FALLOW_HUSH` with `kula_delta = 0.0`.
- Kula Conservation: total Kula across `(player, harbor_keeper, tide_weaver, seat6_trickster, world_commons)` MUST equal `12.0` on every tick. Clamp transfers via `max(0.0, min(kula_delta, issuer_balance, 1.5))` so negative deltas never leak positive payouts.
- Immutable Genome: NEVER mutate `manifest.yaml` at runtime. All `organism_priors.json` files MUST keep `"auto_merge": false`.
- Kintsugi Memory: NEVER silently discard falsified hypotheses, high-surprise transitions, or fallback/error traces (`preserve_error_traces=True`).
- SymPy Grader: keep `-SIGKILL`, `-SIGXCPU`, and worker `MemoryError` mapped to `TIMEOUT`; keep genuine crashes (exit `1`, `SIGSEGV`) mapped to `CHILD_CRASHED`.

## 3. Loopback Air-Gap & Sidecar Isolation
- `server_mount.py` MUST bind loopback-only (`127.0.0.1`) with `/docs` disabled.
- `llm_worker.py` (`:8080`) and `JepaSidecarClient` (`:8787`) MUST reject any URL whose hostname is not `127.0.0.1`, `localhost`, or `::1`.
- Keep neural/ML code strictly isolated under `apps/edu-commons/sidecars/` (never imported by `core/` or `edu_commons/`).
- Do NOT install multi-GB PyTorch/CUDA/ROCm wheels in the laptop `venv`. Maintain dual-backend (`torch` if present, else lightweight `numpy`) in `jepa_sidecar.py` and automatic pure-stdlib `analytic_fallback` with circuit breaker in `jepa_advisory.py`.

## 4. Determinism & Canonical Archiving
- ZERO wall-clock timestamps inside `sim_archive.jsonl`, `organism_priors.json`, `MY_FIELD_JOURNAL.md`, `TRIBAL_CHRONICLE.md`, or benchmark reports. All replay and dream artifacts MUST be byte-identical across runs and hash seeds.
- Use monotonic `seq` counters, sorted-key JSON, atomic file writes (`profile_store.atomic_write_text`), path-traversal containment on `student_id` / `organism_id`, and dedicated local `random.Random(seed)` instances (never global `random`).
- NEVER write raw multi-dimensional neural latent tensors into `sim_archive.jsonl`.

## 5. UPBGE 0.50.1 & Blender 5.0.1 Player Constraints
- `PelicanTelemetryComponent` MUST subclass `bge.types.KX_PythonComponent` whenever `bge` is importable (never guard on `bge.__component__`).
- Never access `KX_GameObject.material_slots` or `KX_Scene.eevee` in player code; update sprite UVs via `bpy.data.materials["PelicanSprite"]`, lighting via `bpy` light data, and lite graphics via `bpy.context.scene`.
- Preserve `scene.jump_in_game_cam = True`, `EDU_GAME_TIMEOUT_S` env override precedence over component default args, and the 68-character HUD line cap for the 800x450 lite window.
- Never block UPBGE's 60 Hz main thread on network I/O; keep `edu_sdk.GameBridge` on a non-blocking daemon thread with `maxsize=1` latest-wins outbox and O(1) `poll()`.
- NEVER call `bpy.ops.wm.read_factory_settings` or `bpy.ops.logic.*` in headless UPBGE scripts (causes segfaults in 0.50.1).
- For Blender 5.0 FFmpeg exports, set `image_settings.media_type = "VIDEO"` before `file_format = "FFMPEG"`.

## 6. Verification Gate & Workflow Discipline
- Never run external network calls in tests; test FastAPI via `TestClient` and sidecars via ephemeral `127.0.0.1:0` loopback servers.
- Before reporting any task done or committing, ALL three commands MUST pass cleanly:
  1. `venv/bin/python tools/ast_lint.py`
  2. `DISPLAY= PYTHONHASHSEED=0 venv/bin/pytest apps/edu-commons/tests -q`
  3. `DISPLAY= PYTHONHASHSEED=42 venv/bin/pytest apps/edu-commons/tests -q`
- Keep changes backward-compatible with existing `/api/game/*`, `/api/kipu/*`, `/api/dream/*`, and `/api/tribe/*` contracts, and commit cleanly on the active feature branch.