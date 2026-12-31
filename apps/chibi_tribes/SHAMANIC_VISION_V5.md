# Chibi Tribes v5 — Tribal Shamanic Sandbox & Full Moon Bonfire Ensemble

## 1. Core Identity (Why This Niche Is Unoccupied)
Chibi Tribes unites five elements rarely combined in one accessible mobile game:
1. **Spoken Visible Language (Not a Fixed Puzzle):** 64 canonical symbols + 5 membranes + 4-part modular chibi face mixer (`Eyes / Brows / Mouth / Accent`) + 16×16 player-drawn slang and Maker's Marks.
2. **Animistic Ecology & Animal Guides:** `hearth`, `river`, `soil`, and `woods` remember reciprocity (`GENEROUS`, `WARY`, `SILENT`). Roaming wildlife (`crow`, `otter`, `stag`, `fox`) reacts to chibi faces, leftovers, and fallow cycles.
3. **Spirit-Sight Trance & 3-Beat Ritual Healing:** `(* 🌙 + ✨ *)` shifts the clearing into bioluminescent Spirit-Sight, revealing golden Social Storage cords, violet `🌀` disharmony knots (`HUBRIS_BURNOUT`, `ECHO_GRIEF`, `TRICKSTER_TANGLE`), rotting locked hoards, and 3-glyph Dream Omens.
4. **Full Moon Bonfire Singing Circle & Playable Tribal Instruments:** Players and companions jam live around the bonfire on 6 distinct instruments—**Shaman Frame Drum (`🥁`)**, **Cedar Flute (`🪈`)**, **Seed Rattle (`🪇`)**, **Cedar Drone (`🪘`)**, **Shell Chimes (`🎐`)**, and **Chibi Throat Chant (`🎵`)**—driven by a lookahead Web Audio synthesizer and Kuramoto phase-lock ($r$).
5. **Social Storage Demurrage + Sacred Clown Comedy:** Fresh food spoils rapidly (except in Winter cold storage), making sharing the optimal survival strategy while keeping Zor's trickster pranks, Burnt Stew blunders, Hoarder Stink clouds, and Annual Winter Fool's Tribunals razor-sharp and 1-tap shareable as 4-panel pixel comics.

---

## 2. Full Moon Bonfire Ensemble — Instrument Design

| Instrument ID | Emoji | Acoustic Role (`synth.js`) | Default Player / Craftable | Ensemble Coupling Bonus |
| :--- | :--- | :--- | :--- | :--- |
| `hand_drum` | `🥁` | Warm low membrane thump + crisp rim tap (4-beat heartbeat) | Starter (`tribal_drum` upgrades resonance) | `+0.14` Kuramoto coupling |
| `bamboo_flute` | `🪈` | Breathy sine + gentle vibrato pentatonic melody | Lina plays / craft `cedar_flute` | `+0.12` coupling + emotional thaw |
| `gourd_rattle` | `🪇` | Filtered white-noise 16th-note shamanic shaker pulse | Zor plays / craft `gourd_rattle` | `+0.10` coupling + playful groove |
| `didgeridoo` | `🪘` | Modulated low sawtooth/triangle harmonic cedar drone | Kael plays / craft `cedar_drone` | `+0.15` coupling + thermal cooling |
| `bone_chimes` | `🎐` | Sparkling high bell harmonics swelling as $r 	o 1$ | Craft `shell_chimes` (`clay` + `fish`) | `+0.12` coupling + Dream Omen clarity |
| `throat_voice` | `🎵` | Formant-filtered chibi chant modulated by `face_spec` | Always available for everyone | `+0.10` coupling + conflict mending |

### How Ensemble Jamming Works
- Tapping **`🌕 Sing`** (or casting `(* 🌙 + 🎵 *)`) lights the **Full Moon Shamanic Bonfire** and opens the **Bonfire Instrument Pad** right above the Glyph Keyboard.
- A local lookahead beat scheduler (`audioCtx.currentTime`) runs a cozy 96 BPM 4-beat circle groove while Kael (`🪘`), Lina (`🪈`), and Zor (`🪇`) join in automatically on their beats.
- Switching Mira's instrument and tapping glyphs or rhythm pads plays real-time pentatonic notes/percussion, increases Kuramoto phase-lock ($r$), draws fireflies into a silver-gold spiral, and—at $r \ge 0.85$—locks a **Full Moon Bonfire Anthem**, heals `ECHO_GRIEF` knots, and carves the anthem onto the clearing's **Petroglyph Stone**.
- Dropping `🤡` or `⚡` fires Zor's comedic off-beat clunker (`SING_TRICKSTER_SYNCOPATION`), wobbling $r$ for an instant 4-panel comic moment.

---

## 3. Diegetic Living Clearing
- **Day $	o$ Dusk $	o$ Ember Night $	o$ Silver Moon** canvas lighting shifts naturally with ticks.
- **Tap-to-Walk** moves Mira smoothly toward tapped clearing coordinates, making Soft Grouping and stealth sightlines physical.
- **Ambient Heartbeat:** Companions gently wander and exchange unprompted 2-glyph banter every ~9 seconds (toggleable).
- **Petroglyph Stone (`petroglyph_stone`):** Physical carved stone in `HOME_HEARTH` archiving canonized Anthems, Winter Fool's Tribunal clan badges, and Maker's Marks.
- **Cold Hearth Opening:** Optional 3-tap guided intro (`POST /api/cold_hearth`) starting on a rainy dusk riverbank with an unlit fire, timber, and a shivering friend (`< 🔥 🙏 >`).
