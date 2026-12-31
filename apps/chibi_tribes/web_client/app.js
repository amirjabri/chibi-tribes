/**
 * Chibi Tribes v7 — Live 2-Phone Multiplayer, Tactile Micro-Play & Hi-Bit 2D Client.
 */
import { HttpSyncTransport } from "./transport.js";
import { loadOptionalAtlases } from "./atlas_loader.js";
import {
  playMembraneProsody,
  playMusicalSignal,
  playKeyTap,
  playInstrument,
  playSpiritSightDrone,
  previewIkaroPattern,
  startBonfireCircleLoop,
  stopBonfireCircleLoop,
} from "./synth.js";
import {
  drawChibiHead,
  drawChibiSprite,
  drawPixelProp,
  drawSpeechVessel,
  drawCustomMeme,
  drawCampPet,
  getChibiHitAnchors,
  PAD_PALETTE,
} from "./face_renderer.js";
import {
  renderFourPanelComic,
  shareOrDownloadComic,
  packComicShareHash,
  unpackComicShareHash,
  SCENE_SNAPSHOT_SIZE,
} from "./comic_exporter.js";

const transport = new HttpSyncTransport("");

const POSTURES = [
  { id: "OPEN", label: "Open", membrane: "AURA_SKIN", glyph: "🌤️", vessel: "Parchment Cloud" },
  { id: "TOGETHER", label: "Together", membrane: "DASHED_SHELL", glyph: "🤝", vessel: "Braided Teal Capsule" },
  { id: "BLOCK", label: "Block", membrane: "ROOT_BARRIER", glyph: "🪨", vessel: "Carved Stone Tablet" },
  { id: "SOFTEN", label: "Soften", membrane: "OSMOTIC_VEIL", glyph: "🌫️", vessel: "Frosted Lavender Veil" },
  { id: "TRANCE", label: "Trance", membrane: "SANCTUARY_SHELL", glyph: "✨", vessel: "Starry Gold Frame" },
];
const POSTURE_BY_ID = Object.fromEntries(POSTURES.map((p) => [p.id, p]));
const POSE_TO_MEMBRANE = Object.fromEntries(POSTURES.map((p) => [p.id, p.membrane]));
const GLYPH_ROLE_COLORS = { world: "#57e2c2", verbs: "#d9b25f", tactics: "#e4665c" };
const FLARE_HOLD_MS = 400;
const PET_POS = [0.40, 0.68];
const SCENE_CAPTURE_SURPRISE = 0.65;
const MAX_SCENE_SNAPSHOTS = 8;
const ECOLOGY_VEIN_COLORS = {
  GENEROUS: "#57e2c2",
  WARY: "#f0a943",
  SILENT: "#6e7378",
  COLLAPSED: "#6e7378",
};
const ECOLOGY_VEIN_ANCHORS = [
  { domain: "woods", x: 0.14, y: 0.84, tendrils: 6, spread: 1.0 },
  { domain: "woods", x: 0.24, y: 0.20, tendrils: 4, spread: 0.85 },
  { domain: "river", x: 0.82, y: 0.52, tendrils: 6, spread: 0.9 },
  { domain: "river", x: 0.80, y: 0.24, tendrils: 4, spread: 0.75 },
  { domain: "river", x: 0.80, y: 0.76, tendrils: 4, spread: 0.75 },
];
const SATCHEL_ICONS = {
  berry: "🍓", herb: "🌿", water: "💧", wood: "🪵", clay: "🧱",
  fish: "🐟", hide: "🦌", pelt: "🦊", meat: "🍖",
  berry_stew: "🥣", burnt_stew: "🍲🔥", smoked_fish: "🐟🔥",
  herbal_salve: "🩹", calm_tea: "🍵", biochar: "🪨",
  kula_vessel: "⚱️", tribal_drum: "🥁", dugout_canoe: "🛶",
  cedar_flute: "🪈", gourd_rattle: "🪇", shell_chimes: "🎐", cedar_drone: "🪘",
  spoiled_food: "☠", fiber: "🧵", woven_tunic: "👕", dyed_cloak: "🧥", ceremonial_sash: "🧣", fur_parka: "🥼",
};
const PROP_POS = {
  berry_bush:       [0.14, 0.34],
  herb_patch:       [0.72, 0.26],
  campfire:         [0.50, 0.54],
  stream:           [0.88, 0.52],
  woodpile:         [0.14, 0.62],
  clay_bank:        [0.74, 0.84],
  tent:             [0.24, 0.20],
  forest_trail:     [0.14, 0.84],
  canoe_dock:       [0.86, 0.78],
  petroglyph_stone: [0.50, 0.22],
};
const BIOME_BG = {
  HOME_HEARTH:   ["#22442e", "#3b4c32", "#3a89a8"],
  CLAY_ISLAND:   ["#294a3c", "#5e4c3a", "#2f7da3"],
  CEDAR_MARSH:   ["#1e3b34", "#32473b", "#2d6d82"],
  NEIGHBOR_CAMP: ["#2b3d4a", "#4b4536", "#357f9e"],
};
const LIGHTING_TINT = {
  DAWN: "rgba(255, 196, 130, 0.10)",
  NOON: "rgba(0, 0, 0, 0.0)",
  DUSK: "rgba(180, 82, 46, 0.16)",
  MOON: "rgba(22, 30, 68, 0.34)",
};
const SEASON_EMOJI = { SPRING: "🌱", SUMMER: "☀️", AUTUMN: "🍂", WINTER: "❄️" };

let manifest = null;
let optionalAtlases = {};
let glyphLookup = {};
let glyphIdLookup = {}; // base glyph code (0..63) -> manifest glyph id for glyphs_64.png
let instEmojiLookup = {};
let customPixelLookup = {}; // custom_id -> 256-int array
let simState = null;
let commEvents = [];
let mySeatId = localStorage.getItem("chibi_seat") || "mira";
let activeTab = "world";
let selectedPose = "OPEN";
let selectedMembrane = "AURA_SKIN";
let selectedFacePresetName = "Neutral";
let selectedTarget = null;
let selectedPin = null;
let selectedWorldItemId = null;
let selectedWildlifeId = null;
let selectedSatchelItems = [];
let composeGlyphs = [];
let composeStartMs = 0;
let backspaceCount = 0;
let currentFace = { eye: 0, brow: 0, mouth: 0, accent: 0 };
let liveBubbles = {};
let padPixels = new Array(256).fill(0);
let padColor = 3;
let beatPulseStep = 0;
let ambientEnabled = true;

// Smooth interpolated walking positions + tactile particles + 2-second fishing ripple state
const renderPos = {}; // actor_id -> { x, y }
const particles = []; // { x, y, vx, vy, color, size, life, maxLife }
let fishingMini = null; // { phase: 'waiting'|'bite', x, y, startedAt, biteAt, expiresAt }
let holdCharge = null; // { pointerId, startedAt, kind, x, y, timer }
let flareRipples = []; // { x, y, startedAt, membrane }
let radialPicker = null; // { kind, el }
let bubbleChips = {}; // actor_id -> { echo: {x,y,r}, remix: {x,y,r}, until }
let petHit = null; // { x, y, r } canvas-space hit circle for camp pet
let sceneSnapshots = []; // rolling 180x135 clearing scene frames for the 4-panel comic
let pendingSnapshots = []; // metadata queued in handlers, flushed after next rendered frame
let lastReplayHash = null; // guards #s= replay from re-triggering on hashchange

const clearingCanvas = document.getElementById("clearingCanvas");
const clearingCtx = clearingCanvas.getContext("2d");
const facePreviewCanvas = document.getElementById("facePreviewCanvas");
const facePreviewCtx = facePreviewCanvas.getContext("2d");

function spawnParticles(nx, ny, color, count = 8, spread = 0.015) {
  const w = clearingCanvas.width, h = clearingCanvas.height;
  for (let i = 0; i < count; i++) {
    particles.push({
      x: nx * w + (Math.random() - 0.5) * 10,
      y: ny * h + (Math.random() - 0.5) * 10,
      vx: (Math.random() - 0.5) * spread * w,
      vy: -0.4 - Math.random() * 1.1,
      color,
      size: 2 + Math.floor(Math.random() * 2),
      life: 24 + Math.floor(Math.random() * 18),
      maxLife: 42,
    });
  }
}

function setPosture(poseId, silent = false) {
  const posture = POSTURE_BY_ID[String(poseId || "").toUpperCase()];
  if (!posture) return;
  selectedPose = posture.id;
  selectedMembrane = posture.membrane;
  if (!silent) playMusicalSignal(selectedPose, currentFace, false);
}

function spawnFlareRipple(nx, ny, poseId) {
  const membrane = POSE_TO_MEMBRANE[poseId] || "AURA_SKIN";
  flareRipples.push({ x: nx, y: ny, startedAt: performance.now(), membrane });
  if (flareRipples.length > 6) flareRipples.shift();
  spawnParticles(nx, ny, membrane === "ROOT_BARRIER" ? "#e4665c" : "#ffe985", 12, 0.02);
}

function cancelHoldCharge() {
  if (!holdCharge) return;
  if (holdCharge.timer) window.clearTimeout(holdCharge.timer);
  if (holdCharge.el) holdCharge.el.classList.remove("charging");
  holdCharge = null;
}

function attachHoldToFlare(el, onTap, onFlare, tag = "key") {
  if (!el) return;
  el.addEventListener("contextmenu", (ev) => ev.preventDefault());
  el.addEventListener("pointerdown", (ev) => {
    if (ev.button && ev.button !== 0) return;
    ev.preventDefault();
    cancelHoldCharge();
    const charge = {
      pointerId: ev.pointerId,
      startedAt: performance.now(),
      kind: tag,
      x: ev.clientX,
      y: ev.clientY,
      el,
      fired: false,
      timer: null,
    };
    el.classList.add("charging");
    charge.timer = window.setTimeout(() => {
      if (holdCharge !== charge) return;
      charge.fired = true;
      el.classList.remove("charging");
      onFlare();
    }, FLARE_HOLD_MS);
    holdCharge = charge;
  });
  el.addEventListener("pointerup", (ev) => {
    if (!holdCharge || holdCharge.pointerId !== ev.pointerId) return;
    const charge = holdCharge;
    if (charge.timer) window.clearTimeout(charge.timer);
    charge.el?.classList.remove("charging");
    holdCharge = null;
    if (!charge.fired) onTap();
  });
  el.addEventListener("pointercancel", cancelHoldCharge);
  el.addEventListener("pointerleave", cancelHoldCharge);
}

function closeRadialPicker() {
  const host = document.getElementById("radialPicker");
  if (host) {
    host.innerHTML = "";
    host.style.display = "none";
  }
  radialPicker = null;
}

function openRadialPicker(kind, clientX, clientY) {
  const host = document.getElementById("radialPicker");
  if (!host) return;
  closeRadialPicker();
  const opts = kind === "face"
    ? manifest.face_presets.slice(0, 6).map((p) => ({
        label: p.name.slice(0, 6),
        title: p.name,
        active: p.name === selectedFacePresetName,
        run: () => {
          currentFace = { eye: p.eye, brow: p.brow, mouth: p.mouth, accent: p.accent };
          selectedFacePresetName = p.name;
          playMusicalSignal(selectedPose, currentFace, false);
          renderFaceBadge();
          renderKeyboardBody();
          setBanner(`Face tone: ${p.name}`);
        },
      }))
    : POSTURES.map((p) => ({
        label: p.glyph,
        title: `${p.label} (${p.vessel})`,
        active: p.id === selectedPose,
        run: () => {
          setPosture(p.id);
          setBanner(`${p.glyph} ${p.label} — ${p.vessel}`);
        },
      }));
  host.style.left = `${Math.round(clientX)}px`;
  host.style.top = `${Math.round(clientY)}px`;
  host.style.display = "block";
  const radius = 62;
  opts.forEach((opt, idx) => {
    const ang = -Math.PI / 2 + (idx * Math.PI * 2) / opts.length;
    const btn = document.createElement("button");
    btn.className = "radial-btn" + (opt.active ? " active" : "");
    btn.textContent = opt.label;
    if (opt.title) btn.title = opt.title;
    btn.style.left = `${Math.round(Math.cos(ang) * radius)}px`;
    btn.style.top = `${Math.round(Math.sin(ang) * radius)}px`;
    btn.addEventListener("pointerenter", () => btn.classList.add("hot"));
    btn.addEventListener("pointerleave", () => btn.classList.remove("hot"));
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      opt.run();
      closeRadialPicker();
      renderAll();
    });
    host.appendChild(btn);
  });
  host.onpointercancel = closeRadialPicker;
  host.oncontextmenu = (ev) => ev.preventDefault();
  radialPicker = { kind, el: host };
  window.setTimeout(() => {
    if (radialPicker && radialPicker.el === host) closeRadialPicker();
  }, 5000);
}

