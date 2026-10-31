"""Tests for P5 (API wiring + LLM repair loop) and P6 (studio invariants).

Run with::

    python -m unittest discover -s tests -v

The route tests go through ``fastapi.testclient`` so they exercise the mounted
app (prefixes, status codes, response shape) rather than calling handlers.
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import unittest
from unittest import mock

import httpx
from fastapi.testclient import TestClient

from backend.glyphlang import llm_plan
from backend.glyphlang.cot import StepPlan, plan_steps, run_trace
from backend.glyphlang.physics_verifier import ETA
from backend.glyphlang.presets import PRESETS, get_preset
from backend.glyphlang.radical_grammar import GLYPHS, RADICALS, WAZN
from backend.server import app
from backend.settings import LLMSettings

FRONTEND = pathlib.Path(__file__).resolve().parent.parent / "frontend"
STUDIO = FRONTEND / "studio"

CROWN = RADICALS["crown"][0].key
FORMS = ["form_8", "form_5", "form_10", "form_6"]


def plan_json(forms=FORMS, crown=CROWN, draw=0.01):
    """A minimal well-formed model reply."""
    steps = ",".join(
        '{"form":"%s","name":"s%d","slots":{"A":{"crown":"%s"}},"draw":%s}'
        % (form, index, crown, draw)
        for index, form in enumerate(forms)
    )
    return '{"steps":[' + steps + "]}"


def plan_json_from_steps(steps):
    """Render the engine's own plan as a model reply (a plan the verifier accepts)."""
    return json.dumps(
        {
            "steps": [
                {
                    "form": step.form,
                    "name": step.name,
                    "slots": step.slots,
                    "draw": step.draw,
                }
                for step in steps
            ]
        }
    )


class GrammarRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_grammar_exposes_the_full_alphabet(self):
        response = self.client.get("/api/glyph/grammar")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["glyph_count"], len(GLYPHS))
        self.assertEqual(body["glyph_count"], 24)
        self.assertEqual(len(body["wazn"]), len(WAZN))

    def test_operators_route_reports_verified_invariants(self):
        operators = self.client.get("/api/glyph/operators").json()["operators"]
        self.assertEqual(operators["dim"], 40)
        self.assertLess(operators["basis_orthonormal_error"], 1e-9)
        self.assertLess(operators["sieve"]["projector_error"], 1e-9)
        self.assertLess(operators["catalyst"]["orthonormal_error"], 1e-9)
        self.assertLess(operators["catalyst"]["fourth_power_error"], 1e-9)
        self.assertLess(operators["vortex"]["spectral_radius"], 1.0)
        self.assertTrue(operators["reciprocity"]["symmetric"])

    def test_presets_route_lists_every_scenario(self):
        body = self.client.get("/api/glyph/presets").json()
        self.assertEqual(body["count"], len(PRESETS))
        self.assertEqual({row["key"] for row in body["presets"]}, set(PRESETS))
        for row in body["presets"]:
            self.assertEqual(row["holons"], 39)

    def test_preset_detail_and_unknown_key(self):
        body = self.client.get("/api/glyph/presets/neighborhood").json()
        self.assertEqual(set(body["triad"]["holons"]), {"A", "M", "B"})
        self.assertEqual(self.client.get("/api/glyph/presets/nope").status_code, 404)


class TraceRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_deterministic_trace_reaches_the_barrier(self):
        body = self.client.post("/api/glyph/trace", json={"preset": "neighborhood"}).json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["plan"]["source"], "deterministic")
        steps = body["trace"]["steps"]
        self.assertEqual(len(steps), 4)
        self.assertEqual([s["form"] for s in steps], FORMS)
        self.assertGreater(steps[-1]["h"], 0.0)
        self.assertTrue(body["trace"]["safe"])
        self.assertTrue(body["trace"]["monotone"])

    def _single_step(self, draw):
        return [
            StepPlan(
                form="form_8",
                name="draw probe",
                arabic=WAZN["form_8"].arabic,
                action=WAZN["form_8"].pipe_op,
                slots={},
                draw=draw,
            )
        ]

    def test_draw_moves_mediator_stock_into_the_parties_without_creating_mass(self):
        """``draw`` moves M into the parties; it is not a source of mass.

        Only the ``form_6`` catalyst may create, which is why a full four-step
        trace ends slightly above its starting mass while this step does not.
        """
        triad = get_preset("neighborhood")
        # A target below the starting h disables the top-up policy, which would
        # otherwise drain M to its floor and mask the draw entirely.
        small = run_trace(triad, target=-9.0, plans=self._single_step(0.02))
        large = run_trace(triad, target=-9.0, plans=self._single_step(0.04))

        def parties(result):
            return result.steps[0].stocks["A"] + result.steps[0].stocks["B"]

        for result in (small, large):
            self.assertAlmostEqual(
                result.total_stock_end, result.total_stock_start, places=9
            )
        self.assertGreater(parties(large), parties(small))
        self.assertLess(large.steps[0].stocks["M"], small.steps[0].stocks["M"])

    def test_catalytic_trace_only_creates_up_to_the_declared_yield(self):
        """A sponge/catalyst step may create stock, but never more than ETA per step."""
        for preset in ("neighborhood", "lab", "watershed"):
            body = self.client.post(
                "/api/glyph/trace", json={"preset": preset}
            ).json()
            start = body["trace"]["total_stock_start"]
            end = body["trace"]["total_stock_end"]
            self.assertGreaterEqual(end, start - 1e-9, "stock must never be destroyed")
            self.assertLessEqual(
                end - start, ETA * len(body["trace"]["steps"]), preset
            )

    def test_unreachable_target_is_rejected_with_the_failing_inequality(self):
        response = self.client.post(
            "/api/glyph/trace", json={"preset": "neighborhood", "target": 5.0}
        )
        self.assertEqual(response.status_code, 422)
        detail = response.json()["detail"]
        self.assertFalse(detail["ok"])
        self.assertTrue(detail["trace"]["issues"])
        self.assertIn("h", detail["trace"]["issues"][0])

    def test_unknown_preset_is_404(self):
        response = self.client.post("/api/glyph/trace", json={"preset": "nowhere"})
        self.assertEqual(response.status_code, 404)

    def test_trace_rejects_extra_fields(self):
        response = self.client.post("/api/glyph/trace", json={"preset": "lab", "h": 0.9})
        self.assertEqual(response.status_code, 422)

    def test_drag_conserves_total_stock(self):
        start = get_preset("watershed").stocks()
        body = self.client.post(
            "/api/glyph/drag",
            json={"preset": "watershed", "stocks": start, "vessel": "A", "delta": 0.2},
        ).json()
        self.assertTrue(body["ok"])
        self.assertAlmostEqual(sum(body["stocks"].values()), sum(start.values()), places=9)
        self.assertGreater(body["applied"], 0.0)
        self.assertIn("physics", body)

    def test_drag_rejects_an_unknown_vessel(self):
        response = self.client.post(
            "/api/glyph/drag", json={"preset": "lab", "vessel": "Z", "delta": 0.1}
        )
        self.assertEqual(response.status_code, 422)


class PlanParsingTests(unittest.TestCase):
    def test_valid_plan_converts_to_engine_steps(self):
        plans = llm_plan.to_step_plans(llm_plan.parse_plan(plan_json()))
        self.assertEqual(len(plans), 4)
        self.assertEqual(plans[0].form, "form_8")
        self.assertEqual(plans[0].action, WAZN["form_8"].pipe_op)

    def test_reply_containing_a_verdict_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            llm_plan.parse_plan(plan_json(draw='0.01,"h":0.9'))
        self.assertIn("forbidden numeric field", str(caught.exception))

    def test_unknown_glyph_is_refused(self):
        with self.assertRaises(ValueError):
            llm_plan.to_step_plans(llm_plan.parse_plan(plan_json(crown="not_a_glyph")))

    def test_wrong_step_count_is_refused(self):
        with self.assertRaises(ValueError):
            llm_plan.parse_plan('{"steps":[]}')

    def test_fenced_reply_is_still_parsed(self):
        self.assertEqual(len(llm_plan.parse_plan("```json\n" + plan_json() + "\n```").steps), 4)


