/**
 * 1-Tap 4-Panel Pixel Comic PNG Generator (960x720) + Mobile Share Sheet hook (v3),
 * extended with scene-aware clearing snapshots (Milestone 2).
 */
import { drawChibiHead } from "./face_renderer.js";

export const SCENE_SNAPSHOT_SIZE = { width: 180, height: 135 };
const SCENE_CAPTION_H = 30;

export function renderFourPanelComic(beats, glyphLookup, headerStamp = "CHIBI TRIBES • CAMPFIRE CHRONICLE", sceneFrames = []) {
  const canvas = document.createElement("canvas");
  canvas.width = 960;
  canvas.height = 720;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;

  ctx.fillStyle = "#0e1f17";
  ctx.fillRect(0, 0, 960, 720);
  ctx.strokeStyle = "#d9b25f";
  ctx.lineWidth = 4;
  ctx.strokeRect(10, 10, 940, 700);

  ctx.fillStyle = "#d9b25f";
  ctx.font = "bold 22px monospace";
  ctx.fillText(headerStamp, 28, 44);

  const recent = beats.slice(-4);
  const scenePanels = Array.isArray(sceneFrames) ? sceneFrames.slice(-4) : [];
  const useScenes = scenePanels.length === 4 && scenePanels.every((f) => f && f.image);
  const panels = [
    [24, 64, 444, 290],
    [492, 64, 444, 290],
    [24, 374, 444, 290],
    [492, 374, 444, 290],
  ];

  const drawWaiting = (idx, px, py, ph) => {
    ctx.fillStyle = "#6c8577";
    ctx.font = "16px monospace";
    ctx.fillText(`PANEL ${idx + 1} — WAITING FOR DRAMA...`, px + 24, py + ph / 2);
  };

  const drawScenePanel = (snap, beat, idx, px, py, pw, ph) => {
    const viewW = pw - 8;
    const viewH = ph - SCENE_CAPTION_H - 6;
    const { width: sw, height: sh } = SCENE_SNAPSHOT_SIZE;
    const scale = Math.min(viewW / sw, viewH / sh);
    const dw = Math.floor(sw * scale);
    const dh = Math.floor(sh * scale);
    const dx = px + Math.floor((pw - dw) / 2);
    const dy = py + 3 + Math.floor((viewH - dh) / 2);
    ctx.save();
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#0b1a12";
    ctx.fillRect(px + 2, py + 2, pw - 4, ph - 4);
    try {
      ctx.drawImage(snap.image, dx, dy, dw, dh);
    } catch {
      ctx.restore();
      return false;
    }
    ctx.restore();

    const capY = py + ph - SCENE_CAPTION_H;
    ctx.fillStyle = "rgba(9, 19, 14, 0.94)";
    ctx.fillRect(px + 2, capY, pw - 4, SCENE_CAPTION_H - 2);
    ctx.strokeStyle = "#d9b25f";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(px + 2, capY);
    ctx.lineTo(px + pw - 2, capY);
    ctx.stroke();

    const speaker = (snap.speaker_id || beat?.speaker_id || "mira").toUpperCase();
    const tick = snap.tick ?? beat?.tick ?? idx + 1;
    const tag = snap.outcome_tag || snap.caption || beat?.outcome_tag || "BEAT";
    ctx.fillStyle = "#d9b25f";
    ctx.font = "bold 13px monospace";
    ctx.fillText(`#${tick} ${speaker} • ${tag}`.slice(0, 48), px + 10, capY + 12);
    const glyphSeq = snap.glyph_seq && snap.glyph_seq.length
      ? snap.glyph_seq
      : (beat?.glyph_seq || []);
    const emojis = glyphSeq.map((g) => glyphLookup[g] || g).join(" ");
    ctx.fillStyle = "#57e2c2";
    ctx.font = "bold 13px monospace";
    ctx.fillText((emojis || "✨").slice(0, 44), px + 10, capY + 25);
    return true;
  };

  const drawPortraitPanel = (beat, idx, px, py, pw, ph) => {
    ctx.fillStyle = "#d9b25f";
    ctx.font = "bold 15px monospace";
    ctx.fillText(`#${beat.tick || idx + 1}  ${(beat.speaker_id || "mira").toUpperCase()}`, px + 16, py + 26);

    drawChibiHead(ctx, px + 95, py + 150, 4.5, beat.speaker_id || "mira", beat.face_spec);

    const bx = px + 175, by = py + 76, bw = 246, bh = 115;
    ctx.fillStyle = "#f4efe1";
    ctx.fillRect(bx, by, bw, bh);
    ctx.strokeStyle = beat.membrane_kind === "ROOT_BARRIER" ? "#c94a3f" : "#244736";
    ctx.lineWidth = 4;
    if (beat.membrane_kind === "DASHED_SHELL") ctx.setLineDash([8, 6]);
    ctx.strokeRect(bx, by, bw, bh);
    ctx.setLineDash([]);

    const emojis = (beat.glyph_seq || []).map((g) => glyphLookup[g] || g).join(" ");
    ctx.fillStyle = "#17241d";
    ctx.font = "36px sans-serif";
    ctx.fillText(emojis || "✨", bx + 18, by + 70);

    ctx.fillStyle = "#57e2c2";
    ctx.font = "bold 14px monospace";
    ctx.fillText(beat.outcome_tag || "SPOKE", px + 16, py + ph - 18);
  };

  panels.forEach(([px, py, pw, ph], idx) => {
    ctx.fillStyle = "#173024";
    ctx.fillRect(px, py, pw, ph);
    ctx.strokeStyle = "#8a723d";
    ctx.lineWidth = 2;
    ctx.strokeRect(px, py, pw, ph);

    const beat = recent[idx];
    const snap = useScenes ? scenePanels[idx] : null;
    if (snap && drawScenePanel(snap, beat, idx, px, py, pw, ph)) return;
    if (!beat) {
      drawWaiting(idx, px, py, ph);
      return;
    }
    drawPortraitPanel(beat, idx, px, py, pw, ph);
  });

  ctx.fillStyle = "#a6b9ad";
  ctx.font = "14px monospace";
  ctx.fillText("GLYPHLANG v3 • LIVING TRIBAL SANDBOX • PLAY & REPLY AT CHIBITRIBES", 28, 696);
  return canvas;
}