function echoBubble(actorId) {
  const b = liveBubbles[actorId];
  if (!b) return;
  composeGlyphs = [...(b.glyphSeq || [])];
  if (b.face) currentFace = { ...b.face };
  setPosture(b.pose || "OPEN", true);
  selectedTarget = actorId === mySeatId ? null : actorId;
  sendCurrentUtterance(true, Boolean(b.isFlare));
}

function remixBubble(actorId) {
  const b = liveBubbles[actorId];
  if (!b) return;
  composeGlyphs = [...(b.glyphSeq || [])];
  if (b.face) currentFace = { ...b.face };
  setPosture(b.pose || "OPEN", true);
  activeTab = "world";
  closeRadialPicker();
  renderAll();
  setBanner("Remix loaded into your speech vessel — tweak glyphs, face, or posture.");
}

async function tapCampPetCue() {
  try {
    const res = await transport.emitPetCue({ actor_id: mySeatId });
    simState = res.state;
    if (res.suggested_root) composeGlyphs = [res.suggested_root];
    if (res.suggested_pose) setPosture(res.suggested_pose, true);
    const me = renderPos[mySeatId] || simState.actors[mySeatId];
    spawnParticles(me.x, me.y, "#b78cff", 7);
    setBanner(`🐾 Camp pet points to ${res.pet_state.gaze_target} — pulled ${res.suggested_root} + ${res.suggested_pose}!`);
    renderAll();
  } catch {
    setBanner("🐾 The camp pet tilts its ears, listening.");
  }
}

function drawBubbleChip(ctx, x, y, glyph, color) {
  ctx.save();
  ctx.fillStyle = "rgba(15, 32, 24, 0.92)";
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.arc(x, y, 10, 0, Math.PI * 2);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.font = "bold 11px sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(glyph, x, y + 1);
  ctx.textBaseline = "alphabetic";
  ctx.restore();
}

function pushMeme(customId) {
  if (!composeStartMs) composeStartMs = performance.now();
  if (composeGlyphs.length >= 4) composeGlyphs.shift();
  composeGlyphs.push(customId);
  playMusicalSignal(selectedPose, currentFace, false);
  renderComposeBar();
}

function isDramaticBeat(meta) {
  if (!meta) return false;
  const tag = String(meta.outcome_tag || meta.caption || "").toUpperCase();
  const surprise = Number(meta.jepa_surprise || 0);
  const anthemLock = tag.includes("BONFIRE_ANTHEM") || tag.includes("FULL_MOON_BONFIRE_ANTHEM");
  const ritualHeal = tag.startsWith("RITUAL_HEALED") || tag.includes("_HEALED_");
  return surprise >= SCENE_CAPTURE_SURPRISE || anthemLock || ritualHeal;
}

function queueSceneSnapshot(meta) {
  if (!meta) return;
  const tick = Number(meta.tick || 0);
  const speakerId = meta.speaker_id || mySeatId;
  const outcome = meta.outcome_tag || meta.caption || "BEAT";
  const key = `${tick}|${speakerId}|${outcome}`;
  if (pendingSnapshots.some((p) => p.key === key)) return;
  if (sceneSnapshots.some((s) => s.key === key)) return;
  pendingSnapshots.push({
    key,
    tick,
    speaker_id: speakerId,
    outcome_tag: outcome,
    caption: meta.caption || outcome,
    glyph_seq: Array.isArray(meta.glyph_seq) ? [...meta.glyph_seq] : [],
  });
}

function maybeQueueSceneSnapshot(res, speakerId, glyphSeq = []) {
  if (!res) return;
  const pick = (beat, fallbackSpeaker, fallbackGlyphs) => ({
    tick: beat.tick ?? res.tick ?? simState?.tick ?? 0,
    speaker_id: beat.speaker_id || fallbackSpeaker || mySeatId,
    outcome_tag: beat.outcome_tag || beat.caption || "BEAT",
    glyph_seq: [...(beat.glyph_seq || fallbackGlyphs || [])],
    jepa_surprise: Number(beat.jepa_surprise || res.jepa_surprise || 0),
  });
  if (isDramaticBeat(res)) {
    queueSceneSnapshot(pick(res, speakerId, glyphSeq));
    return;
  }
  const replies = Array.isArray(res.npc_replies) ? res.npc_replies : [];
  for (const rep of replies) {
    if (isDramaticBeat(rep)) {
      queueSceneSnapshot(pick(rep, rep.speaker_id || speakerId, rep.glyph_seq || glyphSeq));
    }
  }
}

function flushPendingSnapshots() {
  if (!pendingSnapshots.length || !simState) return;
  const { width: sw, height: sh } = SCENE_SNAPSHOT_SIZE;
  const seenThisPass = new Set();
  while (pendingSnapshots.length) {
    const meta = pendingSnapshots.shift();
    if (seenThisPass.has(meta.key)) continue;
    if (sceneSnapshots.some((s) => s.key === meta.key)) continue;
    seenThisPass.add(meta.key);
    try {
      const snap = document.createElement("canvas");
      snap.width = sw;
      snap.height = sh;
      const sctx = snap.getContext("2d");
      sctx.imageSmoothingEnabled = false;
      sctx.drawImage(clearingCanvas, 0, 0, sw, sh);
      sceneSnapshots.push({ ...meta, image: snap, capturedAt: performance.now() });
    } catch {
      // Same-origin clearingCanvas cannot taint; skip the frame safely if it ever does.
    }
  }
  if (sceneSnapshots.length > MAX_SCENE_SNAPSHOTS) {
    sceneSnapshots = sceneSnapshots.slice(-MAX_SCENE_SNAPSHOTS);
  }
}

