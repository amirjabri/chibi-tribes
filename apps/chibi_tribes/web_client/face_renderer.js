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
