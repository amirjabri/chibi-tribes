/**
 * Chibi Tribes — Unified Mobile-Portrait Glyphlang Keyboard, Crafting & Clearing App.
 */
import { HttpSyncTransport } from "./transport.js";
import { playMembraneProsody, playKeyTap } from "./synth.js";
import { drawChibiHead, drawChibiSprite } from "./face_renderer.js";
import { renderFourPanelComic, shareOrDownloadComic } from "./comic_exporter.js";

const transport = new HttpSyncTransport("");

const MEMBRANES = ["AURA_SKIN", "DASHED_SHELL", "ROOT_BARRIER", "OSMOTIC_VEIL", "SANCTUARY_SHELL"];
const MEM_WRAP = {
  AURA_SKIN: ["(", ")"],
  DASHED_SHELL: ["<", ">"],
  ROOT_BARRIER: ["[", "]"],
  OSMOTIC_VEIL: ["{", "}"],
  SANCTUARY_SHELL: ["(*", "*)"],
};
const SATCHEL_ICONS = {
  berry: "🍓", herb: "🌿", water: "💧", wood: "🪵", clay: "🧱",
  berry_stew: "🥣", burnt_stew: "🍲🔥", herbal_salve: "🩹",
  calm_tea: "🍵", biochar: "🪨", kula_vessel: "⚱️",
};
const PROP_POS = {
  berry_bush: [0.16, 0.34],
  herb_patch: [0.84, 0.32],
  campfire:   [0.50, 0.56],
  stream:     [0.86, 0.62],
  woodpile:   [0.14, 0.62],
  clay_bank:  [0.72, 0.82],
  tent:       [0.24, 0.24],
};
const PAD_PALETTE = ["transparent", "#1c130d", "#f4efe1", "#e4665c", "#f0a943", "#6eb567", "#57e2c2", "#8b5fbf"];

let manifest = null;
let glyphLookup = {};
let simState = null;
let commEvents = [];
let activeTab = "world";
let selectedMembrane = "AURA_SKIN";
let selectedTarget = null;
let selectedPin = null;
let selectedSatchelItems = [];
let composeGlyphs = [];
let composeStartMs = 0;
let backspaceCount = 0;
let currentFace = { eye: 0, brow: 0, mouth: 0, accent: 0 };
let liveBubbles = {}; // actor_id -> { emojis, membrane, until }
let padPixels = new Array(256).fill(0);
let padColor = 3;

const clearingCanvas = document.getElementById("clearingCanvas");
const clearingCtx = clearingCanvas.getContext("2d");
const facePreviewCanvas = document.getElementById("facePreviewCanvas");
const facePreviewCtx = facePreviewCanvas.getContext("2d");

async function init() {
  manifest = await (await fetch("/assets/atlas_manifest.json")).json();
  manifest.glyphs.forEach((g) => { glyphLookup[g.code] = g.emoji; });

  const data = await transport.fetchState();
  simState = data.state;
  commEvents = data.events || [];
  if (simState.actors.mira) currentFace = { ...simState.actors.mira.face_spec };

  bindUI();
  renderAll();
  requestAnimationFrame(drawLoop);
}