function hexToRgba(hex, alpha) {
  const clean = String(hex || "#6e7378").replace("#", "");
  const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean;
  const num = parseInt(full, 16) || 0;
  const r = (num >> 16) & 255;
  const g = (num >> 8) & 255;
  const b = num & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function drawEcologyRootVeins(ctx, w, h, ts, ecologyRelations) {
  const ecology = ecologyRelations || {};
  const cx = w * 0.5;
  const cy = h * 0.54;
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ECOLOGY_VEIN_ANCHORS.forEach((anchor, aIdx) => {
    const rel = ecology[anchor.domain] || {};
    const mood = rel.mood || "GENEROUS";
    const col = ECOLOGY_VEIN_COLORS[mood] || ECOLOGY_VEIN_COLORS.SILENT;
    const vigor = Math.max(0.35, Math.min(1.25, 0.55 + 0.45 * Number(rel.herd_stock ?? 0.75)));
    const dim = mood === "COLLAPSED" || mood === "SILENT";
    const ax = anchor.x * w;
    const ay = anchor.y * h;
    for (let i = 0; i < anchor.tendrils; i++) {
      const frac = (i + 0.5) / anchor.tendrils;
      const targetAng = Math.atan2(cy - ay, cx - ax) + (frac - 0.5) * 1.15 * anchor.spread;
      const reach = (0.18 + frac * 0.16) * Math.max(w, h) * vigor;
      const ex = ax + Math.cos(targetAng) * reach;
      const ey = ay + Math.sin(targetAng) * reach;
      const midAng = targetAng + Math.sin(ts / 1100 + aIdx * 1.3 + i) * 0.22;
      const c1x = ax + Math.cos(midAng) * reach * 0.5;
      const c1y = ay + Math.sin(midAng) * reach * 0.5;
      const branchAng = midAng + (i % 2 === 0 ? 0.55 : -0.55);
      const bx = c1x + Math.cos(branchAng) * reach * 0.28;
      const by = c1y + Math.sin(branchAng) * reach * 0.28;
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.quadraticCurveTo(c1x, c1y, ex, ey);
      ctx.moveTo(c1x, c1y);
      ctx.quadraticCurveTo((c1x + bx) / 2, (c1y + by) / 2, bx, by);
      if (dim) {
        ctx.setLineDash([3, 5]);
        ctx.strokeStyle = hexToRgba(col, 0.45);
        ctx.lineWidth = 1.4;
        ctx.stroke();
      } else {
        ctx.setLineDash([]);
        ctx.strokeStyle = hexToRgba(col, 0.22);
        ctx.lineWidth = 5;
        ctx.stroke();
        ctx.strokeStyle = hexToRgba(col, 0.82);
        ctx.lineWidth = 1.5;
        ctx.stroke();
        if (mood === "GENEROUS") {
          const p = (ts / 1400 + frac + aIdx * 0.13) % 1;
          const px2 = (1 - p) * (1 - p) * ax + 2 * (1 - p) * p * c1x + p * p * ex;
          const py2 = (1 - p) * (1 - p) * ay + 2 * (1 - p) * p * c1y + p * p * ey;
          ctx.fillStyle = hexToRgba(col, 0.9);
          ctx.fillRect(Math.round(px2), Math.round(py2), 2, 2);
        }
      }
    }
  });
  ctx.setLineDash([]);
  ctx.restore();
}

function indexCustomPixels(state) {
  (state?.custom_glyphs || []).forEach((g) => {
    if (g.custom_id && Array.isArray(g.pixels)) {
      customPixelLookup[g.custom_id] = g.pixels;
    }
  });
  if (state) {
    const ikId = state.active_ikaro_id || state.actors?.[mySeatId]?.worn_outfit_pattern;
    state.active_ikaro_pixels = ikId ? (customPixelLookup[ikId] || null) : null;
  }
}

async function init() {
  manifest = await (await fetch("/assets/atlas_manifest.json")).json();
  manifest.glyphs.forEach((g) => {
    glyphLookup[g.code] = g.emoji;
    glyphIdLookup[g.code] = g.id;
  });
  (manifest.instruments || []).forEach((ins) => { instEmojiLookup[ins.id] = ins.emoji; });
  optionalAtlases = await loadOptionalAtlases(manifest.optional_atlases || {}, manifest.atlas_slices || {});

  const data = await transport.fetchState();
  simState = data.state;
  commEvents = data.events || [];
  indexCustomPixels(simState);

  // Register seat with relay so other phones see us live
  if (!simState.actors[mySeatId]) mySeatId = "mira";
  await transport.joinSeat(mySeatId, mySeatId.toUpperCase());
  currentFace = { ...simState.actors[mySeatId].face_spec };

  // Seed smooth render coordinates
  Object.entries(simState.actors).forEach(([id, act]) => {
    renderPos[id] = { x: act.x, y: act.y };
  });

  bindUI();
  connectLiveRoomSync();
  renderAll();
  applyComicReplayFromHash();
  window.addEventListener("hashchange", applyComicReplayFromHash);
  requestAnimationFrame(drawLoop);

  // Gentle 11-second autonomous NPC life heartbeat (paused when 2+ humans are active or singing)
  window.setInterval(async () => {
    if (!ambientEnabled || !simState || simState.full_moon_active || simState.cold_hearth_stage > 0) return;
    if (Object.keys(simState.connected_seats || {}).length >= 2) return;
    try {
      const res = await transport.ambientTick();
      simState = res.state;
      if (res.banter) pushNpcBubble(res.banter);
    } catch { /* ignore */ }
  }, 11000);
}

function connectLiveRoomSync() {
  const dot = document.getElementById("liveDot");
  transport.subscribeSync(
    () => simState?.state_rev || 0,
    (msg) => {
      if (!msg.state) return;
      const incomingRev = msg.state_rev || msg.state.state_rev || 0;
      if (simState && incomingRev <= simState.state_rev && msg.kind !== "hello") return;
      simState = msg.state;
      indexCustomPixels(simState);
      if (Array.isArray(msg.events)) commEvents = msg.events;

      // Play live remote peer audio & bubbles!
      if (msg.kind === "bonfire_jam" && msg.actor_id && msg.actor_id !== mySeatId) {
        const deg = msg.is_trickster_clunker ? -1 : ((msg.note_glyph || "R").charCodeAt(0) % 7);
        playInstrument(msg.instrument || "hand_drum", deg, 0, null, 0.9);
        liveBubbles[msg.actor_id] = {
          emojis: `${instEmojiLookup[msg.instrument] || "🎵"} ${msg.is_trickster_clunker ? "🤡" : "🎵"}`,
          membrane: "SANCTUARY_SHELL",
          pose: "TRANCE",
          glyphSeq: [],
          isFlare: false,
          until: performance.now() + 2600,
        };
        spawnParticles(0.50, 0.54, "#ffe066", 7);
      } else if (msg.kind === "utterance" && msg.speaker_id && msg.speaker_id !== mySeatId) {
        const em = (msg.glyph_seq || []).map((c) => glyphLookup[c] || c).join(" ");
        const pose = msg.pose_id || "OPEN";
        const membrane = msg.membrane_kind || POSE_TO_MEMBRANE[pose] || "AURA_SKIN";
        liveBubbles[msg.speaker_id] = {
          emojis: em || "✨",
          membrane,
          pose,
          glyphSeq: msg.glyph_seq || [],
          face: msg.face_spec || null,
          isFlare: Boolean(msg.is_flare),
          until: performance.now() + 4200,
        };
        playMusicalSignal(pose, msg.face_spec || null, Boolean(msg.is_flare));
        if (msg.is_flare) {
          const act = simState.actors?.[msg.speaker_id];
          spawnFlareRipple(act?.x ?? 0.5, act?.y ?? 0.5, pose);
        }
      } else if (msg.kind === "pet_cue") {
        setBanner(`🐾 Camp pet suggests ${msg.suggested_root || "MEAL"} (${msg.suggested_pose || "OPEN"})`);
      } else if (msg.kind === "passport_imported") {
        const origin = msg.origin_tribe_id || "visitor";
        setBanner(msg.already_docked
          ? `🛶 Canoe from ${origin} was already docked.`
          : `📜 Visiting canoe from ${origin} docked!${msg.braided_ikaro_id ? " ✨ Creole Ikaro braided!" : ""}`);
        spawnParticles(0.86, 0.78, "#57e2c2", 10);
      } else if (msg.kind === "move" && msg.actor_id && msg.actor_id !== mySeatId) {
        spawnParticles(msg.x, msg.y, "#c9b38c", 4, 0.008);
      }
      if (msg.kind === "utterance" || msg.kind === "bonfire_jam") {
        maybeQueueSceneSnapshot(
          {
            tick: msg.tick ?? simState.tick,
            speaker_id: msg.speaker_id || msg.actor_id,
            outcome_tag: msg.outcome_tag,
            jepa_surprise: msg.jepa_surprise,
            glyph_seq: msg.glyph_seq || [],
            npc_replies: msg.npc_replies || [],
          },
          msg.speaker_id || msg.actor_id || mySeatId,
          msg.glyph_seq || [],
        );
      }
      if (Array.isArray(msg.npc_replies)) {
        msg.npc_replies.forEach((rep) => pushNpcBubble(rep));
      }
      renderAll();
    },
    (status) => {
      dot.classList.toggle("online", status === "LIVE");
    }
  );
}

function bindUI() {
  document.getElementById("seatBtn").addEventListener("click", openSeatModal);
  document.getElementById("biomePill").addEventListener("click", advanceSeasonCycle);
  document.getElementById("skipColdBtn").addEventListener("click", async () => {
    const res = await transport.startColdHearth(0);
    simState = res.state;
    setBanner("Welcome to the full clearing!");
    renderAll();
  });

  document.getElementById("bubblePreview").addEventListener("click", () => {
    activeTab = "world";
    renderTabs();
    renderKeyboardBody();
    setBanner("Speech vessel: pick a glyph, 16×16 meme, or tap your chibi's torso for posture.");
  });

  document.getElementById("bkspBtn").addEventListener("click", () => {
    if (composeGlyphs.length) {
      composeGlyphs.pop();
      backspaceCount += 1;
      playKeyTap();
      renderComposeBar();
    }
  });

  attachHoldToFlare(
    document.getElementById("sendBtn"),
    () => sendCurrentUtterance(false, false),
    () => sendCurrentUtterance(true, true),
    "send",
  );
  window.addEventListener("pointercancel", () => {
    cancelHoldCharge();
    closeRadialPicker();
  });
  document.getElementById("keyboardBody").addEventListener("contextmenu", (ev) => ev.preventDefault());
  document.getElementById("faceBtn").addEventListener("click", () => {
    activeTab = "face"; renderTabs(); renderKeyboardBody();
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab;
      playKeyTap(); renderTabs(); renderKeyboardBody();
    });
  });

  clearingCanvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
  clearingCanvas.addEventListener("pointerdown", async (ev) => {
    if (!simState) return;
    const rect = clearingCanvas.getBoundingClientRect();
    const nx = (ev.clientX - rect.left) / rect.width;
    const ny = (ev.clientY - rect.top) / rect.height;

    // 0. If tactile Fishing Ripple Mini-Game is active, tapping reels it in!
    if (fishingMini) {
      const now = performance.now();
      const isGolden = fishingMini.phase === "bite" && now <= fishingMini.expiresAt;
      const fx = fishingMini.x, fy = fishingMini.y;
      fishingMini = null;
      const res = await transport.fishRipple({ actor_id: mySeatId, golden_hit: isGolden });
      simState = res.state;
      spawnParticles(fx, fy, isGolden ? "#ffe066" : "#8ce4ff", isGolden ? 14 : 8);
      playInstrument(isGolden ? "bone_chimes" : "bamboo_flute", isGolden ? 4 : 2, 0, currentFace, 0.9);
      setBanner(isGolden ? `⚡ GOLDEN RIPPLE CATCH! +${res.qty} Fresh Fish!` : `🐟 Caught +${res.qty} Fresh Fish!`);
      renderAll();
      return;
    }

    // 0b. Direct-touch hitboxes on my own chibi + camp pet + bubble chips (>= 44px padded)
    const canvasX = nx * clearingCanvas.width;
    const canvasY = ny * clearingCanvas.height;
    const cssToCanvas = clearingCanvas.width / Math.max(1, rect.width);
    const minTouchR = 22 * cssToCanvas;

    const chipNow = performance.now();
    for (const [bid, chips] of Object.entries(bubbleChips)) {
      if (!chips || chips.until < chipNow) continue;
      if (Math.hypot(canvasX - chips.echo.x, canvasY - chips.echo.y) <= Math.max(chips.echo.r, 14 * cssToCanvas)) {
        echoBubble(bid);
        return;
      }
      if (Math.hypot(canvasX - chips.remix.x, canvasY - chips.remix.y) <= Math.max(chips.remix.r, 14 * cssToCanvas)) {
        remixBubble(bid);
        return;
      }
    }

    const myAct = simState.actors[mySeatId];
    const myPos = renderPos[mySeatId] || { x: myAct.x, y: myAct.y };
    const anchors = getChibiHitAnchors(myPos.x * clearingCanvas.width, myPos.y * clearingCanvas.height, 1.35);
    const within = (pt, r) => Math.hypot(canvasX - pt.x, canvasY - pt.y) <= Math.max(r, minTouchR);
    if (within(anchors.head, anchors.head.r)) {
      openRadialPicker("face", ev.clientX, ev.clientY);
      playKeyTap();
      return;
    }
    if (within(anchors.torso, anchors.torso.r)) {
      openRadialPicker("posture", ev.clientX, ev.clientY);
      playKeyTap();
      return;
    }
    if (within(anchors.vessel, anchors.vessel.r)) {
      activeTab = "world";
      renderTabs();
      renderKeyboardBody();
      setBanner("Speech vessel open — add glyphs or 16×16 memes.");
      return;
    }
    if (petHit && Math.hypot(canvasX - petHit.x, canvasY - petHit.y) <= Math.max(petHit.r, minTouchR)) {
      await tapCampPetCue();
      return;
    }

    // 1. Hit test Wildlife Guides (hidden in Cold Hearth intro)
    if (simState.cold_hearth_stage === 0) {
      for (const w of simState.wildlife || []) {
        if (Math.hypot(w.x - nx, w.y - ny) < 0.08) {
          selectedWildlifeId = w.id;
          selectedWorldItemId = null; selectedTarget = null; selectedPin = null;
          playKeyTap(); renderSmartBar();
          setBanner(`${w.emoji} ${w.name} (${w.mood}) — greet calmly or offer a berry!`);
          return;
        }
      }
      // 2. Hit test Persistent World Items
      for (const item of simState.world_items || []) {
        if (Math.hypot(item.x - nx, item.y - ny) < 0.08) {
          selectedWorldItemId = item.item_id;
          selectedWildlifeId = null; selectedTarget = null; selectedPin = null;
          playKeyTap(); renderSmartBar();
          setBanner(`${item.locked ? "🔒" : "🔓"} ${item.recipe_id} (owner: ${item.owner_id}, uses: ${item.uses_left})`);
          return;
        }
      }
    }

    // 3. Hit test Companions / Other Players
    for (const [id, act] of Object.entries(simState.actors)) {
      if (id === mySeatId) continue;
      if (simState.cold_hearth_stage > 0 && id !== "lina") continue;
      const rx = renderPos[id]?.x ?? act.x;
      const ry = renderPos[id]?.y ?? act.y;
      if (Math.hypot(rx - nx, ry - ny) < 0.095) {
        selectedTarget = id; selectedPin = null; selectedWorldItemId = null; selectedWildlifeId = null;
        playKeyTap(); renderSmartBar();
        const isHuman = Boolean(simState.connected_seats?.[id]);
        const knot = (simState.disharmony_knots || []).find((k) => k.actor_id === id);
        setBanner(`${act.name}${isHuman ? " [LIVE PLAYER]" : ""} (${instEmojiLookup[act.instrument] || "🎵"})${knot ? " • 🌀 Ritual Care" : ""}`);
        return;
      }
    }

    // 4. Hit test Props
    const coldProps = new Set(["campfire", "woodpile"]);
    for (const [pid, [px, py]] of Object.entries(PROP_POS)) {
      if (simState.cold_hearth_stage > 0 && !coldProps.has(pid)) continue;
      if (Math.hypot(px - nx, py - ny) < 0.09) {
        if (pid === "petroglyph_stone") { openPetroglyphModal(); return; }
        selectedPin = pid; selectedTarget = null; selectedWorldItemId = null; selectedWildlifeId = null;
        playKeyTap(); renderSmartBar();
        const p = simState.props[pid];
        setBanner(`Pinned ${p.label} (Lv.${p.level}${p.trap_armed ? " • SNARE ARMED" : ""})`);
        return;
      }
    }

    // 5. Open Ground -> Smooth Tap-to-Walk for mySeatId!
    spawnParticles(nx, ny, "#d9c298", 5, 0.008);
    const moved = await transport.moveActor({ actor_id: mySeatId, x: nx, y: ny });
    simState = moved.state;
    playKeyTap();
  });

  document.getElementById("singBtn").addEventListener("click", toggleFullMoonBonfire);
  document.getElementById("tranceBtn").addEventListener("click", toggleTrance);
  document.getElementById("campBtn").addEventListener("click", openCampModal);
  document.getElementById("comicBtn").addEventListener("click", openComicModal);
  document.getElementById("closeModalBtn").addEventListener("click", () => {
    document.getElementById("modalBackdrop").classList.remove("open");
  });
}

function startFishingRippleMiniGame() {
  const now = performance.now();
  fishingMini = { phase: "waiting", x: 0.87, y: 0.50, startedAt: now, biteAt: now + 1150, expiresAt: now + 2850 };
  playInstrument("bamboo_flute", 0, 0, currentFace, 0.5);
  spawnParticles(0.87, 0.50, "#8ce4ff", 6, 0.01);
  setBanner("🎣 Bobber cast... wait for the GOLDEN splash, then tap the water!");
}

function setBanner(text) {
  document.getElementById("bannerText").textContent = text;
}

function pushGlyph(code) {
  if (!composeStartMs) composeStartMs = performance.now();
  if (composeGlyphs.length >= 4) composeGlyphs.shift();
  composeGlyphs.push(code);
  if (simState?.full_moon_active) {
    playInstrument(simState.actors[mySeatId].instrument, code.charCodeAt(0) % 7, 0, currentFace, 0.85);
  } else {
    playKeyTap();
  }
  renderComposeBar();
}

async function toggleFullMoonBonfire() {
  if (!simState.full_moon_active) {
    const myInst = simState.actors[mySeatId].instrument;
    const res = await transport.bonfireJam({
      actor_id: mySeatId, instrument_id: myInst, note_glyph: "RESONANCE", face_spec: currentFace,
    });
    simState = res.state;
    maybeQueueSceneSnapshot(res, mySeatId, ["RESONANCE"]);
    playInstrument(myInst, 0, 0, currentFace, 0.95);
    spawnParticles(0.50, 0.54, "#ffe066", 12);
    startBonfireCircleLoop(() => simState, (step) => { beatPulseStep = step; });
    (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));
    setBanner("🌕 Full Moon Bonfire lit! Pick your instrument & jam live!");
  } else {
    simState.full_moon_active = false;
    stopBonfireCircleLoop();
    setBanner("Bonfire embers settle gently.");
  }
  renderAll();
}

async function toggleTrance() {
  const res = await transport.toggleSpiritSight({ consume_tea: true });
  simState = res.state;
  if (simState.spirit_sight_active) {
    playSpiritSightDrone();
    const omen = (simState.dream_omen || []).map((g) => glyphLookup[g] || g).join(" ");
    setBanner(`👁 Spirit-Sight Omen: ${omen}`);
  } else {
    setBanner("Returned to waking clearing.");
  }
  renderAll();
}

function pushNpcBubble(rep) {
  const repEmojis = (rep.glyph_seq || []).map((c) => glyphLookup[c] || c).join(" ");
  liveBubbles[rep.speaker_id] = {
    emojis: repEmojis,
    membrane: rep.membrane_kind || "AURA_SKIN",
    pose: "OPEN",
    glyphSeq: rep.glyph_seq || [],
    face: rep.face_spec || null,
    isFlare: false,
    until: performance.now() + 4800,
  };
  commEvents.push(rep);
  if (Number(rep?.jepa_surprise || 0) >= SCENE_CAPTURE_SURPRISE) {
    maybeQueueSceneSnapshot(rep, rep.speaker_id, rep.glyph_seq || []);
  }
}

