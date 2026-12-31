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