function bindUI() {
  document.getElementById("bubblePreview").addEventListener("click", () => {
    const idx = (MEMBRANES.indexOf(selectedMembrane) + 1) % MEMBRANES.length;
    selectedMembrane = MEMBRANES[idx];
    playMembraneProsody(selectedMembrane);
    renderComposeBar();
  });

  document.getElementById("bkspBtn").addEventListener("click", () => {
    if (composeGlyphs.length) {
      composeGlyphs.pop();
      backspaceCount += 1;
      playKeyTap();
      renderComposeBar();
    }
  });

  document.getElementById("sendBtn").addEventListener("click", () => sendCurrentUtterance(false));

  document.getElementById("faceBtn").addEventListener("click", () => {
    activeTab = "face";
    renderTabs();
    renderKeyboardBody();
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab;
      playKeyTap();
      renderTabs();
      renderKeyboardBody();
    });
  });

  clearingCanvas.addEventListener("pointerdown", (ev) => {
    if (!simState) return;
    const rect = clearingCanvas.getBoundingClientRect();
    const nx = (ev.clientX - rect.left) / rect.width;
    const ny = (ev.clientY - rect.top) / rect.height;

    // Hit test NPCs first
    for (const [id, act] of Object.entries(simState.actors)) {
      if (id === "mira") continue;
      if (Math.hypot(act.x - nx, act.y - ny) < 0.11) {
        selectedTarget = id;
        selectedPin = null;
        playKeyTap();
        renderSmartBar();
        setBanner(`Targeted ${act.name} (${act.role})`);
        return;
      }
    }
    // Hit test Props
    for (const [pid, [px, py]] of Object.entries(PROP_POS)) {
      if (Math.hypot(px - nx, py - ny) < 0.11) {
        selectedPin = pid;
        selectedTarget = null;
        playKeyTap();
        renderSmartBar();
        setBanner(`Pinned ${simState.props[pid].label} (${simState.props[pid].charges} charges)`);
        return;
      }
    }
  });

  document.getElementById("dramaBtn").addEventListener("click", triggerDramaDemo);
  document.getElementById("comicBtn").addEventListener("click", openComicModal);
  document.getElementById("logBtn").addEventListener("click", openLogModal);
  document.getElementById("closeModalBtn").addEventListener("click", () => {
    document.getElementById("modalBackdrop").classList.remove("open");
  });
}

function setBanner(text) {
  document.getElementById("bannerText").textContent = text;
}

function pushGlyph(code) {
  if (!composeStartMs) composeStartMs = performance.now();
  if (composeGlyphs.length >= 4) composeGlyphs.shift();
  composeGlyphs.push(code);
  playKeyTap();
  renderComposeBar();
}

async function sendCurrentUtterance(predictiveHit = false) {
  if (!composeGlyphs.length && !selectedPin) return;
  const elapsed = composeStartMs ? Math.round(performance.now() - composeStartMs) : 0;
  playMembraneProsody(selectedMembrane);

  const res = await transport.sendUtterance({
    speaker_id: "mira",
    glyph_seq: composeGlyphs.length ? composeGlyphs : ["WORLD_PIN"],
    membrane_kind: selectedMembrane,
    face_spec: currentFace,
    pose_id: "GESTURE",
    target_id: selectedTarget,
    pin_prop: selectedPin,
    items_used: selectedSatchelItems,
    compose_ms: elapsed,
    predictive_hit: predictiveHit,
    backspace_count: backspaceCount,
  });

  simState = res.state;
  const emojis = (composeGlyphs.length ? composeGlyphs : ["WORLD_PIN"]).map((c) => glyphLookup[c] || c).join(" ");
  liveBubbles.mira = { emojis, membrane: selectedMembrane, until: performance.now() + 4200 };

  commEvents.push({
    tick: res.tick,
    speaker_id: "mira",
    glyph_seq: [...composeGlyphs],
    membrane_kind: selectedMembrane,
    face_spec: { ...currentFace },
    outcome_tag: res.outcome_tag,
  });

  (res.npc_replies || []).forEach((rep) => {
    const repEmojis = (rep.glyph_seq || []).map((c) => glyphLookup[c] || c).join(" ");
    liveBubbles[rep.speaker_id] = { emojis: repEmojis, membrane: rep.membrane_kind, until: performance.now() + 4800 };
    commEvents.push(rep);
  });

  setBanner(`Tick #${res.tick}: ${res.outcome_tag}${res.comedy_highlight ? " ✨ COMIC READY!" : ""}`);
  document.getElementById("comicBtn").classList.toggle("highlight", Boolean(res.comedy_highlight));

  composeGlyphs = [];
  selectedSatchelItems = [];
  composeStartMs = 0;
  backspaceCount = 0;
  renderAll();
}

