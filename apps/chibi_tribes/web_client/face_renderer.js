/**
 * Procedural Hi-Bit 2D Chibi Renderer & 4-Part Modular Face Mixer.
 * Composites: BASE HEAD -> BLUSH -> EYES -> BROWS -> MOUTH -> ACCENTS.
 * Ready to swap in PNG sprite sheets from assets/atlas_manifest.json in Milestone 3.
 */
const ACTOR_PALETTES = {
  mira: { hair: "#8b3f23", tunic: "#c4944e", accent: "#6eb567" },
  kael: { hair: "#5a3d2b", tunic: "#6d7863", accent: "#c8a355" },
  zor:  { hair: "#c75828", tunic: "#8c4a2b", accent: "#f2d28b" },
  lina: { hair: "#544034", tunic: "#608c68", accent: "#e5989b" },
};

export function drawChibiHead(ctx, x, y, scale, actorId, faceSpec) {
  const pal = ACTOR_PALETTES[actorId] || ACTOR_PALETTES.mira;
  const { eye = 0, brow = 0, mouth = 0, accent = 0 } = faceSpec || {};
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y));
  ctx.scale(scale, scale);

  // Hair back
  ctx.fillStyle = pal.hair;
  ctx.fillRect(-10, -11, 20, 18);
  // Face base
  ctx.fillStyle = "#f4c9a3";
  ctx.fillRect(-8, -7, 16, 13);
  // Bangs
  ctx.fillStyle = pal.hair;
  ctx.fillRect(-9, -10, 18, 4);
  ctx.fillRect(-9, -6, 2, 4);
  ctx.fillRect(7, -6, 2, 4);
  // Feather/leaf for Mira
  if (actorId === "mira") {
    ctx.fillStyle = "#f7f3e3";
    ctx.fillRect(-11, -12, 3, 4);
    ctx.fillStyle = pal.accent;
    ctx.fillRect(-12, -9, 3, 2);
  }

  // Accent: Blush (under eyes)
  if (accent === 2) {
    ctx.fillStyle = "rgba(235, 110, 115, 0.7)";
    ctx.fillRect(-7, 0, 3, 2);
    ctx.fillRect(4, 0, 3, 2);
  }

  // Eyes (0..5)
  ctx.fillStyle = "#26160f";
  if (eye === 1) { // Happy ^ ^
    ctx.fillRect(-6, -2, 3, 1); ctx.fillRect(3, -2, 3, 1);
  } else if (eye === 2) { // Teary
    ctx.fillRect(-6, -3, 3, 3); ctx.fillRect(3, -3, 3, 3);
    ctx.fillStyle = "#8ce4ff";
    ctx.fillRect(-6, -1, 2, 2); ctx.fillRect(4, -1, 2, 2);
  } else if (eye === 3) { // Sleep
    ctx.fillRect(-6, -1, 3, 1); ctx.fillRect(3, -1, 3, 1);
  } else if (eye === 4) { // Tired / Side-eye
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(-6, -2, 4, 2); ctx.fillRect(2, -2, 4, 2);
    ctx.fillStyle = "#26160f";
    ctx.fillRect(-4, -2, 2, 2); ctx.fillRect(4, -2, 2, 2);
  } else if (eye === 5) { // Shock
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(-7, -3, 5, 4); ctx.fillRect(2, -3, 5, 4);
    ctx.fillStyle = "#26160f";
    ctx.fillRect(-5, -2, 1, 2); ctx.fillRect(4, -2, 1, 2);
  } else { // Normal
    ctx.fillRect(-5, -3, 2, 3); ctx.fillRect(3, -3, 2, 3);
    ctx.fillStyle = "#fff";
    ctx.fillRect(-5, -3, 1, 1); ctx.fillRect(3, -3, 1, 1);
  }

  // Brows (0..5)
  ctx.fillStyle = "#3d2214";
  if (brow === 1) { // Worried
    ctx.fillRect(-6, -4, 3, 1); ctx.fillRect(3, -4, 3, 1);
  } else if (brow === 2 || brow === 5) { // Angry / Fierce V
    ctx.fillRect(-6, -5, 2, 1); ctx.fillRect(-4, -4, 2, 1);
    ctx.fillRect(4, -5, 2, 1); ctx.fillRect(2, -4, 2, 1);
  } else if (brow === 3) { // Skeptical
    ctx.fillRect(-6, -4, 3, 1); ctx.fillRect(3, -5, 3, 1);
  } else if (brow === 4) { // Smug
    ctx.fillRect(-6, -5, 3, 1); ctx.fillRect(3, -4, 3, 1);
  } else {
    ctx.fillRect(-6, -5, 3, 1); ctx.fillRect(3, -5, 3, 1);
  }

  // Mouth (0..5)
  ctx.fillStyle = "#5c2a1e";
  if (mouth === 1) { // Grin
    ctx.fillStyle = "#b84444";
    ctx.fillRect(-3, 2, 6, 3);
  } else if (mouth === 2) { // Frown
    ctx.fillRect(-2, 3, 4, 1);
  } else if (mouth === 3) { // Weary wavy
    ctx.fillRect(-3, 3, 2, 1); ctx.fillRect(-1, 2, 2, 1); ctx.fillRect(1, 3, 2, 1);
  } else if (mouth === 4) { // Puffed
    ctx.fillRect(-2, 2, 4, 2);
  } else if (mouth === 5) { // Grit
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(-3, 2, 6, 2);
  } else { // Smile
    ctx.fillRect(-2, 2, 4, 1);
  }

  // Top Accents (Sweat, Sparkle, Vein, Dizzy, Zzz)
  if (accent === 1) {
    ctx.fillStyle = "#7ad7ff";
    ctx.fillRect(6, -5, 2, 4);
  } else if (accent === 3) {
    ctx.fillStyle = "#ffe066";
    ctx.fillRect(9, -8, 2, 2);
  } else if (accent === 4) {
    ctx.fillStyle = "#e84a4a";
    ctx.fillRect(5, -7, 3, 3);
  } else if (accent === 5) {
    ctx.fillStyle = "#ffe066";
    ctx.fillRect(-8, -13, 3, 2); ctx.fillRect(5, -13, 3, 2);
  } else if (accent === 6) {
    ctx.fillStyle = "#c8e6d5";
    ctx.fillRect(8, -11, 3, 1); ctx.fillRect(9, -10, 1, 1); ctx.fillRect(8, -9, 3, 1);
  }

  ctx.restore();
}

export function drawChibiSprite(ctx, x, y, scale, actorId, faceSpec, bobPx = 0) {
  const pal = ACTOR_PALETTES[actorId] || ACTOR_PALETTES.mira;
  ctx.save();
  ctx.translate(Math.round(x), Math.round(y));

  // Ground shadow
  ctx.fillStyle = "rgba(0,0,0,0.35)";
  ctx.beginPath();
  ctx.ellipse(0, 14 * scale, 9 * scale, 3.5 * scale, 0, 0, Math.PI * 2);
  ctx.fill();

  // Body tunic + boots
  ctx.fillStyle = pal.tunic;
  ctx.fillRect(-6 * scale, 2 * scale, 12 * scale, 9 * scale);
  ctx.fillStyle = "#4d2f1c";
  ctx.fillRect(-5 * scale, 11 * scale, 4 * scale, 3 * scale);
  ctx.fillRect(1 * scale, 11 * scale, 4 * scale, 3 * scale);

  // Modular head with 1px bob sync
  drawChibiHead(ctx, 0, -5 * scale + bobPx, scale, actorId, faceSpec);
  ctx.restore();
}
