/**
 * Hi-Bit 2D Chibi Renderer, 4-Part Modular Face Mixer, 16x16 Outfit Weave Overlay,
 * Pixel-Art Clearing Props, and optional Pixelorama PNG atlas slicing (Milestone 4).
 * Every atlas path silently falls back to the procedural renderer when a sheet is absent.
 */
import { getAtlasSlice, drawAtlasSlice } from "./atlas_loader.js";

const ACTOR_PALETTES = {
  mira: { hair: "#8b3f23", tunic: "#c4944e", accent: "#6eb567" },
  kael: { hair: "#5a3d2b", tunic: "#6d7863", accent: "#c8a355" },
  zor:  { hair: "#c75828", tunic: "#8c4a2b", accent: "#f2d28b" },
  lina: { hair: "#544034", tunic: "#608c68", accent: "#e5989b" },
};

const OUTFIT_COLORS = {
  woven_tunic: "#d94f56",
  dyed_cloak: "#5ea85b",
  ceremonial_sash: "#d88a3d",
  fur_parka: "#efe6d5",
};

export const PAD_PALETTE = [
  "transparent", "#1c130d", "#f4efe1", "#d94f56",
  "#d88a3d", "#5ea85b", "#57e2c2", "#8b5fbf",
];

/**
 * Composite a 16x16 OUTFIT_PATTERN onto a tunic rect (sprite-space pixel coords).
 * Used for both procedural bodies and PNG body atlas cells so weave alignment matches
 * the declared pivot/tunic metadata in atlas_manifest.json.
 */
export function drawOutfitWeave(ctx, scale, outfitPixels, rect, bobPx = 0) {
  if (!Array.isArray(outfitPixels) || outfitPixels.length !== 256) return false;
  const cellW = (rect.w * scale) / 8;
  const cellH = (rect.h * scale) / 8;
  for (let gy = 0; gy < 8; gy++) {
    for (let gx = 0; gx < 8; gx++) {
      const ci = outfitPixels[(gy * 2) * 16 + (gx * 2)];
      if (ci > 0 && PAD_PALETTE[ci]) {
        ctx.fillStyle = PAD_PALETTE[ci];
        ctx.fillRect(
          rect.x * scale + gx * cellW,
          rect.y * scale + bobPx + gy * cellH,
          Math.ceil(cellW),
          Math.ceil(cellH)
        );
      }
    }
  }
  return true;
}

/**
 * Composite the 4-layer chibi_face_mixer atlas. All-or-nothing: if any layer slice is
 * missing, returns false so drawChibiHead() renders the full procedural face instead.
 */
export function drawChibiFaceAtlas(ctx, x, y, scale, faceSpec, anchor = null) {
  const probe = getAtlasSlice("chibi_face_mixer", 0);
  if (!probe) return false;
  const meta = probe.meta || {};
  const layers = meta.layers || { eye: 0, brow: 1, mouth: 2, accent: 3 };
  const cols = Math.max(1, Number(meta.cols || 1));
  const cellW = Number(meta.cell_w || 32);
  const cellH = Number(meta.cell_h || 32);
  const face = faceSpec || {};
  const slices = [];
  for (const [layer, row] of Object.entries(layers)) {
    const raw = Number(face[layer] || 0);
    const value = Math.max(0, Math.min(cols - 1, Number.isFinite(raw) ? raw : 0));
    const slice = getAtlasSlice("chibi_face_mixer", Number(row) * cols + value);
    if (!slice) return false;
    slices.push(slice);
  }
  const pivotX = Number(meta.pivot_x ?? cellW / 2);
  const pivotY = Number(meta.pivot_y ?? cellH / 2);
  const anchorX = anchor ? Number(anchor.x ?? pivotX) : pivotX;
  const anchorY = anchor ? Number(anchor.y ?? pivotY) : pivotY;
  const dx = Math.round(x) - anchorX * scale;
  const dy = Math.round(y) - anchorY * scale;
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  slices.forEach((slice) => {
    ctx.drawImage(
      slice.image,
      slice.sx, slice.sy, slice.sw, slice.sh,
      dx, dy, cellW * scale, cellH * scale
    );
  });
  ctx.restore();
  return true;
}