async function sendCurrentUtterance(predictiveHit = false, isFlare = false) {
  if (!composeGlyphs.length && !selectedPin) return;
  const elapsed = composeStartMs ? Math.round(performance.now() - composeStartMs) : 0;
  const glyphsToSend = composeGlyphs.length ? [...composeGlyphs] : ["WORLD_PIN"];
  playMusicalSignal(selectedPose, currentFace, isFlare);
  const meBefore = renderPos[mySeatId] || simState.actors[mySeatId];
  if (isFlare) spawnFlareRipple(meBefore.x, meBefore.y, selectedPose);

  const res = await transport.sendUtterance({
    speaker_id: mySeatId,
    glyph_seq: glyphsToSend,
    membrane_kind: "AUTO",
    face_spec: currentFace,
    pose_id: selectedPose,
    target_id: selectedTarget,
    pin_prop: selectedPin,
    items_used: selectedSatchelItems,
    compose_ms: elapsed,
    predictive_hit: predictiveHit,
    backspace_count: backspaceCount,
    is_flare: Boolean(isFlare),
  });

  simState = res.state;
  indexCustomPixels(simState);
  maybeQueueSceneSnapshot(res, mySeatId, glyphsToSend);
  const resolvedMembrane = res.membrane_kind || selectedMembrane;
  const resolvedPose = res.pose_id || selectedPose;
  const emojis = glyphsToSend.map((c) => glyphLookup[c] || c).join(" ");
  liveBubbles[mySeatId] = {
    emojis,
    membrane: resolvedMembrane,
    pose: resolvedPose,
    glyphSeq: glyphsToSend,
    face: { ...currentFace },
    isFlare: Boolean(res.is_flare ?? isFlare),
    until: performance.now() + 4200,
  };

  // Tactile particle burst based on outcome!
  const me = simState.actors[mySeatId];
  if (res.outcome_tag.includes("BURNT_STEW")) spawnParticles(0.50, 0.50, "#3a3a3a", 16, 0.025);
  else if (res.outcome_tag.includes("CRAFT") || res.outcome_tag.includes("UPGRADED")) spawnParticles(0.50, 0.52, "#ffe066", 12);
  else if (res.outcome_tag.includes("BLOOM") || res.outcome_tag.includes("HARVEST")) spawnParticles(me.x, me.y, "#67b86d", 10);
  else if (res.outcome_tag.includes("SHARE") || res.outcome_tag.includes("GIFT")) spawnParticles(me.x, me.y, "#ff99a8", 10);

  commEvents.push({
    tick: res.tick, speaker_id: mySeatId, glyph_seq: glyphsToSend,
    membrane_kind: resolvedMembrane, face_spec: { ...currentFace }, outcome_tag: res.outcome_tag,
  });
  (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));

  const toneLabel = res.embodied_tone?.tone && res.embodied_tone.tone !== "NEUTRAL"
    ? ` • ${res.embodied_tone.tone}` : "";
  const flareLabel = res.is_flare ? " ✦ FLARE" : "";
  setBanner(`${res.outcome_tag}${toneLabel}${flareLabel}`);
  document.getElementById("comicBtn").classList.toggle("highlight", Boolean(res.comedy_highlight));
  if (simState.full_moon_active) {
    startBonfireCircleLoop(() => simState, (step) => { beatPulseStep = step; });
  }

  composeGlyphs = [];
  selectedSatchelItems = [];
  composeStartMs = 0;
  backspaceCount = 0;
  renderAll();
}

async function advanceSeasonCycle() {
  const res = await transport.advanceSeason();
  simState = res.state;
  maybeQueueSceneSnapshot(res, mySeatId, ["CYCLE"]);
  (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));
  playMembraneProsody("OSMOTIC_VEIL", currentFace, ["CYCLE"]);
  setBanner(res.notes.join(" • "));
  document.getElementById("comicBtn").classList.toggle("highlight", Boolean(res.comedy_highlight));
  renderAll();
}

function renderAll() {
  const seatCount = Object.keys(simState.connected_seats || {}).length;
  document.getElementById("seatLabel").textContent = `${mySeatId.toUpperCase()}${seatCount > 1 ? ` (${seatCount}P)` : ""}`;
  document.getElementById("biomeLeft").textContent =
    `${SEASON_EMOJI[simState.season] || ""} D${simState.day} ${simState.day_phase} • ${simState.biome.replace("_", " ")}`;
  document.getElementById("singBtn").classList.toggle("moon-on", Boolean(simState.full_moon_active));
  document.getElementById("tranceBtn").classList.toggle("trance-on", Boolean(simState.spirit_sight_active));

  const coldBar = document.getElementById("coldBanner");
  if (simState.cold_hearth_stage > 0) {
    coldBar.style.display = "flex";
    const prompts = {
      1: "🌧️ Step 1/3: Tap Timber 🪵 & Gather Wood",
      2: "🔥 Step 2/3: Tap Cold Hearth 🔥 & Upgrade / Spark Fire",
      3: "🥣 Step 3/3: Tap Shivering Lina & Share Warm Stew",
    };
    document.getElementById("coldPrompt").textContent = prompts[simState.cold_hearth_stage] || "";
  } else {
    coldBar.style.display = "none";
  }

  renderBonfireBar();
  renderFaceBadge();
  renderSatchel();
  renderComposeBar();
  renderSmartBar();
  renderTabs();
  renderKeyboardBody();
}

function renderBonfireBar() {
  const bar = document.getElementById("bonfireBar");
  if (!simState.full_moon_active) { bar.style.display = "none"; return; }
  bar.style.display = "flex";
  bar.innerHTML = "";

  const myInst = simState.actors[mySeatId].instrument;
  (manifest.instruments || []).forEach((ins) => {
    const b = document.createElement("button");
    b.className = "inst-btn" + (myInst === ins.id ? " active" : "");
    b.textContent = ins.emoji;
    b.title = `${ins.name}: ${ins.desc}`;
    b.addEventListener("click", async () => {
      playInstrument(ins.id, 1, 0, currentFace, 0.95);
      const res = await transport.equipInstrument({ actor_id: mySeatId, instrument_id: ins.id });
      simState = res.state;
      setBanner(`Playing ${ins.emoji} ${ins.name} around the Full Moon Bonfire!`);
      renderBonfireBar();
    });
    bar.appendChild(b);
  });

  const jamBtn = document.createElement("button");
  jamBtn.className = "jam-pad-btn";
  jamBtn.textContent = "🔥 Jam Beat";
  jamBtn.addEventListener("click", async () => {
    const inst = simState.actors[mySeatId].instrument;
    playInstrument(inst, (simState.sing_bar % 6), 0, currentFace, 1.0);
    spawnParticles(0.50, 0.54, "#ffe066", 9);
    const res = await transport.bonfireJam({
      actor_id: mySeatId, instrument_id: inst, note_glyph: "RESONANCE", face_spec: currentFace,
    });
    simState = res.state;
    maybeQueueSceneSnapshot(res, mySeatId, ["RESONANCE"]);
    (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));
    liveBubbles[mySeatId] = { emojis: `${instEmojiLookup[inst]} 🎵`, membrane: "SANCTUARY_SHELL", until: performance.now() + 2600 };
    setBanner(`${res.outcome_tag}`);
    document.getElementById("comicBtn").classList.toggle("highlight", Boolean(res.comedy_highlight));
    renderAll();
  });
  bar.appendChild(jamBtn);

  const clunkBtn = document.createElement("button");
  clunkBtn.className = "jam-pad-btn";
  clunkBtn.style.borderColor = "#e4665c";
  clunkBtn.textContent = "🤡 Clunker";
  clunkBtn.addEventListener("click", async () => {
    playInstrument("throat_voice", -1, 0, currentFace, 0.9);
    const res = await transport.bonfireJam({
      actor_id: mySeatId, note_glyph: "CLOWN", face_spec: currentFace, is_trickster_clunker: true,
    });
    simState = res.state;
    maybeQueueSceneSnapshot(res, mySeatId, ["CLOWN"]);
    (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));
    setBanner("🤡 Trickster syncopation wobbled the bonfire!");
    document.getElementById("comicBtn").classList.add("highlight");
    renderAll();
  });
  bar.appendChild(clunkBtn);
}

function renderFaceBadge() {
  facePreviewCtx.clearRect(0, 0, 40, 40);
  drawChibiHead(facePreviewCtx, 20, 22, 1.45, mySeatId, currentFace);
}

function renderSatchel() {
  const bar = document.getElementById("satchelBar");
  bar.innerHTML = "";
  const freshMap = simState.satchel_freshness || {};
  Object.entries(simState.satchel).forEach(([k, qty]) => {
    if (qty <= 0) return;
    const f = freshMap[k];
    const isAging = f === 1;
    const isSpoiled = k === "spoiled_food";
    const btn = document.createElement("button");
    btn.className = "satchel-item" + (selectedSatchelItems.includes(k) ? " active" : "") + (isAging ? " aging" : "") + (isSpoiled ? " spoiled" : "");
    btn.textContent = `${SATCHEL_ICONS[k] || "📦"} ${qty}${isAging ? "🟡" : ""}`;
    btn.title = k;
    btn.addEventListener("click", () => {
      if (selectedSatchelItems.includes(k)) selectedSatchelItems = selectedSatchelItems.filter((x) => x !== k);
      else selectedSatchelItems.push(k);
      playKeyTap(); renderSatchel(); renderSmartBar();
    });
    bar.appendChild(btn);
  });
}

function renderComposeBar() {
  const box = document.getElementById("bubblePreview");
  box.className = `bubble-preview ${selectedMembrane}`;
  box.innerHTML = "";
  const posture = POSTURE_BY_ID[selectedPose] || POSTURES[0];
  const vesselTag = document.createElement("span");
  vesselTag.className = "vessel-tag";
  vesselTag.textContent = `${posture.glyph} ${posture.label}`;
  box.appendChild(vesselTag);
  if (!composeGlyphs.length && !selectedPin) {
    const hint = document.createElement("span");
    hint.className = "vessel-hint";
    hint.textContent = "Tap glyphs, memes, or clearing…";
    box.appendChild(hint);
    return;
  }
  composeGlyphs.forEach((code) => {
    const pixels = customPixelLookup[code];
    if (pixels) {
      const cv = document.createElement("canvas");
      cv.width = 16;
      cv.height = 16;
      cv.className = "meme-inline";
      drawCustomMeme(cv.getContext("2d"), 0, 0, 16, pixels);
      box.appendChild(cv);
    } else {
      const sp = document.createElement("span");
      sp.className = "vessel-glyph";
      sp.textContent = glyphLookup[code] || code;
      box.appendChild(sp);
    }
  });
  if (selectedPin && simState.props[selectedPin]) {
    const pin = document.createElement("span");
    pin.className = "vessel-pin";
    pin.textContent = `📍${simState.props[selectedPin].emoji}`;
    box.appendChild(pin);
  }
}

