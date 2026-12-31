/**
 * Optional Hi-Bit 2D PNG Sprite Atlas Loader (Milestone 3 ready).
 * Silently probes optional PNG sprite sheets declared in atlas_manifest.json.
 * If absent, returns null so the procedural Hi-Bit 2D pixel renderer runs seamlessly.
 */
export async function loadOptionalAtlases(atlasMap = {}) {
  const loaded = {};
  const entries = Object.entries(atlasMap);
  await Promise.all(
    entries.map(([key, url]) =>
      new Promise((resolve) => {
        const img = new Image();
        img.onload = () => { loaded[key] = img; resolve(); };
        img.onerror = () => { loaded[key] = null; resolve(); };
        img.src = url;
      })
    )
  );
  return loaded;
}