async function triggerDramaDemo() {
  // Chaotic Burnt Stew or Hoard Callout showcase
  currentFace = { eye: 4, brow: 4, mouth: 1, accent: 3 };
  selectedPin = "campfire";
  selectedSatchelItems = ["berry", "water"];
  composeGlyphs = ["CRAFT", "MEAL", "CLOWN"];
  selectedMembrane = "AURA_SKIN";
  await sendCurrentUtterance(true);
}

function renderAll() {
  renderFaceBadge();
  renderSatchel();
  renderComposeBar();
  renderSmartBar();
  renderTabs();
  renderKeyboardBody();
}

function renderFaceBadge() {
  facePreviewCtx.clearRect(0, 0, 40, 40);
  drawChibiHead(facePreviewCtx, 20, 22, 1.5, "mira", currentFace);
}

function renderSatchel() {
  const bar = document.getElementById("satchelBar");
  bar.innerHTML = "";
  Object.entries(simState.satchel).forEach(([k, qty]) => {
    if (qty <= 0) return;
    const btn = document.createElement("button");
    btn.className = "satchel-item" + (selectedSatchelItems.includes(k) ? " active" : "");
    btn.textContent = `${SATCHEL_ICONS[k] || "📦"} ${qty}`;
    btn.title = k;
    btn.addEventListener("click", () => {
      if (selectedSatchelItems.includes(k)) {
        selectedSatchelItems = selectedSatchelItems.filter((x) => x !== k);
      } else {
        selectedSatchelItems.push(k);
      }
      playKeyTap();
      renderSatchel();
      renderSmartBar();
    });
    bar.appendChild(btn);
  });
}

function renderComposeBar() {
  const box = document.getElementById("bubblePreview");
  box.className = `bubble-preview ${selectedMembrane}`;
  const [l, r] = MEM_WRAP[selectedMembrane];
  const parts = composeGlyphs.map((c) => glyphLookup[c] || c);
  if (selectedPin && simState.props[selectedPin]) parts.push(`📍${simState.props[selectedPin].emoji}`);
  box.textContent = parts.length ? `${l} ${parts.join(" ")} ${r}` : `${l} Tap glyphs or clearing... ${r}`;
}