function renderSmartBar() {
  const bar = document.getElementById("smartBar");
  bar.innerHTML = "";
  const addActionChip = (label, fn) => {
    const chip = document.createElement("button");
    chip.className = "smart-chip";
    chip.textContent = label;
    chip.addEventListener("click", fn);
    bar.appendChild(chip);
  };

  if (selectedWildlifeId) {
    const w = (simState.wildlife || []).find((x) => x.id === selectedWildlifeId);
    if (w) {
      addActionChip(`${w.emoji} Greet Calmly`, async () => {
        const res = await transport.interactWildlife({ wildlife_id: w.id, face_spec: { eye: 1, brow: 0, mouth: 0, accent: 2 } });
        simState = res.state; selectedWildlifeId = null; setBanner(res.outcome_tag); renderAll();
      });
      if ((simState.satchel.berry || 0) > 0) {
        addActionChip(`🍓 Offer Berry`, async () => {
          const res = await transport.interactWildlife({ wildlife_id: w.id, face_spec: currentFace, offer_item: "berry" });
          simState = res.state; selectedWildlifeId = null; setBanner(res.outcome_tag); renderAll();
        });
      }
      return;
    }
  }

  if (selectedWorldItemId) {
    const item = (simState.world_items || []).find((w) => w.item_id === selectedWorldItemId);
    if (item) {
      addActionChip(item.owner_id === mySeatId ? "✊ Pick Up" : "👀 Swipe (Witnessed)", async () => {
        const res = await transport.worldItemOp({ actor_id: mySeatId, op: "pickup", item_id: item.item_id, stealth: false });
        simState = res.state; selectedWorldItemId = null;
        (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));
        setBanner(res.outcome_tag); renderAll();
      });
      if (item.owner_id !== mySeatId && !item.locked) {
        addActionChip("🫥 Sneak Swipe", async () => {
          const res = await transport.worldItemOp({ actor_id: mySeatId, op: "pickup", item_id: item.item_id, stealth: true });
          simState = res.state; selectedWorldItemId = null; setBanner(res.outcome_tag); renderAll();
        });
      }
      if (item.owner_id === mySeatId) {
        addActionChip(item.locked ? "🔓 Unlock" : "🔒 Lock [Barrier]", async () => {
          const res = await transport.worldItemOp({ actor_id: mySeatId, op: "toggle_lock", item_id: item.item_id });
          simState = res.state; setBanner(res.outcome_tag); renderAll();
        });
      }
      return;
    }
  }

  if (selectedSatchelItems.length === 1 && !selectedPin && !selectedTarget) {
    const itemKey = selectedSatchelItems[0];
    if (["woven_tunic", "dyed_cloak", "ceremonial_sash", "fur_parka"].includes(itemKey)) {
      addActionChip(`👕 Wear ${SATCHEL_ICONS[itemKey]}`, async () => {
        const res = await transport.equipOutfit({ actor_id: mySeatId, recipe_id: itemKey });
        simState = res.state; selectedSatchelItems = []; setBanner(`Wearing custom ${itemKey}!`); renderAll();
      });
    }
    addActionChip(`📍 Place ${SATCHEL_ICONS[itemKey] || itemKey}`, async () => {
      const res = await transport.worldItemOp({ actor_id: mySeatId, op: "place", recipe_id: itemKey, locked: false });
      simState = res.state; selectedSatchelItems = []; setBanner(res.outcome_tag); renderAll();
    });
    addActionChip(`🔒 Lock`, async () => {
      const res = await transport.worldItemOp({ actor_id: mySeatId, op: "place", recipe_id: itemKey, locked: true });
      simState = res.state; selectedSatchelItems = []; setBanner(res.outcome_tag); renderAll();
    });
    addActionChip(`⚖️ Trade Mat`, async () => {
      const res = await transport.postTradeOffer({ seller_id: mySeatId, offer_recipe_id: itemKey, want_item: "fish", want_qty: 2 });
      simState = res.state; selectedSatchelItems = []; setBanner(res.outcome_tag); renderAll();
    });
  }

  if (selectedPin === "stream") {
    addActionChip("🎣 Cast Fishing Ripple!", startFishingRippleMiniGame);
  }

  const suggestions = [];
  if (selectedPin === "campfire") {
    suggestions.push({ label: "🔨 Stew", glyphs: ["CRAFT", "MEAL"], items: ["berry", "water"] });
    suggestions.push({ label: "👕 Woven Tunic", glyphs: ["CRAFT", "SPROUT"], items: ["fiber", "berry"] });
    suggestions.push({ label: "🥁 Craft Drum", glyphs: ["CRAFT", "RESONANCE"], items: ["hide", "wood"] });
    suggestions.push({ label: "🔥 Upgrade Hearth", glyphs: ["CRAFT", "HEARTH"], items: [] });
  } else if (selectedPin === "woodpile") {
    suggestions.push({ label: "✊ Gather Timber", glyphs: ["TAKE", "BREAK"], items: [] });
  } else if (selectedPin === "tent") {
    suggestions.push({ label: "⛺ Upgrade Shelter", glyphs: ["CRAFT", "ENCLAVE"], items: [] });
    suggestions.push({ label: "[🌙] Fallow Rest", glyphs: ["FALLOW"], membrane: "ROOT_BARRIER", items: [] });
  } else if (selectedPin === "stream") {
    suggestions.push({ label: "🙏 Thank River", glyphs: ["GIVE", "FLOW"], items: [] });
    suggestions.push({ label: "✊ Water", glyphs: ["TAKE", "FLOW"], items: [] });
  } else if (selectedPin === "canoe_dock") {
    suggestions.push({ label: "🛶 Paddle Biome", glyphs: ["BOAT"], items: [] });
    suggestions.push({ label: "🔨 Build Canoe", glyphs: ["CRAFT", "BOAT"], items: ["wood", "wood"] });
  } else if (selectedPin === "forest_trail") {
    const armed = simState.props.forest_trail.trap_armed;
    suggestions.push({ label: armed ? "🪤 Check Snare" : "🪤 Set Snare", glyphs: ["TRAP"], items: armed ? [] : ["berry"] });
    suggestions.push({ label: "🫥🐾 Stealth Hunt", glyphs: ["HIDE", "TRACK"], items: [] });
    suggestions.push({ label: "🙏 Thank Woods", glyphs: ["GIVE", "SPROUT"], items: [] });
  } else if (selectedPin === "berry_bush" || selectedPin === "herb_patch") {
    suggestions.push({ label: "✊ Harvest", glyphs: ["TAKE", "SPROUT"], items: [] });
    suggestions.push({ label: "💧 Water Bloom", glyphs: ["GIVE", "FLOW"], items: ["water"] });
    if ((simState.satchel.biochar || 0) > 0) suggestions.push({ label: "🪨 Biochar", glyphs: ["GIVE", "SPROUT"], items: ["biochar"] });
    if ((simState.satchel.spoiled_food || 0) > 0) suggestions.push({ label: "☠ Compost", glyphs: ["GIVE", "TOXIN"], items: ["spoiled_food"] });
  } else if (selectedTarget) {
    const knot = (simState.disharmony_knots || []).find((k) => k.actor_id === selectedTarget);
    if (knot && knot.knot_kind === "HUBRIS_BURNOUT") {
      suggestions.push({ label: "{🍵} Soothe Burnout", glyphs: ["MEND", "BREATH"], membrane: "OSMOTIC_VEIL", items: ["calm_tea"] });
    }
    suggestions.push({ label: "⚖️ Barter", glyphs: ["BARTER"], items: selectedSatchelItems.length ? selectedSatchelItems : ["woven_tunic"] });
    suggestions.push({ label: "🤲 Share Fresh", glyphs: ["GIVE", "MEAL"], items: simState.fresh_surplus?.slice(0, 1) || [] });
    suggestions.push({ label: "🩹🐚 Mend", glyphs: ["MEND", "KULA"], items: [] });
  } else {
    if ((simState.fresh_surplus || []).length > 0) {
      const surplus = simState.fresh_surplus[0];
      suggestions.push({ label: `🤲 Share Fresh ${SATCHEL_ICONS[surplus] || surplus}!`, glyphs: ["GIVE", "MEAL"], items: [surplus] });
    }
    suggestions.push({ label: "🛶 Paddle", glyphs: ["BOAT"], items: [] });
    suggestions.push({ label: "👕 Craft Tunic", glyphs: ["CRAFT", "SPROUT"], items: ["fiber", "berry"] });
  }

  suggestions.forEach((s) => {
    addActionChip(s.label, async () => {
      composeGlyphs = [...s.glyphs];
      selectedSatchelItems = [...s.items];
      if (s.membrane) {
        const matched = POSTURES.find((p) => p.membrane === s.membrane);
        if (matched) setPosture(matched.id, true);
      }
      await sendCurrentUtterance(true);
    });
  });
}

function renderTabs() {
  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === activeTab);
  });
}

function renderKeyboardBody() {
  const body = document.getElementById("keyboardBody");
  body.innerHTML = "";

  if (activeTab === "face") {
    const presetRow = document.createElement("div");
    presetRow.className = "face-chip-row";
    manifest.face_presets.slice(0, 6).forEach((p) => {
      const b = document.createElement("button");
      b.className = "face-chip" + (p.name === selectedFacePresetName ? " active" : "");
      b.textContent = p.name;
      b.title = `1-tap face preset: ${p.name}`;
      b.addEventListener("click", () => {
        currentFace = { eye: p.eye, brow: p.brow, mouth: p.mouth, accent: p.accent };
        selectedFacePresetName = p.name;
        playMusicalSignal(selectedPose, currentFace, false);
        renderFaceBadge();
        renderKeyboardBody();
      });
      presetRow.appendChild(b);
    });
    body.appendChild(presetRow);

    [["EYE", "eye", "eyes"], ["BROW", "brow", "brows"], ["MOUTH", "mouth", "mouths"], ["ACCENT", "accent", "accents"]].forEach(([lbl, key, listKey]) => {
      const row = document.createElement("div");
      row.className = "mixer-row";
      const tag = document.createElement("span");
      tag.className = "mixer-label"; tag.textContent = lbl;
      row.appendChild(tag);
      manifest.face_layers[listKey].slice(0, 6).forEach((name, idx) => {
        const b = document.createElement("button");
        b.className = "mixer-btn" + (currentFace[key] === idx ? " active" : "");
        b.textContent = name.slice(0, 5);
        b.addEventListener("click", () => {
          currentFace[key] = idx;
          selectedFacePresetName = null;
          playKeyTap(); renderFaceBadge(); renderKeyboardBody();
        });
        row.appendChild(b);
      });
      body.appendChild(row);
    });
    return;
  }

  if (activeTab === "pad") {
    const wrap = document.createElement("div");
    wrap.className = "pad-wrap";
    wrap.innerHTML = `
      <canvas id="pixelPad" width="16" height="16"></canvas>
      <div class="pad-controls">
        <div><strong>16x16 Natural Dye Art & Outfit Pad</strong></div>
        <div class="palette-row" id="paletteRow"></div>
        <input id="slangName" type="text" placeholder="Title (e.g. Berry Weave)" style="padding:4px;background:#0f2018;color:#f4efe1;border:1px solid #8a723d;border-radius:4px;" />
        <div style="display:flex;gap:4px;flex-wrap:wrap;">
          <button class="btn-pill" id="testIkaroBtn">🎵 Test Ikaro</button>
          <button class="btn-pill" id="saveIkaroBtn">✨ Save Ikaro</button>
          <button class="btn-pill" id="saveOutfitBtn">👕 Outfit</button>
          <button class="btn-pill" id="saveSlangBtn">🎨 Slang</button>
          <button class="btn-pill" id="saveMarkBtn">🏺 Mark</button>
        </div>
      </div>`;
    body.appendChild(wrap);

    const pad = document.getElementById("pixelPad");
    const pctx = pad.getContext("2d");
    const redrawPad = () => {
      pctx.clearRect(0, 0, 16, 16);
      padPixels.forEach((ci, idx) => {
        if (ci === 0) return;
        pctx.fillStyle = PAD_PALETTE[ci];
        pctx.fillRect(idx % 16, Math.floor(idx / 16), 1, 1);
      });
    };
    redrawPad();

    const paintAt = (ev) => {
      const r = pad.getBoundingClientRect();
      const x = Math.max(0, Math.min(15, Math.floor(((ev.clientX - r.left) / r.width) * 16)));
      const y = Math.max(0, Math.min(15, Math.floor(((ev.clientY - r.top) / r.height) * 16)));
      padPixels[y * 16 + x] = padColor;
      redrawPad();
    };
    let drawing = false;
    pad.addEventListener("pointerdown", (e) => { drawing = true; paintAt(e); });
    pad.addEventListener("pointermove", (e) => { if (drawing) paintAt(e); });
    window.addEventListener("pointerup", () => { drawing = false; });

    const palRow = document.getElementById("paletteRow");
    PAD_PALETTE.forEach((col, i) => {
      const dye = (manifest.natural_dyes || [])[i];
      const sw = document.createElement("div");
      sw.className = "swatch" + (i === padColor ? " active" : "");
      sw.title = dye ? `${dye.name}${dye.resource ? ` (${dye.resource})` : ""}` : "";
      sw.style.background = i === 0 ? "repeating-conic-gradient(#333 0% 25%, #555 0% 50%) 50%/8px 8px" : col;
      sw.addEventListener("click", () => { padColor = i; renderKeyboardBody(); });
      palRow.appendChild(sw);
    });

    const saveArt = async (kind) => {
      const label = document.getElementById("slangName").value.trim() || (kind === "OUTFIT_PATTERN" ? "Custom Weave" : (kind === "MAKERS_MARK" ? "Maker Mark" : "Tribe Slang"));
      const res = await transport.saveCustomGlyph({
        label, kind, author_id: mySeatId, base_anchors: ["SUMMON", "KULA"], pixels: padPixels,
      });
      if (res.state) { simState = res.state; indexCustomPixels(simState); }
      glyphLookup[res.custom_glyph.custom_id] = kind === "OUTFIT_PATTERN" ? "👕" : (kind === "MAKERS_MARK" ? "🏺" : "🎨");
      setBanner(kind === "OUTFIT_PATTERN" ? `Outfit Pattern '${label}' ready — craft a Tunic/Cloak to wear it!` : `Saved '${label}'!`);
      if (kind === "SLANG") { pushGlyph(res.custom_glyph.custom_id); await sendCurrentUtterance(false); }
    };
    document.getElementById("testIkaroBtn").addEventListener("click", () => {
      previewIkaroPattern(padPixels, currentFace);
      setBanner("🎵 Listening to your 16x16 Visual Ikaro!");
    });
    document.getElementById("saveIkaroBtn").addEventListener("click", () => saveArt("IKARO_PATTERN"));
    document.getElementById("saveSlangBtn").addEventListener("click", () => saveArt("SLANG"));
    document.getElementById("saveMarkBtn").addEventListener("click", () => saveArt("MAKERS_MARK"));
    document.getElementById("saveOutfitBtn").addEventListener("click", () => saveArt("OUTFIT_PATTERN"));
    return;
  }

  const memes = (simState?.custom_glyphs || []).slice(0, 8);
  if (memes.length) {
    const strip = document.createElement("div");
    strip.className = "meme-strip";
    const stripLabel = document.createElement("span");
    stripLabel.className = "meme-strip-label";
    stripLabel.textContent = "16×16 Memes";
    strip.appendChild(stripLabel);
    memes.forEach((m) => {
      const chip = document.createElement("button");
      chip.className = "meme-chip";
      chip.title = `${m.label} (adopted ${m.adopt_count}×) — tap to add, hold 400ms to FLARE`;
      const cv = document.createElement("canvas");
      cv.width = 16;
      cv.height = 16;
      drawCustomMeme(cv.getContext("2d"), 0, 0, 16, m.pixels);
      const lbl = document.createElement("span");
      lbl.textContent = m.label.slice(0, 7);
      chip.appendChild(cv);
      chip.appendChild(lbl);
      attachHoldToFlare(
        chip,
        () => pushMeme(m.custom_id),
        () => {
          composeGlyphs = [m.custom_id];
          sendCurrentUtterance(true, true);
        },
        "meme",
      );
      strip.appendChild(chip);
    });
    body.appendChild(strip);
  }

  const grid = document.createElement("div");
  grid.className = "key-grid";
  const items = activeTab === "recents"
    ? manifest.glyphs.filter((g) => ["RESONANCE", "FALLOW", "SUMMON", "FISH", "BOAT", "TRAP", "BARTER", "CRAFT", "KULA", "MEAL", "MEND", "GIVE"].includes(g.code))
    : manifest.glyphs.filter((g) => g.cat === activeTab);

  items.forEach((g) => {
    const k = document.createElement("button");
    k.className = `glyph-key role-${g.cat || "world"}`;
    k.style.borderColor = GLYPH_ROLE_COLORS[g.cat] || "";
    k.title = `${g.code} — tap to add, hold 400ms to FLARE`;
    k.innerHTML = `${g.emoji}<span class="sub">${g.code.slice(0, 6)}</span>`;
    attachHoldToFlare(
      k,
      () => pushGlyph(g.code),
      () => {
        composeGlyphs = [g.code];
        sendCurrentUtterance(true, true);
      },
      "key",
    );
    grid.appendChild(k);
  });
  body.appendChild(grid);
}

