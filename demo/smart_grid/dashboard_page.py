"""The dashboard page: HTML, CSS and inline SVG JavaScript, no CDN, no build step.

Everything here is a template. :func:`build_html` substitutes the JSON that
``visualise.py`` collected and returns one self-contained document, so the page
can only show numbers the engine produced.
"""

from __future__ import annotations

import json
from typing import Any, Dict

PAGE_HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>smart-grid scenarios &middot; live trace</title>
<style>
  :root { --bg:#0b0f14; --panel:#121820; --line:#243040; --ink:#dbe6f2;
          --dim:#7f8fa3; --ok:#3ddc97; --bad:#ff5d5d; --warn:#ffb454;
          --accent:#4cc9f0; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
         font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace; }
  header { padding:18px 22px 10px; border-bottom:1px solid var(--line); }
  h1 { margin:0 0 2px; font-size:17px; letter-spacing:.02em; }
  #sub { margin:0; color:var(--dim); font-size:12px; }
  .controls { display:flex; gap:14px; align-items:center; margin-top:12px; }
  button { background:#1b2431; color:var(--ink); border:1px solid var(--line);
           border-radius:6px; padding:6px 12px; font:inherit; cursor:pointer; }
  button:hover { border-color:var(--accent); }
  button.on { border-color:var(--accent); color:var(--accent); }
  input[type=range] { width:260px; accent-color:var(--accent); }
  #tick { color:var(--accent); min-width:90px; }
  nav { display:flex; gap:8px; padding:12px 22px; flex-wrap:wrap; }
  nav button { font-size:12px; }
  main { padding:0 22px 40px; }
  .tab { display:none; }
  .tab.active { display:block; }
  .card { background:var(--panel); border:1px solid var(--line);
          border-radius:10px; padding:14px 16px; margin-bottom:14px; }
  .card h2 { margin:0 0 4px; font-size:14px; }
  .card p { margin:0 0 10px; color:var(--dim); font-size:12px; }
  .row { display:flex; gap:16px; flex-wrap:wrap; align-items:flex-start; }
  table { border-collapse:collapse; width:100%; font-size:12px; }
  th,td { text-align:left; padding:5px 8px; border-bottom:1px solid var(--line); }
  th { color:var(--dim); font-weight:400; }
  .ok { color:var(--ok); } .bad { color:var(--bad); } .warn { color:var(--warn); }
  .dim { color:var(--dim); }
  .mono { font-variant-numeric:tabular-nums; }
  .badge { display:inline-block; padding:1px 7px; border-radius:999px;
           border:1px solid currentColor; font-size:11px; }
  svg { display:block; }
  .legend { display:flex; gap:14px; font-size:11px; color:var(--dim); margin-top:6px; }
  .swatch { display:inline-block; width:9px; height:9px; border-radius:2px;
            margin-right:5px; vertical-align:middle; }
  .stat { font-size:20px; }
  .grid2 { display:grid; grid-template-columns:repeat(auto-fit,minmax(230px,1fr)); gap:12px; }
</style>
</head>
<body>
<header>
  <h1>smart-grid scenarios &middot; live trace</h1>
  <p id="sub">measured by <span class="mono">demo/smart_grid/visualise.py</span>
     &middot; every number here came out of the engine</p>
  <div class="controls">
    <button id="play">&#9654; play</button>
    <span id="tick">tick 0</span>
    <input id="cursor" type="range" min="0" max="4" step="1" value="0" />
    <span class="dim" id="hint">each tick is one engine coupling step</span>
  </div>
</header>
<nav id="tabs">
  <button class="on" data-tab="panel">1 &middot; 100 A panel guard</button>
  <button data-tab="solar">2 &middot; allostatic islanding</button>
  <button data-tab="mesh">3 &middot; LoRa mesh</button>
  <button data-tab="hvac">4 &middot; HVAC guardrail</button>