class RepairLoopTests(unittest.TestCase):
    def test_missing_key_falls_back_without_calling_out(self):
        cfg = mock.Mock(configured=False)
        result = asyncio.run(
            llm_plan.propose_plan("test", get_preset("neighborhood"), cfg=cfg)
        )
        self.assertEqual(result.source, "deterministic")
        self.assertEqual(result.attempts, 0)
        self.assertEqual([p.form for p in result.plans], [p.form for p in plan_steps()])

    def test_invalid_reply_is_retried_then_degraded(self):
        cfg = mock.Mock(configured=True)
        calls = []

        async def fake_chat(messages, cfg_, client=None):
            calls.append(list(messages))
            return '{"steps":[{"form":"form_8","score":0.9}]}', ""

        with mock.patch.object(llm_plan, "_chat", fake_chat):
            result = asyncio.run(llm_plan.propose_plan("test", get_preset("lab"), cfg=cfg))
        self.assertEqual(len(calls), llm_plan.MAX_REPAIR_ATTEMPTS + 1)
        self.assertEqual(result.source, "deterministic")
        self.assertTrue(any("fell back" in w for w in result.warnings))
        # The retry must carry the verifier's complaint back to the model.
        self.assertIn("rejected", calls[-1][-1]["content"])

    def test_steps_the_verifier_accepts_are_reported_as_model_authored(self):
        """Schema-valid is not enough; the chain must also pass the gates."""
        cfg = mock.Mock(configured=True)

        async def fake_chat(messages, cfg_, client=None):
            return plan_json_from_steps(plan_steps()), ""

        with mock.patch.object(llm_plan, "_chat", fake_chat):
            result = asyncio.run(llm_plan.propose_plan("test", get_preset("lab"), cfg=cfg))
        self.assertEqual(result.source, "llm")
        self.assertEqual(result.attempts, 1)
        self.assertEqual(result.warnings, [])

    def test_schema_valid_but_weak_chain_is_rejected_by_the_verifier(self):
        """A well-formed plan that changes nothing cannot reach the barrier."""
        cfg = mock.Mock(configured=True)

        async def fake_chat(messages, cfg_, client=None):
            return plan_json(), ""  # four valid steps, negligible effect

        with mock.patch.object(llm_plan, "_chat", fake_chat):
            result = asyncio.run(llm_plan.propose_plan("test", get_preset("lab"), cfg=cfg))
        self.assertEqual(result.source, "deterministic")
        self.assertTrue(any("rejected" in warning for warning in result.warnings))
        self.assertTrue(any("h" in warning for warning in result.warnings))


class ThinkingModeTests(unittest.TestCase):
    """DeepSeek thinking mode: request shape, reasoning capture, provenance."""

    def cfg(self, **overrides):
        base = dict(
            api_key="test-key",
            model="deepseek-flash",
            base_url="https://api.deepseek.com",
            thinking=True,
            reasoning_effort="low",
        )
        base.update(overrides)
        return LLMSettings(**base)

    def test_thinking_body_asks_for_reasoning_and_drops_temperature(self):
        body = llm_plan.request_body([{"role": "user", "content": "x"}], self.cfg())
        self.assertEqual(body["thinking"], {"type": "enabled"})
        self.assertEqual(body["reasoning_effort"], "low")
        self.assertNotIn("temperature", body)
        self.assertEqual(body["max_tokens"], llm_plan.MAX_TOKENS)
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_legacy_body_keeps_temperature_and_sends_no_thinking_flag(self):
        body = llm_plan.request_body([], self.cfg(thinking=False))
        self.assertEqual(body["temperature"], 0.2)
        self.assertNotIn("thinking", body)
        self.assertNotIn("reasoning_effort", body)

    def test_chat_returns_the_reasoning_channel(self):
        payload = {
            "choices": [
                {
                    "message": {
                        "content": plan_json(),
                        "reasoning_content": "A is binding; draw from M first.",
                    }
                }
            ]
        }
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json=payload)
        )

        async def run():
            async with httpx.AsyncClient(transport=transport) as client:
                return await llm_plan._chat(
                    [{"role": "user", "content": "x"}], self.cfg(), client
                )

        content, reasoning = asyncio.run(run())
        self.assertIn('"steps"', content)
        self.assertEqual(reasoning, "A is binding; draw from M first.")

    def test_blank_completion_is_retried_then_degrades(self):
        cfg = self.cfg()
        calls = []

        async def fake_chat(messages, cfg_, client=None):
            calls.append(1)
            raise llm_plan.EmptyCompletion("provider returned an empty completion")

        with mock.patch.object(llm_plan, "_chat", fake_chat):
            result = asyncio.run(llm_plan.propose_plan("test", get_preset("lab"), cfg=cfg))
        self.assertEqual(len(calls), llm_plan.MAX_REPAIR_ATTEMPTS + 1)
        self.assertEqual(result.source, "deterministic")
        self.assertTrue(any("empty completion" in w for w in result.warnings))

    def test_provenance_summarises_the_trace_instead_of_returning_it(self):
        cfg = self.cfg()
        reasoning = "deliberate " * 200  # far longer than the preview budget

        async def fake_chat(messages, cfg_, client=None):
            return plan_json_from_steps(plan_steps()), reasoning

        with mock.patch.object(llm_plan, "_chat", fake_chat):
            result = asyncio.run(llm_plan.propose_plan("test", get_preset("lab"), cfg=cfg))
        self.assertEqual(result.source, "llm")
        provenance = result.to_dict()["provenance"]
        self.assertEqual(provenance["thinking"], True)
        self.assertEqual(provenance["model"], "deepseek-flash")
        self.assertEqual(provenance["reasoning_chars"], len(reasoning.strip()))
        self.assertLessEqual(
            len(provenance["reasoning_preview"]), llm_plan.REASONING_PREVIEW_CHARS
        )
        self.assertEqual(len(provenance["reasoning_sha256"]), 64)
        self.assertNotIn("reasoning", provenance)  # never the full trace

    def test_trace_route_reports_provenance(self):
        cfg = self.cfg()
        reasoning = "weigh A against B, then draw only from the reservoir"

        async def fake_chat(messages, cfg_, client=None):
            return plan_json_from_steps(plan_steps()), reasoning

        client = TestClient(app)
        with mock.patch.object(llm_plan, "default_settings", cfg), mock.patch.object(
            llm_plan, "_chat", fake_chat
        ):
            body = client.post(
                "/api/glyph/trace",
                json={"preset": "neighborhood", "use_llm": True, "prompt": "x"},
            ).json()
        plan = body["plan"]
        self.assertEqual(plan["source"], "llm")
        self.assertEqual(plan["provenance"]["reasoning_chars"], len(reasoning))
        self.assertEqual(plan["provenance"]["reasoning_preview"], reasoning)