export async function shareOrDownloadComic(canvas) {
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
  const file = new File([blob], "chibi_tribes_comic.png", { type: "image/png" });
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    try {
      await navigator.share({ title: "Chibi Tribes Chronicle", files: [file] });
      return "shared";
    } catch {
      // Fallback to download
    }
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "chibi_tribes_comic.png";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  return "downloaded";
}

// ---- Replayable #s= comic links (Milestone 5) ----
export const MAX_SHARE_BEATS = 4;
export const MAX_SHARE_TOKEN_LEN = 1024;
export const MAX_SHARE_JSON_LEN = 2048;
const SHARE_MEMBRANES = ["AURA_SKIN", "DASHED_SHELL", "ROOT_BARRIER", "OSMOTIC_VEIL", "SANCTUARY_SHELL"];
const SHARE_CODE_RX = /^[A-Z0-9_]{1,24}$/;
const SHARE_MEME_RX = /^usr_[0-9a-f]{6}$/;
const SHARE_SPEAKER_RX = /^[A-Za-z0-9_-]{1,24}$/;
const SHARE_OUTCOME_RX = /^[A-Z0-9_]{1,48}$/;

function clampShareInt(value, min, max, fallback = 0) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, Math.floor(n)));
}

function sanitizeShareGlyph(tok) {
  if (typeof tok !== "string") return null;
  const trimmed = tok.trim();
  if (SHARE_MEME_RX.test(trimmed)) return trimmed;
  const code = trimmed.toUpperCase();
  return SHARE_CODE_RX.test(code) ? code : null;
}