function drawLoop(ts) {
  if (simState) {
    const w = clearingCanvas.width;
    const h = clearingCanvas.height;
    clearingCtx.imageSmoothingEnabled = false;
    const [grassCol, earthCol, riverCol] = BIOME_BG[simState.biome] || BIOME_BG.HOME_HEARTH;

    // 1. Ground & Animated River
    clearingCtx.fillStyle = simState.spirit_sight_active ? "#12132e" : grassCol;
    clearingCtx.fillRect(0, 0, w, h);
    clearingCtx.fillStyle = simState.spirit_sight_active ? "#1f1d45" : earthCol;
    clearingCtx.beginPath();
    clearingCtx.ellipse(w * 0.5, h * 0.54, w * 0.34, h * 0.25, 0, 0, Math.PI * 2);
    clearingCtx.fill();

    clearingCtx.fillStyle = simState.spirit_sight_active ? "#1e3a6e" : riverCol;
    clearingCtx.fillRect(w * 0.80, 0, w * 0.20, h);
    // Gentle river shore foam pixels
    clearingCtx.fillStyle = "rgba(210, 245, 255, 0.35)";
    for (let ry = 10; ry < h; ry += 26) {
      const off = Math.sin(ts / 500 + ry) * 2;
      clearingCtx.fillRect(w * 0.80 + 2 + off, ry, 3, 8);
    }

    // 2. Full Moon Bonfire Beat Ring & Swirling Fireflies
    if (simState.full_moon_active) {
      const pulse = beatPulseStep % 2 === 0 ? 4 : 0;
      const r = simState.kuramoto_r || 0.35;
      clearingCtx.strokeStyle = `rgba(203, 216, 255, ${0.35 + 0.55 * r})`;
      clearingCtx.lineWidth = 2.5;
      clearingCtx.beginPath();
      clearingCtx.arc(w * 0.5, h * 0.54, 62 + pulse, 0, Math.PI * 2);
      clearingCtx.stroke();
      const radius = 85 - r * 36;
      for (let i = 0; i < 8; i++) {
        const ang = (ts / 900) + (i * Math.PI * 2) / 8;
        clearingCtx.fillStyle = r >= 0.85 ? "#ffe985" : "#8ce8ff";
        clearingCtx.fillRect(Math.round(w * 0.5 + Math.cos(ang) * radius), Math.round(h * 0.54 + Math.sin(ang) * radius * 0.68), 3, 3);
      }
    }

    // 2b. Animated 4-Fold Symmetric Kene Visual Ikaro Weave (Bonfire or Spirit-Sight)
    if ((simState.full_moon_active || simState.spirit_sight_active) && Array.isArray(simState.active_ikaro_pixels)) {
      const ikPix = simState.active_ikaro_pixels;
      const r = simState.kuramoto_r || 0.4;
      const activeCol = simState.full_moon_active ? (beatPulseStep % 16) : Math.floor((ts / 180) % 16);
      const cx0 = w * 0.5, cy0 = h * 0.54;
      const wobble = (1.0 - r) * 5.0;
      clearingCtx.save();
      for (let y = 0; y < 16; y++) {
        for (let x = 0; x < 16; x++) {
          const ci = ikPix[y * 16 + x];
          if (ci === 0 || !PAD_PALETTE[ci]) continue;
          const isBeatCol = (x === activeCol);
          const rad = 18 + (15 - y) * 3.2 + (isBeatCol ? 4 : 0);
          const baseAng = (x / 16) * (Math.PI / 2) + (ts / 4500);
          clearingCtx.fillStyle = isBeatCol ? "#fff6b8" : PAD_PALETTE[ci];
          clearingCtx.globalAlpha = isBeatCol ? 0.95 : (0.35 + r * 0.45);
          // 4-fold radial kene symmetry
          for (let q = 0; q < 4; q++) {
            const ang = baseAng + q * (Math.PI / 2);
            const wx = Math.sin(ts / 300 + y) * wobble;
            const px = cx0 + Math.cos(ang) * (rad + wx);
            const py = cy0 + Math.sin(ang) * (rad * 0.72 + wx);
            const sz = isBeatCol ? 4 : 2;
            clearingCtx.fillRect(Math.round(px), Math.round(py), sz, sz);
          }
        }
      }
      clearingCtx.restore();
    }

    // 3. Spirit-Sight Ecology Root Veins, Cords & Dream Omen
    if (simState.spirit_sight_active) {
      drawEcologyRootVeins(clearingCtx, w, h, ts, simState.ecology_relations);
      const me = renderPos[mySeatId] || simState.actors[mySeatId];
      (simState.reciprocity_credits || []).forEach((c) => {
        const other = renderPos[c.debtor_id] || simState.actors[c.debtor_id];
        if (!other || c.credit <= 0) return;
        clearingCtx.strokeStyle = `rgba(255, 224, 102, ${Math.min(0.9, 0.3 + c.credit * 0.25)})`;
        clearingCtx.lineWidth = 2;
        clearingCtx.beginPath();
        clearingCtx.moveTo(me.x * w, me.y * h);
        clearingCtx.lineTo(other.x * w, other.y * h);
        clearingCtx.stroke();
      });
      const omenText = (simState.dream_omen || []).map((g) => glyphLookup[g] || g).join(" ");
      clearingCtx.fillStyle = "rgba(183, 140, 255, 0.95)";
      clearingCtx.font = "16px sans-serif";
      clearingCtx.textAlign = "center";
      clearingCtx.fillText(`✨ ${omenText} ✨`, w * 0.5, 42);
    }

    // 4. Hi-Bit Pixel Props (filtered during Cold Hearth intro)
    const coldProps = new Set(["campfire", "woodpile"]);
    Object.entries(PROP_POS).forEach(([pid, [px, py]]) => {
      if (simState.cold_hearth_stage > 0 && !coldProps.has(pid)) return;
      const prop = simState.props[pid];
      if (!prop) return;
      const cx = px * w, cy = py * h;
      if (selectedPin === pid) {
        clearingCtx.strokeStyle = "#57e2c2"; clearingCtx.lineWidth = 2;
        clearingCtx.strokeRect(cx - 17, cy - 17, 34, 34);
      }
      drawPixelProp(clearingCtx, pid, prop, cx, cy, ts, simState.full_moon_active, simState.cold_hearth_stage === 1 && pid === "campfire");
      if (pid === "petroglyph_stone") {
        // Top 4 adopted 16x16 memes rendered on the Petroglyph Stone
        (simState.top_memes || []).slice(0, 4).forEach((m, i) => {
          const mx = cx + 14 + i * 19;
          const my = cy - 16;
          clearingCtx.fillStyle = "rgba(15, 32, 24, 0.72)";
          clearingCtx.fillRect(mx - 1, my - 1, 18, 18);
          clearingCtx.strokeStyle = "rgba(217, 178, 95, 0.65)";
          clearingCtx.lineWidth = 1;
          clearingCtx.strokeRect(mx - 1, my - 1, 18, 18);
          drawCustomMeme(clearingCtx, mx, my, 16, m.pixels);
        });
      }
    });

    // 4b. Camp Pet / Guide sprite with stance, gaze pointer & omen cue ring
    const petState = simState.pet_state || { gaze_target: "campfire", stance: "CALM", arousal: 0.25 };
    if (simState.cold_hearth_stage === 0) {
      const petX = PET_POS[0] * w;
      const petY = PET_POS[1] * h;
      petHit = { x: petX, y: petY, r: 15 };
      const gazeAct = simState.actors?.[petState.gaze_target];
      const gazeProp = PROP_POS[petState.gaze_target];
      const petGazePos = gazeAct
        ? {
            x: (renderPos[petState.gaze_target]?.x ?? gazeAct.x) * w,
            y: (renderPos[petState.gaze_target]?.y ?? gazeAct.y) * h,
          }
        : (gazeProp ? { x: gazeProp[0] * w, y: gazeProp[1] * h } : null);
      if (petState.last_cue_tick && simState.tick - petState.last_cue_tick <= 2) {
        clearingCtx.strokeStyle = "rgba(183, 140, 255, 0.7)";
        clearingCtx.lineWidth = 1.5;
        clearingCtx.beginPath();
        clearingCtx.arc(petX, petY, 18 + Math.sin(ts / 140) * 2, 0, Math.PI * 2);
        clearingCtx.stroke();
      }
      drawCampPet(clearingCtx, petX, petY, ts, petState, petGazePos, Boolean(simState.spirit_sight_active));
    } else {
      petHit = null;
    }

    // 5. Tactile Fishing Ripple Bobber
    if (fishingMini) {
      const fx = fishingMini.x * w, fy = fishingMini.y * h;
      if (fishingMini.phase === "waiting" && ts >= fishingMini.biteAt) {
        fishingMini.phase = "bite";
        playInstrument("bone_chimes", 5, 0, currentFace, 0.85);
        setBanner("⚡ GOLDEN SPLASH! TAP THE WATER NOW!");
      } else if (ts > fishingMini.expiresAt) {
        // Gentle cozy auto-catch if player didn't tap in time
        const done = fishingMini;
        fishingMini = null;
        transport.fishRipple({ actor_id: mySeatId, golden_hit: false }).then((res) => {
          simState = res.state;
          setBanner(`🐟 Reeled in +${res.qty} fish.`);
          renderAll();
        });
      }
      const isBite = fishingMini && fishingMini.phase === "bite";
      clearingCtx.strokeStyle = isBite ? "#ffe066" : "#8ce4ff";
      clearingCtx.lineWidth = isBite ? 2.5 : 1.5;
      clearingCtx.beginPath();
      clearingCtx.arc(fx, fy, isBite ? 12 + Math.sin(ts / 60) * 4 : 7, 0, Math.PI * 2);
      clearingCtx.stroke();
      clearingCtx.fillStyle = "#e84a5f";
      clearingCtx.fillRect(fx - 2, fy - 3, 4, 4);
    }

    // 6. Wildlife Guides & Persistent World Items
    if (simState.cold_hearth_stage === 0) {
      (simState.wildlife || []).forEach((wl) => {
        const wx = wl.x * w + Math.sin(ts / 850 + wl.x * 10) * 4;
        const wy = wl.y * h;
        if (selectedWildlifeId === wl.id) {
          clearingCtx.strokeStyle = "#ffe066"; clearingCtx.lineWidth = 2;
          clearingCtx.beginPath(); clearingCtx.arc(wx, wy, 14, 0, Math.PI * 2); clearingCtx.stroke();
        }
        clearingCtx.font = "17px sans-serif"; clearingCtx.textAlign = "center";
        clearingCtx.fillText(wl.emoji, wx, wy + 5);
      });

      (simState.world_items || []).forEach((item) => {
        const ix = item.x * w, iy = item.y * h;
        const isSpoiled = item.recipe_id === "spoiled_food";
        clearingCtx.fillStyle = isSpoiled ? "rgba(121,184,81,0.45)" : (item.locked ? "rgba(228,102,92,0.28)" : "rgba(87,226,194,0.22)");
        clearingCtx.fillRect(ix - 13, iy - 13, 26, 26);
        clearingCtx.strokeStyle = selectedWorldItemId === item.item_id ? "#ffe066" : (item.locked ? "#e4665c" : "#57e2c2");
        clearingCtx.lineWidth = selectedWorldItemId === item.item_id ? 2.5 : 1.5;
        clearingCtx.strokeRect(ix - 13, iy - 13, 26, 26);
        clearingCtx.font = "15px sans-serif"; clearingCtx.textAlign = "center";
        clearingCtx.fillText(SATCHEL_ICONS[item.recipe_id] || "📦", ix, iy + 5);
        clearingCtx.font = "9px sans-serif";
        clearingCtx.fillText(item.locked ? "🔒" : "🔓", ix + 9, iy - 6);
        if (item.freshness >= 2) {
          clearingCtx.fillStyle = "rgba(255,255,255,0.55)";
          clearingCtx.fillRect(ix - 2, iy - 18 - Math.floor((ts / 180) % 6), 2, 4);
        } else if (isSpoiled) {
          clearingCtx.fillStyle = "rgba(148, 224, 96, 0.8)";
          clearingCtx.fillRect(ix + 1, iy - 18 - Math.floor((ts / 150) % 8), 3, 3);
        }
      });
    }

    // 7. Smoothly Interpolated Chibi Actors + Real 16x16 Custom Outfit Patterns
    Object.entries(simState.actors).forEach(([id, act]) => {
      if (simState.cold_hearth_stage > 0 && id !== mySeatId && id !== "lina") return;
      if (!renderPos[id]) renderPos[id] = { x: act.x, y: act.y };
      const rp = renderPos[id];
      const dx = act.x - rp.x, dy = act.y - rp.y;
      const moving = Math.hypot(dx, dy) > 0.004;
      rp.x += dx * 0.14;
      rp.y += dy * 0.14;

      const ax = rp.x * w, ay = rp.y * h;
      const face = id === mySeatId ? currentFace : act.face_spec;
      const bob = Math.sin(ts / (moving ? 95 : (simState.full_moon_active ? 155 : 240)) + (act.phase || 0)) > 0 ? (moving ? 2 : 1) : 0;

      if (selectedTarget === id) {
        clearingCtx.strokeStyle = "#d9b25f"; clearingCtx.lineWidth = 2;
        clearingCtx.beginPath(); clearingCtx.arc(ax, ay + 6, 21, 0, Math.PI * 2); clearingCtx.stroke();
      }
      const outfitPixels = act.worn_outfit_pattern ? customPixelLookup[act.worn_outfit_pattern] : null;
      const poseKey = act.pose_id || (simState.full_moon_active ? "TRANCE" : "IDLE");
      drawChibiSprite(clearingCtx, ax, ay, 1.35, id, face, bob, act.worn_outfit_id, outfitPixels, poseKey);

      if (simState.full_moon_active && act.instrument) {
        clearingCtx.font = "13px sans-serif"; clearingCtx.textAlign = "center";
        clearingCtx.fillText(instEmojiLookup[act.instrument] || "🎵", ax + 16, ay + 10 - bob);
      }
      if (simState.spirit_sight_active && (simState.disharmony_knots || []).some((k) => k.actor_id === id)) {
        clearingCtx.font = "15px sans-serif"; clearingCtx.textAlign = "center";
        clearingCtx.fillText("🌀", ax - 16, ay - 16);
      }

      const isHuman = Boolean(simState.connected_seats?.[id]);
      clearingCtx.fillStyle = id === mySeatId ? "#ffe985" : (isHuman ? "#57e2c2" : "#f4efe1");
      clearingCtx.font = "bold 10px monospace"; clearingCtx.textAlign = "center";
      clearingCtx.fillText(act.name, ax, ay + 30);

      const b = liveBubbles[id];
      if (b && b.until > ts) {
        const bw = Math.max(74, Math.min(160, (b.emojis || "").length * 14 + 30));
        const bh = 30;
        const bx = ax;
        const by = ay - 52;
        const memePixels = (b.glyphSeq || []).map((g) => customPixelLookup[g]).filter(Boolean);
        const glyphTokens = (b.glyphSeq || [])
          .map((g) => glyphIdLookup[g])
          .filter((v) => typeof v === "number" && v >= 0 && v <= 63);
        drawSpeechVessel(clearingCtx, bx, by, bw, bh, b.membrane, b.emojis, memePixels, ts, glyphTokens);
        const echoPos = { x: bx - 18, y: by + bh / 2 + 18, r: 10 };
        const remixPos = { x: bx + 18, y: by + bh / 2 + 18, r: 10 };
        bubbleChips[id] = { echo: echoPos, remix: remixPos, until: b.until };
        drawBubbleChip(clearingCtx, echoPos.x, echoPos.y, "↺", "#57e2c2");
        drawBubbleChip(clearingCtx, remixPos.x, remixPos.y, "✎", "#ffe985");
      } else if (bubbleChips[id]) {
        delete bubbleChips[id];
      }
    });

    // 7b. Hold-to-Flare concentric ripple rings + live charge ring
    for (let i = flareRipples.length - 1; i >= 0; i--) {
      const fr = flareRipples[i];
      const age = ts - fr.startedAt;
      if (age > 900) { flareRipples.splice(i, 1); continue; }
      const t = Math.max(0, age / 900);
      const baseCol = fr.membrane === "ROOT_BARRIER"
        ? "228, 102, 92"
        : (fr.membrane === "SANCTUARY_SHELL" ? "255, 233, 133" : "87, 226, 194");
      for (let ring = 0; ring < 3; ring++) {
        const ringT = t - ring * 0.18;
        if (ringT <= 0 || ringT > 1) continue;
        clearingCtx.strokeStyle = `rgba(${baseCol}, ${0.75 * (1 - ringT)})`;
        clearingCtx.lineWidth = 2.5 - ring * 0.5;
        clearingCtx.beginPath();
        clearingCtx.arc(fr.x * w, fr.y * h, 14 + ringT * 62, 0, Math.PI * 2);
        clearingCtx.stroke();
      }
    }
    if (holdCharge && holdCharge.kind !== "send") {
      const mePos = renderPos[mySeatId] || simState.actors[mySeatId];
      const prog = Math.min(1, (ts - holdCharge.startedAt) / FLARE_HOLD_MS);
      clearingCtx.strokeStyle = `rgba(255, 233, 133, ${0.35 + 0.55 * prog})`;
      clearingCtx.lineWidth = 2;
      clearingCtx.beginPath();
      clearingCtx.arc(mePos.x * w, mePos.y * h, 24 + prog * 12, 0, Math.PI * 2);
      clearingCtx.stroke();
    }

    // 8. Rain streaks during Cold Hearth + Tactile Particle FX
    if (simState.cold_hearth_stage > 0) {
      clearingCtx.strokeStyle = "rgba(170, 210, 255, 0.35)";
      clearingCtx.lineWidth = 1;
      for (let i = 0; i < 18; i++) {
        const rx = ((i * 53 + ts * 0.12) % w);
        const ry = ((i * 37 + ts * 0.28) % h);
        clearingCtx.beginPath(); clearingCtx.moveTo(rx, ry); clearingCtx.lineTo(rx - 3, ry + 8); clearingCtx.stroke();
      }
    }
    for (let i = particles.length - 1; i >= 0; i--) {
      const p = particles[i];
      p.x += p.vx; p.y += p.vy; p.life -= 1;
      if (p.life <= 0) { particles.splice(i, 1); continue; }
      clearingCtx.globalAlpha = Math.max(0, p.life / p.maxLife);
      clearingCtx.fillStyle = p.color;
      clearingCtx.fillRect(Math.round(p.x), Math.round(p.y), p.size, p.size);
    }
    clearingCtx.globalAlpha = 1.0;

    // 9. Day/Dusk/Moon Lighting Mood Wash
    if (!simState.spirit_sight_active) {
      const tint = simState.cold_hearth_stage > 0 ? "rgba(20, 32, 56, 0.28)" : LIGHTING_TINT[simState.day_phase];
      if (tint) { clearingCtx.fillStyle = tint; clearingCtx.fillRect(0, 0, w, h); }
    }

    // 10. Flush queued 180x135 scene snapshots for the 4-panel comic (post-render)
    flushPendingSnapshots();
  }
  requestAnimationFrame(drawLoop);
}