</nav>
<main>
  <section class="tab active" id="tab-panel"></section>
  <section class="tab" id="tab-solar"></section>
  <section class="tab" id="tab-mesh"></section>
  <section class="tab" id="tab-hvac"></section>
</main>
<script id="payload" type="application/json">__DATA__</script>
"""
PAGE_SCRIPT = """<script>
const DATA = JSON.parse(document.getElementById('payload').textContent);
let cursor = 0, playing = null, active = 'panel';
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));

function lineChart(series, opt) {
  opt = opt || {};
  const w = opt.w || 540, h = opt.h || 160, pad = 30;
  const flat = series.reduce((a, s) => a.concat(s.values), []);
  let lo = Math.min.apply(null, flat), hi = Math.max.apply(null, flat);
  if (opt.lo !== undefined) lo = opt.lo;
  if (opt.hi !== undefined) hi = opt.hi;
  if (hi - lo < 1e-9) { hi += 0.1; lo -= 0.1; }
  const n = Math.max(1, Math.max.apply(null, series.map(s => s.values.length - 1)));
  const X = i => pad + (w - pad * 1.6) * (i / n);
  const Y = v => h - pad - (h - pad * 1.7) * ((v - lo) / (hi - lo));
  let out = '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '">';
  if (lo < 0 && hi > 0)
    out += '<line x1="' + pad + '" x2="' + (w - pad / 2) + '" y1="' + Y(0) + '" y2="' + Y(0) +
           '" stroke="#3a4a5e" stroke-dasharray="3 3"/>';
  (opt.lines || []).forEach(l => {
    out += '<line x1="' + pad + '" x2="' + (w - pad / 2) + '" y1="' + Y(l.value) + '" y2="' + Y(l.value) +
           '" stroke="' + l.color + '" stroke-dasharray="4 4" opacity=".85"/>';
    out += '<text x="' + (w - pad - 60) + '" y="' + (Y(l.value) - 4) +
           '" fill="' + l.color + '" font-size="9">' + esc(l.name) + '</text>';
  });
  series.forEach(s => {
    const pts = s.values.map((v, i) => X(i).toFixed(1) + ',' + Y(v).toFixed(1)).join(' ');
    out += '<polyline points="' + pts + '" fill="none" stroke="' + s.color + '" stroke-width="2"/>';
    s.values.forEach((v, i) => {
      const on = i === Math.min(cursor, s.values.length - 1);
      out += '<circle cx="' + X(i) + '" cy="' + Y(v) + '" r="' + (on ? 4.5 : 2.4) +
             '" fill="' + (on ? s.color : '#0b0f14') + '" stroke="' + s.color + '"/>';
    });
  });
  const ci = Math.min(cursor, n);
  out += '<line x1="' + X(ci) + '" x2="' + X(ci) + '" y1="' + (pad / 3) + '" y2="' + (h - pad / 2) +
         '" stroke="#4cc9f0" opacity=".45"/>';
  out += '<text x="' + pad + '" y="' + (h - 8) + '" fill="#7f8fa3" font-size="10">tick 0</text>';
  out += '<text x="' + (w - pad - 34) + '" y="' + (h - 8) + '" fill="#7f8fa3" font-size="10">tick ' + n + '</text>';
  out += '<text x="2" y="' + (Y(hi) + 10) + '" fill="#7f8fa3" font-size="10">' + hi.toFixed(2) + '</text>';
  out += '<text x="2" y="' + Y(lo) + '" fill="#7f8fa3" font-size="10">' + lo.toFixed(2) + '</text>';
  return out + '</svg>';
}

