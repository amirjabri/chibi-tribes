/* ==========================================================================
   In-browser parity harness: app.js (mirror) vs REFERENCE (Python backend).
   ========================================================================== */

(function () {
  const TOL = 1e-6;
  const results = [];

  const record = (label, ok, detail) => results.push({ label, ok: Boolean(ok), detail });

  function close(actual, expected, tol = TOL) {
    const a = Number(actual);
    const e = Number(expected);
    if (!Number.isFinite(a) || !Number.isFinite(e)) return false;
    return Math.abs(a - e) <= tol * Math.max(1, Math.abs(e));
  }

  function runParity() {
    if (!window.URP || !REFERENCE.points) {
      record("app.js loaded", false, "window.URP or REFERENCE missing");
      return;
    }
    for (const point of REFERENCE.points) {
      const tag = `(${point.u1}, ${point.u2}, ${point.u3})`;
      const st = window.URP.buildState({
        u1: point.u1,
        u2: point.u2,
        u3: point.u3,
        tau: REFERENCE.tau,
        betaKl: REFERENCE.beta_kl,
        lens: 1,
      });
      record(`X_eng ${tag}`, close(st.x, point.x_eng), `${st.x} vs ${point.x_eng}`);
      record(`Y_eco ${tag}`, close(st.y, point.y_eco), `${st.y} vs ${point.y_eco}`);
      record(`h(x) ${tag}`, close(st.h, point.h, 1e-9), `${st.h} vs ${point.h}`);
      record(`kappa ${tag}`, close(st.kappa, point.kappa, 1e-9), `${st.kappa} vs ${point.kappa}`);
      record(`synergy ${tag}`, close(st.synergy, point.synergy, 1e-9), `${st.synergy} vs ${point.synergy}`);
      record(`route ${tag}`, st.nodeIndex === point.node, `${st.nodeIndex} vs ${point.node}`);
      record(`reason ${tag}`, st.reason === point.reason, `${st.reason} vs ${point.reason}`);
      record(`entropy ${tag}`, close(st.entropy, point.entropy, 1e-6), `${st.entropy} vs ${point.entropy}`);
      record(`carrier ${tag}`, close(st.carrier, point.carrier_hz, 1e-6), `${st.carrier} vs ${point.carrier_hz}`);
      const diffs = point.probabilities.map((p, i) => Math.abs(p - st.probabilities[i]));
      record(
        `octave field ${tag}`,
        diffs.every((d) => d <= 1e-7),
        `max delta ${Math.max(...diffs).toExponential(2)}`,
      );
      record(`lens KL ${tag}`, close(st.kl, point.lens_kl, 1e-5), `${st.kl} vs ${point.lens_kl}`);
    }

    for (const [text, expected] of Object.entries(REFERENCE.fnv1a)) {
      const got = fnv1a(text);
      record(`fnv1a ${JSON.stringify(text).slice(0, 20)}`, got === expected, `${got} vs ${expected}`);
    }

    const keywords = extractKeywords(REFERENCE.parse.text);
    record(
      "keyword parser",
      JSON.stringify(keywords) === JSON.stringify(REFERENCE.parse.keywords),
      keywords.join(",") || "(none)",
    );
    const percentages = extractPercentages(REFERENCE.parse.text);
    record(
      "percentage parser",
      percentages.length === REFERENCE.parse.percentages.length &&
        percentages.every((v, i) => close(v, REFERENCE.parse.percentages[i])),
      percentages.join(",") || "(none)",
    );

    const af = REFERENCE.auto_find;
    const found = autoFindMizan(af.start[0], af.start[1], af.start[2]);
    record("auto-find u1", close(found.u1, af.u1, 1e-9), `${found.u1} vs ${af.u1}`);
    record("auto-find u2", close(found.u2, af.u2, 1e-9), `${found.u2} vs ${af.u2}`);
    record("auto-find u3", close(found.u3, af.u3, 1e-9), `${found.u3} vs ${af.u3}`);
    record("auto-find h", close(found.h, af.h, 1e-6), `${found.h} vs ${af.h}`);
    record("auto-find safe", found.safe === af.safe, `${found.safe} vs ${af.safe}`);
  }

  function render() {
    const failed = results.filter((r) => !r.ok);
    const summary = document.getElementById("summary");
    summary.className = `summary ${failed.length ? "bad" : "ok"}`;
    summary.textContent = failed.length
      ? `${failed.length} of ${results.length} checks FAILED`
      : `all ${results.length} checks passed`;
    const rows = results
      .map(
        (r) =>
          `<tr class="${r.ok ? "pass" : "fail"}"><td>${r.ok ? "PASS" : "FAIL"}</td>` +
          `<td>${r.label}</td><td>${r.detail}</td></tr>`,
      )
      .join("");
    document.getElementById("tables").innerHTML =
      "<h2>Reference parity (offline mirror)</h2>" +
      "<table><thead><tr><th>status</th><th>check</th>" +
      `<th>observed vs expected</th></tr></thead><tbody>${rows}</tbody></table>`;
    window.URP_SELFTEST = { results, failed: failed.length, total: results.length };
  }

  async function liveCheck() {
    const out = document.getElementById("live-check");
    try {
      const response = await fetch("/api/telemetry?u1=78&u2=22&u3=80&scale=100", {
        cache: "no-store",
      });
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      const local = window.URP.buildState({
        u1: 78,
        u2: 22,
        u3: 80,
        tau: REFERENCE.tau,
        betaKl: REFERENCE.beta_kl,
        lens: 1,
      });
      const backend = data.state;
      const ok =
        close(local.h, backend.cbf_hx, 1e-4) &&
        close(local.x, backend.x_eng, 1e-3) &&
        close(local.y, backend.y_eco, 1e-3);
      out.textContent =
        `backend parity @ (78, 22, 80): h ${local.h.toFixed(4)} vs ${backend.cbf_hx}, ` +
        `X ${local.x.toFixed(2)} vs ${backend.x_eng}, Y ${local.y.toFixed(2)} vs ${backend.y_eco} -> ` +
        (ok ? "MATCH" : "MISMATCH");
      record("live backend parity", ok, "GET /api/telemetry?scale=100");
    } catch (error) {
      out.textContent =
        "backend not reachable: standalone mirror only (expected when opened from disk)";
    }
    render();
  }

  runParity();
  render();
  liveCheck();
})();