export function drawChibiHead(ctx, x, y, scale, actorId, faceSpec) {
  const pal = ACTOR_PALETTES[actorId] || ACTOR_PALETTES.mira;
  const { eye = 0, brow = 0, mouth = 0, accent = 0 } = faceSpec || {};
  if (drawChibiFaceAtlas(ctx, x, y, scale, { eye, brow, mouth, accent })) return;
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y));
  ctx.scale(scale, scale);

  // Dark outline halo for crisp 16-bit silhouette readability
  ctx.fillStyle = "#170e0a";
  ctx.fillRect(-11, -12, 22, 20);

  ctx.fillStyle = pal.hair;
  ctx.fillRect(-10, -11, 20, 18);
  ctx.fillStyle = "#f4c9a3";
  ctx.fillRect(-8, -7, 16, 13);
  ctx.fillStyle = pal.hair;
  ctx.fillRect(-9, -10, 18, 4);
  ctx.fillRect(-9, -6, 2, 4);
  ctx.fillRect(7, -6, 2, 4);

  if (actorId === "mira") {
    ctx.fillStyle = "#f7f3e3";
    ctx.fillRect(-11, -12, 3, 4);
    ctx.fillStyle = pal.accent;
    ctx.fillRect(-12, -9, 3, 2);
  }
  if (accent === 2) {
    ctx.fillStyle = "rgba(235, 110, 115, 0.75)";
    ctx.fillRect(-7, 0, 3, 2); ctx.fillRect(4, 0, 3, 2);
  }

  ctx.fillStyle = "#26160f";
  if (eye === 1) { ctx.fillRect(-6, -2, 3, 1); ctx.fillRect(3, -2, 3, 1); }
  else if (eye === 2) {
    ctx.fillRect(-6, -3, 3, 3); ctx.fillRect(3, -3, 3, 3);
    ctx.fillStyle = "#8ce4ff"; ctx.fillRect(-6, -1, 2, 2); ctx.fillRect(4, -1, 2, 2);
  } else if (eye === 3) { ctx.fillRect(-6, -1, 3, 1); ctx.fillRect(3, -1, 3, 1); }
  else if (eye === 4) {
    ctx.fillStyle = "#ffffff"; ctx.fillRect(-6, -2, 4, 2); ctx.fillRect(2, -2, 4, 2);
    ctx.fillStyle = "#26160f"; ctx.fillRect(-4, -2, 2, 2); ctx.fillRect(4, -2, 2, 2);
  } else if (eye === 5) {
    ctx.fillStyle = "#ffffff"; ctx.fillRect(-7, -3, 5, 4); ctx.fillRect(2, -3, 5, 4);
    ctx.fillStyle = "#26160f"; ctx.fillRect(-5, -2, 1, 2); ctx.fillRect(4, -2, 1, 2);
  } else {
    ctx.fillRect(-5, -3, 2, 3); ctx.fillRect(3, -3, 2, 3);
    ctx.fillStyle = "#fff"; ctx.fillRect(-5, -3, 1, 1); ctx.fillRect(3, -3, 1, 1);
  }

  ctx.fillStyle = "#3d2214";
  if (brow === 1) { ctx.fillRect(-6, -4, 3, 1); ctx.fillRect(3, -4, 3, 1); }
  else if (brow === 2 || brow === 5) {
    ctx.fillRect(-6, -5, 2, 1); ctx.fillRect(-4, -4, 2, 1);
    ctx.fillRect(4, -5, 2, 1); ctx.fillRect(2, -4, 2, 1);
  } else if (brow === 3) { ctx.fillRect(-6, -4, 3, 1); ctx.fillRect(3, -5, 3, 1); }
  else if (brow === 4) { ctx.fillRect(-6, -5, 3, 1); ctx.fillRect(3, -4, 3, 1); }
  else { ctx.fillRect(-6, -5, 3, 1); ctx.fillRect(3, -5, 3, 1); }

  ctx.fillStyle = "#5c2a1e";
  if (mouth === 1) { ctx.fillStyle = "#b84444"; ctx.fillRect(-3, 2, 6, 3); }
  else if (mouth === 2) { ctx.fillRect(-2, 3, 4, 1); }
  else if (mouth === 3) { ctx.fillRect(-3, 3, 2, 1); ctx.fillRect(-1, 2, 2, 1); ctx.fillRect(1, 3, 2, 1); }
  else if (mouth === 4) { ctx.fillRect(-2, 2, 4, 2); }
  else if (mouth === 5) { ctx.fillStyle = "#ffffff"; ctx.fillRect(-3, 2, 6, 2); }
  else { ctx.fillRect(-2, 2, 4, 1); }

  if (accent === 1) { ctx.fillStyle = "#7ad7ff"; ctx.fillRect(6, -5, 2, 4); }
  else if (accent === 3) { ctx.fillStyle = "#ffe066"; ctx.fillRect(9, -8, 2, 2); }
  else if (accent === 4) { ctx.fillStyle = "#e84a4a"; ctx.fillRect(5, -7, 3, 3); }
  else if (accent === 5) { ctx.fillStyle = "#ffe066"; ctx.fillRect(-8, -13, 3, 2); ctx.fillRect(5, -13, 3, 2); }
  else if (accent === 6) { ctx.fillStyle = "#c8e6d5"; ctx.fillRect(8, -11, 3, 1); ctx.fillRect(9, -10, 1, 1); ctx.fillRect(8, -9, 3, 1); }
  ctx.restore();
}