function gauge(amps, limit, max) {
  max = max || 120;
  const w = 220, h = 130, cx = 110, cy = 112, r = 82;
  const pt = (a, rad) => [cx + rad * Math.cos(a), cy - rad * Math.sin(a)];
  const A = v => Math.PI - Math.PI * Math.min(1, Math.max(0, v / max));
  function arc(from, to, color, width) {
    const p0 = pt(A(from), r), p1 = pt(A(to), r);
    const large = Math.abs(A(from) - A(to)) > Math.PI ? 1 : 0;
    return '<path d="M ' + p0[0].toFixed(1) + ' ' + p0[1].toFixed(1) + ' A ' + r + ' ' + r +
           ' 0 ' + large + ' 1 ' + p1[0].toFixed(1) + ' ' + p1[1].toFixed(1) +
           '" fill="none" stroke="' + color + '" stroke-width="' + (width || 12) + '" stroke-linecap="round"/>';
  }
  let out = '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '">';
  out += arc(0, max, '#1b2431');
  out += arc(limit, max, 'rgba(255,93,93,.55)');
  out += arc(0, Math.min(amps, max), amps > limit ? '#ff5d5d' : '#3ddc97', 12);
  const tip = pt(A(Math.min(amps, max)), r - 14);
  out += '<line x1="' + cx + '" y1="' + cy + '" x2="' + tip[0].toFixed(1) + '" y2="' + tip[1].toFixed(1) +
         '" stroke="#dbe6f2" stroke-width="2.5"/>';
  out += '<circle cx="' + cx + '" cy="' + cy + '" r="4" fill="#dbe6f2"/>';
  const lp = pt(A(limit), r + 4);
  out += '<text x="' + (lp[0] - 16) + '" y="' + (lp[1] - 8) + '" fill="#ff5d5d" font-size="10">' + limit.toFixed(0) + ' A</text>';
  out += '<text x="' + cx + '" y="' + (cy - 22) + '" fill="' + (amps > limit ? '#ff5d5d' : '#3ddc97') +
         '" font-size="22" text-anchor="middle">' + amps.toFixed(2) + ' A</text>';
  out += '<text x="' + cx + '" y="' + (cy + 14) + '" fill="#7f8fa3" font-size="10" text-anchor="middle">panel load</text>';
  return out + '</svg>';
}

function bars(values, opt) {
  opt = opt || {};
  const w = opt.w || 540, h = opt.h || 130, pad = 26;
  const max = Math.max.apply(null, values.concat([opt.limit || 0])) * 1.15 || 1;
  const bw = (w - pad * 1.6) / values.length;
  let out = '<svg width="' + w + '" height="' + h + '" viewBox="0 0 ' + w + ' ' + h + '">';
  values.forEach((v, i) => {
    const x = pad + i * bw + bw * 0.15, bh = (h - pad * 1.6) * (v / max);
    const on = i === Math.min(cursor, values.length - 1);
    out += '<rect x="' + x.toFixed(1) + '" y="' + (h - pad - bh).toFixed(1) + '" width="' + (bw * 0.7).toFixed(1) +
           '" height="' + bh.toFixed(1) + '" fill="' + (on ? (opt.color || '#4cc9f0') : 'rgba(76,201,240,.35)') + '"/>';
    out += '<text x="' + (x + bw * 0.35).toFixed(1) + '" y="' + (h - pad + 12) + '" fill="#7f8fa3" font-size="9" text-anchor="middle">' + i + '</text>';
  });
  if (opt.limit) {
    const y = h - pad - (h - pad * 1.6) * (opt.limit / max);
    out += '<line x1="' + pad + '" x2="' + (w - pad / 2) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) +
           '" stroke="#ffb454" stroke-dasharray="4 4"/><text x="' + (pad + 4) + '" y="' + (y - 5) +
           '" fill="#ffb454" font-size="9">budget ' + opt.limit.toFixed(2) + '/tick</text>';
  }
  return out + '</svg>';
}
</script>
"""
PAGE_RENDER = """<script>
const MAXT = {
  panel: Math.max(0, DATA.panel.h_series.length - 1),
  solar: Math.max(0, DATA.solar.reactive.h_series.length - 1),
  mesh: 0,
  hvac: Math.max.apply(null, DATA.hvac.plans.map(p => p.flux.length - 1))
};

