# Chibi Tribes v7 — Live 2-Phone Multiplayer, Tactile Polish & Cold Hearth Onboarding

v7 freezes feature sprawl and focuses squarely on the four playability gaps identified in the v6 evaluation:

## 1. Live 2-Phone Multiplayer Sync (Pure-Stdlib SSE — Zero Dependencies)
- **`GET /api/stream` (Server-Sent Events):** `server/relay.py` maintains a thread-safe `RoomBroadcaster` with monotonic `state_rev` and pushes `state_update` + `bonfire_beat` events instantly to every connected browser/phone tab (with automatic reconnect + `/api/state?since=<rev>` fallback).
- **Multi-Seat Joining (`POST /api/join`):** Players on different phones can choose `mira`, `kael`, `lina`, or `zor` from the header seat badge. All utterances, walking, outfit crafting, world-item placement, and bonfire instrument jams use the active `player_id`.
- **Shared Full Moon Bonfire Audio:** When Phone 2 plays a `🥁 Drum`, `🪈 Flute`, `🪇 Rattle`, `🪘 Drone`, `🎐 Chimes`, or `🤡 Clunker` beat, Phone 1 immediately plays that instrument in `synth.js`, animates Phone 2's chibi, and updates the shared Kuramoto firefly spiral.

## 2. Tactile Micro-Play & Hi-Bit 2D Visual Upgrade
- **Smooth Interpolated Walking & Dust Particles:** Characters glide smoothly across the clearing with walk-bobbing and dust puffs instead of teleporting.
- **2-Second Interactive Fishing Ripple:** Casting at the river drops a bobber into animated pixel water; tapping when the golden ripple flashes lands a **Golden Catch** (`+2 fish`, splash particles, chime) while never punishing a missed tap.
- **Particle System:** Rising hearth embers, cooking steam, burnt-stew smoke bursts, harvest sparkles, Cold Hearth rain streaks, and rotting-stash stink clouds.
- **Pixel-Art Clearing Props & Real 16×16 Outfit Rendering:** Campfires (tiered Lv.1–3 with animated flames), berry bushes (visible berries + golden biochar rim), upgradable shelter lodges, moored dugout canoes, and carved petroglyph stones are rendered as crisp pixel art—and painted 16×16 `OUTFIT_PATTERN` textures now composite directly onto chibi tunics both in the clearing and in 4-panel comics!
- **Optional PNG Atlas Loader (`web_client/atlas_loader.js`):** Automatically detects optional `assets/glyphs_64.png`, `assets/chibi_bodies.png`, and `assets/chibi_face_mixer.png` and falls back cleanly to the procedural Hi-Bit 2D renderer.

## 3. Progressive Cold Hearth Onboarding & Cleaner 390px HUD
- **De-Cluttered Top Bar:** Trimmed to 4 clean pills (`🌕 Sing`, `👁 Trance`, `🏕️ Camp`, `📸 Comic`) + compact clickable **Player Seat** badge. Tapping the **Season/Day pill** advances a cycle directly.
- **Guided 3-Tap Cold Hearth Mode:** Optional wordless rainy-dusk riverbank start showing only the cold hearth, timber pile, and shivering Lina (`< 🔥 🙏 >`)—teaching pinning, crafting, and Social Storage in 3 taps with a 1-tap **Skip to Full Camp** option.