/**
 * Draws chibi sprite with optional custom 16x16 outfit pixel pattern composited onto the tunic!
 */
export function drawChibiSprite(ctx, x, y, scale, actorId, faceSpec, bobPx = 0, wornOutfitId = null, outfitPixels = null, poseId = "IDLE") {
  const pal = ACTOR_PALETTES[actorId] || ACTOR_PALETTES.mira;
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y));

  // Ground shadow (identical anchor for procedural & PNG atlas sprites)
  ctx.fillStyle = "rgba(0,0,0,0.38)";
  ctx.beginPath();
  ctx.ellipse(0, 14 * scale, 9 * scale, 3.5 * scale, 0, 0, Math.PI * 2);
  ctx.fill();

  // Optional chibi_bodies.png slice (foot pivot lands on sprite origin)
  let bodyFromAtlas = false;
  let bodyMeta = null;
  const poseKey = String(poseId || "IDLE").toUpperCase();
  const bodyKey = getAtlasSlice("chibi_bodies", poseKey)
    ? poseKey
    : (getAtlasSlice("chibi_bodies", "IDLE") ? "IDLE" : null);
  if (bodyKey) {
    const probe = getAtlasSlice("chibi_bodies", bodyKey);
    const meta = (probe && probe.meta) || {};
    const cellW = Number(meta.cell_w || 48);
    const cellH = Number(meta.cell_h || 56);
    const pivotX = Number(meta.pivot_x ?? cellW / 2);
    const pivotY = Number(meta.pivot_y ?? cellH - 4);
    if (drawAtlasSlice(
      ctx, "chibi_bodies", bodyKey,
      -pivotX * scale, -pivotY * scale + bobPx, cellW * scale, cellH * scale
    )) {
      bodyFromAtlas = true;
      bodyMeta = { ...meta, cellW, cellH, pivotX, pivotY };
    }
  }

  if (!bodyFromAtlas) {
    // Procedural body outline + tunic base
    ctx.fillStyle = "#170e0a";
    ctx.fillRect(-7 * scale, 1 * scale, 14 * scale, 11 * scale);
    ctx.fillStyle = (wornOutfitId && OUTFIT_COLORS[wornOutfitId]) || pal.tunic;
    ctx.fillRect(-6 * scale, 2 * scale, 12 * scale, 9 * scale);
  }

  // ALWAYS composite the real 16x16 OUTFIT_PATTERN weave onto the tunic overlay.
  // In atlas mode, the manifest tunic rect is converted from cell space into
  // sprite-origin space by subtracting pivot_x / pivot_y.
  let tunicRect = { x: -6, y: 2, w: 12, h: 9 };
  let weaveBob = 0;
  if (bodyFromAtlas && bodyMeta && bodyMeta.tunic && typeof bodyMeta.tunic === "object") {
    const t = bodyMeta.tunic;
    tunicRect = {
      x: Number(t.x ?? 0) - bodyMeta.pivotX,
      y: Number(t.y ?? 0) - bodyMeta.pivotY,
      w: Number(t.w ?? bodyMeta.cellW),
      h: Number(t.h ?? bodyMeta.cellH),
    };
    weaveBob = bobPx;
  }
  if (!drawOutfitWeave(ctx, scale, outfitPixels, tunicRect, weaveBob)) {
    if (!bodyFromAtlas) {
      if (wornOutfitId === "ceremonial_sash") {
        ctx.fillStyle = "#ffe066";
        ctx.fillRect(-5 * scale, 3 * scale, 10 * scale, 2 * scale);
      }
      if (wornOutfitId === "fur_parka") {
        ctx.fillStyle = "#fff8eb";
        ctx.fillRect(-6 * scale, 2 * scale, 12 * scale, 2.5 * scale);
      }
    }
  }

  if (!bodyFromAtlas) {
    // Boots
    ctx.fillStyle = "#4d2f1c";
    ctx.fillRect(-5 * scale, 11 * scale, 4 * scale, 3 * scale);
    ctx.fillRect(1 * scale, 11 * scale, 4 * scale, 3 * scale);
  }

  if (bodyFromAtlas && bodyMeta && bodyMeta.head_anchor && typeof bodyMeta.head_anchor === "object") {
    const h = bodyMeta.head_anchor;
    const headX = (Number(h.x ?? bodyMeta.cellW / 2) - bodyMeta.pivotX) * scale;
    const headY = (Number(h.y ?? 18) - bodyMeta.pivotY) * scale + bobPx;
    drawChibiHead(ctx, headX, headY, scale, actorId, faceSpec);
  } else {
    drawChibiHead(ctx, 0, -5 * scale + bobPx, scale, actorId, faceSpec);
  }
  ctx.restore();
}