function card(title, body, note) {
  return '<div class="card"><h2>' + title + '</h2>' +
         (note ? '<p>' + note + '</p>' : '') + body + '</div>';
}
function table(headers, rows) {
  return '<table><tr>' + headers.map(h => '<th>' + h + '</th>').join('') + '</tr>' + rows + '</table>';
}
function badge(text, cls) { return '<span class="badge ' + cls + '">' + esc(text) + '</span>'; }

function renderPanel() {
  const d = DATA.panel;
  const chosen = d.plans.filter(p => p.label === d.chosen)[0] || {};
  const over = d.panel_amps > d.panel_limit_amps;
  const rows = d.plans.map(p =>
    '<tr><td>' + esc(p.label) + '</td>' +
    '<td class="mono">' + p.panel_amps.toFixed(2) + ' A</td>' +
    '<td class="mono">' + p.ev_duty.toFixed(2) + ' %</td>' +
    '<td>' + esc(p.wh_relay) + '</td>' +
    '<td class="' + (p.ok ? 'ok' : 'bad') + '">' + (p.ok ? 'ACCEPT' : 'VETO') + '</td>' +
    '<td class="dim">' + esc(p.reason || 'certified by both layers') + '</td></tr>').join('');

  const g = card('the panel, right now',
    '<div class="row"><div>' + gauge(d.panel_amps, d.panel_limit_amps) + '</div>' +
    '<div style="flex:1;min-width:250px">' +
    '<p class="stat ' + (over ? 'bad' : 'ok') + '">' + d.panel_amps.toFixed(2) +
      ' A <span class="dim" style="font-size:12px">against the ' + d.panel_limit_amps.toFixed(1) +
      ' A continuous limit</span></p>' +
    '<p class="dim">vessel A ' + d.vessel_a.toFixed(6) +
      ' &middot; inverse map recovers ' + (256 * (0.98 - d.vessel_a)).toFixed(2) + ' A</p>' +
    '<p class="ok">certified: ' + esc(d.chosen) + ' &rarr; ' + chosen.panel_amps.toFixed(2) +
      ' A &middot; EV ' + chosen.ev_amps.toFixed(2) + ' A (' + chosen.ev_duty.toFixed(2) +
      ' % duty) &middot; ' + esc(chosen.wh_relay) + '</p>' +
    '</div></div>',
    'the arc turns red above the limit; the needle is the measured load');

  const p = card('five plans, two layers',
    table(['plan', 'panel', 'EV duty', 'water heater', 'verdict', 'why'], rows),
    'the guard judges amps, verify_and_select judges the graph: a plan must pass both');

  const h = card('barrier series (h_dag)',
    lineChart([{ name: 'h_dag', values: d.h_series, color: '#4cc9f0' }],
      { lines: [{ name: 'target 0.05', value: 0.05, color: '#3ddc97' }] }),
    'engine margin per tick; the panel guard does not read this number');

  return g + p + h;
}

