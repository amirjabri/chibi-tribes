/**
 * Procedural Hi-Bit 2D Chibi Renderer, 4-Part Modular Face Mixer,
 * Real 16x16 Custom Outfit Pattern Compositing, & Pixel-Art Clearing Props (v7).
 */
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

export function drawChibiHead(ctx, x, y, scale, actorId, faceSpec) {
  const pal = ACTOR_PALETTES[actorId] || ACTOR_PALETTES.mira;
  const { eye = 0, brow = 0, mouth = 0, accent = 0 } = faceSpec || {};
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
export function drawChibiSprite(ctx, x, y, scale, actorId, faceSpec, bobPx = 0, wornOutfitId = null, outfitPixels = null) {
  const pal = ACTOR_PALETTES[actorId] || ACTOR_PALETTES.mira;
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y));

  // Ground shadow
  ctx.fillStyle = "rgba(0,0,0,0.38)";
  ctx.beginPath();
  ctx.ellipse(0, 14 * scale, 9 * scale, 3.5 * scale, 0, 0, Math.PI * 2);
  ctx.fill();

  // Body outline + tunic base
  ctx.fillStyle = "#170e0a";
  ctx.fillRect(-7 * scale, 1 * scale, 14 * scale, 11 * scale);
  ctx.fillStyle = (wornOutfitId && OUTFIT_COLORS[wornOutfitId]) || pal.tunic;
  ctx.fillRect(-6 * scale, 2 * scale, 12 * scale, 9 * scale);

  // Composite real player-painted 16x16 OUTFIT_PATTERN onto tunic (downsampled 2x2 -> 6x4 weave)
  if (Array.isArray(outfitPixels) && outfitPixels.length === 256) {
    const cellW = (12 * scale) / 8;
    const cellH = (9 * scale) / 8;
    for (let gy = 0; gy < 8; gy++) {
      for (let gx = 0; gx < 8; gx++) {
        const ci = outfitPixels[(gy * 2) * 16 + (gx * 2)];
        if (ci > 0 && PAD_PALETTE[ci]) {
          ctx.fillStyle = PAD_PALETTE[ci];
          ctx.fillRect(-6 * scale + gx * cellW, 2 * scale + gy * cellH, Math.ceil(cellW), Math.ceil(cellH));
        }
      }
    }
  } else {
    if (wornOutfitId === "ceremonial_sash") {
      ctx.fillStyle = "#ffe066";
      ctx.fillRect(-5 * scale, 3 * scale, 10 * scale, 2 * scale);
    }
    if (wornOutfitId === "fur_parka") {
      ctx.fillStyle = "#fff8eb";
      ctx.fillRect(-6 * scale, 2 * scale, 12 * scale, 2.5 * scale);
    }
  }

  // Boots
  ctx.fillStyle = "#4d2f1c";
  ctx.fillRect(-5 * scale, 11 * scale, 4 * scale, 3 * scale);
  ctx.fillRect(1 * scale, 11 * scale, 4 * scale, 3 * scale);

  drawChibiHead(ctx, 0, -5 * scale + bobPx, scale, actorId, faceSpec);
  ctx.restore();
}

/**
 * Crisp Hi-Bit 2D Procedural Pixel Art for Clearing Props (replaces mixed OS emojis on canvas).
 */
export function drawPixelProp(ctx, pid, prop, cx, cy, ts, fullMoonActive = false, coldHearthUnlit = false) {
  ctx.save();
  ctx.translate(Math.round(cx), Math.round(cy));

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
export function drawSpeechVessel(ctx, cx, cy, w, h, membraneKind, emojis = "", memePixels = [], ts = 0) {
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
  let textCx = cx;
  if (memes.length) {
    const total = memes.length * (memeSize + 3);
    let mx = x + w - total - 4;
    memes.forEach((pixels) => {
      ctx.fillStyle = "rgba(15, 32, 24, 0.55)";
      ctx.fillRect(mx - 1, cy - memeSize / 2 - 1, memeSize + 2, memeSize + 2);
      drawCustomMeme(ctx, mx, cy - memeSize / 2, memeSize, pixels);
      mx += memeSize + 3;
    });
    textCx = cx - total / 2;
  }
  if (emojis) {
    ctx.fillStyle = style.ink;
    ctx.font = `${Math.max(12, Math.floor(h * 0.46))}px sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(emojis, textCx, cy + 1);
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