/**
 * Crisp Hi-Bit 2D Procedural Pixel Art for Clearing Props (replaces mixed OS emojis on canvas).
 */
export function drawPixelProp(ctx, pid, prop, cx, cy, ts, fullMoonActive = false, coldHearthUnlit = false) {
  ctx.save();
  ctx.translate(Math.round(cx), Math.round(cy));

  // Optional props.png slice (pivot lands on the prop anchor point)
  const propSlice = getAtlasSlice("props", pid);
  if (propSlice) {
    const meta = propSlice.meta || {};
    const cellW = Number(meta.cell_w || 32);
    const cellH = Number(meta.cell_h || 32);
    const pivotX = Number(meta.pivot_x ?? cellW / 2);
    const pivotY = Number(meta.pivot_y ?? cellH - 4);
    if (drawAtlasSlice(ctx, "props", pid, -pivotX, -pivotY, cellW, cellH)) {
      ctx.restore();
      return;
    }
  }

  if (pid === "campfire") {
    // Stone hearth ring (more ornate at Lv 2-3)
    ctx.fillStyle = prop.level >= 2 ? "#8f948e" : "#676c66";
    ctx.beginPath(); ctx.ellipse(0, 5, 14 + prop.level * 2, 7 + prop.level, 0, 0, Math.PI * 2); ctx.fill();
    // Crossed logs
    ctx.fillStyle = "#5c361e";
    ctx.fillRect(-9, 2, 18, 4);
    ctx.fillRect(-6, 5, 12, 3);
    if (!coldHearthUnlit) {
      const flick = Math.sin(ts / 95) * 2;
      const fScale = fullMoonActive ? 1.45 : (0.9 + prop.level * 0.2);
      // Radial cozy ember glow
      ctx.fillStyle = fullMoonActive ? "rgba(255, 190, 95, 0.24)" : "rgba(255, 148, 56, 0.16)";
      ctx.beginPath(); ctx.arc(0, 0, 26 * fScale, 0, Math.PI * 2); ctx.fill();
      // Multi-layer pixel flames
      ctx.fillStyle = "#e85d2a";
      ctx.fillRect(-6 * fScale, -10 * fScale + flick * 0.5, 12 * fScale, 13 * fScale);
      ctx.fillStyle = "#f5a631";
      ctx.fillRect(-4 * fScale, -8 * fScale - flick * 0.4, 8 * fScale, 10 * fScale);
      ctx.fillStyle = "#fff1a8";
      ctx.fillRect(-2 * fScale, -4 * fScale, 4 * fScale, 6 * fScale);
    }
    ctx.restore();
    return;
  }

  if (pid === "berry_bush" || pid === "herb_patch") {
    // Soil bed (golden border if biochar enriched)
    ctx.fillStyle = prop.enriched ? "#3d2e1b" : "#4a3827";
    ctx.fillRect(-13, 2, 26, 9);
    if (prop.enriched) {
      ctx.strokeStyle = "#ffe066"; ctx.lineWidth = 1.5;
      ctx.strokeRect(-13, 2, 26, 9);
    }
    // Leafy canopy
    ctx.fillStyle = pid === "berry_bush" ? "#2d6a3e" : "#458b52";
    ctx.fillRect(-11, -8, 22, 12);
    ctx.fillStyle = pid === "berry_bush" ? "#3f8c51" : "#67b86d";
    ctx.fillRect(-8, -10, 16, 8);
    // Visible berries / herb blooms matching charges
    const dotCol = pid === "berry_bush" ? "#e84a5f" : "#d8f59d";
    const coords = [[-6, -5], [2, -7], [6, -2], [-2, -1]];
    ctx.fillStyle = dotCol;
    for (let i = 0; i < Math.min(prop.charges, coords.length); i++) {
      ctx.fillRect(coords[i][0], coords[i][1], 3, 3);
    }
    ctx.restore();
    return;
  }

  if (pid === "tent") {
    const lv = prop.level || 1;
    // Upgradeable Tribal Shelter (Lv.1 hide lean-to -> Lv.2 timber teepee -> Lv.3 Elder Lodge)
    ctx.fillStyle = "#2b1a10";
    ctx.beginPath(); ctx.moveTo(0, -16 - lv * 2); ctx.lineTo(15 + lv * 2, 10); ctx.lineTo(-15 - lv * 2, 10); ctx.closePath(); ctx.fill();
    ctx.fillStyle = lv === 1 ? "#b89668" : (lv === 2 ? "#c78b4a" : "#d9b25f");
    ctx.beginPath(); ctx.moveTo(0, -14 - lv * 2); ctx.lineTo(13 + lv * 2, 9); ctx.lineTo(-13 - lv * 2, 9); ctx.closePath(); ctx.fill();
    ctx.fillStyle = "#22140d";
    ctx.fillRect(-4, 0, 8, 9);
    if (lv >= 2) {
      ctx.fillStyle = "#d94f56";
      ctx.fillRect(-8, -3, 16, 2);
    }
    ctx.restore();
    return;
  }

  if (pid === "woodpile") {
    ctx.fillStyle = "#6e4226";
    ctx.fillRect(-11, 2, 22, 5);
    ctx.fillRect(-9, -3, 18, 5);
    ctx.fillStyle = "#9c6844";
    ctx.fillRect(-11, 3, 3, 3); ctx.fillRect(-3, 3, 3, 3); ctx.fillRect(5, 3, 3, 3);
    ctx.fillRect(-8, -2, 3, 3); ctx.fillRect(2, -2, 3, 3);
    ctx.restore();
    return;
  }

  if (pid === "clay_bank") {
    ctx.fillStyle = "#a6633c";
    ctx.fillRect(-12, -3, 24, 11);
    ctx.fillStyle = "#c97f51";
    ctx.fillRect(-9, -6, 18, 6);
    ctx.restore();
    return;
  }

  if (pid === "canoe_dock") {
    // Wooden pier + bobbing dugout canoe
    ctx.fillStyle = "#6e492c";
    ctx.fillRect(-14, -4, 16, 6);
    const bob = Math.sin(ts / 420) * 1.5;
    ctx.fillStyle = "#8a522a";
    ctx.fillRect(-4, 3 + bob, 20, 6);
    ctx.fillStyle = "#522e15";
    ctx.fillRect(-1, 4 + bob, 14, 3);
    ctx.restore();
    return;
  }

  if (pid === "petroglyph_stone") {
    ctx.fillStyle = "#5e6664";
    ctx.fillRect(-10, -13, 20, 22);
    ctx.fillStyle = "#7a8582";
    ctx.fillRect(-8, -11, 16, 18);
    // Glowing carved spiral rune
    ctx.fillStyle = "#57e2c2";
    ctx.fillRect(-4, -7, 8, 2);
    ctx.fillRect(-4, -5, 2, 6);
    ctx.fillRect(2, -5, 2, 4);
    ctx.fillRect(-2, -1, 6, 2);
    ctx.restore();
    return;
  }

  if (pid === "forest_trail") {
    ctx.fillStyle = "#2b4d31";
    ctx.fillRect(-12, -8, 24, 16);
    // Pawprints
    ctx.fillStyle = "#d9c298";
    ctx.fillRect(-5, -2, 3, 3); ctx.fillRect(2, 1, 3, 3);
    if (prop.trap_armed) {
      ctx.strokeStyle = "#57e2c2"; ctx.lineWidth = 1.5;
      ctx.strokeRect(-9, -6, 18, 12);
    }
    ctx.restore();
    return;
  }

  if (pid === "stream") {
    // Animated water shimmer ripples
    const shift = Math.floor((ts / 220) % 6);
    ctx.fillStyle = "#8ce4ff";
    ctx.fillRect(-8, -4 + shift, 10, 2);
    ctx.fillRect(-2, 4 - shift, 10, 2);
    ctx.restore();
    return;
  }

  ctx.font = "18px sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(prop.emoji || "📍", 0, 6);
  ctx.restore();
}