function openSeatModal() {
  const seats = ["mira", "kael", "lina", "zor"];
  const btns = seats.map((id) => {
    const a = simState.actors[id];
    const active = id === mySeatId ? " (YOU)" : (simState.connected_seats?.[id] ? " [LIVE]" : "");
    return `<button class="btn-pill seat-pick" data-seat="${id}" style="padding:8px;text-align:left;">${a.name} — ${a.role} ${instEmojiLookup[a.instrument] || ""}${active}</button>`;
  }).join("");
  document.getElementById("modalBody").innerHTML = `
    <div class="camp-section">
      <strong>2-Phone Live Clearing • Pick Your Tribe Seat</strong>
      <div style="color:var(--muted)">Open this URL on a second phone on the same Wi-Fi and choose another companion to walk, craft, trade outfits, and jam on the Full Moon Bonfire together!</div>
      ${btns}
    </div>`;
  document.getElementById("modalTitle").textContent = "👥 Switch Tribe Seat";
  document.getElementById("modalBackdrop").classList.add("open");
  document.querySelectorAll(".seat-pick").forEach((b) => {
    b.addEventListener("click", async () => {
      mySeatId = b.dataset.seat;
      localStorage.setItem("chibi_seat", mySeatId);
      const res = await transport.joinSeat(mySeatId, mySeatId.toUpperCase());
      simState = res.state;
      currentFace = { ...simState.actors[mySeatId].face_spec };
      document.getElementById("modalBackdrop").classList.remove("open");
      setBanner(`Playing live as ${simState.actors[mySeatId].name}!`);
      renderAll();
    });
  });
}

function openPetroglyphModal() {
  const stones = simState.petroglyphs || [];
  const rows = stones.length
    ? stones.map((s) => `<div class="camp-section"><strong>${s.kind}: ${s.title}</strong><div>${(s.glyph_sig || []).map((g) => glyphLookup[g] || g).join(" ")} • ${s.season_stamp}</div><div style="color:var(--muted)">Ensemble: ${(s.instruments_used || []).map((i) => instEmojiLookup[i] || i).join(" ")}</div></div>`).join("")
    : `<div class="camp-section">No carvings yet. Lock a Full Moon Bonfire Anthem or hold a Winter Fool's Tribunal!</div>`;
  document.getElementById("modalBody").innerHTML = `${rows}<button class="btn-pill" id="runTribunalBtn">🎭 Hold Winter Fool's Tribunal</button>`;
  document.getElementById("modalTitle").textContent = "🗿 Camp Petroglyph Wall";
  document.getElementById("modalBackdrop").classList.add("open");
  document.getElementById("runTribunalBtn").addEventListener("click", async () => {
    const res = await transport.runTribunal();
    simState = res.state;
    maybeQueueSceneSnapshot(res, mySeatId, ["TRIBUNAL"]);
    (res.npc_replies || []).forEach((rep) => pushNpcBubble(rep));
    setBanner("🎭 Fool's Tribunal pardoned old grudges & carved a new Petroglyph!");
    renderAll(); openPetroglyphModal();
  });
}

