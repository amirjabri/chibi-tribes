# Chibi Tribes (`apps/chibi_tribes`)

A Tier 3 mobile-first Hi-Bit 2D JRPG & expressive communication module powered by **Glyphlang (64-symbol IR)**, a **4-part Modular Chibi Face Mixer**, unified **crafting & environmental tending**, and a local-first **event-sourced cultural memory database** (`comm_events`).

## Quickstart (Zero External Dependencies)

```bash
# 1. Run tests
python3 -m unittest discover -s apps/chibi_tribes/tests -v

# 2. Launch local web + API server
python3 -m apps.chibi_tribes.server.relay --host 0.0.0.0 --port 8765
```

Open `http://127.0.0.1:8765` on desktop or `http://<your-lan-ip>:8765` on your phone.

## Module Layout

- `glyph_ir.py` — 64-symbol canonical IR, 5 membranes, synonym folding, and compact `<=32B` binary wire codec for future WebRTC/LoRa mesh sync.
- `comm_store.py` — SQLite + JSONL event ledger (`comm_events`, `tribal_culture`, `custom_glyphs`) with witness fog-of-war queries.
- `sim_adapter.py` — Decoupled Tier 3 bridge to core `shamanic_engine` with a complete standalone deterministic 3-NPC + crafting/tending engine.
- `server/relay.py` — Lightweight local-first HTTP server & JSON sync API (upgradable to WebSocket/WebRTC).
- `web_client/` — Portrait mobile PWA with Hi-Bit 2D clearing, 6-tab Glyph Keyboard, 4-part Face Mixer, Satchel & Crafting, 16x16 Custom Pixel Pad, 16-bit Web Audio prosody, and 1-tap 4-Panel Pixel Comic PNG export.
- `assets/atlas_manifest.json` — Canonical single source of truth for glyphs, faces, presets, and recipes.