/**
 * Draw a base lexicon glyph (IDs 0..63) from optional glyphs_64.png.
 * Returns false when the sheet/slice is absent so callers keep the emoji fallback.
 * Custom 16x16 memes (slots 64..127) always stay on drawCustomMeme().
 */
export function drawGlyphIcon(ctx, glyphIdOrKey, x, y, size) {
  if (glyphIdOrKey === null || glyphIdOrKey === undefined) return false;
  const key = typeof glyphIdOrKey === "number" ? glyphIdOrKey : String(glyphIdOrKey);
  return drawAtlasSlice(ctx, "glyphs_64", key, x, y, size, size);
}

/**
 * Draw a crisp 16x16 player-painted meme sticker (atlas slots 64..127) at any size.
 */
export function drawCustomMeme(ctx, x, y, size, pixels) {
  if (!Array.isArray(pixels) || pixels.length !== 256) return;
  const cell = size / 16;
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  for (let i = 0; i < 256; i++) {
    const ci = pixels[i];
    if (!ci || !PAD_PALETTE[ci]) continue;
    ctx.fillStyle = PAD_PALETTE[ci];
    const gx = x + (i % 16) * cell;
    const gy = y + Math.floor(i / 16) * cell;
    ctx.fillRect(Math.floor(gx), Math.floor(gy), Math.max(1, Math.ceil(cell)), Math.max(1, Math.ceil(cell)));
  }
  ctx.restore();
}

