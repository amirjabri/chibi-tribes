/* ==========================================================================
   Radical Algebra Studio - UI wiring.
   Every number displayed comes from the API; the client never re-derives a
   verdict, so the screen cannot drift from the verified engine.
   ========================================================================== */

(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };

  //: Captured before anything can rewrite the address bar; ``loadPreset`` syncs
  //: the URL on every load, so re-reading ``location.search`` later would lose
  //: the deep link we are trying to apply.
  var INITIAL_PARAMS = new URLSearchParams(window.location.search);

  var app = {
    preset: "neighborhood",
    physics: null,
    trace: null,
    step: -1,
    muted: false,
    target: 0.05,
    grammar: null,
    dragging: null,
    lastViolations: 0,
  };

  function getJSON(path, options) {
    var init = Object.assign({ cache: "no-store" }, options || {});
    return fetch(path, init).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        if (!response.ok) {
          var error = new Error("HTTP " + response.status);
          error.payload = body;
          throw error;
        }
        return body;
      });
    });
  }

  function boot() {
    Engine.attach($("stage-canvas"));
    return getJSON("/api/glyph/grammar")
      .then(function (grammar) {
        app.grammar = grammar;
        prepareVocabularies(grammar);
        $("pill-link").textContent = "connected";
        $("pill-link").className = "pill ok";
        return getJSON("/api/glyph/presets");
      })
      .then(function (presets) {
        var select = $("preset");
        select.innerHTML = presets.presets
          .map(function (row) {
            return '<option value="' + row.key + '">' + row.title + "</option>";
          })
          .join("");
        select.addEventListener("change", function () {
          app.preset = select.value;
          loadPreset();
        });
        $("btn-trace").addEventListener("click", function () { runTrace(false); });
        $("btn-llm").addEventListener("click", function () { runTrace(true); });
        $("btn-mute").addEventListener("click", toggleMute);
        $("btn-selftest").addEventListener("click", function () { runSelftest(); });
        $("target").addEventListener("input", function () {
          app.target = Number($("target").value);
          $("target-val").textContent = app.target.toFixed(2);
        });
        bindCanvas();
        bindZoom();
        bindZoomInput();
        bindDemo();
        bindCompose();
        bindDag();
        bindPointerHooks();
        bindPresetDrag();
        bindStagePointers($("stage-canvas"));
        initTelemetryStream();
        return loadPreset().then(function () {
          return applyUrlState();
        });
      })
      .then(function () {
        requestAnimationFrame(loop);
      })
      .catch(function (error) {
        $("pill-link").textContent = "offline";
        $("pill-link").className = "pill bad";
        renderWarnings([String(error.message)]);
      });
  }

  function prepareVocabularies(grammar) {
    var pictograms = {};
    Object.keys(grammar.radicals).forEach(function (slot) {
      grammar.radicals[slot].forEach(function (glyph) {
        pictograms[glyph.key] = glyph.pictogram;
      });
    });
    window.__glyphPictograms = pictograms;
    window.__waznParts = grammar.wazn;
  }

  function loadPreset() {
    return getJSON("/api/glyph/presets/" + encodeURIComponent(app.preset))
      .then(function (payload) {
        Engine.setPreset(payload);
        Engine.setStepPhysics(null);
        Engine.clearDag();
        app.dag = null;
        app.payload = payload;
        app.physics = payload.physics;
        app.trace = null;
        app.step = -1;
        $("preset-title").textContent = payload.title;
        buildAtlas(payload.triad);
        renderSlots(payload.triad, payload.physics);
        renderCompose();
        renderCrumbs();
        syncUrl();
        $("step-list").innerHTML = "";
        $("plan-source").textContent = "idle";
        $("plan-source").className = "pill idle mono";
        renderWarnings([]);
        updateChrome(payload.physics, payload.triad.wazn);
      });
  }

  function buildAtlas(triad) {
    var pictograms = [];
    Object.keys(window.__glyphPictograms || {}).forEach(function (key) {
      pictograms.push(window.__glyphPictograms[key]);
    });
    // Coupling badges are wazn pictograms, drawn as sprites like everything else.
    Object.keys(window.__waznParts || {}).forEach(function (key) {
      pictograms.push(window.__waznParts[key].pictogram);
    });
    ["A", "M", "B"].forEach(function (key) {
      var holon = triad.holons[key];
      pictograms.push(holon.subject);
      (holon.organs || []).forEach(function (organ) {
        pictograms.push(organ.icon);
      });
    });
    Engine.buildAtlas(pictograms);
  }

  /* -- multi-branch graph view -------------------------------------------
     A graph is fetched with its trace, handed to the engine and framed by the
     camera.  Nothing here recomputes a number: the frame strip is whatever
     run_dag_trace produced on the server. */

  function applyDagFrame(index) {
    var frames = (app.dagTrace && app.dagTrace.frames) || [];
    if (!frames.length) return null;
    var bounded = Math.max(0, Math.min(frames.length - 1, Number(index) || 0));
    Engine.setDagFrame(frames[bounded]);
    app.dagStep = bounded;
    return frames[bounded];
  }

  function fitDag() {
    var canvas = $("stage-canvas");
    if (!canvas) return;
    var rect = canvas.getBoundingClientRect();
    Engine.fitWorld(rect.width, rect.height);
    syncDagHud();
  }

  function syncDagHud() {
    var node = $("dag-zoom");
    if (node) node.textContent = Math.round(Engine.getCamera().scale * 100) + "%";
    var cam = $("cam-zoom");
    if (cam) cam.textContent = Math.round(Engine.getCamera().scale * 100) + "%";
  }

  function renderDagStatus(payload) {
    var node = $("dag-status");
    if (!node) return;
    var trace = (payload && payload.trace) || {};
    var source = (payload && payload.plan && payload.plan.source) || "?";
    var worst = Number(trace.h_dag || 0);
    node.textContent =
      source + " \u00b7 h_dag " + (worst >= 0 ? "+" : "") + worst.toFixed(3) +
      " \u00b7 " + (trace.safe ? "safe" : "rejected");
    node.className = "mono small " + (trace.safe ? "ok-text" : "bad-text");
  }

  function loadDag(key, options) {
    var useLlm = Boolean(options && options.useLlm);
    return getJSON("/api/glyph/dags/" + encodeURIComponent(key))
      .then(function (detail) {
        app.dag = detail.dag;
        // Adopt the loaded graph as the draft so its nodes and overrides are
        // immediately editable rather than only visible on the canvas.
        app.dagDraft = {
          key: detail.dag.key,
          title: detail.dag.title,
          nodes: JSON.parse(JSON.stringify(detail.dag.nodes || [])),
          edges: JSON.parse(JSON.stringify(detail.dag.edges || [])),
        };
        return getJSON("/api/glyph/dags/trace", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ key: key, use_llm: useLlm }),
        });
      })
      .then(function (payload) {
        app.dagTrace = payload.trace;
        applyDagFrame(payload.trace.frames.length - 1);
        Engine.setDag(app.dag, (payload.trace.frames || []).slice(-1)[0]);
        Engine.setDagIssues((payload.trace && payload.trace.issues) || []);
        fitDag();
        // ?dagz= forces a camera scale so the macro (dot) view is reproducible.
        var requested = Number(INITIAL_PARAMS.get("dagz") || 0);
        if (requested > 0) {
          Engine.setCamera(requested, Engine.getCamera().panX, Engine.getCamera().panY);
          var rect = $("stage-canvas").getBoundingClientRect();
          Engine.fitWorld(rect.width, rect.height);
          Engine.setCamera(requested, Engine.getCamera().panX, Engine.getCamera().panY);
          syncDagHud();
        }
        renderDagStatus(payload);
        renderDagDraft();
        return payload;
      })
      .catch(function (error) {
        renderWarnings(["graph: " + error.message]);
        return null;
      });
  }

  function openNode(nodeId) {
    if (!app.dag) return Promise.resolve(null);
    var graphKey = app.dag.key;
    return getJSON(
      "/api/glyph/dags/" + encodeURIComponent(graphKey) + "/nodes/" + encodeURIComponent(nodeId)
    )
      .then(function (detail) {
        // Drill into the node: the server expanded the preset with its overrides.
        Engine.clearDag();
        Engine.setPreset({ triad: detail.triad });
        Engine.setStepPhysics(null);
        app.dag = null;
        app.dagTrace = null;
        app.physics = detail.physics;
        app.nodeView = { graph: graphKey, node: nodeId };
        updateChrome(detail.physics, null);
        renderCrumbs();
        setDagStatus(
          "node " + nodeId + " \u00b7 h " + Number(detail.physics.cbf_hx).toFixed(3),
          Boolean(detail.physics.safe)
        );
        syncUrl();
        return detail;
      })
      .catch(function (error) {
        renderWarnings(["node: " + error.message]);
        return null;
      });
  }

  function showPreset() {
    Engine.clearDag();
    app.dag = null;
    app.dagTrace = null;
    renderDagStatus(null);
    var status = $("dag-status");
    if (status) {
      status.textContent = "\u2014";
      status.className = "mono small dim";
    }
    return loadPreset();
  }

  function refreshDagList() {
    return getJSON("/api/glyph/dags").then(function (payload) {
      var select = $("dag-select");
      if (!select) return payload;
      var current = select.value;
      select.innerHTML = payload.dags
        .map(function (row) {
          var label = row.title + (row.source === "user" ? "  (custom)" : "");
          return '<option value="' + row.key + '">' + label + "</option>";
        })
        .join("");
      if (current) select.value = current;
      return payload;
    });
  }


  function runTrace(useLlm) {
    var button = useLlm ? $("btn-llm") : $("btn-trace");
    button.disabled = true;
    button.textContent = useLlm ? "asking..." : "running...";
    getJSON("/api/glyph/trace", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        preset: app.preset,
        target: app.target,
        use_llm: Boolean(useLlm),
        prompt: $("prompt").value || "",
      }),
    })
      .then(function (payload) {
        app.trace = payload.trace;
        renderTrace(payload.trace, payload.plan);
        playTrace();
      })
      .catch(function (error) {
        var detail = error.payload && error.payload.detail;
        if (detail && detail.trace) {
          app.trace = detail.trace;
          renderTrace(detail.trace, detail.plan);
          renderWarnings((detail.trace.issues || []).concat(["trace rejected"]));
        } else {
          renderWarnings([String(error.message)]);
        }
      })
      .then(function () {
        button.disabled = false;
        button.textContent = useLlm ? "Ask model" : "Run 4-step trace";
      });
  }

  function renderTrace(trace, plan) {
    var list = $("step-list");
    list.innerHTML = (trace.steps || [])
      .map(function (step, index) {
        var h = (step.h >= 0 ? "+" : "") + step.h.toFixed(3);
        return '<li data-step="' + index + '"><span class="mono">' + step.form +
          "</span> <b>" + step.name + "</b> " +
          '<span class="mono dim">h ' + h + "</span> " +
          '<span class="mono dim">A ' + step.scores.A.toFixed(1) +
          " / B " + step.scores.B.toFixed(1) + "</span></li>";
      })
      .join("");
    Array.prototype.forEach.call(list.querySelectorAll("li"), function (node) {
      node.addEventListener("click", function () {
        app.step = Number(node.dataset.step);
        var step = app.trace.steps[app.step];
        Engine.setTrace(app.trace, app.step);
        Engine.setStepPhysics(step);
        updateChrome(step, step.form);
      });
    });
    var source = (plan && plan.source) || "deterministic";
    $("plan-source").textContent = source;
    $("plan-source").className = "pill mono " + (source === "llm" ? "ok" : "idle");
    renderWarnings(((plan && plan.warnings) || []).concat(trace.issues || []));
  }

  function playTrace(intervalMs) {
    if (!app.trace) return;
    var gap = intervalMs || 900;
    var index = 0;
    var tick = function () {
      if (!app.trace || index >= app.trace.steps.length) return;
      app.step = index;
      var step = app.trace.steps[index];
      Engine.setTrace(app.trace, index);
      Engine.setStepPhysics(step);
      updateChrome(step, step.form);
      index += 1;
      setTimeout(tick, gap);
    };
    tick();
  }

  function renderWarnings(items) {
    var list = (items || []).filter(Boolean);
    $("warnings").innerHTML = list.length
      ? list.map(function (item) { return "<li>" + String(item) + "</li>"; }).join("")
      : "<li class='dim'>none</li>";
  }

  function renderSlots(triad, physics) {
    var glyphs = window.__glyphPictograms || {};
    $("vessel-panel").innerHTML = ["A", "M", "B"]
      .map(function (key) {
        var holon = triad.holons[key];
        return '<div class="vessel-row"><span class="dot" style="background:' +
          holon.color + '"></span><span>' + holon.title + "</span>" +
          '<span class="mono dim">' + physics.scores[key].toFixed(1) + "</span>" +
          '<span class="mono dim">' + Math.round(holon.stock * 100) + "%</span></div>";
      })
      .join("");
    $("slot-panel").innerHTML = ["A", "M", "B"]
      .map(function (key) {
        var holon = triad.holons[key];
        var chips = ["crown", "wall", "affect", "base"]
          .map(function (slot) {
            return '<span class="chip">' + slot + " " +
              (glyphs[holon[slot]] || holon[slot]) + "</span>";
          })
          .join("");
        return '<div class="slot-row"><b style="color:' + holon.color + '">' +
          key + "</b>" + chips + "</div>";
      })
      .join("");
  }

  function updateChrome(physics, wazn) {
    if (physics) {
      // A trace step and a preset report are both telemetry packets; steps name
      // the barrier `h`, preset reports name it `cbf_hx`.
      var hx = physics.cbf_hx !== undefined ? physics.cbf_hx : physics.h;
      $("pill-cbf").textContent =
        "h " + (hx >= 0 ? "+" : "") + hx.toFixed(3);
      $("pill-cbf").className = "pill " + (physics.safe ? "ok" : "bad");
      $("cert").innerHTML = "<div>status <b>" + physics.cbf.smt_status + "</b> " +
        (physics.safe ? "mizan safe" : "fracture") + "</div>" +
        "<div>margins A " + physics.cbf.margins.A.toFixed(3) + " / B " +
        physics.cbf.margins.B.toFixed(3) + "</div>" +
        "<div>binding " + physics.binding + " imbalance " +
        physics.imbalance.toFixed(2) + "</div>" +
        "<div>total stock " + physics.total_stock.toFixed(6) + "</div>" +
        "<div>operator " + (wazn || "") + " (" + physics.operator.pipe_op +
        ", conserves=" + physics.operator.conserves + ")</div>";
    }
    var stocks = Engine.state.stocks;
    $("conservation").textContent = "\u03A3stock " +
      (stocks.A + stocks.M + stocks.B).toFixed(6);
    $("expression").textContent = wazn ? "wazn " + wazn : "";
    $("pill-perf").textContent = Engine.hud.fps.toFixed(0) + " fps";
  }

  function bindCanvas() {
    var canvas = $("stage-canvas");
    // Hover is a world-space question: invert the camera, then compare against
    // the same coordinates the engine draws with.
    canvas.addEventListener("pointermove", function (event) {
      var rect = canvas.getBoundingClientRect();
      var world = Engine.screenToWorld(event.clientX - rect.left, event.clientY - rect.top);
      app.lastPointerWorld = world;
      if (Engine.dagActive()) return;
      var info = Engine.layout();
      var best = null;
      ["A", "M", "B"].forEach(function (key) {
        if (Math.hypot(info[key].x - world.x, info[key].y - world.y) < info.radius * 1.3) {
          best = key;
        }
      });
      Engine.setHover(best);
    });
  }

  /* -- level of detail ---------------------------------------------------
     The engine already renders three LODs; these buttons are the only way to
     reach them interactively (1x vessels, 4x slot ring, 16x organ satellites).
     1x / 4x / 16x map onto Engine.setZoom. */

  function syncZoomUi() {
    var level = Engine.getZoom();
    Array.prototype.forEach.call(
      document.querySelectorAll(".zoom-btn[data-zoom]"),
      function (btn) {
        var on = Number(btn.dataset.zoom) === level;
        btn.classList.toggle("is-on", on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
      }
    );
    syncDagHud();
  }

  function setZoom(level) {
    Engine.setZoom(level);
    syncZoomUi();
    syncUrl();
  }

  function bindZoom() {
    Array.prototype.forEach.call(
      document.querySelectorAll(".zoom-btn[data-zoom]"),
      function (btn) {
        btn.addEventListener("click", function () {
          setZoom(Number(btn.dataset.zoom));
        });
      }
    );
    var up = $("btn-up");
    if (up) {
      up.addEventListener("click", function () { leaveVessel(); });
    }
    syncZoomUi();
  }

  /* -- fractal drill-down ------------------------------------------------
     The lattice is 3 -> 9 -> 27 holons deep.  Raising the zoom level only
     decorates the root; descending swaps the engine's triad for a vessel's
     child triad, so the same renderer draws the deeper structure.  Physics for
     the node comes from the server: the client never scores a triad. */

  function nodeRequest(path) {
    return getJSON(
      "/api/glyph/presets/" + encodeURIComponent(app.preset) + "/node",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: path }),
      }
    );
  }

  function renderCrumbs() {
    var host = $("crumbs");
    if (!host) return;
    var path = Engine.focusPath();
    var html = ['<button type="button" class="crumb" data-depth="0">root</button>'];
    path.forEach(function (key, index) {
      html.push('<span class="crumb-sep">&rsaquo;</span>');
      html.push(
        '<button type="button" class="crumb" data-depth="' + (index + 1) + '">' + key + "</button>"
      );
    });
    host.innerHTML = html.join("");
    Array.prototype.forEach.call(host.querySelectorAll(".crumb"), function (chip) {
      chip.addEventListener("click", function () {
        leaveVessel(Number(chip.dataset.depth));
      });
    });
    var up = $("btn-up");
    if (up) up.disabled = !path.length;
  }

  function applyNode(payload) {
    app.physics = payload.physics;
    Engine.setStepPhysics(null);
    updateChrome(payload.physics, null);
    return payload;
  }

  function enterVessel(key) {
    if (!Engine.descend(key)) return Promise.resolve(null);
    Engine.resetPositions();
    Engine.centerView();
    app.trace = null;
    app.step = -1;
    $("step-list").innerHTML = "";
    renderCrumbs();
    syncUrl();
    return nodeRequest(Engine.focusPath())
      .then(applyNode)
      .catch(function (error) {
        renderWarnings([String(error.message)]);
        return null;
      });
  }

  function leaveVessel(toDepth) {
    var target = typeof toDepth === "number" ? toDepth : Engine.depth() - 1;
    while (Engine.depth() > target) {
      if (!Engine.ascend()) break;
    }
    Engine.resetPositions();
    Engine.centerView();
    renderCrumbs();
    syncUrl();
    return nodeRequest(Engine.focusPath())
      .then(applyNode)
      .catch(function () { return null; });
  }

  function syncUrl() {
    if (app.suppressUrl || demoActive()) return;
    if (!window.history || !window.history.replaceState) return;
    var params = new URLSearchParams(window.location.search);
    var zoom = Engine.getZoom();
    if (zoom === 1) params.delete("z");
    else params.set("z", String(zoom));
    var path = Engine.focusPath();
    if (path.length) params.set("focus", path.join("."));
    else params.delete("focus");
    if (app.dag && app.dag.key) params.set("dag", app.dag.key);
    else params.delete("dag");
    var query = params.toString();
    window.history.replaceState(
      null,
      "",
      window.location.pathname + (query ? "?" + query : "")
    );
  }

  function applyUrlState() {
    var params = INITIAL_PARAMS;
    var zoom = Number(params.get("z") || 1);
    app.suppressUrl = true;
    var chain = Promise.resolve(null);
    (params.get("focus") || "")
      .split(".")
      .filter(Boolean)
      .forEach(function (key) {
        chain = chain.then(function () { return enterVessel(key); });
      });
    var graph = params.get("dag");
    if (graph) {
      chain = chain.then(function () { return loadDag(graph, {}); });
    }
    return chain.then(function (result) {
      // Zoom is applied last: focusing a node re-centres the camera.
      if (zoom === 4 || zoom === 16) setZoom(zoom);
      app.suppressUrl = false;
      syncUrl();
      return result;
    });
  }

  function stepZoom(direction) {
    var ladder = [1, 4, 16];
    var index = ladder.indexOf(Engine.getZoom());
    if (index < 0) index = 0;
    index = Math.max(0, Math.min(ladder.length - 1, index + direction));
    setZoom(ladder[index]);
  }

  function bindZoomInput() {
    var canvas = $("stage-canvas");
    if (canvas) {
      canvas.addEventListener("wheel", function (event) {
        event.preventDefault();
        if (Engine.dagActive()) {
          var rect = canvas.getBoundingClientRect();
          Engine.zoomAt(
            event.deltaY < 0 ? 1.12 : 1 / 1.12,
            event.clientX - rect.left,
            event.clientY - rect.top
          );
          syncDagHud();
        } else {
          var rect = canvas.getBoundingClientRect();
          var before = Engine.getZoom();
          Engine.zoomAt(
            event.deltaY < 0 ? 1.15 : 1 / 1.15,
            event.clientX - rect.left,
            event.clientY - rect.top
          );
          if (Engine.getZoom() !== before) syncUrl();
        }
      }, { passive: false });

      canvas.addEventListener("dblclick", function (event) {
        if (!Engine.dagActive()) return;
        var rect = canvas.getBoundingClientRect();
        var nodeId = Engine.nodeAt(event.clientX - rect.left, event.clientY - rect.top);
        if (nodeId) openNode(nodeId);
      });
    }
    document.addEventListener("keydown", function (event) {
      if (demoActive()) return;
      if (event.key === "0") {
        fitAll();
      } else if (event.key === "+" || event.key === "=") {
        stepZoom(1);
      } else if (event.key === "-" || event.key === "_") {
        stepZoom(-1);
      } else if (event.key === "Enter") {
        if (Engine.state.hover) enterVessel(Engine.state.hover);
      } else if (event.key === "Backspace") {
        event.preventDefault();
        leaveVessel();
      } else if (event.key === "Escape") {
        leaveVessel(0);
      }
    });
  }

  /* -- silent demo -------------------------------------------------------
     The claim under test: a multi-variable conflict resolves with no English
     on screen.  The canvas gate is muted, the prose chrome is hidden, and the
     deterministic four-step chain runs so the barrier itself is the narration. */

  var DEMO_PRESET = "cognitive_watershed_collapse";
  var DEMO_STEP_MS = 1400;

  function demoActive() {
    return document.body.classList.contains("demo-silent");
  }

  function startSilentDemo() {
    if (demoActive()) {
      return Promise.resolve(null);
    }
    // A graph that is already on screen stays: the demo mutes it and walks its
    // frames instead of switching to the single-triad preset.
    if (app.dag && app.dagTrace) {
      app.demoReturn = { preset: app.preset, muted: app.muted, graph: true };
      document.body.classList.add("demo-silent");
      app.muted = true;
      Engine.setMute(true);
      syncMuteUi();
      var frames = app.dagTrace.frames || [];
      var index = 0;
      var walk = function () {
        if (!demoActive() || index >= frames.length) return;
        applyDagFrame(index);
        index += 1;
        setTimeout(walk, DEMO_STEP_MS);
      };
      walk();
      return Promise.resolve(null);
    }
    app.demoReturn = { preset: app.preset, muted: app.muted };
    document.body.classList.add("demo-silent");
    app.muted = true;
    Engine.setMute(true);
    syncMuteUi();
    app.preset = DEMO_PRESET;
    $("preset").value = DEMO_PRESET;
    return loadPreset()
      .then(function () {
        return getJSON("/api/glyph/trace", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            preset: DEMO_PRESET,
            target: app.target,
            use_llm: false,
            prompt: "",
          }),
        });
      })
      .then(function (payload) {
        app.trace = payload.trace;
        renderTrace(payload.trace, payload.plan);
        playTrace(DEMO_STEP_MS);
        return payload;
      })
      .catch(function (error) {
        stopSilentDemo();
        renderWarnings([String(error.message)]);
        return null;
      });
  }

  function stopSilentDemo() {
    if (!demoActive()) {
      return;
    }
    document.body.classList.remove("demo-silent");
    var restore = app.demoReturn || {};
    app.muted = Boolean(restore.muted);
    Engine.setMute(app.muted);
    Engine.setStepPhysics(null);
    syncMuteUi();
    if (restore.graph) {
      return;
    }
    if (restore.preset && restore.preset !== app.preset) {
      app.preset = restore.preset;
      $("preset").value = app.preset;
      loadPreset();
    }
  }

  function bindDemo() {
    var start = $("btn-demo");
    if (start) {
      start.addEventListener("click", function () { startSilentDemo(); });
    }
    var exit = $("demo-exit");
    if (exit) {
      exit.addEventListener("click", stopSilentDemo);
    }
    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        stopSilentDemo();
      }
    });
  }

  var dragQueue = Promise.resolve();
  function pushDrag(key, delta) {
    var step = Math.max(-0.25, Math.min(0.25, delta));
    dragQueue = dragQueue.then(function () {
      return getJSON("/api/glyph/drag", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          preset: app.preset,
          stocks: Engine.state.stocks,
          vessel: key,
          delta: step,
        }),
      })
        .then(function (payload) {
          Engine.setStocks(payload.stocks);
          app.physics = payload.physics;
          updateChrome(payload.physics, Engine.state.triad.wazn);
        })
        .catch(function (error) {
          renderWarnings([String(error.message)]);
        });
    });
  }

  function cycleOperator() {
    var order = Object.keys(app.grammar.wazn);
    var current = Engine.state.triad.wazn;
    var next = order[(order.indexOf(current) + 1) % order.length];
    Engine.setWazn(next);
    var meta = window.__waznParts[next] || {};
    $("expression").textContent = "wazn " + next + " (" + (meta.label || "") + ")";
  }

  function toggleMute() {
    app.muted = !app.muted;
    Engine.setMute(app.muted);
    syncMuteUi();
  }

  var loopTicks = 0;
  function loop(time) {
    // A throwing frame must never take the animation loop down with it: report
    // once and keep scheduling, otherwise the canvas stays blank forever.
    try {
      Engine.frame(time, app.physics);
    } catch (error) {
      var message = "render error: " + String(error && error.message);
      if (app.lastRenderError !== message) {
        app.lastRenderError = message;
        renderWarnings([message]);
      }
    }
    var stats = Engine.getSuppression();
    if (stats.suppressed !== app.lastViolations) {
      app.lastViolations = stats.suppressed;
      $("filltext-count").textContent = String(stats.suppressed);
    }
    loopTicks += 1;
    if (loopTicks % 15 === 0) {
      $("pill-perf").textContent = Engine.hud.fps.toFixed(0) + " fps";
    }
    requestAnimationFrame(loop);
  }

  /* -- browser self-test -------------------------------------------------
     Runs a real Canvas2D pass at 1x / 4x / 16x with words muted, then posts
     the measurements to the server so a browser run is verifiable from the
     FastAPI log rather than from a claim in a README. */

  function percentile(values, p) {
    if (!values.length) return 0;
    var sorted = values.slice().sort(function (a, b) { return a - b; });
    var index = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
    return sorted[index];
  }

  function postJSON(path, payload) {
    return fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (body) {
        if (!response.ok) {
          var error = new Error("HTTP " + response.status);
          error.payload = body;
          throw error;
        }
        return body;
      });
    });
  }

  function reportStatus(text, ok) {
    var node = $("selftest-status");
    if (!node) return;
    node.textContent = text;
    node.className = "mono small " + (ok ? "ok-text" : "bad-text");
  }

  function runSelftest() {
    var canvas = $("stage-canvas");
    var rect = canvas.getBoundingClientRect();
    if (rect.width < 2 || !app.physics) {
      reportStatus("self-test needs a sized canvas", false);
      return Promise.resolve(null);
    }
    var previousZoom = Engine.getZoom();
    var framesPerZoom = 30;
    var passes = [];
    var wasMuted = app.muted;
    app.muted = true;
    Engine.setMute(true);
    syncMuteUi();
    reportStatus("running 1x/4x/16x...", true);

    [1, 4, 16].forEach(function (zoom) {
      Engine.setZoom(zoom);
      // Warm the path so the first-frame JIT cost is not the p95.
      for (var warm = 0; warm < 5; warm += 1) {
        Engine.frame(performance.now(), app.physics);
      }
      Engine.resetSuppression();
      var times = [];
      for (var i = 0; i < framesPerZoom; i += 1) {
        var started = performance.now();
        Engine.frame(started, app.physics);
        times.push(performance.now() - started);
      }
      var stats = Engine.getSuppression();
      passes.push({
        zoom: zoom,
        frames: framesPerZoom,
        p50_ms: percentile(times, 50),
        p95_ms: percentile(times, 95),
        max_ms: times[times.length - 1] || 0,
        filltext_leaks: stats.leaked,
        suppressed: stats.suppressed,
      });
    });

    Engine.setZoom(previousZoom);
    syncZoomUi();
    if (!wasMuted) {
      app.muted = false;
      Engine.setMute(false);
      syncMuteUi();
    }

    var payload = {
      user_agent: String(navigator.userAgent || "").slice(0, 300),
      muted: true,
      zoom_passes: passes,
      note: "auto self-test from the studio",
    };
    return postJSON("/api/glyph/selftest-report", payload)
      .then(function (result) {
        var worst = 0;
        passes.forEach(function (pass) { worst = Math.max(worst, pass.p95_ms); });
        var suppressed = passes.reduce(function (a, p) { return a + p.suppressed; }, 0);
        var leaks = passes.reduce(function (a, p) { return a + p.filltext_leaks; }, 0);
        reportStatus(
          (result.ok ? "PASS" : "FAIL") + " · p95 " + worst.toFixed(2) + "ms · suppressed " +
          suppressed + " · leaks " + leaks,
          result.ok
        );
        return result;
      })
      .catch(function (error) {
        reportStatus("self-test POST failed: " + error.message, false);
        return null;
      });
  }

  function syncMuteUi() {
    $("btn-mute").textContent = app.muted ? "Show words" : "Mute all words";
    $("mute-state").textContent = "muted: " + (app.muted ? "yes" : "no");
    $("pill-text").textContent = app.muted ? "text: muted" : "text: on";
    $("pill-text").className = "pill " + (app.muted ? "bad" : "ok");
  }

  /* -- compose ------------------------------------------------------------
     Authoring stays inside the fixed alphabet: you pick glyph keys, stock and a
     title, and the server validates the result through the same Triad models the
     built-ins use.  Built-ins are read-only, so editing one starts with Fork. */

  function setComposeStatus(text, ok) {
    var node = $("compose-status");
    if (!node) return;
    node.textContent = text;
    node.className = "mono small " + (ok ? "ok-text" : "bad-text");
  }

  function currentTriad() {
    return app.payload && app.payload.triad ? app.payload.triad : null;
  }

  function renderCompose() {
    var host = $("compose-slots");
    if (!host) return;
    var triad = currentTriad();
    if (!triad) {
      host.innerHTML = "";
      return;
    }
    var vocab = (app.grammar && app.grammar.radicals) || {};
    var slots = (app.grammar && app.grammar.slots) || ["crown", "wall", "affect", "base"];
    var rows = [];
    ["A", "M", "B"].forEach(function (vessel) {
      var holon = triad.holons[vessel];
      var cells = slots.map(function (slot) {
        var options = (vocab[slot] || []).map(function (glyph) {
          var chosen = glyph.key === holon[slot] ? " selected" : "";
          return '<option value="' + glyph.key + '"' + chosen + ">" + glyph.pictogram + "</option>";
        });
        return (
          '<select data-vessel="' + vessel + '" data-slot="' + slot + '" title="' + slot + '">' +
          options.join("") +
          "</select>"
        );
      });
      rows.push(
        '<div class="slot-edit mono small"><b>' + vessel + "</b>" + cells.join("") +
          '<input data-stock="' + vessel + '" type="number" min="0.05" max="0.98" ' +
          'step="0.01" value="' + Number(holon.stock).toFixed(2) + '" title="stock" /></div>'
      );
    });
    host.innerHTML = rows.join("");
    if ($("compose-key") && !$("compose-key").value) {
      $("compose-key").value = app.preset + "_copy";
    }
    if ($("compose-title") && !$("compose-title").value) {
      $("compose-title").value = (app.payload.title || app.preset) + " (motif)";
    }
  }

  function composeSpec() {
    var triad = currentTriad();
    if (!triad) return null;
    var spec = JSON.parse(JSON.stringify(triad));
    Array.prototype.forEach.call(
      document.querySelectorAll("#compose-slots select"),
      function (sel) {
        spec.holons[sel.dataset.vessel][sel.dataset.slot] = sel.value;
      }
    );
    Array.prototype.forEach.call(
      document.querySelectorAll("#compose-slots input[data-stock]"),
      function (input) {
        spec.holons[input.dataset.stock].stock = Number(input.value);
      }
    );
    return {
      title: ($("compose-title").value || "").trim() || "Custom motif",
      triad: spec,
    };
  }

  function refreshPresetList() {
    return getJSON("/api/glyph/presets").then(function (payload) {
      var select = $("preset");
      select.innerHTML = payload.presets
        .map(function (row) {
          var label = row.title + (row.source === "user" ? "  (custom)" : "");
          return '<option value="' + row.key + '">' + label + "</option>";
        })
        .join("");
      select.value = app.preset;
      return payload;
    });
  }

  function bindCompose() {
    if (!$("compose")) return;

    $("btn-fork").addEventListener("click", function () {
      var key = ($("compose-key").value || "").trim();
      if (!key) return setComposeStatus("key required", false);
      postJSON("/api/glyph/presets/" + encodeURIComponent(app.preset) + "/fork", { key: key })
        .then(function () { app.preset = key; return refreshPresetList(); })
        .then(function () { return loadPreset(); })
        .then(function () { setComposeStatus("forked to " + app.preset, true); })
        .catch(function (error) { setComposeStatus("fork failed: " + error.message, false); });
    });

    $("btn-save").addEventListener("click", function () {
      var spec = composeSpec();
      var key = ($("compose-key").value || "").trim();
      if (!spec || !key) return setComposeStatus("key and triad required", false);
      postJSON("/api/glyph/presets", { key: key, title: spec.title, triad: spec.triad })
        .then(function () { app.preset = key; return refreshPresetList(); })
        .then(function () { return loadPreset(); })
        .then(function () { setComposeStatus("saved presets/" + key + ".json", true); })
        .catch(function (error) { setComposeStatus("rejected: " + error.message, false); });
    });

    $("btn-delete").addEventListener("click", function () {
      var key = ($("compose-key").value || "").trim();
      if (!key) return setComposeStatus("key required", false);
      fetch("/api/glyph/presets/" + encodeURIComponent(key), { method: "DELETE" })
        .then(function (response) { return response.json(); })
        .then(function (body) {
          setComposeStatus(body.ok ? "deleted " + key : "not deleted", Boolean(body.ok));
          if (!body.ok) return null;
          app.preset = "neighborhood";
          return refreshPresetList().then(loadPreset);
        })
        .catch(function (error) { setComposeStatus("delete failed: " + error.message, false); });
    });

    $("btn-export").addEventListener("click", function () {
      var spec = composeSpec();
      if (!spec) return;
      var blob = new Blob([JSON.stringify(spec, null, 2)], { type: "application/json" });
      var link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = (($("compose-key").value || "preset").trim() + ".json").replace(/\//g, "_");
      link.click();
      URL.revokeObjectURL(link.href);
      setComposeStatus("exported " + link.download, true);
    });

    $("compose-import").addEventListener("change", function (event) {
      var file = event.target.files && event.target.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        var body;
        try {
          body = JSON.parse(String(reader.result));
        } catch (error) {
          setComposeStatus("import: not JSON", false);
          return;
        }
        var spec = body.spec || body;
        var key = body.key || ($("compose-key").value || "").trim();
        if (!key || !spec || !spec.triad) {
          setComposeStatus("import: needs key and triad", false);
          return;
        }
        postJSON("/api/glyph/presets", { key: key, title: spec.title, triad: spec.triad })
          .then(function () { app.preset = key; return refreshPresetList(); })
          .then(function () { return loadPreset(); })
          .then(function () { setComposeStatus("imported " + key, true); })
          .catch(function (error) { setComposeStatus("import rejected: " + error.message, false); });
      };
      reader.readAsText(file);
    });
  }
  /* -- graph composer (panel 9) ------------------------------------------
     A draft is built from presets and pipes, posted to /api/glyph/dags (which
     validates the graph), then traced.  The engine draws whatever the server
     returns; the draft never computes a number. */

  function dagDraft() {
    if (!app.dagDraft) {
      app.dagDraft = { key: "my_graph", title: "My graph", nodes: [], edges: [] };
    }
    return app.dagDraft;
  }

  function setDagStatus(text, ok) {
    var node = $("dag-status");
    if (!node) return;
    node.textContent = text;
    node.className = "mono small " + (ok ? "ok-text" : "bad-text");
  }

  //: Server rejections arrive as a list (validation) or as a payload with
  //: issues (trace); flatten either into one line the status bar can show.
  function describeError(error) {
    var payload = error && error.payload ? error.payload : null;
    var detail = payload ? payload.detail : null;
    if (Array.isArray(detail)) return detail.join("; ");
    if (detail && Array.isArray(detail.issues)) return detail.issues.join("; ");
    if (detail && detail.trace) {
      var issues = (detail.trace.issues || []).join("; ");
      if (issues) return issues;
    }
    if (typeof detail === "string") return detail;
    return String(error && error.message);
  }

  function selectedDagNode() {
    var draft = dagDraft();
    for (var i = 0; i < draft.nodes.length; i += 1) {
      if (draft.nodes[i].id === app.dagSelected) return draft.nodes[i];
    }
    return null;
  }

  function syncDagNodeSelect() {
    var select = $("dag-node-select");
    if (!select) return;
    var draft = dagDraft();
    var ids = draft.nodes.map(function (node) { return node.id; });
    if (ids.indexOf(app.dagSelected) < 0) app.dagSelected = ids.length ? ids[0] : null;
    select.innerHTML = ids
      .map(function (id) {
        var chosen = id === app.dagSelected ? " selected" : "";
        return '<option value="' + id + '"' + chosen + ">" + id + "</option>";
      })
      .join("");
  }

  //: The inspector is the same slot editor the inline row uses, scoped to the
  //: selected node, so the two can never disagree about the schema.
  function renderDagInspector() {
    var host = $("dag-inspector");
    if (!host) return;
    var node = selectedDagNode();
    if (!node) {
      host.innerHTML = "";
      return;
    }
    host.innerHTML = nodeEditorHtml(node);
    bindNodeRows(host);
  }

  function selectDagNode(nodeId) {
    app.dagSelected = nodeId;
    app.dagEditing = nodeId;
    syncDagNodeSelect();
    renderDagInspector();
    return nodeId;
  }

  //: Slot edits are coalesced: a burst of changes becomes one save plus trace.
  var dagSyncTimer = null;
  function scheduleDagSync() {
    if (dagSyncTimer) clearTimeout(dagSyncTimer);
    dagSyncTimer = setTimeout(function () {
      dagSyncTimer = null;
      runDag(false);
    }, 220);
  }

  function resetDagNode() {
    var node = selectedDagNode();
    if (!node) {
      setDagStatus("select a node first", false);
      return;
    }
    delete node.override;
    renderDagDraft();
    setDagStatus("node " + node.id + " reset to preset", true);
    scheduleDagSync();
  }

  function syncDagSelects() {
    var draft = dagDraft();
    ["dag-src", "dag-dst"].forEach(function (id) {
      var select = $(id);
      if (!select) return;
      var current = select.value;
      select.innerHTML = draft.nodes
        .map(function (node) {
          return '<option value="' + node.id + '">' + node.id + "</option>";
        })
        .join("");
      if (current) select.value = current;
    });
    var presets = $("dag-preset");
    if (presets) {
      presets.innerHTML = (app.dagPresets || [])
        .map(function (key) {
          return '<option value="' + key + '">' + key + "</option>";
        })
        .join("");
    }
    var forms = $("dag-form");
    if (forms) {
      forms.innerHTML = (app.dagForms || [])
        .map(function (key) {
          return '<option value="' + key + '">' + key + "</option>";
        })
        .join("");
    }
  }

  function renderDagDraft() {
    var draft = dagDraft();
    var nodeHost = $("dag-nodes");
    if (nodeHost) {
      nodeHost.innerHTML = draft.nodes.length
        ? draft.nodes.map(nodeRowHtml).join("")
        : '<p class="dim">no nodes yet</p>';
      bindNodeRows(nodeHost);
    }
    var edgeHost = $("dag-edges");
    if (edgeHost) {
      edgeHost.innerHTML = draft.edges.length
        ? draft.edges
            .map(function (edge) {
              return (
                '<div class="slot-edit"><b>' + edge.id + "</b><span>" + edge.src_node + "." +
                edge.src_vessel + " \u2192 " + edge.form + " \u2192 " + edge.dst_node + "." +
                edge.dst_vessel + " w " + edge.weight + "</span></div>"
              );
            })
            .join("")
        : '<p class="dim">no pipes yet</p>';
    }
    syncDagSelects();
    renderDagInspector();
  }

  function nodeRowHtml(node) {
    var editing = app.dagEditing === node.id;
    var custom = node.override && Object.keys(node.override).length;
    return (
      '<div class="slot-edit dag-node">' +
      "<b>" + node.id + "</b>" +
      "<span>" + node.preset + (custom ? ' <em class="chip">custom</em>' : "") + "</span>" +
      '<button type="button" class="chip" data-edit-node="' + node.id + '">' +
      (editing ? "close" : "edit") + "</button>" +
      '<button type="button" class="chip" data-drop-node="' + node.id + '">drop</button>' +
      "</div>" +
      (editing ? nodeEditorHtml(node) : "")
    );
  }

  function nodeEditorHtml(node) {
    var slots = ["crown", "wall", "affect", "base"];
    var vocab = (app.grammar && app.grammar.radicals) || {};
    return ["A", "B"]
      .map(function (vessel) {
        var override = (node.override || {})[vessel] || {};
        var selects = slots.map(function (slot) {
          var options = ['<option value="">\u2014 preset \u2014</option>'];
          (vocab[slot] || []).forEach(function (glyph) {
            var chosen = override[slot] === glyph.key ? " selected" : "";
            options.push(
              '<option value="' + glyph.key + '"' + chosen + ">" +
              glyph.pictogram + " " + glyph.key + "</option>"
            );
          });
          return (
            '<select data-node-id="' + node.id + '" data-vessel="' + vessel +
            '" data-slot="' + slot + '">' + options.join("") + "</select>"
          );
        });
        return (
          '<div class="slot-edit dag-override"><b>' + vessel + "</b>" + selects.join("") +
          '<input type="number" min="0.05" max="0.98" step="0.01" placeholder="stock" value="' +
          (override.stock != null ? override.stock : "") + '" data-node-stock="' + node.id +
          '" data-vessel="' + vessel + '" /></div>'
        );
      })
      .join("");
  }

  function nodeOverride(nodeId) {
    var draft = dagDraft();
    for (var i = 0; i < draft.nodes.length; i += 1) {
      if (draft.nodes[i].id === nodeId) return draft.nodes[i];
    }
    return null;
  }

  function setNodeOverride(nodeId, vessel, slot, glyphKey) {
    var node = nodeOverride(nodeId);
    if (!node) return;
    node.override = node.override || {};
    node.override[vessel] = node.override[vessel] || {};
    if (glyphKey) node.override[vessel][slot] = glyphKey;
    else delete node.override[vessel][slot];
    if (!Object.keys(node.override[vessel]).length) delete node.override[vessel];
    if (!Object.keys(node.override).length) delete node.override;
    renderDagDraft();
    scheduleDagSync();
  }

  function setNodeStock(nodeId, vessel, value) {
    var node = nodeOverride(nodeId);
    if (!node) return;
    node.override = node.override || {};
    node.override[vessel] = node.override[vessel] || {};
    if (value === "") delete node.override[vessel].stock;
    else node.override[vessel].stock = Number(value);
    if (!Object.keys(node.override[vessel]).length) delete node.override[vessel];
    if (!Object.keys(node.override).length) delete node.override;
    renderDagDraft();
    scheduleDagSync();
  }

  function bindNodeRows(host) {
    Array.prototype.forEach.call(host.querySelectorAll("[data-edit-node]"), function (button) {
      button.addEventListener("click", function () {
        app.dagEditing =
          app.dagEditing === button.dataset.editNode ? null : button.dataset.editNode;
        renderDagDraft();
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-drop-node]"), function (button) {
      button.addEventListener("click", function () {
        dropDagNode(button.dataset.dropNode);
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("select[data-node-id]"), function (select) {
      select.addEventListener("change", function () {
        setNodeOverride(
          select.dataset.nodeId,
          select.dataset.vessel,
          select.dataset.slot,
          select.value
        );
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-node-stock]"), function (input) {
      input.addEventListener("change", function () {
        setNodeStock(input.dataset.nodeStock, input.dataset.vessel, input.value);
      });
    });
  }

  function dropDagNode(id) {
    var draft = dagDraft();
    draft.nodes = draft.nodes.filter(function (node) { return node.id !== id; });
    draft.edges = draft.edges.filter(function (edge) {
      return edge.src_node !== id && edge.dst_node !== id;
    });
    renderDagDraft();
  }

  function addDagNode() {
    var preset = $("dag-preset") && $("dag-preset").value
      ? $("dag-preset").value
      : "watershed";
    return addDagNodeAt(preset, app.lastPointerWorld || null);
  }

  function addDagEdge() {
    var draft = dagDraft();
    if (draft.nodes.length < 2) {
      setDagStatus("add at least two nodes first", false);
      return;
    }
    var src = $("dag-src").value;
    var dst = $("dag-dst").value;
    if (!src || !dst) return;
    draft.edges.push({
      id: nextEdgeId(draft),
      src_node: src,
      src_vessel: "B",
      dst_node: dst,
      dst_vessel: "A",
      form: $("dag-form").value,
      weight: Number($("dag-weight").value) || 0.5,
    });
    renderDagDraft();
  }

  function saveDagDraft() {
    var draft = dagDraft();
    if ($("dag-key") && $("dag-key").value.trim()) draft.key = $("dag-key").value.trim();
    if ($("dag-title") && $("dag-title").value.trim()) {
      draft.title = $("dag-title").value.trim();
    }
    return postJSON("/api/glyph/dags", {
      key: draft.key,
      title: draft.title,
      nodes: draft.nodes,
      edges: draft.edges,
    });
  }

  function runDag(useLlm) {
    setDagStatus(useLlm ? "asking the model..." : "running...", true);
    return saveDagDraft()
      .then(function (detail) {
        return loadDag(detail.dag.key, { useLlm: useLlm });
      })
      .then(function (payload) {
        if (!payload) return null;
        return refreshDagList().then(function () { return payload; });
      })
      .catch(function (error) {
        setDagStatus("graph rejected: " + describeError(error), false);
        return null;
      });
  }

  function bindDag() {
    if (!$("dag-builder")) return;
    $("btn-dag-load").addEventListener("click", function () {
      loadDag($("dag-select").value, {});
    });
    $("btn-dag-fit").addEventListener("click", fitAll);
    if ($("dag-node-select")) {
      $("dag-node-select").addEventListener("change", function (event) {
        selectDagNode(event.target.value);
      });
    }
    if ($("btn-dag-reset-node")) {
      $("btn-dag-reset-node").addEventListener("click", resetDagNode);
    }
    $("btn-dag-node").addEventListener("click", addDagNode);
    $("btn-dag-edge").addEventListener("click", addDagEdge);
    $("btn-dag-run").addEventListener("click", function () { runDag(false); });
    $("btn-dag-llm").addEventListener("click", function () { runDag(true); });
    $("btn-dag-export").addEventListener("click", function () {
      var draft = dagDraft();
      var blob = new Blob([JSON.stringify(draft, null, 2)], { type: "application/json" });
      var link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = (draft.key || "graph") + ".json";
      link.click();
      URL.revokeObjectURL(link.href);
      setDagStatus("exported " + link.download, true);
    });
    getJSON("/api/glyph/presets").then(function (payload) {
      app.dagPresets = payload.presets.map(function (row) { return row.key; });
      app.dagForms = Object.keys((app.grammar && app.grammar.wazn) || {});
      renderDagDraft();
    });
    refreshDagList().then(renderDagDraft);
  }

  function bindStagePointers(canvas) {
    var active = false;
    var local = function (event) {
      var rect = canvas.getBoundingClientRect();
      return { x: event.clientX - rect.left, y: event.clientY - rect.top };
    };
    canvas.addEventListener("pointerdown", function (event) {
      if (event.button !== 0) return;
      var p = local(event);
      if (event.shiftKey && !Engine.dagActive()) {
        var info = Engine.layout();
        var world = Engine.screenToWorld(p.x, p.y);
        var key = null;
        ["A", "M", "B"].forEach(function (name) {
          if (Math.hypot(info[name].x - world.x, info[name].y - world.y) < info.radius * 1.3) {
            key = name;
          }
        });
        if (key) {
          app.dragging = { key: key, y: event.clientY };
          Engine.setDrag(key);
          return;
        }
      }
      active = true;
      Engine.pointerDown(p.x, p.y);
      canvas.style.cursor = cursorFor(Engine.pointerState());
      if (canvas.setPointerCapture) canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", function (event) {
      if (app.dragging) {
        var radius = Engine.layout().radius;
        var delta = (app.dragging.y - event.clientY) / (radius * 2);
        app.dragging.y = event.clientY;
        if (Math.abs(delta) > 1e-4) pushDrag(app.dragging.key, delta);
        return;
      }
      if (!active) return;
      var p = local(event);
      Engine.pointerMove(p.x, p.y);
      canvas.style.cursor = cursorFor(Engine.pointerState());
    });
    canvas.addEventListener("pointerup", function (event) {
      if (app.dragging) {
        app.dragging = null;
        Engine.setDrag(null);
        return;
      }
      if (!active) return;
      active = false;
      var p = local(event);
      Engine.pointerUp(p.x, p.y);
      canvas.style.cursor = "default";
      if (canvas.releasePointerCapture) {
        try { canvas.releasePointerCapture(event.pointerId); } catch (error) { /* ignore */ }
      }
      syncDagHud();
    });
    canvas.addEventListener("dragover", function (event) {
      event.preventDefault();
    });
    canvas.addEventListener("drop", function (event) {
      event.preventDefault();
      var key = "";
      try { key = event.dataTransfer.getData("text/plain") || ""; } catch (error) { key = ""; }
      if (!key) return;
      var p = local(event);
      addDagNodeAt(key, Engine.screenToWorld(p.x, p.y));
    });
  }

  function cursorFor(state) {
    if (!state) return "default";
    if (state.mode === "panning-camera") return "grabbing";
    if (state.mode === "dragging-node") return "move";
    if (state.mode === "dragging-wire") return "crosshair";
    return "default";
  }

  //: Fit is also the reset gesture: session vessel/organ offsets drop, then the
  //: world (or the graph) is framed again.
  function fitAll() {
    Engine.resetPositions();
    if (Engine.dagActive()) {
      fitDag();
      return;
    }
    Engine.fitView();
    syncDagHud();
  }

  function nextEdgeId(draft) {
    var index = draft.edges.length + 1;
    var id = "pipe_" + index;
    while (draft.edges.some(function (edge) { return edge.id === id; })) {
      index += 1;
      id = "pipe_" + index;
    }
    return id;
  }

  function addDagNodeAt(presetKey, world) {
    var draft = dagDraft();
    var index = draft.nodes.length + 1;
    var id = "node_" + index;
    while (draft.nodes.some(function (node) { return node.id === id; })) {
      index += 1;
      id = "node_" + index;
    }
    var node = { id: id, preset: presetKey };
    if (world) {
      node.pos = [Math.round(world.x * 100) / 100, Math.round(world.y * 100) / 100];
    }
    draft.nodes.push(node);
    renderDagDraft();
    // Show it immediately; Run posts the graph and re-traces it.
    var frames = (app.dagTrace && app.dagTrace.frames) || [];
    Engine.setDag(draft, frames.length ? frames[frames.length - 1] : null);
    setDagStatus("added " + id + " from " + presetKey, true);
    return node;
  }

  //: Canvas gestures are wired to the engine's pointer state machine; only the
  //: draft is mutated here, so the engine stays free of HTTP and the panel stays
  //: the single source of truth for the graph.
  function bindPointerHooks() {
    Engine.setHooks({
      select: function (nodeId) {
        selectDagNode(nodeId);
        setDagStatus("selected " + nodeId, true);
      },
      focus: function (key) {
        if (Engine.lodOf().organs && Engine.canDescend(key)) {
          enterVessel(key);
          return;
        }
        cycleOperator();
      },
      moved: function (nodeId, pos) {
        var draft = dagDraft();
        draft.nodes.forEach(function (node) {
          if (node.id === nodeId) {
            node.pos = [Math.round(pos.x * 100) / 100, Math.round(pos.y * 100) / 100];
          }
        });
        // The layout belongs to the graph, so persist it; a drag must not
        // re-trace on every tick, so only the save runs.
        saveDagDraft().catch(function () { return null; });
      },
      connect: function (srcId, dstId) {
        var draft = dagDraft();
        draft.edges.push({
          id: nextEdgeId(draft),
          src_node: srcId,
          src_vessel: "B",
          dst_node: dstId,
          dst_vessel: "A",
          form: "form_5",
          weight: 0.5,
        });
        renderDagDraft();
        setDagStatus("pipe " + srcId + " \u2192 " + dstId, true);
        runDag(false);
      },
      form: function (edgeId, form) {
        var draft = dagDraft();
        draft.edges.forEach(function (edge) {
          if (edge.id === edgeId) edge.form = form;
        });
        renderDagDraft();
        setDagStatus("pipe " + edgeId + " \u2192 " + form, true);
        runDag(false);
      },
    });
  }

  //: Presets can be dropped on the canvas; the node lands where the cursor is.
  function bindPresetDrag() {
    ["preset", "dag-preset"].forEach(function (id) {
      var select = $(id);
      if (!select) return;
      select.setAttribute("draggable", "true");
      select.addEventListener("dragstart", function (event) {
        if (!event.dataTransfer) return;
        event.dataTransfer.setData("text/plain", select.value);
        event.dataTransfer.effectAllowed = "copy";
      });
    });
  }

  /* -- live telemetry ----------------------------------------------------
     The stream is advisory input, never authority: a local trace keeps the
     canvas while it plays, the silent demo is untouched, and a repair arrives
     as panel text rather than as a number the client invented. */

  var telemetryStream = null;

  function setLivePill(text, cls) {
    var pill = $("pill-live");
    if (!pill) return;
    pill.textContent = text;
    pill.className = "pill mono " + cls;
  }

  function showRepair(packet) {
    if (demoActive()) return;
    var steps = (packet.steps || []).map(function (step) { return step.form; });
    var expression = $("expression");
    if (expression) {
      expression.textContent =
        "repair " + (packet.verified ? "verified" : "unverified") +
        (steps.length ? ": " + steps.join(" \u2192 ") : "");
    }
    app.lastRepair = packet;
  }

  function applyTelemetry(packet) {
    if (!packet || !packet.stocks) return;
    if (app.telemetryPaused || demoActive()) return;
    // A local run owns the canvas; telemetry resumes when it finishes.
    if (app.trace && app.step >= 0) return;
    Engine.setStocks(packet.stocks);
    Engine.setStepPhysics(packet);
    updateChrome(packet, packet.operator && packet.operator.key);
  }

  function initTelemetryStream() {
    if (typeof EventSource === "undefined") {
      setLivePill("live: n/a", "idle");
      return null;
    }
    if (telemetryStream) return telemetryStream;
    var stream = new EventSource("/api/glyph/telemetry/stream");
    telemetryStream = stream;
    setLivePill("live: connecting", "idle");
    var pill = $("pill-live");
    if (pill && !pill.dataset.bound) {
      pill.dataset.bound = "1";
      pill.addEventListener("click", toggleTelemetry);
    }
    stream.onopen = function () {
      setLivePill(app.telemetryPaused ? "live: paused" : "live", app.telemetryPaused ? "idle" : "ok");
    };
    stream.onerror = function () {
      // EventSource reconnects on its own; the pill only reports the state.
      setLivePill(app.telemetryPaused ? "live: paused" : "live: retrying", "idle");
    };
    stream.onmessage = function (event) {
      var packet = null;
      try {
        packet = JSON.parse(event.data);
      } catch (error) {
        return;
      }
      if (!packet) return;
      if (packet.type === "repair") {
        showRepair(packet);
        return;
      }
      applyTelemetry(packet);
    };
    if (window.addEventListener) {
      window.addEventListener("beforeunload", function () {
        if (telemetryStream) telemetryStream.close();
      });
    }
    return stream;
  }

  function toggleTelemetry() {
    app.telemetryPaused = !app.telemetryPaused;
    setLivePill(
      app.telemetryPaused ? "live: paused" : "live",
      app.telemetryPaused ? "idle" : "ok"
    );
  }


  window.URPStudio = app;
  app.runSelftest = runSelftest;
  document.addEventListener("DOMContentLoaded", function () {
    boot().then(function () {
      var params = new URLSearchParams(window.location.search);
      if (params.get("selftest") === "1") {
        setTimeout(runSelftest, 400);
      }
      if (params.get("demo") === "1") {
        setTimeout(startSilentDemo, 400);
      }
    });
  });
})();
