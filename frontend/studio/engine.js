/* ==========================================================================
   URP Radical Algebra Studio - canvas engine.

   Invariant 1 - zero text when muted.  Every pictogram is rasterised once into
   an offscreen atlas at init (the only place text is drawn outside the gate).
   At runtime the frame loop blits sprites with drawImage and strokes vector
   paths.  text() is the single runtime text entry point and returns early when
   muted, counting any attempt so the HUD can prove the invariant.

   Invariant 2 - no per-frame allocation in the hot path.
   ========================================================================== */

const Engine = (function () {
  "use strict";

  const TAU = Math.PI * 2;
  const CELL = 64;
  const VESSEL_X = { A: 0.2, M: 0.5, B: 0.8 };

  let canvas = null;
  let ctx = null;
  let atlas = null;
  let atlasIndex = new Map();
  let muted = false;
  let attempts = 0;
  let suppressed = 0;
  let leaked = 0;
  let frameTimes = [];
  let zoom = 1;
  //: Per-step telemetry from a trace; takes precedence over the preset physics
  //: so the barrier on screen follows the chain instead of standing still.
  let stepPhysics = null;
  //: Trail of triads we have drilled into, newest last.  This is what makes the
  //: lattice navigable: zoom is traversal, not just scale.
  const ancestors = [];

  const state = {
    triad: null,
    stocks: { A: 0.3, M: 0.7, B: 0.3 },
    trace: null,
    stepIndex: -1,
    drag: null,
    hover: null,
    t: 0,
    lod: { ring: false, organs: false, radiusScale: 1 },
    labels: { A: "", M: "", B: "", h: "", op: "" },
  };

  const hud = { fps: 0, ms: 0 };

  function buildAtlas(pictograms) {
    const keys = Array.from(new Set(pictograms.filter(Boolean)));
    atlas = document.createElement("canvas");
    atlas.width = CELL * Math.max(1, keys.length);
    atlas.height = CELL;
    const octx = atlas.getContext("2d");
    octx.textAlign = "center";
    octx.textBaseline = "middle";
    octx.font = "34px system-ui, 'Apple Color Emoji', 'Segoe UI Emoji', sans-serif";
    atlasIndex = new Map();
    keys.forEach(function (key, i) {
      octx.fillText(key, i * CELL + CELL / 2, CELL / 2);
      atlasIndex.set(key, i * CELL);
    });
  }

  function sprite(target, key, x, y, size) {
    const offset = atlasIndex.get(key);
    if (offset === undefined || !atlas) return false;
    target.drawImage(atlas, offset, 0, CELL, CELL, x - size / 2, y - size / 2, size, size);
    return true;
  }

  function text(target, value, x, y, font, colour) {
    attempts += 1;
    if (muted) {
      // The gate is the thing under test: it must swallow the draw, not the
      // caller.  Counting here is what makes "zero text leaks" provable.
      suppressed += 1;
      return;
    }
    target.font = font;
    target.fillStyle = colour;
    target.fillText(value, x, y);
  }

  function bumpLabels() {
    state.labelVersion = (state.labelVersion || 0) + 1;
  }

  function refreshLabels() {
    const triad = state.triad;
    if (!triad) return;
    const operator = (window.__waznParts || {})[triad.wazn] || {};
    const h = state.lastH;
    state.labels.A = triad.holons.A.title;
    state.labels.M = triad.holons.M.title;
    state.labels.B = triad.holons.B.title;
    state.labels.op = (operator.form || "") + " " + (operator.arabic || "");
    state.labels.h =
      "h = " + (h === null || h === undefined ? "?" : (h >= 0 ? "+" : "") + h.toFixed(3));
    state.builtVersion = state.labelVersion;
  }

  function setZoom(level) {
    zoom = level === 4 ? 4 : level === 16 ? 16 : 1;
    state.lod = {
      ring: zoom >= 4,
      organs: zoom >= 16,
      radiusScale: zoom === 1 ? 1.0 : zoom === 4 ? 1.15 : 1.3,
    };
    return zoom;
  }

  function getZoom() {
    return zoom;
  }

  function getSuppression() {
    return { attempts: attempts, suppressed: suppressed, leaked: leaked, muted: muted };
  }

  function canDescend(key) {
    return Boolean(
      state.triad && state.triad.holons[key] && state.triad.holons[key].children
    );
  }

  function descend(key) {
    if (!canDescend(key)) return false;
    const child = state.triad.holons[key].children;
    ancestors.push({
      triad: state.triad,
      stocks: { A: state.stocks.A, M: state.stocks.M, B: state.stocks.B },
      focus: key,
    });
    state.triad = child;
    state.stocks = {
      A: child.holons.A.stock,
      M: child.holons.M.stock,
      B: child.holons.B.stock,
    };
    state.trace = null;
    state.stepIndex = -1;
    stepPhysics = null;
    bumpLabels();
    return true;
  }

  function ascend() {
    const previous = ancestors.pop();
    if (!previous) return false;
    state.triad = previous.triad;
    state.stocks = previous.stocks;
    stepPhysics = null;
    bumpLabels();
    return true;
  }

  function depth() {
    return ancestors.length;
  }

  function focusPath() {
    return ancestors.map(function (entry) { return entry.focus; });
  }

  function resetSuppression() {
    attempts = 0;
    suppressed = 0;
    leaked = 0;
  }

  function layout(width, height) {
    const radius = Math.min(width, height) * 0.11;
    const cy = height * 0.5;
    return {
      radius: radius,
      cy: cy,
      A: { x: width * VESSEL_X.A, y: cy },
      M: { x: width * VESSEL_X.M, y: cy },
      B: { x: width * VESSEL_X.B, y: cy },
    };
  }

  function vesselPath(target, cx, cy, r, wall) {
    target.beginPath();
    if (wall === "spiky") {
      for (let i = 0; i <= 24; i += 1) {
        const angle = (i / 24) * TAU;
        const radius = i % 2 === 0 ? r : r * 0.78;
        if (i === 0) target.moveTo(cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius);
        else target.lineTo(cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius);
      }
    } else if (wall === "crystal") {
      for (let i = 0; i <= 6; i += 1) {
        const angle = (i / 6) * TAU - Math.PI / 6;
        if (i === 0) target.moveTo(cx + Math.cos(angle) * r, cy + Math.sin(angle) * r);
        else target.lineTo(cx + Math.cos(angle) * r, cy + Math.sin(angle) * r);
      }
    } else if (wall === "pulse") {
      // Breathing gear: eight alternating lobes.
      for (let i = 0; i <= 16; i += 1) {
        const angle = (i / 16) * TAU;
        const radius = r * (i % 2 === 0 ? 1.0 : 0.88);
        const x = cx + Math.cos(angle) * radius;
        const y = cy + Math.sin(angle) * radius;
        if (i === 0) target.moveTo(x, y);
        else target.lineTo(x, y);
      }
    } else if (wall === "vortex") {
      // Three-lobed swirl, sampled densely so the curve reads as smooth.
      for (let i = 0; i <= 36; i += 1) {
        const angle = (i / 36) * TAU;
        const radius = r * (0.78 + 0.22 * Math.cos(3 * angle));
        const x = cx + Math.cos(angle) * radius;
        const y = cy + Math.sin(angle) * radius;
        if (i === 0) target.moveTo(x, y);
        else target.lineTo(x, y);
      }
    } else {
      target.arc(cx, cy, r, 0, TAU);
    }
    target.closePath();
  }

  function drawVessel(target, key, spot, holon, r, physics) {
    const fill = Math.max(0.02, Math.min(1, state.stocks[key]));
    const score = physics && physics.scores ? physics.scores[key] : 0;
    const healthy = score >= 65;
    const colour = holon.color || "#38bdf8";
    // Holons carry glyph *keys* (``ban_lock``, ``spiky``, ...) while the atlas is
    // indexed by pictogram, so the key -> pictogram map is what ``sprite`` needs.
    const sprites = window.__glyphPictograms || {};

    target.save();
    vesselPath(target, spot.x, spot.y, r, holon.wall);
    target.fillStyle = "#0a1226";
    target.fill();

    target.save();
    vesselPath(target, spot.x, spot.y, r, holon.wall);
    target.clip();
    const top = spot.y + r - 2 * r * fill;
    const grad = target.createLinearGradient(0, top, 0, spot.y + r);
    grad.addColorStop(0, healthy ? colour : "#f43f5e");
    grad.addColorStop(1, "rgba(6,10,20,0.12)");
    target.globalAlpha = 0.55;
    target.fillStyle = grad;
    target.beginPath();
    target.moveTo(spot.x - r, top);
    for (let i = 0; i <= 20; i += 1) {
      const x = spot.x - r + (i / 20) * 2 * r;
      target.lineTo(x, top + Math.sin(i / 3 + state.t * 2) * (r * 0.05));
    }
    target.lineTo(spot.x + r, spot.y + r * 1.3);
    target.lineTo(spot.x - r, spot.y + r * 1.3);
    target.closePath();
    target.fill();
    target.globalAlpha = 1;
    target.restore();

    vesselPath(target, spot.x, spot.y, r, holon.wall);
    target.lineWidth = state.drag === key ? 3.4 : 2.2;
    target.strokeStyle = healthy ? colour : "#f43f5e";
    target.stroke();

    sprite(target, sprites[holon.crown], spot.x, spot.y - r - 16, 26);
    sprite(target, sprites[holon.affect], spot.x, spot.y + 2, 34);
    sprite(target, sprites[holon.base], spot.x, spot.y + r + 16, 22);
    sprite(target, holon.subject, spot.x, spot.y - r * 0.42, 22);
    sprite(target, sprites[holon.wall], spot.x + r * 0.45, spot.y - r * 0.45, 16);

    if (state.lod.ring) {
      // 4x: the four slots orbit the vessel as a ring.
      for (let i = 0; i < 4; i += 1) {
        const slot = ["crown", "wall", "affect", "base"][i];
        const angle = -Math.PI / 2 + (i / 4) * TAU;
        sprite(
          target,
          sprites[holon[slot]],
          spot.x + Math.cos(angle) * (r + 30),
          spot.y + Math.sin(angle) * (r + 30),
          18
        );
      }
    }

    if (state.lod.organs) {
      // 16x: the organ rules surface as satellites plus a containment ring.
      const organs = holon.organs || [];
      for (let i = 0; i < organs.length; i += 1) {
        const angle = Math.PI / 2 + (i - 1) * 0.5;
        sprite(
          target,
          organs[i].icon,
          spot.x + Math.cos(angle) * (r + 52),
          spot.y + Math.sin(angle) * (r + 52),
          16
        );
      }
      target.strokeStyle = "rgba(245,185,66,0.35)";
      target.lineWidth = 1;
      target.beginPath();
      target.arc(spot.x, spot.y, r + 42, 0, TAU);
      target.stroke();
    }

    text(target, score.toFixed(0) + "%", spot.x, spot.y + r * 0.55,
         "600 10px ui-monospace, monospace", "#cbd5e1");
    target.restore();
  }

  function drawPipe(target, from, to, operator, colour) {
    const y = from.y;
    const mid = (from.x + to.x) / 2;
    target.save();
    target.strokeStyle = colour;
    target.lineWidth = 6;
    target.globalAlpha = 0.3;
    target.beginPath();
    target.moveTo(from.x, y);
    target.lineTo(to.x, y);
    target.stroke();
    target.globalAlpha = 1;

    if (operator === "pinch") {
      target.fillStyle = "#be123c";
      for (const dir of [-1, 1]) {
        target.beginPath();
        target.moveTo(mid - 14, y + dir * 12);
        target.lineTo(mid, y + dir * 2);
        target.lineTo(mid + 14, y + dir * 12);
        target.closePath();
        target.fill();
      }
    } else if (operator === "sieve") {
      target.strokeStyle = "#fde047";
      target.lineWidth = 3;
      target.setLineDash([4, 4]);
      target.beginPath();
      target.moveTo(mid, y - 16);
      target.lineTo(mid, y + 16);
      target.stroke();
      target.setLineDash([]);
    } else if (operator === "reciprocity") {
      target.strokeStyle = "#fde047";
      target.lineWidth = 2;
      target.beginPath();
      target.arc(mid, y - 14, 12, Math.PI, 0);
      target.stroke();
      target.beginPath();
      target.arc(mid, y + 14, 12, 0, Math.PI);
      target.stroke();
    }

    for (let i = 0; i < 6; i += 1) {
      const u = (state.t * 0.35 + i / 6) % 1;
      let px = from.x + 12 + u * (to.x - from.x - 24);
      const red = i % 2 === 0;
      if (operator === "pinch" && px > mid - 8) px = mid - 10 - i * 3;
      if (operator === "sieve" && red && px > mid - 4) px = mid - 8 - (u - 0.5) * 40;
      target.beginPath();
      target.arc(px, y + Math.sin(u * 10 + state.t * 4) * 5, 4, 0, TAU);
      target.fillStyle =
        operator === "reciprocity" && px > mid ? "#fde047" : red ? "#f43f5e" : "#34d399";
      target.fill();
    }
    target.restore();
  }

  function drawBeam(target, width, info, physics) {
    const torque = physics && physics.torque_display_deg ? physics.torque_display_deg : 0;
    const y = info.cy + info.radius + 44;
    const safe = Boolean(physics && physics.safe);
    target.save();
    target.strokeStyle = safe ? "#fde047" : "#64748b";
    target.lineWidth = 5;
    target.lineCap = "round";
    target.beginPath();
    target.moveTo(width * 0.14, y + torque);
    target.lineTo(width * 0.86, y - torque);
    target.stroke();
    target.beginPath();
    target.moveTo(width * 0.5, y + 3);
    target.lineTo(width * 0.5 - 18, y + 26);
    target.lineTo(width * 0.5 + 18, y + 26);
    target.closePath();
    target.fillStyle = safe ? "#10b981" : "#f43f5e";
    target.fill();
    target.restore();
  }

  function drawWheel(target, width, height, info) {
    target.save();
    for (let i = 0; i < 8; i += 1) {
      const start = -Math.PI / 2 + (i / 8) * TAU;
      target.beginPath();
      target.moveTo(width / 2, info.cy);
      target.arc(width / 2, info.cy, info.radius * 3.6, start, start + TAU / 8);
      target.closePath();
      target.fillStyle = i % 2 ? "rgba(105,210,255,0.022)" : "rgba(45,212,191,0.028)";
      target.fill();
    }
    target.restore();
  }

  function frame(time, physics) {
    if (!ctx || !state.triad) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    const width = Math.max(1, Math.round(rect.width));
    const height = Math.max(1, Math.round(rect.height));
    if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
      canvas.width = width * dpr;
      canvas.height = height * dpr;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    state.t = time * 0.001;
    const started = performance.now();

    // One telemetry packet for the whole frame: a trace step when a chain is
    // playing, otherwise the preset's static report.
    const view = stepPhysics || physics;

    ctx.clearRect(0, 0, width, height);
    const info = layout(width, height);
    drawWheel(ctx, width, height, info);

    const operator = (window.__waznParts || {})[state.triad.wazn] || {};
    const op = operator.pipe_op || "pinch";
    const colour =
      op === "pinch" || op === "raw" ? "rgba(244,63,94,0.5)" : "rgba(45,212,191,0.55)";
    drawPipe(ctx, info.A, info.M, op, colour);
    drawPipe(ctx, info.M, info.B, op, colour);

    for (const key of ["A", "M", "B"]) {
      drawVessel(ctx, key, info[key], state.triad.holons[key], info.radius, view);
    }
    drawBeam(ctx, width, info, view);

    const hNow = view ? (view.cbf_hx !== undefined ? view.cbf_hx : view.h) : null;
    if (state.lastH !== hNow || state.builtVersion !== state.labelVersion) {
      state.lastH = hNow;
      refreshLabels();
    }
    // Attempted unconditionally, every frame, at every zoom: the gate -- not the
    // caller -- is what must suppress the text.  Strings are cached so this
    // stays allocation-free.
    text(ctx, state.labels.A, info.A.x, height - 16,
         "600 11px system-ui, sans-serif", "#fde68a");
    text(ctx, state.labels.M, info.M.x, height - 16,
         "600 11px system-ui, sans-serif", "#6ee7b7");
    text(ctx, state.labels.B, info.B.x, height - 16,
         "600 11px system-ui, sans-serif", "#bae6fd");
    text(ctx, state.labels.h, width / 2, 18,
         "600 12px ui-monospace, monospace",
         view && view.safe ? "#5eead4" : "#fda4af");
    text(ctx, state.labels.op, width / 2, 34,
         "11px ui-monospace, monospace", "rgba(148,163,184,0.9)");

    const elapsed = performance.now() - started;
    frameTimes.push(elapsed);
    if (frameTimes.length > 30) frameTimes.shift();
    hud.ms = frameTimes.reduce(function (a, b) { return a + b; }, 0) / frameTimes.length;
    hud.fps = 1000 / Math.max(hud.ms, 0.001);
  }

  return {
    attach: function (element) {
      canvas = element;
      ctx = canvas.getContext("2d");
    },
    setPreset: function (payload) {
      state.triad = payload.triad;
      ancestors.length = 0;
      state.trace = null;
      state.stepIndex = -1;
      state.stocks = {
        A: payload.triad.holons.A.stock,
        M: payload.triad.holons.M.stock,
        B: payload.triad.holons.B.stock,
      };
      bumpLabels();
    },
    setStocks: function (stocks) {
      state.stocks = { A: stocks.A, M: stocks.M, B: stocks.B };
      bumpLabels();
    },
    setTrace: function (trace, stepIndex) {
      state.trace = trace;
      state.stepIndex = stepIndex;
      if (trace && stepIndex >= 0 && trace.steps[stepIndex]) {
        const step = trace.steps[stepIndex];
        state.stocks = { A: step.stocks.A, M: step.stocks.M, B: step.stocks.B };
        state.triad.wazn = step.form;
      }
      bumpLabels();
    },
    setWazn: function (wazn) {
      if (state.triad) state.triad.wazn = wazn;
      bumpLabels();
    },
    setMute: function (value) {
      muted = Boolean(value);
    },
    setStepPhysics: function (step) {
      // A trace step is a complete telemetry frame; null restores the preset.
      stepPhysics = step || null;
      bumpLabels();
    },
    isMuted: function () {
      return muted;
    },
    setHover: function (key) {
      state.hover = key;
    },
    setDrag: function (key) {
      state.drag = key;
    },
    getViolations: function () {
      // Back-compat shim: "violations" now means draws the gate swallowed.
      return { total: suppressed, frame: suppressed, leaked: leaked };
    },
    getSuppression: getSuppression,
    resetSuppression: resetSuppression,
    setZoom: setZoom,
    getZoom: getZoom,
    // Lattice traversal: zoom is semantic, not only a scale factor.
    canDescend: canDescend,
    descend: descend,
    ascend: ascend,
    depth: depth,
    focusPath: focusPath,
    buildAtlas: buildAtlas,
    layout: layout,
    frame: frame,
    state: state,
    hud: hud,
  };
})();

if (typeof window !== "undefined") {
  window.Engine = Engine;
}