export const SPEECH_VESSELS = {
  AURA_SKIN: { label: "Parchment Cloud", fill: "#f4efe1", stroke: "#d9b25f", ink: "#17241d" },
  DASHED_SHELL: { label: "Braided Teal Capsule", fill: "#12352f", stroke: "#57e2c2", ink: "#e8fff8" },
  ROOT_BARRIER: { label: "Carved Stone Tablet", fill: "#4b5350", stroke: "#cfd8d4", ink: "#f4efe1" },
  OSMOTIC_VEIL: { label: "Frosted Lavender Veil", fill: "rgba(206, 190, 255, 0.34)", stroke: "#b78cff", ink: "#f4efe1" },
  SANCTUARY_SHELL: { label: "Starry Gold Frame", fill: "rgba(27, 32, 72, 0.92)", stroke: "#ffe985", ink: "#fff6c7" },
};

/**
 * Draw one of the 5 morphing speech vessels with inline 16x16 meme stickers.
 */
export function drawSpeechVessel(ctx, cx, cy, w, h, membraneKind, emojis = "", memePixels = [], ts = 0, glyphTokens = null) {
  const style = SPEECH_VESSELS[membraneKind] || SPEECH_VESSELS.AURA_SKIN;
  const x = cx - w / 2;
  const y = cy - h / 2;
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ctx.lineWidth = 2;
  ctx.fillStyle = style.fill;
  ctx.strokeStyle = style.stroke;
  if (membraneKind === "AURA_SKIN") {
    // Parchment Cloud
    ctx.beginPath();
    ctx.moveTo(x + 14, y + h);
    ctx.quadraticCurveTo(x + 22, y + h, x + 24, y + h - 6);
    ctx.quadraticCurveTo(x + 6, y + h - 2, x + 2, y + h * 0.62);
    ctx.quadraticCurveTo(x - 2, y + h * 0.3, x + 9, y + h * 0.18);
    ctx.quadraticCurveTo(x + w * 0.3, y - 3, x + w * 0.5, y + 1);
    ctx.quadraticCurveTo(x + w * 0.7, y - 3, x + w - 8, y + h * 0.2);
    ctx.quadraticCurveTo(x + w + 2, y + h * 0.5, x + w - 8, y + h * 0.8);
    ctx.quadraticCurveTo(x + w - 20, y + h, x + w - 34, y + h - 2);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  } else if (membraneKind === "DASHED_SHELL") {
    // Braided Teal Capsule
    const r = h / 2;
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.arc(x + w - r, y + r, r, -Math.PI / 2, Math.PI / 2);
    ctx.lineTo(x + r, y + h);
    ctx.arc(x + r, y + r, r, Math.PI / 2, Math.PI * 1.5);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x + 8, y + h / 2);
    ctx.lineTo(x + w - 8, y + h / 2);
    ctx.stroke();
    ctx.setLineDash([]);
  } else if (membraneKind === "ROOT_BARRIER") {
    // Carved Stone Tablet
    const cut = 6;
    ctx.beginPath();
    ctx.moveTo(x + cut, y);
    ctx.lineTo(x + w - cut, y);
    ctx.lineTo(x + w, y + cut);
    ctx.lineTo(x + w, y + h - cut);
    ctx.lineTo(x + w - cut, y + h);
    ctx.lineTo(x + cut, y + h);
    ctx.lineTo(x, y + h - cut);
    ctx.lineTo(x, y + cut);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
    ctx.strokeStyle = "rgba(255, 255, 255, 0.18)";
    ctx.lineWidth = 1;
    ctx.strokeRect(x + cut, y + 4, w - cut * 2, h - 8);
  } else if (membraneKind === "OSMOTIC_VEIL") {
    // Frosted Lavender Veil
    const r = 10;
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.quadraticCurveTo(x + w * 0.5, y - 4, x + w - r, y);
    ctx.quadraticCurveTo(x + w, y + h / 2, x + w - r, y + h);
    ctx.quadraticCurveTo(x + w * 0.5, y + h + 4, x + r, y + h);
    ctx.quadraticCurveTo(x, y + h / 2, x + r, y);
    ctx.closePath();
    ctx.fill();
    ctx.setLineDash([2, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
  } else {
    // Starry Gold Frame
    ctx.beginPath();
    ctx.rect(x, y, w, h);
    ctx.fill();
    ctx.stroke();
    ctx.strokeStyle = "rgba(255, 233, 133, 0.45)";
    ctx.lineWidth = 1;
    ctx.strokeRect(x + 3, y + 3, w - 6, h - 6);
    const tw = 0.5 + 0.5 * Math.sin(ts / 260);
    ctx.fillStyle = `rgba(255, 246, 199, ${0.35 + 0.55 * tw})`;
    ctx.fillRect(x + 6, y + 5, 2, 2);
    ctx.fillRect(x + w - 9, y + 6, 2, 2);
    ctx.fillRect(x + w - 12, y + h - 9, 2, 2);
    ctx.fillRect(x + 9, y + h - 8, 2, 2);
  }

  const memes = Array.isArray(memePixels)
    ? memePixels.filter((p) => Array.isArray(p) && p.length === 256)
    : [];
  const memeSize = Math.max(12, Math.min(h - 10, 26));
  let memeTotal = 0;
  let textCx = cx;
  if (memes.length) {
    memeTotal = memes.length * (memeSize + 3);
    let mx = x + w - memeTotal - 4;
    memes.forEach((pixels) => {
      ctx.fillStyle = "rgba(15, 32, 24, 0.55)";
      ctx.fillRect(mx - 1, cy - memeSize / 2 - 1, memeSize + 2, memeSize + 2);
      drawCustomMeme(ctx, mx, cy - memeSize / 2, memeSize, pixels);
      mx += memeSize + 3;
    });
    textCx = cx - memeTotal / 2;
  }

  // Optional glyphs_64.png slice path for base lexicon glyphs (0..63).
  // Custom memes stay on the 16x16 pixel path above.
  let renderEmojis = emojis;
  const tokens = Array.isArray(glyphTokens)
    ? glyphTokens.filter((t) => t !== null && t !== undefined)
    : [];
  if (tokens.length && tokens.every((t) => getAtlasSlice("glyphs_64", t))) {
    const gsize = Math.max(12, Math.min(h - 8, 22));
    const gap = 3;
    const totalG = tokens.length * gsize + (tokens.length - 1) * gap;
    const available = w - 16 - memeTotal;
    if (totalG <= available) {
      const gxStart = memes.length ? (x + 8) : (cx - totalG / 2);
      tokens.forEach((t, i) => {
        drawAtlasSlice(ctx, "glyphs_64", t, gxStart + i * (gsize + gap), cy - gsize / 2, gsize, gsize);
      });
      renderEmojis = "";
      if (memes.length) textCx = cx;
    }
  }

  if (renderEmojis) {
    ctx.fillStyle = style.ink;
    ctx.font = `${Math.max(12, Math.floor(h * 0.46))}px sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(renderEmojis, textCx, cy + 1);
    ctx.textBaseline = "alphabetic";
  }
  ctx.restore();
}

export const PET_STANCE_STYLES = {
  CALM: { body: "#b9935a", accent: "#f4efe1", ear: 0.0, tail: 0.5 },
  CURIOUS: { body: "#c9a063", accent: "#ffe985", ear: 1.0, tail: 0.8 },
  PLAYFUL: { body: "#d9b25f", accent: "#57e2c2", ear: 1.2, tail: 1.4 },
  ALERT: { body: "#b9935a", accent: "#e4665c", ear: 1.6, tail: 0.25 },
  TRANCE: { body: "#8f7fc9", accent: "#b78cff", ear: 1.1, tail: 1.0 },
};

/**
 * Draw the camp pet / guide sprite with stance, gaze pointer and omen threads.
 */
export function drawCampPet(ctx, x, y, ts, petState, gazePos = null, spiritSight = false) {
  const state = petState || {};
  const stance = PET_STANCE_STYLES[state.stance] || PET_STANCE_STYLES.CALM;
  const arousal = Math.max(0, Math.min(1, Number(state.arousal || 0)));
  ctx.save();
  ctx.imageSmoothingEnabled = false;

  ctx.fillStyle = "rgba(0, 0, 0, 0.35)";
  ctx.beginPath();
  ctx.ellipse(Math.round(x), Math.round(y + 12), 11, 4, 0, 0, Math.PI * 2);
  ctx.fill();

  if (spiritSight && gazePos) {
    ctx.strokeStyle = "rgba(183, 140, 255, 0.5)";
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 4]);
    ctx.beginPath();
    ctx.moveTo(Math.round(x), Math.round(y));
    ctx.lineTo(Math.round(gazePos.x), Math.round(gazePos.y));
    ctx.stroke();
    ctx.setLineDash([]);
  }

  const wob = Math.sin(ts / (420 - arousal * 220));
  // Tail (stance-dependent flick)
  const tailSwing = wob * 6 * stance.tail;
  ctx.fillStyle = stance.body;
  ctx.beginPath();
  ctx.moveTo(x + 7, y + 2);
  ctx.quadraticCurveTo(x + 17 + tailSwing, y - 4, x + 19 + tailSwing, y - 12 - arousal * 4);
  ctx.quadraticCurveTo(x + 12, y - 6, x + 5, y - 2);
  ctx.fill();

  // Body + belly
  ctx.fillStyle = stance.body;
  ctx.fillRect(Math.round(x - 8), Math.round(y - 2), 16, 11);
  ctx.fillStyle = "#f4c9a3";
  ctx.fillRect(Math.round(x - 5), Math.round(y + 2), 10, 6);

  // Head + stance-driven ears
  ctx.fillStyle = stance.body;
  ctx.fillRect(Math.round(x - 7), Math.round(y - 12), 14, 11);
  const earH = 3 + stance.ear * 2 + arousal * 2;
  ctx.fillRect(Math.round(x - 7), Math.round(y - 12 - earH), 4, Math.ceil(earH));
  ctx.fillRect(Math.round(x + 3), Math.round(y - 12 - earH), 4, Math.ceil(earH));

  // Eyes track gaze target
  const eyeDx = gazePos ? Math.max(-2, Math.min(2, (gazePos.x - x) / 40)) : 0;
  const eyeDy = gazePos ? Math.max(-1.5, Math.min(1.5, (gazePos.y - y) / 40)) : 0;
  ctx.fillStyle = "#1c130d";
  ctx.fillRect(Math.round(x - 4 + eyeDx), Math.round(y - 8 + eyeDy), 2, 2);
  ctx.fillRect(Math.round(x + 2 + eyeDx), Math.round(y - 8 + eyeDy), 2, 2);

  // Accent collar + trance wing tips
  ctx.fillStyle = stance.accent;
  ctx.fillRect(Math.round(x - 6), Math.round(y + 1), 12, 2);
  if (state.stance === "TRANCE") {
    ctx.fillRect(Math.round(x - 10), Math.round(y - 4), 3, 6);
    ctx.fillRect(Math.round(x + 7), Math.round(y - 4), 3, 6);
  }
  ctx.restore();
}

/**
 * Canvas-space anchors for direct-touch chibi hitboxes (head / torso / speech vessel).
 */
export function getChibiHitAnchors(ax, ay, scale = 1.35) {
  return {
    head: { x: ax, y: ay - 5 * scale, r: 12 * scale },
    torso: { x: ax, y: ay + 5 * scale, r: 10 * scale },
    vessel: { x: ax, y: ay - 52, r: 16 },
  };
}