class StudioInvariantTests(unittest.TestCase):
    """P6: the mute-words invariant and the route split."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_root_serves_the_studio_and_chat_is_moved(self):
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("Radical Algebra Studio", root.text)
        chat = self.client.get("/chat")
        self.assertEqual(chat.status_code, 200)
        self.assertNotIn("Radical Algebra Studio", chat.text)

    def test_studio_assets_are_served(self):
        for path, needle in (
            ("/studio.css", "--aubergine"),
            ("/engine.js", "Engine"),
            ("/studio.js", "URPStudio"),
        ):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn(needle, response.text, path)

    def test_filltext_is_rasterised_once_and_gated_once(self):
        source = (STUDIO / "engine.js").read_text()
        self.assertEqual(source.count("fillText"), 2)
        self.assertIn("octx.fillText", source)
        self.assertIn("function text(target, value, x, y, font, colour) {", source)

    def test_text_helper_is_the_only_runtime_entry_point(self):
        source = (STUDIO / "engine.js").read_text()
        call_sites = [
            line.strip()
            for line in source.splitlines()
            if "fillText" in line and "octx.fillText" not in line
        ]
        self.assertEqual(call_sites, ["target.fillText(value, x, y);"])

    def test_mute_gate_precedes_the_runtime_filltext(self):
        source = (STUDIO / "engine.js").read_text()
        helper = source.split("function text(target", 1)[1].split("\n  }", 1)[0]
        gate = helper.index("if (muted) {")
        self.assertLess(gate, helper.index("fillText"))
        self.assertIn("return;", helper[gate:])

    def test_frame_loop_draws_no_text_directly(self):
        source = (STUDIO / "engine.js").read_text()
        body = source.split("function frame(time, physics) {", 1)[1].split("\n  }", 1)[0]
        self.assertNotIn("fillText", body)

    def test_studio_html_is_canvas_first(self):
        html = (STUDIO / "index.html").read_text()
        self.assertIn('id="stage-canvas"', html)
        self.assertIn('id="filltext-count"', html)
        self.assertNotIn("<svg", html)


class SilentDemoTests(unittest.TestCase):
    """The demo claim is checkable: muted canvas, hidden chrome, real telemetry."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_demo_controls_exist_and_are_wired(self):
        html = (STUDIO / "index.html").read_text()
        script = (STUDIO / "studio.js").read_text()
        self.assertIn('id="btn-demo"', html)
        self.assertIn('id="demo-exit"', html)
        self.assertIn("function startSilentDemo()", script)
        self.assertIn("function stopSilentDemo()", script)
        self.assertIn("Engine.setMute(true)", script)
        self.assertIn('params.get("demo") === "1"', script)

    def test_demo_mode_hides_every_prose_surface(self):
        css = (STUDIO / "studio.css").read_text()
        for selector in (
            ".bar",
            ".composer",
            ".cot",
            ".foot-bar",
            ".stage .head",
            ".stage .foot",
        ):
            self.assertIn("body.demo-silent " + selector, css)

    def test_engine_accepts_per_step_telemetry(self):
        source = (STUDIO / "engine.js").read_text()
        self.assertIn("setStepPhysics:", source)
        self.assertIn("const view = stepPhysics || physics;", source)

    def test_demo_preset_starts_unsafe_and_heals(self):
        body = self.client.post(
            "/api/glyph/trace", json={"preset": "cognitive_watershed_collapse"}
        ).json()
        steps = body["trace"]["steps"]
        self.assertEqual(len(steps), 4)
        self.assertLess(steps[0]["h"], 0.0)
        self.assertTrue(steps[-1]["safe"])
        for step in steps:
            for key in (
                "cbf",
                "cbf_hx",
                "imbalance",
                "torque_display_deg",
                "scores",
                "operator",
            ):
                self.assertIn(key, step)
        # The aliases must agree, so a step is a drop-in preset report.
        for step in steps:
            self.assertEqual(step["cbf_hx"], step["h"])