function renderSolar() {
  const d = DATA.solar;
  const h = card('barrier across the evening window',
    lineChart([
      { name: 'reactive', values: d.reactive.h_series, color: '#ff5d5d' },
      { name: 'allostatic', values: d.allostatic.h_series, color: '#3ddc97' }
    ], { lines: [{ name: 'target', value: 0.05, color: '#4cc9f0' }] }),
    'red waits for 30 % SOC, green pre-charges from the forecast. Press play above.');

  const b = card('battery vessel A across the window',
    lineChart([
      { name: 'reactive', values: d.reactive.battery, color: '#ff5d5d' },
      { name: 'allostatic', values: d.allostatic.battery, color: '#3ddc97' }
    ]),
    'the stock the bank actually held at each tick');

  const cells = d.attempts.map(a =>
    '<div title="SOC ' + a.soc.toFixed(4) + ' -> end h ' + a.end_h.toFixed(6) + '" style="width:24px;' +
    'height:24px;border-radius:4px;display:inline-block;margin:2px;background:' +
    (a.ok ? 'rgba(61,220,151,.85)' : 'rgba(255,93,93,.5)') + '"></div>').join('');

  const a = card('the planner&rsquo;s search',
    '<div class="row"><div>' + cells + '</div><div style="flex:1;min-width:250px">' +
    '<p>forecast: dusk SOC <span class="mono">' + d.required_dusk_soc.toFixed(4) +
      '</span> was enough &rarr; ' + badge('refused', 'bad') + '</p>' +
    '<p>gate certified <span class="mono ok">' + d.certified_at.toFixed(4) + '</span> ' +
      badge('certified', 'ok') + '</p>' +
    '<p class="dim">worst point raised by ' + d.min_h_gain.toFixed(6) +
      ' &middot; battery at end +' + d.battery_end_gain.toFixed(6) + '</p></div></div>',
    'each square is one attempt; red means the barrier dipped at the final tick');

  return h + b + a;
}
</script>
"""
PAGE_RENDER2 = """<script>
function renderMesh() {
  const d = DATA.mesh;
  const cards = Object.keys(d.nodes).map(id => {
    const n = d.nodes[id];
    return '<div class="card"><h2>' + esc(id) + '</h2>' +
      '<p class="stat ' + (n.h >= 0.05 ? 'ok' : 'bad') + '">h ' + n.h.toFixed(6) + '</p>' +
      '<p class="dim">A ' + n.stocks.A.toFixed(3) + ' &middot; M ' + n.stocks.M.toFixed(3) +
      ' &middot; B ' + n.stocks.B.toFixed(3) + '</p>' +
      '<p class="dim">islanded: ' + n.islanded + '</p></div>';
  }).join('');

  const dec = d.decisions.map(x =>
    '<tr><td>' + esc(x.node) + '</td><td class="dim">&larr; ' + esc(x.from) + '</td>' +
    '<td class="' + (x.action === 'aid' ? 'ok' : x.action === 'pinch' ? 'warn' : 'dim') + '">' +
      esc(x.action) + '</td><td>' + esc(x.form || '-') + '</td>' +
    '<td class="dim">' + esc(x.reason) + '</td></tr>').join('');

  const cp = d.compacts.map(c =>
    '<tr><td class="mono">' + c.local_h.toFixed(2) + '</td>' +
    '<td class="mono">' + c.neighbour_h.toFixed(2) + '</td><td>' + c.islanded + '</td>' +
    '<td class="' + (c.action === 'aid' ? 'ok' : c.action === 'pinch' ? 'warn' : 'dim') + '">' +
      esc(c.action) + '</td><td>' + esc(c.form || '-') + '</td>' +
    '<td class="mono">' + c.flux.toFixed(3) + '</td>' +
    '<td class="dim">' + esc((c.reasons || []).join('; ')) + '</td></tr>').join('');

  const un = d.collapse.unaffected.main_house;
  const proof = card('zero cascade when the suite collapses',
    '<p>garden_suite taken to its floors &rarr; h <span class="mono bad">' +
      d.collapse.collapsed_h.toFixed(6) + '</span></p>' +
    '<p>main_house h <span class="mono">' + un.h_before.toFixed(6) + '</span> &rarr; ' +
      '<span class="mono ' + (un.h_before === un.h_after ? 'ok' : 'bad') + '">' +
      un.h_after.toFixed(6) + '</span> &middot; stocks identical ' +
      badge(String(un.stocks_identical), un.stocks_identical ? 'ok' : 'bad') + '</p>' +
    '<p class="dim">' + d.collapse.aid_towards_collapsed.length +
      ' aid decisions answered the collapse</p>',
    'a frame can close a valve, never move a stock');

  return '<div class="grid2">' + cards + '</div>' +
    card('what went over the air',
      '<p class="mono">' + d.bytes_on_air + ' bytes in total &middot; ' +
        d.avg_frame_bytes.toFixed(1) + ' per frame &middot; region h ' + d.region_h.toFixed(6) + '</p>' +
      table(['node', 'from', 'action', 'form', 'reason'], dec),
      'sealed frames: a digest travels with the payload') +
    card('the compact, as a table',
      table(['local h', 'neighbour h', 'islanded', 'action', 'form', 'flux', 'reason'], cp),
      'the non-sacrifice rule: at h 0.06 with a neighbour at 0.03 the answer is hold') +
    proof;
}

