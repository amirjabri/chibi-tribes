/**
 * Optional Hi-Bit 2D PNG Sprite Atlas Loader (Milestone 4).
 * Non-blocking probes: missing sheets stay null so every renderer silently falls back
 * to the procedural Hi-Bit 2D pixel art. Slice metadata lives in atlas_manifest.json
 * under ``atlas_slices`` (cell size, grid, pivots, row/index maps).
 */
const atlasSlices = {};
const atlasImages = {};
const atlasProbing = new Set();

function normalizeUrl(entry) {
  if (typeof entry === "string") return entry;
  if (entry && typeof entry === "object") {
    return entry.sheet_path || entry.url || entry.path || null;
  }
  return null;
}

export async function loadOptionalAtlases(atlasMap = {}, sliceMeta = {}) {
  if (sliceMeta && typeof sliceMeta === "object") {
    Object.entries(sliceMeta).forEach(([name, meta]) => {
      if (meta && typeof meta === "object") atlasSlices[name] = { ...meta };
    });
  }
  if (typeof Image === "undefined") return atlasImages;
  Object.entries(atlasMap || {}).forEach(([name, entry]) => {
    const url = normalizeUrl(entry);
    if (!url) return;
    if (name in atlasImages || atlasProbing.has(name)) return;
    atlasProbing.add(name);
    const img = new Image();
    img.onload = () => {
      atlasImages[name] = img;
      atlasProbing.delete(name);
    };
    img.onerror = () => {
      atlasImages[name] = null;
      atlasProbing.delete(name);
    };
    img.src = url;
  });
  return atlasImages;
}

export function getAtlasStatus() {
  const status = {};
  Object.keys(atlasSlices).forEach((name) => {
    if (name in atlasImages) status[name] = atlasImages[name] ? "loaded" : "missing";
    else status[name] = atlasProbing.has(name) ? "probing" : "unloaded";
  });
  return status;
}

function resolveSliceCell(meta, keyOrIndex) {
  const cols = Math.max(1, Number(meta.cols || 1));
  const rows = Math.max(1, Number(meta.rows || 1));
  let row = null;
  let col = null;
  if (typeof keyOrIndex === "number" && Number.isFinite(keyOrIndex)) {
    const idx = Math.floor(keyOrIndex);
    if (idx < 0) return null;
    col = idx % cols;
    row = Math.floor(idx / cols);
  } else if (typeof keyOrIndex === "string") {
    const indexMap = meta.index_map || {};
    const rowsMap = meta.rows_map || {};
    if (Object.prototype.hasOwnProperty.call(indexMap, keyOrIndex)) {
      const idx = Number(indexMap[keyOrIndex]);
      if (!Number.isFinite(idx) || idx < 0) return null;
      col = idx % cols;
      row = Math.floor(idx / cols);
    } else if (Object.prototype.hasOwnProperty.call(rowsMap, keyOrIndex)) {
      const mapped = Number(rowsMap[keyOrIndex]);
      if (!Number.isFinite(mapped) || mapped < 0) return null;
      col = 0;
      row = mapped;
    } else if (/^\d+$/.test(keyOrIndex)) {
      const idx = parseInt(keyOrIndex, 10);
      col = idx % cols;
      row = Math.floor(idx / cols);
    } else {
      return null;
    }
  } else {
    return null;
  }
  if (row === null || col === null || row < 0 || row >= rows || col < 0 || col >= cols) {
    return null;
  }
  return { col, row };
}

export function getAtlasSlice(sheetName, keyOrIndex) {
  const meta = atlasSlices[sheetName];
  const image = atlasImages[sheetName];
  if (!meta || !image) return null;
  const cell = resolveSliceCell(meta, keyOrIndex);
  if (!cell) return null;
  const cellW = Math.max(1, Number(meta.cell_w || 16));
  const cellH = Math.max(1, Number(meta.cell_h || 16));
  const sx = cell.col * cellW;
  const sy = cell.row * cellH;
  if (Number(image.width) > 0 && (sx + cellW > image.width || sy + cellH > image.height)) {
    return null;
  }
  return { image, sx, sy, sw: cellW, sh: cellH, meta };
}

export function drawAtlasSlice(ctx, sheetName, keyOrIndex, dx, dy, dw, dh) {
  const slice = getAtlasSlice(sheetName, keyOrIndex);
  if (!slice || !ctx) return false;
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(slice.image, slice.sx, slice.sy, slice.sw, slice.sh, dx, dy, dw, dh);
  ctx.restore();
  return true;
}
