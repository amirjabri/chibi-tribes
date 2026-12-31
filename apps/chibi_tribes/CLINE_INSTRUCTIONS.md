# Chibi Tribes v9 — Complete Cline Implementation Plan (`apps/chibi_tribes`)

This package is the **complete, cumulative v9 baseline** (includes all v5–v9 systems: Full Moon Bonfire Instruments, Sustainable Nature-Dyed Outfits & Carrying Capacity, Live 2-Phone SSE Multiplayer, Visual *Ikaro* 16×16 Sequencer & Animated *Kené* Filigree, Cultural Shaman Norms, and Autonomous NPC Utility Routines).

Do **not** unpack older v2–v8 zips on top of this directory.

---

## Phase 0: Baseline Setup & Verification

Run from the repository root (`/home/aj/projects/cybernetic_harness`):

```bash
unzip -o chibi_tribes_cline_ready-v9-v2.zip -d .
cp apps/chibi_tribes/.clinerules .clinerules
python3 -m unittest discover -s apps/chibi_tribes/tests -v
python3 tools/ast_lint.py
python3 -m apps.chibi_tribes.server.relay --host 0.0.0.0 --port 8765
```

Commit the clean v9 baseline before running Milestone 1:
```bash
git add apps/chibi_tribes .clinerules
git commit -m "feat(chibi_tribes): unpack v9 cline-ready baseline (with Milestone 1.5 spec)"
```

---

## Cline Workflow Protocol (Every Milestone)

1. **Plan Mode (Gemini):** Point Cline to a single milestone below. Confirm minimal diffs and zero `.clinerules` violations (pure stdlib Python, 64-glyph cap, <= 24-byte wire frame, no Tier 0/1 `core/` mutations).
2. **Act Mode (DeepSeek / coder):** Execute the approved plan.
3. **Verification Gate:**
   - `python3 -m unittest discover -s apps/chibi_tribes/tests -v`
   - `python3 tools/ast_lint.py`
   - Phone/browser smoke test via `python3 -m apps.chibi_tribes.server.relay --host 0.0.0.0 --port 8765`
4. **Atomic Commit:** Commit each passing milestone before moving to the next.

---

## Phased Milestones (Point Cline Here One by One)

### Milestone 1 — Bridge `sim_adapter.py` to Tier 0/1 `core/` `shamanic_engine`
**Goal:** Connect the standalone v9 simulation to verified core invariants without breaking offline/standalone tests.

**Prompt for Cline:**
> Inspect `apps/chibi_tribes/sim_adapter.py` and the Tier 0/1 `shamanic_engine` modules in `core/`. Plan how to delegate `FALLOW` hysteresis, `KULA` conservation, perishable demurrage decay, Kuramoto phase-lock `r`, and Seat-6 trickster audit hooks to `core/` while preserving the standalone fallback if `core/` is absent. Do NOT modify Tier 0/1 invariants. Keep all v9 SQLite tables (`tribal_norms`, `ecology_relations`, `disharmony_knots`, `petroglyphs`, `custom_glyphs`, `crafted_goods`) and all 11 existing unit tests passing. Verify with `unittest` and `tools/ast_lint.py`.

---

### Milestone 1.5 — Embodied Glyphlang UX, Musical Signals, Meme Stickers, Pet Cues & Direct-Touch Hitboxes
**Goal:** Eliminate manual bracket toggles and tab-hunting by making **Posture** (outer membrane) + **Face** (inner tone) + **Root/Meme** (64-glyph or 16×16 custom sticker) drive speech vessels, 6 Web Audio musical signals, Hold-to-Flare ripples, 1-tap Echo & Remix, non-verbal Pet Omen cues, and direct-touch chibi body hitboxes—while preserving the 64-glyph cap, 22-byte wire frame, and pure-stdlib Python core.

