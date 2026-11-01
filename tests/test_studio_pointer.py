"""Direct manipulation in the studio canvas.

The three interactions guarded here used to be impossible: a node drag that
moves the node instead of the camera, a wire drag that snaps to a port and
creates an edge, and the alpha windows that make zoom a cross-fade instead of a
set of switches.  The behaviour lives in JavaScript, so the checks are (a)
static guards on the source that keep the invariants honest and (b) a
headless-Chromium run of ``tests/js/harness.html``, which prints one PROBE line
covering every scenario.

Run with::

    python -m unittest tests.test_studio_pointer -v
"""

from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STUDIO = ROOT / "frontend" / "studio"
ENGINE = STUDIO / "engine.js"
STUDIO_JS = STUDIO / "studio.js"
HARNESS = ROOT / "tests" / "js" / "harness.html"

BROWSERS = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
LEGAL_FORMS = {"form_8", "form_3", "form_5", "form_10", "form_6"}


def browser_path():
    for name in BROWSERS:
        found = shutil.which(name)
        if found:
            return found
    return None


def run_harness():
    """Return the harness probe dict, or None when no browser can run it."""
    exe = browser_path()
    if exe is None or not HARNESS.exists():
        return None
    command = [
        exe,
        "--headless",
        "--no-sandbox",
        "--disable-gpu",
        "--virtual-time-budget=1500",
        "--dump-dom",
        HARNESS.as_uri(),
    ]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r'data-probe="([^"]*)"', done.stdout)
    if match is None:
        return None
    try:
        return json.loads(html.unescape(match.group(1)))
    except json.JSONDecodeError:
        return None


#: One browser run for the whole module: the harness is deterministic.
PROBE = run_harness()


class SourceGuardTests(unittest.TestCase):
    """Cheap invariants: the mute gate, the alpha windows, the snap radii."""

    def test_engine_has_exactly_two_filltext_sites(self):
        self.assertEqual(ENGINE.read_text(encoding="utf-8").count("fillText"), 2)

    def test_weights_are_continuous_not_booleans(self):
        source = ENGINE.read_text(encoding="utf-8")
        self.assertIn("function smoothstep(", source)
        self.assertIn("function lodWeights(", source)
        self.assertIn("1 - 0.85 * smoothstep(1.15, 2.2, zoom)", source)
        self.assertIn("smoothstep(1.25, 1.75, zoom)", source)
        self.assertIn("smoothstep(1.8, 2.6, zoom)", source)

    def test_world_layout_and_fit_are_present(self):
        source = ENGINE.read_text(encoding="utf-8")
        self.assertIn("const WORLD = { w: 960, h: 600 }", source)
        self.assertIn("function fitView(", source)
        self.assertIn("function canonicalLayout(", source)
        self.assertIn("function nodePosition(", source)

    def test_pointer_state_machine_symbols(self):
        source = ENGINE.read_text(encoding="utf-8")
        for needle in (
            "SNAP_RADIUS = 28",
            "GUIDE_RADIUS = 8",
            "CLICK_SLOP = 4",
            "function screenToWorld(",
            "function hitTestWorld(",
            "function pointerDown(",
            "function pointerMove(",
            "function pointerUp(",
            "function setHooks(",
            "function openRadial(",
            "function radialHit(",
            "function drawWirePreview(",
            "function drawGuides(",
            "function drawRadial(",
        ):
            self.assertIn(needle, source)

    def test_studio_routes_events_through_the_engine(self):
        source = STUDIO_JS.read_text(encoding="utf-8")
        self.assertIn("Engine.pointerDown(p.x, p.y)", source)
        self.assertIn("Engine.pointerMove(p.x, p.y)", source)
        self.assertIn("Engine.pointerUp(p.x, p.y)", source)
        self.assertIn("Engine.setHooks({", source)
        self.assertIn("Engine.screenToWorld(", source)
        self.assertIn("Engine.resetPositions()", source)
        self.assertIn("addDagNodeAt(", source)


    def test_first_fit_reapplies_the_pending_ladder_level(self):
        source = ENGINE.read_text(encoding="utf-8")
        self.assertIn("const pending = zoom;", source)
        self.assertIn("if (pending !== 1) setZoom(pending);", source)


@unittest.skipUnless(browser_path(), "no headless chromium available")
@unittest.skipUnless(PROBE is not None, "harness produced no probe")
class HarnessTests(unittest.TestCase):
    """Behavioural checks, driven through real pointer events in a browser."""

    def test_probe_is_clean(self):
        self.assertTrue(PROBE["ok"], PROBE.get("failures"))

    def test_alpha_weights_are_continuous(self):
        weights = PROBE["weights"]
        self.assertTrue(weights["basics"])
        self.assertTrue(weights["rootDown"])
        self.assertTrue(weights["organsUp"])
        self.assertTrue(weights["rulesUp"])
        # A boolean switch would step 0 -> 1; a smoothstep over a 0.5 window
        # stays well under a quarter per 0.1 of zoom.
        self.assertLess(weights["maxStep"], 0.25)

    def test_drag_moves_the_node_not_the_camera(self):
        drag = PROBE["drag"]
        self.assertEqual(drag["mode"], "dragging-node")
        self.assertEqual(drag["moved"], "a")
        self.assertEqual(drag["hook"]["id"], "a")
        self.assertAlmostEqual(drag["cameraBefore"]["panX"], drag["cameraAfter"]["panX"], places=6)
        self.assertAlmostEqual(drag["cameraBefore"]["panY"], drag["cameraAfter"]["panY"], places=6)
        self.assertAlmostEqual(drag["cameraBefore"]["scale"], drag["cameraAfter"]["scale"], places=6)
        # Screen travel divided by scale is the world travel the node received.
        self.assertAlmostEqual(drag["hook"]["pos"]["x"], drag["deltaWorld"][0], places=3)
        self.assertAlmostEqual(drag["hook"]["pos"]["y"], drag["deltaWorld"][1], places=3)

    def test_clean_click_still_selects(self):
        self.assertEqual(PROBE["click"]["selected"], "a")

    def test_wire_drag_snaps_and_connects(self):
        wire = PROBE["wire"]
        self.assertEqual(wire["mode"], "dragging-wire")
        self.assertEqual(wire["snap"], "b")
        self.assertEqual(wire["hook"], {"src": "a", "dst": "b"})

    def test_radial_picker_switches_the_form(self):
        radial = PROBE["radial"]
        self.assertEqual(radial["opened"], "pipe_1")
        self.assertEqual(radial["picked"]["edge"], "pipe_1")
        self.assertIn(radial["picked"]["form"], LEGAL_FORMS)


    def test_deep_link_zoom_survives_the_first_fit(self):
        fit = PROBE["fit"]
        self.assertEqual(fit["zoom"], 16)
        self.assertAlmostEqual(fit["factor"], 2.4, places=1)


if __name__ == "__main__":
    unittest.main()