function renderSmartBar() {
  const bar = document.getElementById("smartBar");
  bar.innerHTML = "";
  const suggestions = [];

  if (selectedPin === "campfire") {
    suggestions.push({ label: "🔨 Cook Stew", glyphs: ["CRAFT", "MEAL"], items: ["berry", "water"] });
    suggestions.push({ label: "🪨 Make Biochar", glyphs: ["CRAFT", "HEARTH"], items: ["wood"] });
  } else if (selectedPin === "berry_bush" || selectedPin === "herb_patch") {
    suggestions.push({ label: "✊ Harvest", glyphs: ["TAKE", "SPROUT"], items: [] });
    suggestions.push({ label: "💧 Water Bloom", glyphs: ["GIVE", "FLOW"], items: ["water"] });
    if ((simState.satchel.biochar || 0) > 0) {
      suggestions.push({ label: "🪨 Enrich Soil", glyphs: ["GIVE", "SPROUT"], items: ["biochar"] });
    }
  } else if (selectedPin === "stream") {
    suggestions.push({ label: "✊ Draw Water", glyphs: ["TAKE", "FLOW"], items: [] });
  } else if (selectedTarget === "zor") {
    suggestions.push({ label: "👀🚩 Call Out Hoard", glyphs: ["SIDE_EYE", "KULA", "RED_FLAG"], items: [] });
  } else {
    suggestions.push({ label: "🤲 Share Meal", glyphs: ["GIVE", "MEAL"], items: [] });
    suggestions.push({ label: "[🌙] Fallow Rest", glyphs: ["FALLOW"], membrane: "ROOT_BARRIER", items: [] });
  }

  suggestions.forEach((s) => {
    const chip = document.createElement("button");
    chip.className = "smart-chip";
    chip.textContent = s.label;
    chip.addEventListener("click", async () => {
      composeGlyphs = [...s.glyphs];
      selectedSatchelItems = [...s.items];
      if (s.membrane) selectedMembrane = s.membrane;
      await sendCurrentUtterance(true);
    });
    bar.appendChild(chip);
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
    // Presets strip + 4-part mixer
    const presetRow = document.createElement("div");
    presetRow.className = "mixer-row";
    manifest.face_presets.slice(0, 6).forEach((p) => {
      const b = document.createElement("button");
      b.className = "mixer-btn";
      b.textContent = p.name;
      b.addEventListener("click", () => {
        currentFace = { eye: p.eye, brow: p.brow, mouth: p.mouth, accent: p.accent };
        playKeyTap();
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
      tag.className = "mixer-label";
      tag.textContent = lbl;
      row.appendChild(tag);
      manifest.face_layers[listKey].slice(0, 6).forEach((name, idx) => {
        const b = document.createElement("button");
        b.className = "mixer-btn" + (currentFace[key] === idx ? " active" : "");
        b.textContent = name.slice(0, 5);
        b.addEventListener("click", () => {
          currentFace[key] = idx;
          playKeyTap();
          renderFaceBadge();
          renderKeyboardBody();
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
        <div><strong>16x16 Custom Slang Pad</strong></div>
        <div class="palette-row" id="paletteRow"></div>
        <input id="slangName" type="text" placeholder="Slang name (e.g. Burnt Stew)" style="padding:4px;background:#0f2018;color:#f4efe1;border:1px solid #8a723d;border-radius:4px;" />
        <button class="btn-pill" id="saveSlangBtn">Save & Send Slang</button>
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
    window.addEventListener("pointerup", () => { drawing = false; }, { once: false });

    const palRow = document.getElementById("paletteRow");
    PAD_PALETTE.forEach((col, i) => {
      const sw = document.createElement("div");
      sw.className = "swatch" + (i === padColor ? " active" : "");
      sw.style.background = i === 0 ? "repeating-conic-gradient(#333 0% 25%, #555 0% 50%) 50%/8px 8px" : col;
      sw.addEventListener("click", () => { padColor = i; renderKeyboardBody(); });
      palRow.appendChild(sw);
    });

    document.getElementById("saveSlangBtn").addEventListener("click", async () => {
      const label = document.getElementById("slangName").value.trim() || "Tribe Slang";
      const res = await transport.saveCustomGlyph({
        label,
        author_id: "mira",
        base_anchors: ["MEAL", "CLOWN"],
        pixels: padPixels,
      });
      glyphLookup[res.custom_glyph.custom_id] = "🎨";
      pushGlyph(res.custom_glyph.custom_id);
      await sendCurrentUtterance(false);
    });
    return;
  }

  const grid = document.createElement("div");
  grid.className = "key-grid";
  let items = [];
  if (activeTab === "recents") {
    items = manifest.glyphs.slice(0, 12);
  } else {
    items = manifest.glyphs.filter((g) => g.cat === activeTab);
  }
  items.forEach((g) => {
    const k = document.createElement("button");
    k.className = "glyph-key";
    k.innerHTML = `${g.emoji}<span class="sub">${g.code.slice(0, 6)}</span>`;
    k.addEventListener("click", () => pushGlyph(g.code));
    grid.appendChild(k);
  });
  body.appendChild(grid);
}

function drawLoop(ts) {
  if (simState) {
    const w = clearingCanvas.width;
    const h = clearingCanvas.height;
    clearingCtx.imageSmoothingEnabled = false;

    // Forest grass clearing
    clearingCtx.fillStyle = "#22442e";
    clearingCtx.fillRect(0, 0, w, h);
    clearingCtx.fillStyle = "#3b4c32";
    clearingCtx.beginPath();
    clearingCtx.ellipse(w * 0.5, h * 0.56, w * 0.34, h * 0.25, 0, 0, Math.PI * 2);
    clearingCtx.fill();

    // Stream ribbon on right
    clearingCtx.fillStyle = "#3a89a8";
    clearingCtx.fillRect(w * 0.80, 0, w * 0.20, h);

    // Draw props
    Object.entries(PROP_POS).forEach(([pid, [px, py]]) => {
      const prop = simState.props[pid];
      const cx = px * w, cy = py * h;
      if (selectedPin === pid) {
        clearingCtx.strokeStyle = "#57e2c2";
        clearingCtx.lineWidth = 2;
        clearingCtx.strokeRect(cx - 18, cy - 18, 36, 36);
      }
      clearingCtx.font = "22px sans-serif";
      clearingCtx.textAlign = "center";
      clearingCtx.fillText(prop.emoji, cx, cy + 7);
      if (prop.enriched) {
        clearingCtx.fillStyle = "#ffe066";
        clearingCtx.fillRect(cx + 10, cy - 14, 4, 4);
      }
    });

    // Pointer tether beam
    if (selectedPin && PROP_POS[selectedPin]) {
      const m = simState.actors.mira;
      const [px, py] = PROP_POS[selectedPin];
      clearingCtx.strokeStyle = "#57e2c2";
      clearingCtx.setLineDash([5, 4]);
      clearingCtx.beginPath();
      clearingCtx.moveTo(m.x * w, m.y * h);
      clearingCtx.lineTo(px * w, py * h);
      clearingCtx.stroke();
      clearingCtx.setLineDash([]);
    }

    // Draw chibi actors
    const bob = Math.sin(ts / 260) > 0 ? 1 : 0;
    Object.entries(simState.actors).forEach(([id, act]) => {
      const ax = act.x * w, ay = act.y * h;
      const face = id === "mira" ? currentFace : act.face_spec;
      if (selectedTarget === id) {
        clearingCtx.strokeStyle = "#d9b25f";
        clearingCtx.lineWidth = 2;
        clearingCtx.beginPath();
        clearingCtx.arc(ax, ay + 6, 22, 0, Math.PI * 2);
        clearingCtx.stroke();
      }
      drawChibiSprite(clearingCtx, ax, ay, 1.4, id, face, bob);
      clearingCtx.fillStyle = "#f4efe1";
      clearingCtx.font = "bold 10px monospace";
      clearingCtx.textAlign = "center";
      clearingCtx.fillText(act.name, ax, ay + 31);

      // Active speech bubble
      const b = liveBubbles[id];
      if (b && b.until > ts) {
        const bw = Math.max(54, b.emojis.length * 14);
        clearingCtx.fillStyle = "#f4efe1";
        clearingCtx.fillRect(ax - bw / 2, ay - 56, bw, 26);
        clearingCtx.strokeStyle = b.membrane === "ROOT_BARRIER" ? "#e4665c" : "#173024";
        clearingCtx.lineWidth = 2;
        clearingCtx.strokeRect(ax - bw / 2, ay - 56, bw, 26);
        clearingCtx.fillStyle = "#111";
        clearingCtx.font = "15px sans-serif";
        clearingCtx.fillText(b.emojis, ax, ay - 38);
      }
    });
  }
  requestAnimationFrame(drawLoop);
}

function openComicModal() {
  const canvas = renderFourPanelComic(commEvents, glyphLookup);
  const body = document.getElementById("modalBody");
  body.innerHTML = `<img src="${canvas.toDataURL("image/png")}" alt="4-Panel Pixel Comic" />
    <button class="btn-pill" id="shareComicAction">Share / Save PNG</button>`;
  document.getElementById("modalTitle").textContent = "4-Panel Pixel Comic";
  document.getElementById("modalBackdrop").classList.add("open");
  document.getElementById("shareComicAction").addEventListener("click", () => shareOrDownloadComic(canvas));
}

function openLogModal() {
  const body = document.getElementById("modalBody");
  body.innerHTML = `<pre class="log-box">${JSON.stringify(commEvents.slice(-15), null, 2)}</pre>`;
  document.getElementById("modalTitle").textContent = `comm_events Telemetry (${commEvents.length})`;
  document.getElementById("modalBackdrop").classList.add("open");
}

init();