function renderHvac() {
  const d = DATA.hvac;
  const charts = d.plans.map(p => {
    const okPlan = p.safe && p.monotone;
    return card(p.label + ' &middot; ' + p.form + ' w=' + p.weight,
      bars(p.flux, { limit: d.coupling_budget, color: okPlan ? '#3ddc97' : '#ff5d5d' }) +
      '<p class="' + (okPlan ? 'ok' : 'bad') + '">' + (okPlan ? 'CERTIFIED' : 'refused') +
        ' &middot; max ' + p.max_flux.toFixed(6) + '/tick</p>' +
      '<p class="dim">comfort B ' + p.comfort.map(v => v.toFixed(3)).join(' &rarr; ') + '</p>');
  }).join('');
  return card('one budget, four plans',
    '<p>harsh ask and staged ask produce the same measured flux: ' +
    badge(String(d.same_profile), d.same_profile ? 'ok' : 'bad') +
    ' &middot; comfort floor ' + d.comfort_floor.toFixed(2) + '</p>',
    'the orange line is the ' + d.coupling_budget.toFixed(2) + ' per-tick coupling budget') + charts;
}

const RENDER = { panel: renderPanel, solar: renderSolar, mesh: renderMesh, hvac: renderHvac };

function paint() {
  document.querySelectorAll('.tab').forEach(s => s.classList.remove('active'));
  document.getElementById('tab-' + active).classList.add('active');
  document.getElementById('tab-' + active).innerHTML = RENDER[active]();
  document.querySelectorAll('#tabs button').forEach(b =>
    b.classList.toggle('on', b.dataset.tab === active));
  const slider = $('#cursor');
  slider.max = String(MAXT[active]);
  cursor = Math.min(cursor, MAXT[active]);
  slider.value = String(cursor);
  $('#tick').textContent = 'tick ' + cursor + ' / ' + MAXT[active];
}

document.querySelectorAll('#tabs button').forEach(b => {
  b.addEventListener('click', () => { active = b.dataset.tab; cursor = 0; paint(); });
});
$('#cursor').addEventListener('input', e => { cursor = Number(e.target.value); paint(); });
$('#play').addEventListener('click', () => {
  if (playing) { clearInterval(playing); playing = null; $('#play').textContent = '\\u25B6 play'; return; }
  if (cursor >= MAXT[active]) cursor = 0;
  $('#play').textContent = '\\u23F8 pause';
  playing = setInterval(() => {
    cursor += 1;
    if (cursor > MAXT[active]) { cursor = MAXT[active]; clearInterval(playing); playing = null; $('#play').textContent = '\\u25B6 play'; }
    paint();
  }, 700);
});
window.addEventListener('resize', paint);
paint();
</script>
</body>
</html>
"""
def build_html(data: Dict[str, Any]) -> str:
    """Return the whole dashboard as one self-contained HTML document.

    Args:
        data: the dict produced by ``visualise.collect()`` — scenario results
            reduced to what the page draws.

    Returns:
        A complete HTML string. The payload is embedded as JSON in a
        ``<script type="application/json">`` block, so the file needs no server,
        no network and no build step: write it and open it.
    """
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True)
    # A payload containing "</script>" would end the block early; escaping the
    # slash is the standard fix and keeps the JSON identical after parsing.
    payload = payload.replace("</", "<\\/")
    head = PAGE_HEAD.replace("__DATA__", payload)
    return head + PAGE_SCRIPT + PAGE_RENDER + PAGE_RENDER2


__all__ = ["build_html", "PAGE_HEAD", "PAGE_SCRIPT", "PAGE_RENDER", "PAGE_RENDER2"]

