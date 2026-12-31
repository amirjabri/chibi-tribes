# Chibi Tribes v9 — Cultural Shamanism, Multi-Shaman Norms & Autonomous NPC Utility

## 1. Cultural Ethos & Taboo Steering (`tribal_norms`)
Instead of assigning work queues, players act as **cultural shamans**—setting shared norms and taboos that autonomous NPCs absorb into their daily routines:
- **`FALLOW_WOODS` (`[ 🌙 ]` on `forest_trail`):** Kael shifts from hunting to guarding the woods trail (`[ 🐾 🌙 ]`) and `woods.herd_stock` recovers faster.
- **`FALLOW_RIVER` (`[ 🌙 ]` on `stream`):** Companions pause fishing and thank the river spirit.
- **`HEARTH_SHARING` (`(* 🔥 + 🐚 *)`):** Companions prioritize communal hearth warmth and Social Storage sharing.
- **`RENEWABLE_CRAFT`:** Companions favor plant-fiber tending and sustainable outfits.

## 2. Multi-Shaman & Shared Pool Attribution
Any connected seat (`mira`, `kael`, `lina`, `zor`) can set or lift a cultural norm (`set_by`), allowing larger tribes to split shamanic stewardship (e.g., Botany/Hearth vs. Woods/River vs. Moon Cantor) or invite a visiting shaman to guide recovery.

## 3. Autonomous NPC Utility Loop & Sacred Clown Hypocrisy Audit
- `run_ambient_heartbeat()` evaluates each NPC's real state (`vitality`, `thermal`, `ecology_relations`, active `tribal_norms`, and nearby `world_items`) instead of cycling static banter.
- **Zor's Sacred Clown Audit:** If a shaman sets `FALLOW_WOODS` and then breaks their own taboo by hunting or trapping, Zor immediately calls out the hypocrisy (`👀 🦊 🤡 🚩`) for an instant 4-panel comic moment.