function sanitizeShareBeat(beat, strict = false) {
  if (!beat || typeof beat !== "object") return null;
  const glyphRaw = Array.isArray(beat.glyph_seq) ? beat.glyph_seq : [];
  const glyphSeq = [];
  glyphRaw.slice(0, 4).forEach((tok) => {
    const code = sanitizeShareGlyph(tok);
    if (code && !glyphSeq.includes(code)) glyphSeq.push(code);
  });
  if (!glyphSeq.length) {
    if (strict) return null;
    glyphSeq.push("WORLD_PIN");
  }
  const speakerRaw = typeof beat.speaker_id === "string" ? beat.speaker_id.trim() : "";
  const speaker = SHARE_SPEAKER_RX.test(speakerRaw) ? speakerRaw : "mira";
  const outcomeRaw = typeof beat.outcome_tag === "string" ? beat.outcome_tag.trim().toUpperCase() : "";
  const outcome = SHARE_OUTCOME_RX.test(outcomeRaw) ? outcomeRaw : "SPOKE";
  const membrane = SHARE_MEMBRANES.includes(beat.membrane_kind) ? beat.membrane_kind : "AURA_SKIN";
  const face = beat.face_spec && typeof beat.face_spec === "object" ? beat.face_spec : {};
  return {
    tick: clampShareInt(beat.tick, 0, 1000000000, 0),
    speaker_id: speaker,
    glyph_seq: glyphSeq,
    outcome_tag: outcome,
    membrane_kind: membrane,
    face_spec: {
      eye: clampShareInt(face.eye, 0, 5, 0),
      brow: clampShareInt(face.brow, 0, 5, 0),
      mouth: clampShareInt(face.mouth, 0, 5, 0),
      accent: clampShareInt(face.accent, 0, 6, 0),
    },
  };
}

/**
 * Pack the last 4 beats into a compact URL-safe base64 token for `#s=...` links.
 * Returns "" when there is nothing to share or encoding fails.
 */
export function packComicShareHash(beats) {
  const list = (Array.isArray(beats) ? beats : [])
    .slice(-MAX_SHARE_BEATS)
    .map((b) => sanitizeShareBeat(b, false))
    .filter(Boolean);
  if (!list.length) return "";
  const compact = {
    v: 1,
    b: list.map((beat) => ({
      t: beat.tick,
      s: beat.speaker_id,
      g: beat.glyph_seq,
      o: beat.outcome_tag,
      m: beat.membrane_kind,
      f: [
        beat.face_spec.eye,
        beat.face_spec.brow,
        beat.face_spec.mouth,
        beat.face_spec.accent,
      ],
    })),
  };
  try {
    const json = JSON.stringify(compact);
    if (json.length > MAX_SHARE_JSON_LEN) return "";
    let b64 = btoa(json).split("+").join("-").split("/").join("_");
    while (b64.endsWith("=")) b64 = b64.slice(0, -1);
    return b64.length <= MAX_SHARE_TOKEN_LEN ? b64 : "";
  } catch {
    return "";
  }
}

/**
 * Decode and strictly validate a `#s=...` replay hash (or raw token).
 * Returns `{ version: 1, beats: [...] }` or null; never throws, never evals.
 */
export function unpackComicShareHash(hashStr) {
  if (typeof hashStr !== "string") return null;
  let token = hashStr.trim();
  if (token.startsWith("#")) token = token.slice(1);
  if (token.startsWith("s=")) token = token.slice(2);
  if (!token || token.length > MAX_SHARE_TOKEN_LEN) return null;
  if (!/^[A-Za-z0-9_-]+$/.test(token)) return null;
  try {
    let padded = token.replace(/-/g, "+").replace(/_/g, "/");
    while (padded.length % 4 !== 0) padded += "=";
    const json = atob(padded);
    if (json.length > MAX_SHARE_JSON_LEN) return null;
    const data = JSON.parse(json);
    if (!data || typeof data !== "object" || data.v !== 1 || !Array.isArray(data.b)) return null;
    if (data.b.length < 1 || data.b.length > MAX_SHARE_BEATS) return null;
    const beats = [];
    for (const raw of data.b) {
      if (!raw || typeof raw !== "object" || !Array.isArray(raw.g)) return null;
      const faceArr = Array.isArray(raw.f) ? raw.f : [];
      const beat = sanitizeShareBeat({
        tick: raw.t,
        speaker_id: raw.s,
        glyph_seq: raw.g,
        outcome_tag: raw.o,
        membrane_kind: raw.m,
        face_spec: {
          eye: faceArr[0],
          brow: faceArr[1],
          mouth: faceArr[2],
          accent: faceArr[3],
        },
      }, true);
      if (!beat) return null;
      beats.push(beat);
    }
    return { version: 1, beats };
  } catch {
    return null;
  }
}