class LatticeTests(unittest.TestCase):
    """Drill-down: the 3 -> 9 -> 27 lattice, scored on the server."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def node(self, preset, path):
        return self.client.post("/api/glyph/presets/%s/node" % preset, json={"path": path})

    def test_root_node_matches_the_preset(self):
        root = self.node("neighborhood", []).json()
        self.assertEqual(sorted(root["triad"]["holons"]), ["A", "B", "M"])
        self.assertTrue(all(root["can_descend"].values()))
        preset = self.client.get("/api/glyph/presets/neighborhood").json()
        self.assertAlmostEqual(
            root["physics"]["cbf_hx"], preset["physics"]["cbf_hx"], places=9
        )

    def test_child_node_has_three_vessels_and_its_own_physics(self):
        child = self.node("neighborhood", ["A"]).json()
        self.assertEqual(len(child["triad"]["holons"]), 3)
        self.assertEqual(child["path"], ["A"])
        self.assertIn("cbf_hx", child["physics"])
        self.assertTrue(all(child["can_descend"].values()))

    def test_leaf_node_has_micro_rules_and_no_children(self):
        leaf = self.node("neighborhood", ["A", "M"]).json()
        self.assertFalse(any(leaf["can_descend"].values()))
        for holon in leaf["triad"]["holons"].values():
            self.assertEqual(len(holon["micro"]), 3)
            self.assertIsNone(holon["children"])

    def test_beyond_the_lattice_is_refused(self):
        self.assertEqual(self.node("neighborhood", ["A", "M", "B"]).status_code, 422)
        self.assertEqual(self.node("neighborhood", ["Z"]).status_code, 422)
        self.assertEqual(self.node("nope", []).status_code, 404)


class DrillDownUiTests(unittest.TestCase):
    """The canvas can now traverse the lattice, not just scale it."""

    def test_engine_exposes_traversal(self):
        source = (STUDIO / "engine.js").read_text()
        for needle in (
            "function descend(key)",
            "function ascend()",
            "function focusPath()",
            "function canDescend(key)",
            "descend: descend",
        ):
            self.assertIn(needle, source)

    def test_studio_wires_wheel_keys_and_url_state(self):
        source = (STUDIO / "studio.js").read_text()
        for needle in (
            'params.set("focus"',
            'params.set("z"',
            'addEventListener("wheel"',
            '"Backspace"',
            "enterVessel",
            "leaveVessel",
        ):
            self.assertIn(needle, source)

    def test_breadcrumbs_and_ascend_control_exist(self):
        html = (STUDIO / "index.html").read_text()
        self.assertIn('id="crumbs"', html)
        self.assertIn('id="btn-up"', html)


class ComposeUiTests(unittest.TestCase):
    """Authoring UI: scenario-only, inside the fixed alphabet, server-validated."""

    def test_compose_panel_is_present(self):
        html = (STUDIO / "index.html").read_text()
        for needle in (
            'id="compose"',
            'id="compose-slots"',
            'id="compose-key"',
            'id="compose-title"',
            'id="btn-fork"',
            'id="btn-save"',
            'id="btn-export"',
            'id="btn-delete"',
            'id="compose-import"',
        ):
            self.assertIn(needle, html)

    def test_compose_wiring_uses_the_store_routes(self):
        source = (STUDIO / "studio.js").read_text()
        for needle in (
            "function composeSpec()",
            "function refreshPresetList()",
            'postJSON("/api/glyph/presets"',
            "/fork\"",
            'method: "DELETE"',
            "FileReader",
        ):
            self.assertIn(needle, source)

    def test_alphabet_is_not_extensible_from_the_ui(self):
        # Scenario authoring only: no glyph-composer controls, which is what keeps
        # the 24-glyph basis and the LLM vocabulary contract fixed.
        source = (STUDIO / "studio.js").read_text()
        for forbidden in ("btn-add-glyph", "postGlyph", "/api/glyph/glyphs"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