**Prompt for Cline:**
> Read `.clinerules` and `apps/chibi_tribes/CLINE_INSTRUCTIONS.md`. Plan **Milestone 1.5** with minimal, atomic diffs across `apps/chibi_tribes/`:
>
> 1. **Backend (`sim_adapter.py`, `comm_store.py`, `server/relay.py`):**
>    - In `sim_adapter.py`, auto-derive `membrane_kind` from `pose_id` when `membrane_kind` is omitted or `"AUTO"` (`OPEN` -> `AURA_SKIN`, `TOGETHER` -> `DASHED_SHELL`, `BLOCK` -> `ROOT_BARRIER`, `SOFTEN` -> `OSMOTIC_VEIL`, `TRANCE` -> `SANCTUARY_SHELL`), while keeping explicit overrides working for existing tests.
>    - Add `_classify_embodied_tone(pose_id, face_spec)` to detect irony/warnings (`BLOCK` + `NERVOUS` = reluctant warning; `OPEN` + `SMUG` = Trickster bluff with higher `jepa_surprise`; `BLOCK` + `SHOCK` = alarm).
>    - Support `is_flare: bool` on `POST /api/utterance` and SSE broadcasts: expands `witness_ids` to the whole clearing, spooks nearby wildlife on alarms, and nudges high-reciprocity NPCs toward pleas.
>    - Add `list_top_memes(limit=4)` in `comm_store.py` (ordered by `adopt_count DESC`) and a lightweight `pet_state` dict (`gaze_target`, `stance`, `arousal`, `last_cue_tick`) + `PET_CUE` event in `snapshot()`.
> 2. **Audio (`web_client/synth.js`):**
>    - Add `playMusicalSignal(poseId, facePreset, isFlare = false)` using the existing 6 synthesizers (`hand_drum`, `bamboo_flute`, `bone_chimes`, `gourd_rattle`, `didgeridoo`, `throat_voice`) for Alarm, Plea, Discovery, Bluff/Irony, Hush/Taboo, and Rally; scale gain `1.35×` and decay `1.5×` on flares.
> 3. **Canvas, Direct-Touch Hitboxes, Gestures & Pets (`web_client/app.js`, `web_client/face_renderer.js`, `web_client/styles.css`):**
>    - Replace ASCII bracket toggles with 5 distinct morphing speech vessels (Parchment Cloud, Braided Teal Capsule, Carved Stone Tablet, Frosted Lavender Veil, Starry Gold Frame) and render 16×16 custom memes (`64..127`) inline + top 4 on the clearing's Petroglyph Stone.
>    - Surface 6 1-tap face preset chips above the 4-part Fine-Tune mixer, plus color-coded glyph borders by role.
>    - Add diegetic hit-testing on the player's own chibi sprite (`head` -> radial 6-expression picker, `torso` -> radial 5-posture picker, `pet` -> pull suggested omen cue into compose bar, `speech vessel` -> open glyph/meme keyboard) with `>= 44px` padded touch zones and auto-dismiss on selection.
>    - Add `400ms` Hold-to-Flare on Send and Root/Meme keys with concentric ripple rings in `drawLoop()`, plus `touch-action: none; user-select: none; -webkit-touch-callout: none;` and `contextmenu` `preventDefault()` guards for mobile browsers.
>    - Add hit-tested 1-tap Echo & Remix on active speech bubbles.
>    - Render a camp pet/guide sprite with tail/ear/wing stance, gaze pointer toward `gaze_target`, and faint Spirit-Sight (`👁 Trance`) omen threads; tapping its cue pulls a suggested root + stance into the compose bar.
> 4. **Tests & Verification:**
>    - Add unit tests in `tests/test_chibi_tribes.py` for auto-membrane derivation, Trickster bluff / reluctant warning classification, flare witness expansion, `list_top_memes()`, and `pet_state`.
>    - Verify with `python3 -m unittest discover -s apps/chibi_tribes/tests -v` and `python3 tools/ast_lint.py`.

---

### Milestone 2 — Scene-Aware 4-Panel Comic Snapshots & Spirit-Sight Ecology Roots
**Goal:** Make exported 4-panel comics capture real clearing scenes (bonfire *kené* weaves, burnt stew smoke, custom outfits, morphing speech vessels, meme stickers) and make `👁 Trance` visually display ecological health.

**Prompt for Cline:**
> Inspect `apps/chibi_tribes/web_client/app.js` and `apps/chibi_tribes/web_client/comic_exporter.js`.
> 1. Whenever `jepa_surprise >= 0.65`, a Full Moon Anthem locks, or a ritual healing completes, capture a `180x135` offscreen canvas snapshot of `clearingCanvas` into a rolling 4-frame buffer. Update `renderFourPanelComic()` to composite these live scene snapshots (with crisp pixel captions) instead of generic portrait boxes, falling back to portraits if fewer than 4 snapshots exist.
> 2. In `app.js` inside `drawLoop()`, when `simState.spirit_sight_active` is true, draw glowing bioluminescent root veins radiating from the trees and river colored by `ecology_relations` (`GENEROUS` = teal `#57e2c2`, `WARY` = amber `#f0a943`, `COLLAPSED/SILENT` = ash `#6e7378`). Keep `imageSmoothingEnabled = false`.