function openCampModal() {
  const sk = simState.skills[mySeatId] || simState.skills.mira;
  const labels = manifest.skills.labels;
  const skillRows = manifest.skills.keys.map((k) => {
    const val = sk.skills[k];
    return `<div class="skill-bar-row"><span style="width:82px;">${labels[k]}</span><div class="skill-bar-track"><div class="skill-bar-fill" style="width:${val}%"></div></div><span style="width:32px;text-align:right;">${val.toFixed(0)}</span></div>`;
  }).join("");

  const ecoRows = Object.values(simState.ecology_relations || {}).map((e) =>
    `${e.domain_id.toUpperCase()}: <strong>${e.mood}</strong> (${Math.round((e.herd_stock ?? 0.75) * 100)}%)`
  ).join(" • ");

  const zoneRows = simState.camp_zones.map((z) => {
    const tiers = ["PUBLIC", "FRIEND", "OWNER"];
    const nextTier = tiers[(tiers.indexOf(z.access_tier) + 1) % tiers.length];
    return `<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
      <span>${z.label} (${z.access_tier})${z.locked_out_actors.length ? " ⛔" : ""}</span>
      <button class="btn-pill zone-toggle" data-zone="${z.zone_id}" data-next="${nextTier}">-> ${nextTier}</button>
    </div>`;
  }).join("");

  const offerRows = (simState.trade_offers || []).slice(0, 4).map((o) =>
    `<div>${o.status}: ${SATCHEL_ICONS[o.offer_recipe_id] || o.offer_recipe_id}${o.mark_custom_id ? "🏺" : ""} for ${o.want_qty}×${SATCHEL_ICONS[o.want_item] || o.want_item}</div>`
  ).join("") || "<div style='color:var(--muted)'>Tap a Satchel item to list it on Lina's Trade Mat.</div>";

  const activeNormMap = {};
  (simState.tribal_norms || []).forEach((n) => { activeNormMap[n.norm_id] = n; });
  const normRows = (manifest.cultural_norms || []).map((n) => {
    const cur = activeNormMap[n.id];
    const isOn = Boolean(cur && cur.active);
    return `<div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
      <span>${n.emoji} ${n.label}${isOn ? ` (by ${cur.set_by})` : ""}</span>
      <button class="btn-pill norm-toggle" data-norm="${n.id}" data-next="${isOn ? "0" : "1"}">${isOn ? "Lift" : "Set"}</button>
    </div>`;
  }).join("");

  const visitorRows = (simState.visitors || []).length
    ? (simState.visitors || []).map((v) =>
        `🛶 ${v.visitor_id} — ${v.origin_tribe_id}${v.braided_ikaro_id ? " ✨ Creole" : ""}`
      ).join(" • ")
    : "No visiting canoes docked yet.";

  const body = document.getElementById("modalBody");
  body.innerHTML = `
    <div class="camp-section">
      <strong>Shamanic Cultural Norms & Taboos (Multi-Shaman)</strong>
      ${normRows}
    </div>
    <div class="camp-section">
      <strong>Animistic Ecology & Carrying Capacity</strong>
      <div>${ecoRows}</div>
    </div>
    <div class="camp-section">
      <strong>Social Storage • Reciprocity Credits (Spoil: -${simState.season_decay}/cycle)</strong>
      <div>${(simState.reciprocity_credits || []).length ? simState.reciprocity_credits.map((c) => `${c.debtor_id.toUpperCase()}: +${c.credit.toFixed(1)} 💞`).join(" • ") : "Share fresh food before it spoils to bank durable goodwill!"}</div>
    </div>
    <div class="camp-section">
      <strong>${mySeatId.toUpperCase()} Skills (${sk.total.toFixed(1)} / ${sk.cap}) • ${sk.reputation_title}</strong>
      ${skillRows}
    </div>
    <div class="camp-section">
      <strong>Homestead Zone Membranes</strong>
      ${zoneRows}
    </div>
    <div class="camp-section">
      <strong>Hearth Keeper Trade Mat & Camp Controls</strong>
      ${offerRows}
      <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:4px;">
        <button class="btn-pill" id="runOvernightBtn">🛶 Visitors</button>
        <button class="btn-pill" id="coldHearthBtn">🌧️ Cold Hearth</button>
        <button class="btn-pill" id="toggleAmbientBtn">${ambientEnabled ? "⏸ Banter" : "▶ Banter"}</button>
        <button class="btn-pill" id="openLogBtn">📊 Research Log</button>
      </div>
    </div>
    <div class="camp-section">
      <strong>Tribe Cultural Passport (Inter-Tribal Canoes)</strong>
      <div style="color:var(--muted)">Exchange active Ikaro, top slang memes, latest Anthem &amp; a trade-mat outfit (&lt;1.5 KB JSON).</div>
      <div style="display:flex;gap:4px;flex-wrap:wrap;">
        <button class="btn-pill" id="exportPassportBtn">📜 Export Passport</button>
        <button class="btn-pill" id="copyPassportBtn">📋 Copy</button>
        <button class="btn-pill" id="downloadPassportBtn">💾 Download</button>
      </div>
      <div id="passportStatus"></div>
      <textarea id="passportOut" class="passport-box" readonly placeholder="Exported passport JSON appears here..."></textarea>
      <div style="color:var(--muted);font-size:10px;">Import a visiting camp's passport:</div>
      <textarea id="passportIn" class="passport-box" placeholder="Paste a visiting tribe's passport JSON here..."></textarea>
      <button class="btn-pill" id="importPassportBtn">📥 Dock Visiting Canoe</button>
      <div style="color:var(--muted)">${visitorRows}</div>
    </div>`;

  document.getElementById("modalTitle").textContent = "🏕️ Camp Spirits, Skills & Trade";
  document.getElementById("modalBackdrop").classList.add("open");

  body.querySelectorAll(".norm-toggle").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await transport.setCulturalNorm({
        actor_id: mySeatId, norm_id: btn.dataset.norm, active: btn.dataset.next === "1",
      });
      simState = res.state;
      setBanner(res.outcome_tag);
      openCampModal();
    });
  });
  body.querySelectorAll(".zone-toggle").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const res = await transport.updateZonePolicy({ zone_id: btn.dataset.zone, access_tier: btn.dataset.next });
      simState = res.state; openCampModal();
    });
  });
  document.getElementById("runOvernightBtn").addEventListener("click", async () => {
    const res = await transport.simulateOvernight();
    simState = res.state;
    (res.visitor_beats || []).forEach((b) => pushNpcBubble(b));
    setBanner(`Overnight: ${res.outcome_tag}`);
    renderAll(); openCampModal();
  });
  document.getElementById("coldHearthBtn").addEventListener("click", async () => {
    const res = await transport.startColdHearth();
    simState = res.state;
    (res.npc_replies || []).forEach((b) => pushNpcBubble(b));
    document.getElementById("modalBackdrop").classList.remove("open");
    renderAll();
  });
  document.getElementById("toggleAmbientBtn").addEventListener("click", () => {
    ambientEnabled = !ambientEnabled; openCampModal();
  });
  document.getElementById("openLogBtn").addEventListener("click", openLogModal);
  const passportStatus = () => document.getElementById("passportStatus");
  document.getElementById("exportPassportBtn").addEventListener("click", async () => {
    try {
      const packet = await transport.fetchPassport();
      const raw = JSON.stringify(packet);
      const bytes = new Blob([raw]).size;
      document.getElementById("passportOut").value = raw;
      passportStatus().textContent =
        `📜 Passport ready — ${bytes} bytes (hash ${packet.passport_hash}).`;
    } catch (err) {
      passportStatus().textContent = `Export failed: ${err.message}`;
    }
  });
  document.getElementById("copyPassportBtn").addEventListener("click", async () => {
    const raw = document.getElementById("passportOut").value;
    if (!raw) { passportStatus().textContent = "Export a passport first."; return; }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(raw);
        passportStatus().textContent = "📋 Passport JSON copied.";
      } else {
        document.getElementById("passportOut").select();
        passportStatus().textContent = "Select the JSON above & copy manually.";
      }
    } catch {
      document.getElementById("passportOut").select();
      passportStatus().textContent = "Select the JSON above & copy manually.";
    }
  });
  document.getElementById("downloadPassportBtn").addEventListener("click", () => {
    const raw = document.getElementById("passportOut").value;
    if (!raw) { passportStatus().textContent = "Export a passport first."; return; }
    const blob = new Blob([raw], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "chibi_tribes_passport.json";
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 2000);
    passportStatus().textContent = "💾 Passport downloaded.";
  });
  document.getElementById("importPassportBtn").addEventListener("click", async () => {
    const raw = (document.getElementById("passportIn").value || "").trim();
    if (!raw) { passportStatus().textContent = "Paste a passport JSON packet first."; return; }
    let packet;
    try {
      packet = JSON.parse(raw);
    } catch {
      passportStatus().textContent = "Invalid JSON — check the pasted passport.";
      return;
    }
    try {
      const res = await transport.importPassport(packet);
      simState = res.state;
      indexCustomPixels(simState);
      const origin = (res.visitor && res.visitor.origin_tribe_id) || packet.origin_tribe_id || "visitor";
      const braided = res.braided_ikaro_id ? " ✨ Creole Ikaro braided!" : "";
      const rejected = (res.rejected_items || []).length ? ` (${res.rejected_items.length} item(s) rejected)` : "";
      const warned = (res.lineage_warnings || []).length ? ` (${res.lineage_warnings.length} lineage warning(s))` : "";
      const msg = res.already_docked
        ? `🛶 Canoe from ${origin} was already docked.`
        : `📜 Canoe from ${origin} docked!${braided}${rejected}${warned}`;
      setBanner(msg);
      renderAll();
      openCampModal();
      const st = passportStatus();
      if (st) st.textContent = msg;
    } catch (err) {
      passportStatus().textContent = `Import failed: ${err.message}`;
    }
  });
}

function focusGlyphKeyboard() {
  activeTab = "world";
  renderTabs();
  renderKeyboardBody();
  const body = document.getElementById("keyboardBody");
  if (!body) return;
  if (!body.hasAttribute("tabindex")) body.setAttribute("tabindex", "-1");
  try {
    body.scrollIntoView({ block: "nearest" });
    body.focus({ preventScroll: true });
  } catch { /* ignore focus quirks */ }
}

function applyComicReplayFromHash() {
  const rawHash = window.location.hash || "";
  if (!rawHash.startsWith("#s=")) return;
  if (rawHash === lastReplayHash) return;
  lastReplayHash = rawHash;
  const decoded = unpackComicShareHash(rawHash);
  if (!decoded || !decoded.beats.length) {
    setBanner("Invalid or oversized comic replay link.");
    return;
  }
  activeTab = "world";
  renderTabs();
  renderKeyboardBody();
  openComicModal(decoded.beats, { replay: true });
  setBanner("🎞️ Replaying a shared campfire comic — reply with glyphs!");
}

function openComicModal(beatsOverride = null, options = {}) {
  const isReplay = Boolean(options.replay);
  const beats = Array.isArray(beatsOverride) ? beatsOverride : commEvents;
  const frames = isReplay ? [] : sceneSnapshots;
  const stamp = `${isReplay ? "SHARED REPLAY • " : ""}DAY ${simState.day} ${simState.season} • ${simState.biome.replace("_", " ")}`;
  const canvas = renderFourPanelComic(beats, glyphLookup, stamp, frames);
  const body = document.getElementById("modalBody");
  const sceneCount = Math.min(4, frames.length);
  const sceneHint = isReplay
    ? "Shared replay • portrait renderer"
    : (frames.length >= 4
      ? `${sceneCount}/4 live clearing scene snapshots`
      : `${sceneCount}/4 scene snapshots — portrait fallback until 4 dramatic beats`);
  const replayAction = isReplay
    ? `<button class="btn-pill" id="replayReplyAction">⌨ Reply with Glyphs</button>`
    : "";
  body.innerHTML = `<img src="${canvas.toDataURL("image/png")}" alt="4-Panel Pixel Comic" />
    <div class="vessel-hint" style="margin:4px 0;white-space:normal;">🎞️ ${sceneHint}</div>
    <div style="display:flex;gap:4px;flex-wrap:wrap;">
      <button class="btn-pill" id="shareComicAction">Share / Save PNG</button>
      <button class="btn-pill" id="copyReplayLinkBtn">🔗 Copy Replay Link</button>
      ${replayAction}
    </div>
    <input id="replayLinkOut" class="passport-box" readonly placeholder="Replay link appears here..." />
    <div id="replayLinkStatus" class="vessel-hint" style="white-space:normal;"></div>`;
  document.getElementById("modalTitle").textContent = isReplay ? "🎞️ Shared Comic Replay" : "4-Panel Pixel Comic";
  document.getElementById("modalBackdrop").classList.add("open");
  document.getElementById("shareComicAction").addEventListener("click", () => shareOrDownloadComic(canvas));
  document.getElementById("copyReplayLinkBtn").addEventListener("click", async () => {
    const status = document.getElementById("replayLinkStatus");
    const out = document.getElementById("replayLinkOut");
    const token = packComicShareHash(beats);
    if (!token) {
      status.textContent = "No dramatic beats to link yet — play a beat first!";
      return;
    }
    const link = `${window.location.origin}${window.location.pathname}#s=${token}`;
    out.value = link;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(link);
        status.textContent = "🔗 Replay link copied to clipboard.";
      } else {
        out.select();
        status.textContent = "Select the link above and copy it.";
      }
    } catch {
      out.select();
      status.textContent = "Select the link above and copy it.";
    }
  });
  const replyBtn = document.getElementById("replayReplyAction");
  if (replyBtn) {
    replyBtn.addEventListener("click", () => {
      document.getElementById("modalBackdrop").classList.remove("open");
      focusGlyphKeyboard();
    });
  }
}

function openLogModal() {
  const body = document.getElementById("modalBody");
  body.innerHTML = `<pre class="log-box">${JSON.stringify({
    state_rev: simState.state_rev,
    connected_seats: simState.connected_seats,
    season: simState.season, day: simState.day, day_phase: simState.day_phase,
    ensemble: simState.ensemble, kuramoto_r: simState.kuramoto_r,
    ecology: simState.ecology_relations, events: commEvents.slice(-8),
  }, null, 2)}</pre>`;
  document.getElementById("modalTitle").textContent = `📊 comm_events & Live Sync (${commEvents.length})`;
  document.getElementById("modalBackdrop").classList.add("open");
}

init();
