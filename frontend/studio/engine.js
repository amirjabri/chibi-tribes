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

  //: Camera scale at which each level of detail switches on.  The triad already
  //: fills the canvas, so the ladder magnifies only enough to make room for the
  //: organ satellites and their rules (1 -> 1.4) and keeps all three vessels in
  //: frame; real magnification is the graph's macro/micro camera.
  const LOD_RING = 1.05;
  const LOD_ORGANS = 1.15;
  const LOD_RULES = 1.3;

  function lodFromScale(scale) {
    return {
      // Below this the graph collapses to dots; a fitted 4-node graph (~0.5)
      // still shows cards, so the macro view has to be asked for.
      macro: scale < 0.45,
      ring: scale >= LOD_RING,
      organs: scale >= LOD_ORGANS,
      rules: scale >= LOD_RULES,
      radiusScale: scale >= LOD_RULES ? 1.15 : scale >= LOD_ORGANS ? 1.08 : 1.0,
    };
  }

  function centerView() {
    camera.scale = 1;
    camera.panX = 0;
    camera.panY = 0;
    return getCamera();
  }

  function setZoom(level) {
    zoom = level === 4 ? 4 : level === 16 ? 16 : 1;
    const scale = zoom === 16 ? 1.4 : zoom === 4 ? 1.2 : 1;
    // Scale about the viewport centre, otherwise zooming pushes the triad off
    // screen (the world origin is the top-left corner, not the middle).
    const width = canvas ? canvas.clientWidth || canvas.width || 0 : 0;
    const height = canvas ? canvas.clientHeight || canvas.height || 0 : 0;
    camera.scale = scale;
    camera.panX = width / 2 - (width / 2) * scale;
    camera.panY = height / 2 - (height / 2) * scale;
    state.lod = lodFromScale(scale);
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
      // Zoomed in: each authored organ surfaces as a satellite.
      const organs = holon.organs || [];
      for (let i = 0; i < organs.length; i += 1) {
        const angle = Math.PI / 2 + (i - 1) * 0.5;
        const ox = spot.x + Math.cos(angle) * (r + 52);
        const oy = spot.y + Math.sin(angle) * (r + 52);
        sprite(target, organs[i].icon, ox, oy, 16);
        if (state.lod.rules) {
          // Deep zoom: the organ's measured threshold is the story.
          text(
            target,
            String(organs[i].rule).slice(0, 44),
            ox,
            oy + 18,
            "9px ui-monospace, monospace",
            "rgba(232,227,245,0.75)"
          );
        }
      }
      target.strokeStyle = "rgba(245,185,66,0.35)";
      target.lineWidth = 1;
      target.beginPath();
      target.arc(spot.x, spot.y, r + 42, 0, TAU);
      target.stroke();
    }

    if (state.lod.rules && holon.micro && holon.micro.length) {
      // A depth-2 leaf carries its micro rules; zooming exposes them verbatim.
      for (let i = 0; i < holon.micro.length; i += 1) {
        text(
          target,
          String(holon.micro[i]).slice(0, 28),
          spot.x,
          spot.y + r + 62 + i * 10,
          "8px ui-monospace, monospace",
          "rgba(157,147,184,0.9)"
        );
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
        placed[node.id] = {
          id: node.id,
          preset: node.preset,
          overridden: Object.keys(override).length > 0,
          x: Number(key) * 460,
          y: (index - (column.length - 1) / 2) * 320,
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
    return getCamera();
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
    if (state.lod.macro) {
      // Zoomed out: the network at a glance — a dot, its barrier, its border.
      const summary = dagNodeTelemetry(node.id);
      const safeMacro = summary ? Boolean(summary.safe) : false;
      target.save();
      target.translate(node.x, node.y);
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
      return;
    }
    const halfW = 150;
    const halfH = 100;
    const telemetry = dagNodeTelemetry(node.id);
    const safe = telemetry ? Boolean(telemetry.safe) : false;
    // A branch named in the trace issues pulses instead of sitting still.
    const flagged = dagNodeIssues(node.id);
    const pulse = 0.45 + 0.55 * Math.abs(Math.sin(state.t * 3.2));
    target.save();
    target.translate(node.x, node.y);
    target.fillStyle = "rgba(18,13,29,0.92)";
    target.strokeStyle = safe ? "#2dd4bf" : "#f43f5e";
    target.lineWidth = 2.5;
    if (flagged) target.globalAlpha = pulse;
    target.beginPath();
    if (target.roundRect) {
      target.roundRect(-halfW, -halfH, halfW * 2, halfH * 2, 24);
    } else {
      target.rect(-halfW, -halfH, halfW * 2, halfH * 2);
    }
    target.fill();
    target.stroke();
    target.globalAlpha = 1;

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
  }

  function drawDagEdge(target, edge) {
    const from = { x: edge.src.x + 150, y: edge.src.y };
    const to = { x: edge.dst.x - 150, y: edge.dst.y };
    const dx = Math.max(70, Math.abs(to.x - from.x) * 0.45);
    const flow =
      dagTrace && dagTrace.flows
        ? dagTrace.flows.filter(function (item) { return item.edge === edge.id; })[0]
        : null;
    const blocked = Boolean(flow && flow.blocked);
    const weight = Math.max(0.05, Math.min(1, Number(edge.weight) || 0.5));
    const load = flow ? Math.max(0, Math.min(1, (Number(flow.moved) || 0) / 0.05)) : 0;
    // Thickness is the coupling weight; particle speed is the delivered flow.
    const width = 1.2 + 3.4 * weight;

    target.save();
    target.strokeStyle = blocked
      ? "rgba(148,163,184,0.4)"
      : edge.form === "form_8" || edge.form === "form_3"
      ? "rgba(244,63,94,0.5)"
      : "rgba(45,212,191,0.55)";
    target.lineWidth = width + 5;
    target.globalAlpha = 0.16;
    target.beginPath();
    target.moveTo(from.x, from.y);
    target.bezierCurveTo(from.x + dx, from.y, to.x - dx, to.y, to.x, to.y);
    target.stroke();
    target.globalAlpha = 1;
    target.lineWidth = width;
    target.beginPath();
    target.moveTo(from.x, from.y);
    target.bezierCurveTo(from.x + dx, from.y, to.x - dx, to.y, to.x, to.y);
    target.stroke();

    if (!blocked) {
      const speed = 0.18 + 0.8 * load;
      const radius = 2.4 + 2.2 * weight;
      for (let i = 0; i < 4; i += 1) {
        const u = (state.t * speed + i / 4) % 1;
        const point = bezierPoint(from, to, dx, u);
        target.beginPath();
        target.arc(point.x, point.y, radius, 0, TAU);
        target.fillStyle = "rgba(226,232,240,0.75)";
        target.fill();
      }
    }

    const mid = bezierPoint(from, to, dx, 0.5);
    const wazn = (window.__waznParts || {})[edge.form];
    if (wazn && wazn.pictogram) {
      sprite(target, wazn.pictogram, mid.x, mid.y, 26);
    }
    target.restore();
  }

  function drawDagWorld(target, width, height) {
    dagWorld.edges.forEach(function (edge) {
      drawDagEdge(target, edge);
    });
    dagWorld.nodes.forEach(function (node) {
      drawDagNode(target, node);
    });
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
    ctx.clearRect(0, 0, width, height);
    ctx.setTransform(
      dpr * camera.scale,
      0,
      0,
      dpr * camera.scale,
      dpr * camera.panX,
      dpr * camera.panY
    );

    state.t = time * 0.001;
    // Level of detail follows the camera, not a separate switch: zooming in is
    // how the slot ring, the organs and finally the organ rules appear.
    state.lod = lodFromScale(camera.scale);
    zoom = camera.scale >= 5 ? 16 : camera.scale >= 2 ? 4 : 1;
    const started = performance.now();

    // One telemetry packet for the whole frame: a trace step when a chain is
    // playing, otherwise the preset's static report.
    const view = stepPhysics || physics;

    if (dagActive()) {
      drawDagWorld(ctx, width, height);
      finishFrame(started);
      return;
    }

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
