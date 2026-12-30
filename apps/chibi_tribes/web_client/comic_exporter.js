/**
 * 1-Tap 4-Panel Pixel Comic PNG Generator (960x720) + Mobile Share Sheet hook.
 */
import { drawChibiHead } from "./face_renderer.js";

export function renderFourPanelComic(beats, glyphLookup) {
  const canvas = document.createElement("canvas");
  canvas.width = 960;
  canvas.height = 720;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;

  // Frame background
  ctx.fillStyle = "#0e1f17";
  ctx.fillRect(0, 0, 960, 720);
  ctx.strokeStyle = "#d9b25f";
  ctx.lineWidth = 4;
  ctx.strokeRect(10, 10, 940, 700);

  // Title header
  ctx.fillStyle = "#d9b25f";
  ctx.font = "bold 24px monospace";
  ctx.fillText("CHIBI TRIBES • CAMPFIRE CHRONICLE", 28, 44);

  const recent = beats.slice(-4);
  const panels = [
    [24, 64, 444, 290],
    [492, 64, 444, 290],
    [24, 374, 444, 290],
    [492, 374, 444, 290],
  ];

  panels.forEach(([px, py, pw, ph], idx) => {
    ctx.fillStyle = "#173024";
    ctx.fillRect(px, py, pw, ph);
    ctx.strokeStyle = "#8a723d";
    ctx.lineWidth = 2;
    ctx.strokeRect(px, py, pw, ph);

    const beat = recent[idx];
    if (!beat) {
      ctx.fillStyle = "#6c8577";
      ctx.font = "16px monospace";
      ctx.fillText(`PANEL ${idx + 1} — WAITING FOR DRAMA...`, px + 24, py + ph / 2);
      return;
    }

    // Panel header
    ctx.fillStyle = "#d9b25f";
    ctx.font = "bold 15px monospace";
    ctx.fillText(`#${beat.tick || idx + 1}  ${(beat.speaker_id || "mira").toUpperCase()}`, px + 16, py + 26);

    // Big chibi portrait
    drawChibiHead(ctx, px + 95, py + 150, 4.5, beat.speaker_id || "mira", beat.face_spec);

    // Speech bubble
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

    // Outcome caption footer
    ctx.fillStyle = "#57e2c2";
    ctx.font = "bold 14px monospace";
    ctx.fillText(beat.outcome_tag || "SPOKE", px + 16, py + ph - 18);
  });

  ctx.fillStyle = "#a6b9ad";
  ctx.font = "14px monospace";
  ctx.fillText("GLYPHLANG 4-CHANNEL ARCHIVE • PLAY & REPLY AT CHIBITRIBES", 28, 696);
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
      // User dismissed or unsupported — fall through to download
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
