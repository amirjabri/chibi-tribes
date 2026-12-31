# Chibi Tribes v8 — Visual *Ikaro* Sequencer, Animated *Kené* Filigree & Hybrid Braiding

## 1. 16×16 Art as a Playable Visual *Ikaro*
Any 16×16 pattern painted on the `🎨` Natural Dye Pad (Slang, Maker's Mark, Outfit Pattern, or dedicated `IKARO_PATTERN`) doubles as a **16-step synesthetic musical score**:
- **Horizontal axis (`x = 0..15`):** 16 time steps sweeping across a 2-bar Full Moon Bonfire loop.
- **Vertical axis (`y = 0..15`):** Mapped bottom-to-top onto a pentatonic scale (`degree = (15 - y) % 8`).
- **Natural Dye Color -> Instrument Timbre (`synth.js`):**
  - `1` Charcoal (`biochar`) -> `🥁` Frame Drum
  - `2` Fur Cream (`hide`) -> `🎵` Throat Chant
  - `3` Berry Crimson (`berry`) -> `🪇` Seed Rattle
  - `4` Clay Ochre (`clay`) -> `🪘` Cedar Drone
  - `5` Moss Sage (`herb`) -> `🪈` Cedar Flute
  - `6` River Teal (`water`) -> `🎐` Shell Chimes
  - `7` Elder Plum (`berry`) -> `🎵` Throat Chant

## 2. Animated *Kené* Geometric Weave (`app.js`)
During **`🌕 Sing` (Full Moon Bonfire)** or **`👁 Trance` (Spirit-Sight)**, the active 16×16 *Ikaro* (or the player's worn custom outfit pattern) unfolds into a **4-fold symmetric glowing *kené* filigree** radiating around the campfire:
- Pulses in real time with the active playhead column (`x = step % 16`).
- Wobbles organically when Kuramoto order parameter $r$ is low, and crystallizes into tight luminous symmetry as $r 	o 0.85+$.

## 3. Hybrid Creole *Ikaro* Braiding & Cultural Lineage
- `custom_glyphs` tracks `origin_tribe_id` and `parent_hash` for every pattern.
- When a Full Moon Bonfire hits harmonic lock ($r \ge 0.85$), the engine braids the active *Ikaro* with the worn outfit / companion motif into a brand-new content-addressed **Hybrid Creole *Ikaro*** (`kind = 'IKARO_PATTERN'`) and carves it onto the **`🗿 Petroglyph Stone`**.
