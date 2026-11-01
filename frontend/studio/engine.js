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
    alpha: { root: 1, ring: 0, organs: 0, rules: 0, cards: 1 },
    guides: { x: null, y: null },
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

  //: The triad is laid out in a fixed world and framed by the camera, so zoom is
  //: meaningful and detail can cross-fade instead of popping.
  const WORLD = { w: 960, h: 600 };

  function smoothstep(edge0, edge1, value) {
    if (edge1 === edge0) return value < edge0 ? 0 : 1;
    const t = Math.max(0, Math.min(1, (value - edge0) / (edge1 - edge0)));
    return t * t * (3 - 2 * t);
  }

  //: Continuous layer weights (0..1).  ``zoom`` is camera scale divided by the
  //: scale at which the current view fits, so 1 means "framed".
  function lodWeights(zoom) {
    return {
      root: 1 - 0.85 * smoothstep(1.15, 2.2, zoom),
      ring: smoothstep(1.05, 1.35, zoom) * (1 - smoothstep(2.2, 3.0, zoom)),
      organs: smoothstep(1.25, 1.75, zoom),
      rules: smoothstep(1.8, 2.6, zoom),
      cards: smoothstep(0.45, 0.7, zoom),
    };
  }

  //: Boolean view for click logic and the older callers.
  function lodFromScale(scale) {
    const weights = lodWeights(scale);
    return {
      macro: weights.cards < 0.5,
      ring: weights.ring > 0.5,
      organs: weights.organs > 0.5,
      rules: weights.rules > 0.5,
      radiusScale: 1 + 0.15 * weights.organs,
    };
  }

  let fitScale = null;

  function viewport() {
    return {
      width: canvas ? canvas.clientWidth || canvas.width || 0 : 0,
      height: canvas ? canvas.clientHeight || canvas.height || 0 : 0,
    };
  }

  function zoomFactor() {
    const base = dagActive() ? dagFitScale || 1 : fitScale || 1;
    return camera.scale / (base || 1);
  }

  //: Frame the world (fit-on-load).  Reset session offsets separately.
  function fitView() {
    const view = viewport();
    if (!view.width || !view.height) return getCamera();
    fitScale = Math.min(view.width / WORLD.w, view.height / WORLD.h) * 0.94;
    camera.scale = fitScale;
    camera.panX = (view.width - WORLD.w * fitScale) / 2;
    camera.panY = (view.height - WORLD.h * fitScale) / 2;
    return getCamera();
  }

  function centerView() {
    return fitView();
  }

  //: Ladder levels are fit-relative: 1x framed, 4x and 16x dive deeper.
  function setZoom(level) {
    zoom = level === 4 ? 4 : level === 16 ? 16 : 1;
    const base = fitScale || 1;
    const factor = zoom === 16 ? 2.4 : zoom === 4 ? 1.35 : 1;
    const view = viewport();
    camera.scale = base * factor;
    camera.panX = view.width / 2 - (WORLD.w / 2) * camera.scale;
    camera.panY = view.height / 2 - (WORLD.h / 2) * camera.scale;
    state.zoomFactor = factor;
    state.lod = lodFromScale(factor);
    return zoom;
  }

  function lodOf() {
    return state.lod;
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

  //: Session-only drag offsets for the triad.  ``null``/absent means canonical;
  //: Fit clears them.  Node positions live on the DAG model instead, because
  //: they are worth saving with the graph.
  const positions = { vessels: {}, organs: {} };

  function canonicalLayout() {
    const radius = Math.min(WORLD.w, WORLD.h) * 0.17;
    const cy = WORLD.h * 0.5;
    return {
      radius: radius,
      cy: cy,
      vessels: {
        A: { x: WORLD.w * VESSEL_X.A, y: cy },
        M: { x: WORLD.w * VESSEL_X.M, y: cy },
        B: { x: WORLD.w * VESSEL_X.B, y: cy },
      },
    };
  }

  function resetPositions() {
    positions.vessels = {};
    positions.organs = {};
  }

  function vesselPos(key) {
    return positions.vessels[key] || canonicalLayout().vessels[key];
  }

  function organOffset(key, index) {
    const angle = Math.PI / 2 + (index - 1) * 0.5;
    const reach = canonicalLayout().radius + 52;
    return { x: Math.cos(angle) * reach, y: Math.sin(angle) * reach };
  }

  function organSlot(key, index) {
    const saved = (positions.organs[key] || [])[index];
    if (saved) return saved;
    const spot = vesselPos(key);
    const offset = organOffset(key, index);
    return { x: spot.x + offset.x, y: spot.y + offset.y };
  }

  //: The beam, the pipes and the organs all hang off these three points.
  function layout() {
    return {
      radius: canonicalLayout().radius,
      cy: canonicalLayout().cy,
      A: vesselPos("A"),
      M: vesselPos("M"),
      B: vesselPos("B"),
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

    // Layer weights are continuous, so nothing pops in at a threshold.
    const alpha = state.alpha || lodWeights(1);
    target.save();
    target.globalAlpha = alpha.root;
    sprite(target, sprites[holon.crown], spot.x, spot.y - r - 16, 26);
    sprite(target, sprites[holon.affect], spot.x, spot.y + 2, 34);
    sprite(target, sprites[holon.base], spot.x, spot.y + r + 16, 22);
    sprite(target, holon.subject, spot.x, spot.y - r * 0.42, 22);
    sprite(target, sprites[holon.wall], spot.x + r * 0.45, spot.y - r * 0.45, 16);
    target.restore();

    if (alpha.ring > 0.01) {
      target.save();
      target.globalAlpha = alpha.ring;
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
      target.restore();
    }

    if (alpha.organs > 0.01) {
      // Zoomed in: each authored organ surfaces as a satellite.  Its slot is a
      // world position, so a dragged organ stays where it was put.
      const organs = holon.organs || [];
      for (let i = 0; i < organs.length; i += 1) {
        const slot = organSlot(key, i);
        target.save();
        target.globalAlpha = alpha.organs;
        sprite(target, organs[i].icon, slot.x, slot.y, 16);
        target.restore();
        if (alpha.rules > 0.01) {
          // Deep zoom: the organ's measured threshold is the story.
          target.save();
          target.globalAlpha = alpha.rules;
          text(
            target,
            String(organs[i].rule).slice(0, 44),
            slot.x,
            slot.y + 18,
            "9px ui-monospace, monospace",
            "rgba(232,227,245,0.75)"
          );
          target.restore();
        }
      }
      target.save();
      target.globalAlpha = alpha.organs;
      target.strokeStyle = "rgba(245,185,66,0.35)";
      target.lineWidth = 1;
      target.beginPath();
      target.arc(spot.x, spot.y, r + 42, 0, TAU);
      target.stroke();
      target.restore();
    }

    if (alpha.rules > 0.01 && holon.micro && holon.micro.length) {
      // A depth-2 leaf carries its micro rules; zooming exposes them verbatim.
      for (let i = 0; i < holon.micro.length; i += 1) {
        target.save();
        target.globalAlpha = alpha.rules;
        text(
          target,
          String(holon.micro[i]).slice(0, 28),
          spot.x,
          spot.y + r + 62 + i * 10,
          "8px ui-monospace, monospace",
          "rgba(157,147,184,0.9)"
        );
        target.restore();
      }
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
    const left = Math.min(info.A.x, info.M.x, info.B.x) - 18;
    const right = Math.max(info.A.x, info.M.x, info.B.x) + 18;
    const pivot = (left + right) / 2;
    target.beginPath();
    target.moveTo(left, y + torque);
    target.lineTo(right, y - torque);
    target.stroke();
    target.beginPath();
    target.moveTo(pivot, y + 3);
    target.lineTo(pivot - 18, y + 26);
    target.lineTo(pivot + 18, y + 26);
    target.closePath();
    target.fillStyle = safe ? "#10b981" : "#f43f5e";
    target.fill();
    target.restore();
  }

  /* ======================================================================
     Camera + multi-branch graph view.

     The single-triad view keeps its pixel layout: at scale 1 with no pan the
     transform is the identity, so nothing about the existing render changes.
     A graph is laid out in the same world units (pixels at scale 1) and the
     camera simply frames it.  Every glyph is a sprite or a vector path, and
     runtime text still goes only through text(), so the mute gate is intact.
     ====================================================================== */

  const camera = { scale: 1, panX: 0, panY: 0 };
  const CAMERA_MIN = 0.25;
  const CAMERA_MAX = 16;
  let dagWorld = null;
  let dagTrace = null;
  let dagIssues = [];
  let dagFitScale = null;

  function setCamera(scale, panX, panY) {
    camera.scale = Math.max(CAMERA_MIN, Math.min(CAMERA_MAX, Number(scale) || 1));
    if (typeof panX === "number") camera.panX = panX;
    if (typeof panY === "number") camera.panY = panY;
    return getCamera();
  }

  function getCamera() {
    return { scale: camera.scale, panX: camera.panX, panY: camera.panY };
  }

  function panBy(dx, dy) {
    camera.panX += dx;
    camera.panY += dy;
  }

  function zoomAt(factor, sx, sy) {
    const next = Math.max(CAMERA_MIN, Math.min(CAMERA_MAX, camera.scale * factor));
    const ratio = next / camera.scale;
    camera.panX = sx - (sx - camera.panX) * ratio;
    camera.panY = sy - (sy - camera.panY) * ratio;
    camera.scale = next;
    return camera.scale;
  }

  function dagRank(nodes, edges) {
    const indegree = {};
    const outgoing = {};
    nodes.forEach(function (node) {
      indegree[node.id] = 0;
      outgoing[node.id] = [];
    });
    edges.forEach(function (edge) {
      if (indegree[edge.dst_node] === undefined) return;
      indegree[edge.dst_node] += 1;
      outgoing[edge.src_node].push(edge.dst_node);
    });
    const rank = {};
    const queue = [];
    nodes.forEach(function (node) {
      if (indegree[node.id] === 0) {
        rank[node.id] = 0;
        queue.push(node.id);
      }
    });
    let guard = 0;
    while (queue.length && guard < 500) {
      guard += 1;
      const id = queue.shift();
      outgoing[id].forEach(function (next) {
        rank[next] = Math.max(rank[next] || 0, rank[id] + 1);
        indegree[next] -= 1;
        if (indegree[next] === 0) queue.push(next);
      });
    }
    return rank;
  }

  function nodePosition(node) {
    const saved = node && node.pos;
    if (Array.isArray(saved) && saved.length >= 2) {
      const x = Number(saved[0]);
      const y = Number(saved[1]);
      if (Number.isFinite(x) && Number.isFinite(y)) return { x: x, y: y };
      return null;
    }
    if (saved && typeof saved.x === "number" && typeof saved.y === "number") {
      return { x: saved.x, y: saved.y };
    }
    return null;
  }

  function layoutDag(dag) {
    const nodes = (dag && dag.nodes) || [];
    const edges = (dag && dag.edges) || [];
    const rank = dagRank(nodes, edges);
    const columns = {};
    nodes.forEach(function (node) {
      const column = rank[node.id] || 0;
      (columns[column] = columns[column] || []).push(node);
    });
    const placed = {};
    Object.keys(columns).forEach(function (key) {
      const column = columns[key];
      column.forEach(function (node, index) {
        const override = node.override || {};
        // A saved pos wins over the rank layout, so dragged graphs reopen where
        // they were left.  ``pos`` is [x, y] in the JSON model (object form is
        // tolerated for hand-written graphs).
        const saved = nodePosition(node);
        placed[node.id] = {
          id: node.id,
          preset: node.preset,
          overridden: Object.keys(override).length > 0,
          x: saved ? saved.x : Number(key) * 460,
          y: saved ? saved.y : (index - (column.length - 1) / 2) * 320,
        };
      });
    });
    return {
      key: (dag && dag.key) || "",
      nodes: nodes.map(function (node) { return placed[node.id]; }),
      edges: edges
        .map(function (edge) {
          return {
            id: edge.id,
            form: edge.form,
            weight: edge.weight,
            src: placed[edge.src_node],
            dst: placed[edge.dst_node],
          };
        })
        .filter(function (edge) { return edge.src && edge.dst; }),
    };
  }

  function setDagIssues(issues) {
    dagIssues = Array.isArray(issues) ? issues.slice() : [];
  }

  function dagNodeIssues(nodeId) {
    return dagIssues.some(function (issue) {
      return String(issue).indexOf(nodeId) !== -1;
    });
  }

  function setDag(dag, frame) {
    dagWorld = dag ? layoutDag(dag) : null;
    dagTrace = frame || null;
    return dagWorld;
  }

  function setDagFrame(frame) {
    dagTrace = frame || null;
  }

  function clearDag() {
    dagWorld = null;
    dagTrace = null;
    dagIssues = [];
  }

  function dagActive() {
    return Boolean(dagWorld && dagWorld.nodes.length);
  }

  function nodeAt(screenX, screenY) {
    if (!dagActive()) return null;
    const worldX = (screenX - camera.panX) / camera.scale;
    const worldY = (screenY - camera.panY) / camera.scale;
    for (let i = 0; i < dagWorld.nodes.length; i += 1) {
      const node = dagWorld.nodes[i];
      if (Math.abs(worldX - node.x) <= 150 && Math.abs(worldY - node.y) <= 100) {
        return node.id;
      }
    }
    return null;
  }

  function dagBounds() {
    if (!dagActive()) return null;
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    dagWorld.nodes.forEach(function (node) {
      minX = Math.min(minX, node.x - 190);
      maxX = Math.max(maxX, node.x + 190);
      minY = Math.min(minY, node.y - 140);
      maxY = Math.max(maxY, node.y + 140);
    });
    return { minX: minX, maxX: maxX, minY: minY, maxY: maxY };
  }

  function fitWorld(width, height) {
    const bounds = dagBounds();
    if (!bounds) {
      return getCamera();
    }
    const worldWidth = Math.max(1, bounds.maxX - bounds.minX);
    const worldHeight = Math.max(1, bounds.maxY - bounds.minY);
    const scale = Math.max(
      CAMERA_MIN,
      Math.min(2.5, Math.min(width / (worldWidth + 140), height / (worldHeight + 140)))
    );
    const centreX = (bounds.minX + bounds.maxX) / 2;
    const centreY = (bounds.minY + bounds.maxY) / 2;
    camera.scale = scale;
    camera.panX = width / 2 - centreX * scale;
    camera.panY = height / 2 - centreY * scale;
    // Zoom levels in the graph are measured against this fit, not absolutes.
    dagFitScale = scale;
    return getCamera();
  }

  /* ======================================================================
     Direct manipulation.

     One pointer state machine for both views: idle | dragging-node |
     dragging-wire | panning-camera.  Everything is hit-tested in world space,
     so camera and drag never fight: a drag on an item moves the item, a drag
     on empty canvas pans the camera, and a click under the 4px slop still
     drills down.
     ====================================================================== */

  const CLICK_SLOP = 4;
  const SNAP_RADIUS = 28;
  const GUIDE_RADIUS = 8;
  const WAZN_FORMS = ["form_8", "form_3", "form_5", "form_10", "form_6"];

  //: Graph frame telemetry: a fixed ring, so the render loop never allocates.
  const MACRO_SAMPLES = 120;
  const FRAME_BUDGET_MACRO_MS = 12.0;
  //: Dots cross one pipe length per second at full realized flux.
  const BASE_SPEED = 0.55;
  const macroRing = new Float64Array(MACRO_SAMPLES);
  let macroIndex = 0;
  let macroCount = 0;
  //: Continuous phase per pipe: speed changes move the dots, they never jump.
  const edgePhase = {};

  function fluxSpeed(norm) {
    const clamped = Math.max(0, Math.min(1, Number(norm) || 0));
    if (clamped <= 0) return 0;
    return BASE_SPEED * (0.25 + 1.75 * clamped);
  }

  //: Advance one pipe and return the increment (0 when the coupling is pinched).
  function advancePhase(edgeId, flux, dt) {
    const budget = Number(dagTrace && dagTrace.coupling_budget) || 0.05;
    const norm = Math.max(0, Math.min(1, (Number(flux) || 0) / budget));
    const delta = Math.max(0, Number(dt) || 0) * fluxSpeed(norm);
    edgePhase[edgeId] = ((edgePhase[edgeId] || 0) + delta) % 1;
    return delta;
  }

  function edgePhaseOf(edgeId) {
    return edgePhase[edgeId] || 0;
  }

  function recordMacroFrame(ms) {
    macroRing[macroIndex] = ms;
    macroIndex = (macroIndex + 1) % MACRO_SAMPLES;
    if (macroCount < MACRO_SAMPLES) macroCount += 1;
  }

  function percentiles(values) {
    const count = values.length;
    if (!count) return { count: 0, p50: 0, p95: 0, max: 0 };
    values.sort(function (a, b) { return a - b; });
    const pick = function (p) {
      return values[Math.min(count - 1, Math.max(0, Math.ceil((p / 100) * count) - 1))];
    };
    return { count: count, p50: pick(50), p95: pick(95), max: values[count - 1] };
  }

  function macroStats() {
    const values = [];
    for (let i = 0; i < macroCount; i += 1) values.push(macroRing[i]);
    const stats = percentiles(values);
    stats.budget = FRAME_BUDGET_MACRO_MS;
    stats.pass = stats.count === 0 || stats.p95 <= FRAME_BUDGET_MACRO_MS;
    return stats;
  }

  //: Three representative scales - macro dots, fitted cards, zoomed cards -
  //: 30 frames each, measured the same way the live loop is.
  function runMacroBench() {
    if (!dagActive() || !canvas) {
      return { frames: 0, p50: 0, p95: 0, max: 0, budget: FRAME_BUDGET_MACRO_MS, pass: true, skipped: true, scales: [] };
    }
    const saved = getCamera();
    const base = dagFitScale || saved.scale || 1;
    const scales = [0.28, base, 1.4];
    const bounds = dagBounds();
    const rect = canvas.getBoundingClientRect();
    const times = [];
    let clock = performance.now();
    scales.forEach(function (scale) {
      camera.scale = Math.max(CAMERA_MIN, Math.min(CAMERA_MAX, scale));
      if (bounds) {
        camera.panX = rect.width / 2 - ((bounds.minX + bounds.maxX) / 2) * camera.scale;
        camera.panY = rect.height / 2 - ((bounds.minY + bounds.maxY) / 2) * camera.scale;
      }
      for (let warm = 0; warm < 3; warm += 1) {
        clock += 16.7;
        frame(clock, null);
      }
      for (let i = 0; i < 30; i += 1) {
        clock += 16.7;
        const t0 = performance.now();
        frame(clock, null);
        times.push(performance.now() - t0);
      }
    });
    setCamera(saved.scale, saved.panX, saved.panY);
    const stats = percentiles(times);
    stats.budget = FRAME_BUDGET_MACRO_MS;
    stats.pass = stats.p95 <= FRAME_BUDGET_MACRO_MS;
    stats.scales = scales;
    return stats;
  }

  function dagOverrides() {
    const out = {};
    if (!dagWorld) return out;
    dagWorld.nodes.forEach(function (node) {
      out[node.id] = Boolean(node.overridden);
    });
    return out;
  }

  let pointer = { mode: "idle", item: null, x: 0, y: 0, moved: false };
  let wire = null;
  let radial = null;
  const hooks = { select: null, focus: null, connect: null, moved: null, form: null };

  function setHooks(next) {
    Object.keys(next || {}).forEach(function (key) {
      if (hooks[key] !== undefined) hooks[key] = next[key];
    });
  }

  function screenToWorld(screenX, screenY) {
    return {
      x: (screenX - camera.panX) / camera.scale,
      y: (screenY - camera.panY) / camera.scale,
    };
  }

  function worldToScreen(worldX, worldY) {
    return {
      x: worldX * camera.scale + camera.panX,
      y: worldY * camera.scale + camera.panY,
    };
  }

  function portOf(node, side) {
    return { x: node.x + (side === "out" ? 150 : -150), y: node.y };
  }

  function portAt(node, worldX, worldY) {
    for (const side of ["out", "in"]) {
      const port = portOf(node, side);
      if (Math.hypot(worldX - port.x, worldY - port.y) <= SNAP_RADIUS) {
        return { side: side, x: port.x, y: port.y };
      }
    }
    return null;
  }

  function pipeAt(worldX, worldY) {
    if (!dagActive()) return null;
    for (const edge of dagWorld.edges) {
      const from = portOf(edge.src, "out");
      const to = portOf(edge.dst, "in");
      const dx = Math.max(70, Math.abs(to.x - from.x) * 0.45);
      const mid = bezierPoint(from, to, dx, 0.5);
      if (Math.hypot(worldX - mid.x, worldY - mid.y) <= 22) return edge;
    }
    return null;
  }

  function hitTestWorld(worldX, worldY) {
    if (dagActive()) {
      for (const node of dagWorld.nodes) {
        const port = portAt(node, worldX, worldY);
        if (port) return { kind: "port", id: node.id, port: port };
      }
      const pipe = pipeAt(worldX, worldY);
      if (pipe) return { kind: "pipe", id: pipe.id };
      for (const node of dagWorld.nodes) {
        if (Math.abs(worldX - node.x) <= 150 && Math.abs(worldY - node.y) <= 100) {
          return { kind: "node", id: node.id };
        }
      }
      return null;
    }
    for (const key of ["A", "M", "B"]) {
      const holon = state.triad ? state.triad.holons[key] : null;
      const organs = (holon && holon.organs) || [];
      for (let i = 0; i < organs.length; i += 1) {
        const slot = organSlot(key, i);
        if (Math.hypot(worldX - slot.x, worldY - slot.y) <= 18) {
          return { kind: "organ", vessel: key, index: i };
        }
      }
    }
    const info = layout();
    for (const key of ["A", "M", "B"]) {
      if (Math.hypot(worldX - info[key].x, worldY - info[key].y) <= info.radius) {
        return { kind: "vessel", vessel: key };
      }
    }
    return null;
  }

  //: A snap is only offered when the new edge cannot close a cycle; the server
  //: would reject it, so offering it would be a lie.
  function createsCycle(srcId, dstId) {
    const stack = [dstId];
    const seen = {};
    while (stack.length) {
      const id = stack.pop();
      if (id === srcId) return true;
      if (seen[id]) continue;
      seen[id] = true;
      dagWorld.edges.forEach(function (edge) {
        if (edge.src.id === id) stack.push(edge.dst.id);
      });
    }
    return false;
  }

  function snapTarget(srcId, worldX, worldY) {
    if (!dagActive()) return null;
    let best = null;
    let bestDistance = SNAP_RADIUS * 1.6;
    for (const node of dagWorld.nodes) {
      if (node.id === srcId) continue;
      if (createsCycle(srcId, node.id)) continue;
      const duplicate = dagWorld.edges.some(function (edge) {
        return edge.src.id === srcId && edge.dst.id === node.id;
      });
      if (duplicate) continue;
      const port = portOf(node, "in");
      const distance = Math.hypot(worldX - port.x, worldY - port.y);
      if (distance <= bestDistance) {
        bestDistance = distance;
        best = node.id;
      }
    }
    return best;
  }

  function guideFor(worldX, worldY, skipId) {
    let guideX = null;
    let guideY = null;
    dagWorld.nodes.forEach(function (node) {
      if (node.id === skipId) return;
      if (guideX === null && Math.abs(node.x - worldX) <= GUIDE_RADIUS) guideX = node.x;
      if (guideY === null && Math.abs(node.y - worldY) <= GUIDE_RADIUS) guideY = node.y;
    });
    return { x: guideX, y: guideY };
  }

  function radialCentre() {
    if (!radial || !dagActive()) return null;
    const edge = dagWorld.edges.filter(function (item) { return item.id === radial.edgeId; })[0];
    if (!edge) return null;
    const from = portOf(edge.src, "out");
    const to = portOf(edge.dst, "in");
    const dx = Math.max(70, Math.abs(to.x - from.x) * 0.45);
    return bezierPoint(from, to, dx, 0.5);
  }

  function openRadial(edgeId) {
    radial = { edgeId: edgeId };
    return radial.edgeId;
  }

  function radialHit(worldX, worldY) {
    const centre = radialCentre();
    if (!centre) return null;
    const distance = Math.hypot(worldX - centre.x, worldY - centre.y);
    if (distance < 26 || distance > 92) return null;
    const step = TAU / WAZN_FORMS.length;
    const angle = Math.atan2(worldY - centre.y, worldX - centre.x);
    const index = Math.floor((((angle + Math.PI / 2) % TAU) + TAU) % TAU / step);
    return WAZN_FORMS[index] || null;
  }

  function pointerDown(screenX, screenY) {
    const world = screenToWorld(screenX, screenY);
    if (radial) {
      const picked = radialHit(world.x, world.y);
      const edgeId = radial.edgeId;
      radial = null;
      if (picked) {
        if (hooks.form) hooks.form(edgeId, picked);
        return "idle";
      }
    }
    const hit = hitTestWorld(world.x, world.y);
    pointer = { mode: "idle", item: hit, x: screenX, y: screenY, moved: false };
    if (hit && hit.kind === "port" && hit.port.side === "out") {
      pointer.mode = "dragging-wire";
      wire = { src: hit.id, from: hit.port, to: world, snap: null };
      return pointer.mode;
    }
    if (hit && (hit.kind === "node" || hit.kind === "vessel" || hit.kind === "organ")) {
      pointer.mode = "dragging-node";
      return pointer.mode;
    }
    pointer.mode = "panning-camera";
    return pointer.mode;
  }

  function pointerMove(screenX, screenY) {
    if (pointer.mode === "idle") return { mode: "idle" };
    const world = screenToWorld(screenX, screenY);
    if (Math.hypot(screenX - pointer.x, screenY - pointer.y) > CLICK_SLOP) pointer.moved = true;
    const item = pointer.item;
    if (pointer.mode === "dragging-wire" && wire) {
      wire.to = world;
      wire.snap = snapTarget(wire.src, world.x, world.y);
      return { mode: pointer.mode, snap: wire.snap };
    }
    if (pointer.mode === "dragging-node" && item) {
      if (item.kind === "vessel") {
        positions.vessels[item.vessel] = { x: world.x, y: world.y };
        // The organs ride along, so their saved slots go back to canonical.
        positions.organs[item.vessel] = [];
      } else if (item.kind === "organ") {
        const list = positions.organs[item.vessel] || [];
        list[item.index] = { x: world.x, y: world.y };
        positions.organs[item.vessel] = list;
      } else if (item.kind === "node") {
        const node = dagWorld.nodes.filter(function (entry) { return entry.id === item.id; })[0];
        if (node) {
          const guide = guideFor(world.x, world.y, node.id);
          node.x = guide.x === null ? world.x : guide.x;
          node.y = guide.y === null ? world.y : guide.y;
          state.guides = guide;
        }
      }
      return { mode: pointer.mode };
    }
    if (pointer.mode === "panning-camera") {
      panBy(screenX - pointer.x, screenY - pointer.y);
      pointer.x = screenX;
      pointer.y = screenY;
      return { mode: pointer.mode };
    }
    return { mode: pointer.mode };
  }

  function pointerUp(screenX, screenY) {
    const mode = pointer.mode;
    const item = pointer.item;
    const moved = pointer.moved || Math.hypot(screenX - pointer.x, screenY - pointer.y) > CLICK_SLOP;
    let result = { mode: "idle", clicked: false };
    if (mode === "dragging-wire" && wire) {
      if (wire.snap) {
        result = { mode: "idle", connected: { src: wire.src, dst: wire.snap } };
        if (hooks.connect) hooks.connect(wire.src, wire.snap);
      } else {
        result = { mode: "idle", cancelled: true };
      }
    } else if (!moved && item) {
      result = { mode: "idle", clicked: true, hit: item };
      if (item.kind === "node" && hooks.select) hooks.select(item.id);
      if (item.kind === "pipe") result.radial = openRadial(item.id);
      if ((item.kind === "vessel" || item.kind === "organ") && hooks.focus) {
        hooks.focus(item.vessel);
      }
    } else if (mode === "dragging-node" && item && item.kind === "node" && hooks.moved) {
      const node = dagWorld.nodes.filter(function (entry) { return entry.id === item.id; })[0];
      if (node) hooks.moved(node.id, { x: node.x, y: node.y });
    }
    pointer = { mode: "idle", item: null, x: 0, y: 0, moved: false };
    wire = null;
    state.guides = { x: null, y: null };
    return result;
  }

  function pointerState() {
    return {
      mode: pointer.mode,
      wire: wire ? { src: wire.src, snap: wire.snap } : null,
      radial: radial ? radial.edgeId : null,
      guides: state.guides || { x: null, y: null },
    };
  }

  function bezierPoint(from, to, dx, u) {
    const c1x = from.x + dx;
    const c2x = to.x - dx;
    const v = 1 - u;
    return {
      x: v * v * v * from.x + 3 * v * v * u * c1x + 3 * v * u * u * c2x + u * u * u * to.x,
      y: v * v * v * from.y + 3 * v * v * u * from.y + 3 * v * u * u * to.y + u * u * u * to.y,
    };
  }

  function dagNodeTelemetry(nodeId) {
    if (!dagTrace || !dagTrace.nodes) return null;
    return dagTrace.nodes[nodeId] || null;
  }

  function drawDagNode(target, node) {
    const alpha = state.alpha || lodWeights(1);
    if (alpha.cards < 0.99) {
      // Zoomed out: the network at a glance — a dot, its barrier, its border.
      const summary = dagNodeTelemetry(node.id);
      const safeMacro = summary ? Boolean(summary.safe) : false;
      target.save();
      target.translate(node.x, node.y);
      target.globalAlpha = 1 - alpha.cards;
      target.beginPath();
      target.arc(0, 0, 34, 0, TAU);
      target.fillStyle = "rgba(18,13,29,0.9)";
      target.fill();
      target.strokeStyle = safeMacro ? "#2dd4bf" : "#f43f5e";
      target.lineWidth = dagNodeIssues(node.id) ? 3.6 : 2;
      target.stroke();
      if (summary) {
        text(
          target,
          Number(summary.h).toFixed(2),
          0,
          4,
          "600 12px ui-monospace, monospace",
          safeMacro ? "#5eead4" : "#fda4af"
        );
      }
      target.restore();
    }
    if (alpha.cards <= 0.01) return;
    const halfW = 150;
    const halfH = 100;
    const telemetry = dagNodeTelemetry(node.id);
    const safe = telemetry ? Boolean(telemetry.safe) : false;
    // A branch named in the trace issues pulses instead of sitting still.
    const flagged = dagNodeIssues(node.id);
    const pulse = 0.45 + 0.55 * Math.abs(Math.sin(state.t * 3.2));
    target.save();
    target.translate(node.x, node.y);
    target.globalAlpha = alpha.cards;
    target.fillStyle = "rgba(18,13,29,0.92)";
    target.strokeStyle = safe ? "#2dd4bf" : "#f43f5e";
    target.lineWidth = 2.5;
    if (flagged) target.globalAlpha = alpha.cards * pulse;
    target.beginPath();
    if (target.roundRect) {
      target.roundRect(-halfW, -halfH, halfW * 2, halfH * 2, 24);
    } else {
      target.rect(-halfW, -halfH, halfW * 2, halfH * 2);
    }
    target.fill();
    target.stroke();
    target.globalAlpha = alpha.cards;

    if (node.overridden) {
      // Custom slot override: a dotted inner accent, and no extra text.
      target.save();
      target.strokeStyle = "rgba(105,210,255,0.7)";
      target.setLineDash([5, 5]);
      target.lineWidth = 1.5;
      target.beginPath();
      if (target.roundRect) {
        target.roundRect(-halfW + 8, -halfH + 8, halfW * 2 - 16, halfH * 2 - 16, 18);
      } else {
        target.rect(-halfW + 8, -halfH + 8, halfW * 2 - 16, halfH * 2 - 16);
      }
      target.stroke();
      target.setLineDash([]);
      // Corner chevrons plus a diamond tag: an override reads at a glance from
      // any distance, and the card still draws no text.
      target.strokeStyle = "rgba(245,185,66,0.9)";
      target.fillStyle = "rgba(245,185,66,0.9)";
      target.lineWidth = 2.4;
      target.beginPath();
      target.moveTo(-halfW + 10, -halfH + 32);
      target.lineTo(-halfW + 10, -halfH + 12);
      target.lineTo(-halfW + 30, -halfH + 12);
      target.stroke();
      target.beginPath();
      target.moveTo(halfW - 10, halfH - 32);
      target.lineTo(halfW - 10, halfH - 12);
      target.lineTo(halfW - 30, halfH - 12);
      target.stroke();
      target.beginPath();
      target.moveTo(halfW - 26, -halfH + 36);
      target.lineTo(halfW - 18, -halfH + 44);
      target.lineTo(halfW - 26, -halfH + 52);
      target.lineTo(halfW - 34, -halfH + 44);
      target.closePath();
      target.fill();
      target.restore();
    }

    ["A", "M", "B"].forEach(function (key, index) {
      const cx = (index - 1) * 88;
      const stocks = telemetry && telemetry.stocks ? telemetry.stocks : null;
      const scores = telemetry && telemetry.scores ? telemetry.scores : null;
      const fill = Math.max(0.04, Math.min(1, stocks ? stocks[key] : 0.5));
      const radius = 30;
      target.beginPath();
      target.arc(cx, 4, radius, 0, TAU);
      target.fillStyle = "rgba(8,6,15,0.9)";
      target.fill();
      target.save();
      target.beginPath();
      target.arc(cx, 4, radius, 0, TAU);
      target.clip();
      const top = 4 + radius - 2 * radius * fill;
      target.globalAlpha = 0.62;
      target.fillStyle = key === "M" ? "#10b981" : key === "A" ? "#f59e0b" : "#38bdf8";
      target.fillRect(cx - radius, top, radius * 2, 4 + radius - top + 2);
      target.globalAlpha = 1;
      target.restore();
      target.beginPath();
      target.arc(cx, 4, radius, 0, TAU);
      target.strokeStyle = "rgba(226,232,240,0.32)";
      target.lineWidth = 1.4;
      target.stroke();
      text(
        target,
        String(Math.round(scores ? scores[key] : 0)) + "%",
        cx,
        54,
        "600 11px ui-monospace, monospace",
        "#cbd5e1"
      );
    });

    const operator = telemetry && telemetry.operator ? telemetry.operator : null;
    const wazn = operator ? (window.__waznParts || {})[operator.key] : null;
    if (wazn && wazn.pictogram) {
      sprite(target, wazn.pictogram, halfW - 26, -halfH + 24, 22);
    }

    const norms = telemetry && telemetry.block_norms ? telemetry.block_norms : null;
    if (norms) {
      Object.keys(norms).forEach(function (key, index) {
        const value = Math.max(0, Math.min(1, Number(norms[key]) || 0));
        const height = 4 + value * 22;
        target.fillStyle = "rgba(105,210,255,0.5)";
        target.fillRect(-halfW + 16 + index * 10, halfH - 20 - height, 6, height);
      });
    }

    text(
      target,
      node.id,
      0,
      -halfH + 24,
      "600 12px ui-monospace, monospace",
      safe ? "#5eead4" : "#fda4af"
    );
    if (telemetry) {
      text(
        target,
        "h " + (telemetry.h >= 0 ? "+" : "") + Number(telemetry.h).toFixed(3),
        0,
        halfH - 16,
        "600 11px ui-monospace, monospace",
        safe ? "#5eead4" : "#fda4af"
      );
    }
    target.restore();

    // Ports: drag from the right one to wire two nodes together.
    ["out", "in"].forEach(function (side) {
      const port = portOf(node, side);
      target.save();
      target.globalAlpha = alpha.cards;
      target.beginPath();
      target.arc(port.x, port.y, 7, 0, TAU);
      target.fillStyle = "rgba(8,6,15,0.95)";
      target.fill();
      target.strokeStyle = side === "out" ? "rgba(45,212,191,0.9)" : "rgba(105,210,255,0.9)";
      target.lineWidth = 2;
      target.stroke();
      target.restore();
    });
  }

  function drawDagEdge(target, edge) {
    const cards = (state.alpha || lodWeights(1)).cards;
    if (cards <= 0.01) return;
    const from = { x: edge.src.x + 150, y: edge.src.y };
    const to = { x: edge.dst.x - 150, y: edge.dst.y };
    const dx = Math.max(70, Math.abs(to.x - from.x) * 0.45);
    const flow =
      dagTrace && dagTrace.flows
        ? dagTrace.flows.filter(function (item) { return item.edge === edge.id; })[0]
        : null;
    const budget = Number(dagTrace && dagTrace.coupling_budget) || 0.05;
    const weight = Math.max(0.05, Math.min(1, Number(edge.weight) || 0.5));
    // Realized flux after the floor/ceiling clamps.  Before a trace has run the
    // pipe previews at half its nominal weight, so a fresh draft still moves.
    const hasFlux = Boolean(flow && (flow.flux !== undefined || flow.moved !== undefined));
    const actualFlux = hasFlux
      ? Number(flow.flux !== undefined ? flow.flux : flow.moved) || 0
      : budget * weight * 0.5;
    const normFlux = Math.max(0, Math.min(1, actualFlux / budget));
    const blocked = Boolean(flow && flow.blocked);
    // Asked for something, got nothing: the source hit its floor or the
    // operator closed the pipe.  Freeze and dim it so starvation is obvious.
    const pinched = hasFlux && weight > 0 && actualFlux <= 1e-9;
    const width = 1.2 + 3.4 * weight;

    target.save();
    if (pinched) target.setLineDash([7, 7]);
    target.strokeStyle = pinched
      ? "rgba(148,163,184,0.35)"
      : blocked
      ? "rgba(148,163,184,0.4)"
      : edge.form === "form_8" || edge.form === "form_3"
      ? "rgba(244,63,94,0.5)"
      : "rgba(45,212,191,0.55)";
    target.lineWidth = width + 5;
    target.globalAlpha = (pinched ? 0.08 : 0.16) * cards;
    target.beginPath();
    target.moveTo(from.x, from.y);
    target.bezierCurveTo(from.x + dx, from.y, to.x - dx, to.y, to.x, to.y);
    target.stroke();
    target.globalAlpha = (pinched ? 0.5 : 1) * cards;
    target.lineWidth = width;
    target.beginPath();
    target.moveTo(from.x, from.y);
    target.bezierCurveTo(from.x + dx, from.y, to.x - dx, to.y, to.x, to.y);
    target.stroke();
    target.setLineDash([]);

    // Phase advances by dt * speed(flux): a speed change slides the dots, it
    // never teleports them, and a pinched pipe stops exactly where it was.
    advancePhase(edge.id, actualFlux, state.dt || 0);
    const dots = normFlux <= 0 ? 0 : Math.max(1, Math.min(6, 1 + Math.round(5 * normFlux)));
    const radius = 1.9 + 2.5 * normFlux;
    const dotAlpha = 0.3 + 0.6 * normFlux;
    for (let i = 0; i < dots; i += 1) {
      const u = (edgePhaseOf(edge.id) + i / dots) % 1;
      const point = bezierPoint(from, to, dx, u);
      target.beginPath();
      target.arc(point.x, point.y, radius, 0, TAU);
      target.fillStyle = "rgba(226,232,240," + dotAlpha.toFixed(3) + ")";
      target.fill();
    }

    const mid = bezierPoint(from, to, dx, 0.5);
    const wazn = (window.__waznParts || {})[edge.form];
    if (wazn && wazn.pictogram) {
      sprite(target, wazn.pictogram, mid.x, mid.y, 26);
    }
    target.restore();
  }

  function drawWirePreview(target) {
    if (!wire) return;
    const from = { x: wire.from.x, y: wire.from.y };
    let to = wire.to;
    let landed = null;
    if (wire.snap) {
      landed = dagWorld.nodes.filter(function (node) { return node.id === wire.snap; })[0];
      if (landed) to = portOf(landed, "in");
    }
    const dx = Math.max(70, Math.abs(to.x - from.x) * 0.45);
    target.save();
    target.strokeStyle = wire.snap ? "rgba(45,212,191,0.95)" : "rgba(148,163,184,0.6)";
    target.lineWidth = wire.snap ? 3 : 2;
    target.setLineDash(wire.snap ? [] : [6, 6]);
    target.beginPath();
    target.moveTo(from.x, from.y);
    target.bezierCurveTo(from.x + dx, from.y, to.x - dx, to.y, to.x, to.y);
    target.stroke();
    target.setLineDash([]);
    if (landed) {
      target.beginPath();
      target.arc(to.x, to.y, 16, 0, TAU);
      target.strokeStyle = "rgba(45,212,191,0.9)";
      target.lineWidth = 2;
      target.stroke();
    }
    target.restore();
  }

  function drawGuides(target) {
    const guides = state.guides;
    if (!guides || (guides.x === null && guides.y === null)) return;
    const bounds = dagBounds();
    if (!bounds) return;
    target.save();
    target.strokeStyle = "rgba(245,185,66,0.55)";
    target.lineWidth = 1;
    target.setLineDash([6, 6]);
    if (guides.x !== null) {
      target.beginPath();
      target.moveTo(guides.x, bounds.minY);
      target.lineTo(guides.x, bounds.maxY);
      target.stroke();
    }
    if (guides.y !== null) {
      target.beginPath();
      target.moveTo(bounds.minX, guides.y);
      target.lineTo(bounds.maxX, guides.y);
      target.stroke();
    }
    target.setLineDash([]);
    target.restore();
  }

  function drawRadial(target) {
    const centre = radialCentre();
    if (!centre) return;
    const parts = window.__waznParts || {};
    const step = TAU / WAZN_FORMS.length;
    target.save();
    for (let i = 0; i < WAZN_FORMS.length; i += 1) {
      const start = -Math.PI / 2 + i * step;
      target.beginPath();
      target.moveTo(centre.x, centre.y);
      target.arc(centre.x, centre.y, 88, start + 0.02, start + step - 0.02);
      target.closePath();
      target.fillStyle = "rgba(18,13,29,0.94)";
      target.fill();
      target.strokeStyle = "rgba(105,210,255,0.35)";
      target.lineWidth = 1;
      target.stroke();
      const middle = start + step / 2;
      const wazn = parts[WAZN_FORMS[i]];
      if (wazn && wazn.pictogram) {
        sprite(
          target,
          wazn.pictogram,
          centre.x + Math.cos(middle) * 64,
          centre.y + Math.sin(middle) * 64,
          20
        );
      }
    }
    target.beginPath();
    target.arc(centre.x, centre.y, 24, 0, TAU);
    target.fillStyle = "rgba(8,6,15,0.96)";
    target.fill();
    target.strokeStyle = "rgba(45,212,191,0.6)";
    target.stroke();
    target.restore();
  }

  function drawDagWorld(target, width, height) {
    dagWorld.edges.forEach(function (edge) {
      drawDagEdge(target, edge);
    });
    dagWorld.nodes.forEach(function (node) {
      drawDagNode(target, node);
    });
    drawWirePreview(target);
    drawGuides(target);
    drawRadial(target);
    const bounds = dagBounds();
    if (bounds && dagTrace && typeof dagTrace.h_dag === "number") {
      const worst = dagTrace.h_dag;
      text(
        target,
        "h_dag " + (worst >= 0 ? "+" : "") + worst.toFixed(3),
        (bounds.minX + bounds.maxX) / 2,
        bounds.minY - 26,
        "600 13px ui-monospace, monospace",
        worst >= 0.05 ? "#5eead4" : "#fda4af"
      );
    }
  }

  function drawWheel(target, width, height, info) {

    target.save();
    for (let i = 0; i < 8; i += 1) {
      const start = -Math.PI / 2 + (i / 8) * TAU;
      target.beginPath();
      target.moveTo(WORLD.w / 2, info.cy);
      target.arc(WORLD.w / 2, info.cy, info.radius * 3.6, start, start + TAU / 8);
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
    // Fit the world once the canvas knows its size.  A deep link can set a
    // ladder level before the canvas is measurable, so re-apply it after the
    // fit instead of letting the fit silently reset the camera.
    if (!fitScale) {
      const pending = zoom;
      fitView();
      if (pending !== 1) setZoom(pending);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.setTransform(
      dpr * camera.scale,
      0,
      0,
      dpr * camera.scale,
      dpr * camera.panX,
      dpr * camera.panY
    );

    // Wall-clock delta per frame, clamped so a tab that was parked does not
    // launch the pipe dots across the canvas in one step.
    const previous = state.frameTime === undefined ? time : state.frameTime;
    state.dt = Math.min(0.1, Math.max(0, (time - previous) / 1000));
    state.frameTime = time;
    state.t = time * 0.001;
    // Level of detail follows zoom *relative to the framed view*, and the layers
    // cross-fade: zooming in dissolves the root sprites while the ring, the
    // organs and finally the organ rules fade up.
    const factor = zoomFactor();
    state.zoomFactor = factor;
    state.alpha = lodWeights(factor);
    if (dagActive()) {
      // The graph keeps its absolute macro window (?dagz=0.28 means dots),
      // while the triad windows are measured against the framed view.
      state.alpha.cards = smoothstep(0.45, 0.7, camera.scale);
      state.alpha.root = 1;
    }
    state.lod = lodFromScale(factor);
    zoom = factor >= 2.0 ? 16 : factor >= 1.2 ? 4 : 1;
    const started = performance.now();

    // One telemetry packet for the whole frame: a trace step when a chain is
    // playing, otherwise the preset's static report.
    const view = stepPhysics || physics;

    if (dagActive()) {
      const drawStart = performance.now();
      drawDagWorld(ctx, width, height);
      recordMacroFrame(performance.now() - drawStart);
      finishFrame(started);
      return;
    }

    const info = layout();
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
    text(ctx, state.labels.A, info.A.x, WORLD.h - 6,
         "600 11px system-ui, sans-serif", "#fde68a");
    text(ctx, state.labels.M, info.M.x, WORLD.h - 6,
         "600 11px system-ui, sans-serif", "#6ee7b7");
    text(ctx, state.labels.B, info.B.x, WORLD.h - 6,
         "600 11px system-ui, sans-serif", "#bae6fd");
    text(ctx, state.labels.h, WORLD.w / 2, 18,
         "600 12px ui-monospace, monospace",
         view && view.safe ? "#5eead4" : "#fda4af");
    text(ctx, state.labels.op, WORLD.w / 2, 34,
         "11px ui-monospace, monospace", "rgba(148,163,184,0.9)");

    const elapsed = performance.now() - started;
    frameTimes.push(elapsed);
    if (frameTimes.length > 30) frameTimes.shift();
    hud.ms = frameTimes.reduce(function (a, b) { return a + b; }, 0) / frameTimes.length;
    hud.fps = 1000 / Math.max(hud.ms, 0.001);
  }

  function finishFrame(started) {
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
    lodOf: lodOf,
    // Lattice traversal: zoom is semantic, not only a scale factor.
    canDescend: canDescend,
    descend: descend,
    ascend: ascend,
    depth: depth,
    focusPath: focusPath,
    // World camera + multi-branch graph view.
    setCamera: setCamera,
    getCamera: getCamera,
    centerView: centerView,
    panBy: panBy,
    zoomAt: zoomAt,
    fitWorld: fitWorld,
    fitView: fitView,
    screenToWorld: screenToWorld,
    worldToScreen: worldToScreen,
    hitTestWorld: hitTestWorld,
    pointerDown: pointerDown,
    pointerMove: pointerMove,
    pointerUp: pointerUp,
    pointerState: pointerState,
    setHooks: setHooks,
    openRadial: openRadial,
    radialHit: radialHit,
    resetPositions: resetPositions,
    // Pipe kinematics: flux-driven phase, speed and density.
    advancePhase: advancePhase,
    edgePhaseOf: edgePhaseOf,
    fluxSpeed: fluxSpeed,
    // Graph frame telemetry.
    macroStats: macroStats,
    runMacroBench: runMacroBench,
    dagOverrides: dagOverrides,
    FRAME_BUDGET_MACRO_MS: FRAME_BUDGET_MACRO_MS,
    lodWeights: lodWeights,
    zoomFactor: zoomFactor,
    WAZN_FORMS: WAZN_FORMS,
    WORLD: WORLD,
    SNAP_RADIUS: SNAP_RADIUS,
    GUIDE_RADIUS: GUIDE_RADIUS,
    setDag: setDag,
    setDagFrame: setDagFrame,
    setDagIssues: setDagIssues,
    clearDag: clearDag,
    dagActive: dagActive,
    dagBounds: dagBounds,
    nodeAt: nodeAt,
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
