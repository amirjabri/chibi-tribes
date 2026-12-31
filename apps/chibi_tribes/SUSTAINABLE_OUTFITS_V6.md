# Chibi Tribes v6 — Custom Outfits, Natural Dyes & Sustainable Ecology

## 1. Custom Clothing & Outfit Bartering
- **16×16 Outfit Patterns (`kind = 'OUTFIT_PATTERN'`):** Paint tunic weaves, cloaks, and ceremonial sashes directly on the `🎨` Pixel Pad and stamp them onto crafted garments (`woven_tunic`, `dyed_cloak`, `ceremonial_sash`, `fur_parka`).
- **Nature-Bound Dye Palettes:** Color swatches tie to real resources (`biochar` charcoal, `clay` ochre, `berry` crimson, `herb` sage, `hide`/`pelt` warm cream).
- **Functional & Ritual Effects:**
  - `woven_tunic` (`fiber + berry`): Renewable, breathable (cools Summer thermal load).
  - `dyed_cloak` (`fiber + herb`): Renewable heirloom with high barter prestige.
  - `ceremonial_sash` (`fiber + clay`): Boosts Kuramoto phase-lock coupling in Full Moon Bonfire circles.
  - `fur_parka` (`pelt + hide`): Maximum Winter warmth shield and trade value, strictly bounded by wildlife population stock.
- **Circular Fashion (`MEND`):** Garments wear via `uses_left`; mending restores durability with 1 `fiber` or `herb`.

## 2. Logistic Wildlife Carrying Capacity (`herd_stock`)
Each domain in `ecology_relations` tracks `herd_stock` (0.0..1.0) and `collapse_cycles`:
- **Thriving (`0.60 – 1.00`):** Fast breeding regen, wildlife guides present, **STEWARD** grade garments earn trust/barter bonuses.
- **Strained (`0.25 – 0.59`):** Sparse tracks, **NORMAL** grade garments.
- **Collapsed (`< 0.25`):** Wildlife vanishes from the clearing, hunting/trapping yields zero, and garments made from strained/collapsed materials stamp **`POACHED`** (visible as a shadow mist in `👁 Trance` and drawing witness `SIDE_EYE` / `RED_FLAG` reactions during barter).