---

### Milestone 3 — Tribe Cultural Passports (Inter-Tribal Cross-Pollination)
**Goal:** Let two separate camps exchange their active 16×16 *Ikaro*, top slang glyphs, Petroglyph Anthem, and an open trade-mat outfit via a `< 1.5 KB` JSON/QR payload.

**Prompt for Cline:**
> Inspect `apps/chibi_tribes/comm_store.py`, `sim_adapter.py`, `server/relay.py`, and `web_client/app.js`.
> 1. Add `export_cultural_passport()` and `import_cultural_passport(packet)` to `ChibiTribesSim` (pure stdlib JSON, `< 1.5 KB`): exports camp biome, active `IKARO_PATTERN`, top 2 `SLANG` glyphs, latest `ANTHEM` petroglyph, and 1 open `trade_offers` item. Importing docks a visiting canoe, registers the visitor's slang/*ikaro* with `origin_tribe_id`, and lists their outfit on the trade mat.
> 2. Expose `GET /api/passport` and `POST /api/passport/import` in `server/relay.py` with SSE broadcast, and add Export/Import Passport buttons inside the `🏕️ Camp` modal.
> 3. Add a unit test in `tests/test_chibi_tribes.py` verifying round-trip passport export/import and cross-camp Hybrid Creole *Ikaro* braiding.

---

### Milestone 4 — Hi-Bit 2D Pixelorama Sprite Atlases (`atlas_loader.js`)
**Goal:** Swap procedural placeholder shapes for real 16-bit pixel art while keeping automatic procedural fallback.

**Prompt for Cline:**
> Inspect `apps/chibi_tribes/web_client/atlas_loader.js`, `face_renderer.js`, and `assets/atlas_manifest.json`. Wire sprite-slice coordinates for optional PNG sheets (`assets/glyphs_64.png`, `assets/chibi_bodies.png`, `assets/chibi_face_mixer.png`, `assets/props.png`) so that whenever a PNG is present, `drawChibiSprite()` and `drawPixelProp()` render crisp nearest-neighbor sprites—still compositing player-painted 16×16 `OUTFIT_PATTERN` weaves onto the tunic—and silently fall back to the procedural renderer when any PNG is missing.

---

### Milestone 5 — Optional OpenRouter Campfire Director & Replayable `#s=` Comic Links
**Goal:** Add rich unscripted NPC twists on high-surprise beats without making the game depend on an API key.

**Prompt for Cline:**
> Inspect `apps/chibi_tribes/server/relay.py`, `comm_store.py` (`build_cultural_context_packet()`), and `web_client/comic_exporter.js`.
> 1. Add an opt-in `POST /api/director/beat` endpoint in `relay.py` using pure-stdlib `urllib.request` that calls an OpenRouter-compatible endpoint ONLY when `OPENROUTER_API_KEY` is set in the environment and `jepa_surprise >= 0.7`, returning a validated 1–3 glyph NPC reaction (falling back cleanly to deterministic replies when offline or unconfigured).
> 2. In `comic_exporter.js`, add a helper to pack the last 4 comic beats into a compact `#s=...` base64 URL hash so opening a shared link replays the 4-panel beat and opens the Glyph Keyboard.

---

### Milestone 6 — Zero-Server P2P & LoRa Mesh Readiness
**Goal:** Prepare the transport layer for browser-to-browser WebRTC (QR/Nostr) and off-grid ESP32 LoRa without changing gameplay.

**Prompt for Cline:**
> Inspect `apps/chibi_tribes/glyph_ir.py` (`pack_utterance_binary` / `unpack_utterance_binary`) and `apps/chibi_tribes/web_client/transport.js`.
> 1. Mirror the exact 22-byte binary codec (with CRC32) in `web_client/wire_codec.js` and add cross-language hex test vectors to `tests/test_chibi_tribes.py` proving byte-for-byte parity.
> 2. Wrap outgoing `TransportAdapter` events in a Web Crypto API Ed25519 signed envelope (`{ event_id, author_pubkey, prev_hash, payload_b64, sig }`) while keeping `HttpSyncTransport` working seamlessly for LAN playtesting.
