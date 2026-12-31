# Chibi Tribes v9 — Release Notes (`feat/chibi-tribes`)

Locked at `8c3c265` (Milestones 1, 1.5, 2, 3, 4, 5, and 6).

## Milestones
- **M1 — Core Engine Bridge:** `CoreEngineBridge` delegates FALLOW hysteresis, Kula conservation (`12.0`), Kuramoto `r`, perishable accounting, and Seat-6 trickster audits to Tier 0/1 `core/`, with a deterministic `prefer_core=False` standalone fallback.
- **M1.5 — Embodied Glyphlang UX:** 5 postures auto-deriving membranes, embodied tone classification, `is_flare` clearing-wide witnesses/wildlife/plea nudges, derived `pet_state` + persisted `PET_CUE`, 6 synthesized musical signals, morphing speech vessels, inline 16×16 meme stickers, 400 ms Hold-to-Flare ripples, ≥44 px direct-touch hitboxes, and 1-tap Echo & Remix.
- **M2 — Scene Comics & Spirit-Sight Roots:** rolling `180×135` clearing snapshots (deduped by `(tick, speaker_id, outcome_tag)`) composited into the 4-panel comic with portrait fallback, plus mood-colored bioluminescent eco-root veins in Spirit-Sight.
- **M3 — Tribe Cultural Passports:** `< 1.5 KB` pure-JSON `GET /api/passport` / `POST /api/passport/import`, idempotent canoe docking (rehydrated from `comm_events`), three-tier remix-lineage validation, trade-mat outfit listing, and Hybrid Creole *Ikaro* braiding into a new derived pattern.
- **M4 — Optional Pixelorama Atlases:** non-blocking silent probes + slice helpers for `glyphs_64`, `chibi_bodies`, `chibi_face_mixer`, `props` with editable `atlas_slices` metadata; always-on 16×16 `OUTFIT_PATTERN` weave overlay aligned via `pivot_x/pivot_y` + `tunic` rect; procedural fallback when sheets are absent.
- **M5 — Optional Campfire Director & Replay Links:** read-only pure-stdlib `POST /api/director/beat` (opt-in `OPENROUTER_API_KEY` + `jepa_surprise >= 0.7`, 6 s timeout, 64 KB read cap, strict 1–3 `CODE_TO_ID` validation, deterministic fallback) and URL-safe `#s=` comic replay links with **Copy Replay Link** / **Reply with Glyphs**.
- **M6 — P2P & LoRa Readiness:** pure-JS byte-for-byte mirror of the 22-byte `!BIHHBHB4BBI` wire codec (`wire_codec.js`, 6 Python-computed hex parity vectors + `verifyWireParityVectors()`) and opt-in `Ed25519EnvelopeSigner` with deterministic `prev_hash` chaining; default `HttpSyncTransport` / SSE LAN sync unchanged.

## Invariants & verification
- Core & wire invariants: `core/` and `glyph_ir.py` untouched; Kula conserved at `12.0`; `prefer_core=True/False` parity verified.
- Verification: 34/34 unit tests (default & `PYTHONHASHSEED=42`), `tools/ast_lint.py` OK, `git diff --check` clean.
- Security & non-goals: `OPENROUTER_API_KEY` stays server-side only (never exposed to `web_client/`); no binary PNG atlases are required at runtime; three-tier passport lineage validation never blocks canoe docking on a single malformed meme.
- Optional env vars: `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `OPENROUTER_CHAT_URL` (server-side only; unset = offline deterministic fallback).

## Pre-merge gates (manual signoff)
1. Wire parity self-test (DevTools): `import("/wire_codec.js").then(m => m.verifyWireParityVectors())` → `{ ok: true, passed: 6, total: 6 }`.
2. Envelope capability check (especially mobile browsers): `new (await import("/transport.js")).Ed25519EnvelopeSigner({ enabled: true }).init()` → `"ready"` or a clean `"unsupported"` fallback without breaking SSE sync.
3. Phone smoke: 2-phone SSE sync, Hold-to-Flare ripples, scene-comic capture, passport export/import, and `#s=` replay link.
