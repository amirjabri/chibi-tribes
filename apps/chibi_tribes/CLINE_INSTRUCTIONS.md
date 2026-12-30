# Building `apps/chibi_tribes` in VS Code + Cline

This guide is structured for a **Plan Mode (Gemini) -> Act Mode (DeepSeek / fast coder)** workflow in Cline.

---

## 0. Unpack & Verify Baseline (2 Minutes)

From the root of your repository (e.g. `~/projects/cybernetic_harness`):

```bash
unzip chibi_tribes_module.zip -d .
python3 -m unittest discover -s apps/chibi_tribes/tests -v
python3 -m apps.chibi_tribes.server.relay --port 8765
```

Open `http://127.0.0.1:8765` in a desktop browser (toggle Mobile Portrait Device view in DevTools, e.g. `390x844`) or from your phone over LAN (`http://<your-lan-ip>:8765`).

---

## 1. Configure Cline for This Module

1. Copy `apps/chibi_tribes/.clinerules` into your repo root (or merge it into your existing `.clinerules`) so Cline enforces Tier 3 isolation and pure-stdlib constraints automatically.
2. Switch Cline to **Plan Mode** before starting each milestone below. Review the file diff plan, then flip to **Act Mode** to execute and run `unittest`.

---

## 2. Copy-Paste Cline Prompts by Milestone

### Milestone 1 — Wire `sim_adapter.py` to Your Live Core `shamanic_engine`
**Use in Plan Mode first, then Act Mode:**
> Inspect `apps/chibi_tribes/sim_adapter.py` and the existing Tier 0/1 `shamanic_engine` modules in this repository. Plan how to bridge `sim_adapter.py` to the real core engine's `FALLOW`, `KULA`, vitality/thermal telemetry, and Seat-6 trickster puncture hooks while preserving the standalone deterministic fallback when core modules are absent. Keep all core invariants untouched. After implementing, run `python3 -m unittest discover -s apps/chibi_tribes/tests -v` and verify all tests pass.

### Milestone 2 — Connect `web_client/` to Live Backend Sync & SQLite `comm_events`
**Use in Plan Mode first, then Act Mode:**
> Inspect `apps/chibi_tribes/server/relay.py`, `apps/chibi_tribes/comm_store.py`, and `apps/chibi_tribes/web_client/transport.js`. Upgrade `HttpSyncTransport` (and add an optional `WebSocketTransport` fallback if `websockets` is installed) so every player utterance, `+ ADOPT` slang action, custom 16x16 glyph pixel payload, crafting event, and environmental tend action persists to SQLite `comm_events` and broadcasts to other connected browser/phone tabs in real time. Verify multi-tab sync and add a unit test in `tests/test_chibi_tribes.py`.

### Milestone 3 — Upgrade Art Pipeline (Pixelorama Sprite Atlases & Modular Face Sheet)
**Use in Plan Mode first, then Act Mode:**
> Inspect `apps/chibi_tribes/assets/atlas_manifest.json` and `apps/chibi_tribes/web_client/face_renderer.js`. Add optional PNG sprite-atlas loading (`assets/glyphs_64.png`, `assets/chibi_bodies.png`, `assets/chibi_face_mixer.png`) with SHA-256 manifest verification and graceful fallback to the built-in procedural Hi-Bit 2D renderer when PNG files are missing. Ensure `face_renderer.js` composites `BASE_HEAD -> BLUSH -> EYES -> BROWS -> MOUTH -> ACCENT` with 1px walk-bob alignment and nearest-neighbor scaling.

### Milestone 4 — Optional LLM Campfire Director & Replayable Share Links
**Use in Plan Mode first, then Act Mode:**
> Add an opt-in director endpoint in `apps/chibi_tribes/server/relay.py` (`POST /api/director/beat`) that builds a compact Cultural Context Packet from `comm_store.py` (last 10 `comm_events`, active `tribal_culture` motifs, pair trust) and calls an OpenRouter-compatible API using an environment variable `OPENROUTER_API_KEY` (never exposed to the client). Also implement URL hash state packing (`#s=...`) in `comic_exporter.js` so anyone opening a shared link can replay the 4-panel scene and reply immediately with the Glyph Keyboard.

### Milestone 5 — Phase 2/3 P2P & Mesh Readiness (WebRTC / LoRa Wire Format)
**Use in Plan Mode first, then Act Mode:**
> Inspect `pack_utterance_binary()` and `unpack_utterance_binary()` in `apps/chibi_tribes/glyph_ir.py` and `apps/chibi_tribes/web_client/transport.js`. Mirror the compact binary wire codec (`<= 32 bytes` per utterance, `<= 160 bytes` per 4-bit 16x16 custom glyph) in JS so a future `WebRTCTransport` or `WebSerial/BLE-to-LoRa` adapter can swap into `transport.js` with zero UI or simulation changes. Add cross-language byte-for-byte test vectors to `tests/test_chibi_tribes.py`.

---

## 3. Useful Verification Commands

```bash
# Run full pure-stdlib test suite
python3 -m unittest discover -s apps/chibi_tribes/tests -v

# Start local dev server (reachable from phone on same Wi-Fi)
python3 -m apps.chibi_tribes.server.relay --host 0.0.0.0 --port 8765

# Inspect recorded communication research telemetry
sqlite3 apps/chibi_tribes/data/chibi_tribes.db   "SELECT tick, speaker_id, membrane_kind, glyph_seq, outcome_tag FROM comm_events ORDER BY tick DESC LIMIT 15;"
```
