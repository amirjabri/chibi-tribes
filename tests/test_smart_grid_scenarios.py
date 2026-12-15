"""The four smart-grid scenarios must stay true, and stay green.

Two levels of checking:

* **the guard maths** — the CT calibration, the inclusive 80 A boundary and the
  J1772 duty cycle are asserted numerically, because they are the demo's promise
  to an electrician and they must not drift;
* **each scenario's verdict** — every scenario exposes ``run() -> dict``, so the
  tests assert on measured values instead of scraping stdout.

``demo/smart_grid/run_all_scenarios.py`` runs the same checks for a human; this
module runs them in CI. There is deliberately no *second* implementation of any
assertion here: both call the same ``run()``.

Run with::

    python -m unittest tests.test_smart_grid_scenarios -v
"""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCENARIOS = ROOT / "demo" / "smart_grid" / "scenarios"

from demo.common.panel_guard import (
    J1772_MAX_DUTY,
    J1772_MIN_DUTY,
    PANEL_LIMIT_AMPS,
    amps_to_duty,
    check_panel,
    duty_to_amps,
    headroom_to_vessel,
    parse_panel_payload,
    vessel_to_headroom,
)


def load(name: str):
    """Import a scenario module by path, the way the runner does."""
    spec = importlib.util.spec_from_file_location(
        "scenario_%s" % name, SCENARIOS / ("%s.py" % name)
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PanelGuardMathTests(unittest.TestCase):
    """The affine map and the 80 A boundary are exact, and exact is the point."""

    def test_80_amps_is_the_exact_boundary(self):
        at_limit = check_panel(80.0)
        above = check_panel(80.01)
        self.assertTrue(at_limit.ok, "80.00 A must be legal: the boundary is inclusive")
        self.assertFalse(above.ok, "80.01 A must be vetoed")
        self.assertAlmostEqual(at_limit.vessel, 0.6675, places=6)
        self.assertAlmostEqual(at_limit.headroom_amps, 0.0, places=6)
        self.assertLess(above.headroom_amps, 0.0)

    def test_the_map_is_invertible(self):
        for amps in (0.0, 20.0, 72.0, 80.0, 96.0, 116.75):
            vessel = headroom_to_vessel(amps)
            self.assertAlmostEqual(vessel_to_headroom(vessel), amps, places=4)

    def test_headroom_shrinks_as_current_rises(self):
        values = [headroom_to_vessel(amps) for amps in (0.0, 20.0, 80.0, 116.75)]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_the_guard_clamps_absurd_readings(self):
        self.assertAlmostEqual(headroom_to_vessel(-50.0), 0.98, places=6)
        self.assertAlmostEqual(headroom_to_vessel(5000.0), 0.05, places=6)

    def test_j1772_duty_cycle(self):
        self.assertAlmostEqual(amps_to_duty(14.0), 23.33, places=2)
        self.assertAlmostEqual(amps_to_duty(0.0), J1772_MIN_DUTY, places=2)
        self.assertAlmostEqual(amps_to_duty(500.0), J1772_MAX_DUTY, places=2)
        self.assertAlmostEqual(duty_to_amps(23.33), 14.0, places=2)

    def test_payload_parsing(self):
        reading = parse_panel_payload(
            {
                "stove_amps": 28.0,
                "dryer_amps": 24.0,
                "heat_pump_amps": 14.0,
                "water_heater_amps": 18.75,
                "ev_amps": 32.0,
                "water_heater": "on",
                "panel_l1_amps": 58.0,
                "panel_l2_amps": 58.75,
            }
        )
        self.assertAlmostEqual(reading.total_amps, 116.75, places=6)
        self.assertAlmostEqual(reading.measured_amps, 116.75, places=6)

    def test_a_shed_water_heater_stops_drawing(self):
        reading = parse_panel_payload(
            {"water_heater_amps": 18.75, "water_heater": "off", "ev_amps": 14.0}
        )
        self.assertEqual(reading.components["water_heater"], 0.0)
        self.assertAlmostEqual(reading.total_amps, 14.0, places=6)


class PanelScenarioTests(unittest.TestCase):
    """Scenario 1: the dinner peak is impossible, the throttled plan is not."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = load("guard_100a_panel").run()

    def test_the_reading_matches_the_itemised_total(self):
        self.assertAlmostEqual(self.result["panel_amps"], 116.75, places=6)
        self.assertAlmostEqual(self.result["reading"]["measured_amps"], 116.75, places=6)

    def test_the_engine_certifies_the_graph(self):
        self.assertTrue(self.result["trace"]["safe"], self.result["trace"]["issues"])
        self.assertTrue(self.result["trace"]["monotone"])

    def test_the_panel_itself_is_over_the_limit_before_any_plan(self):
        self.assertFalse(self.result["panel_ok"])
        self.assertGreater(self.result["panel_amps"], PANEL_LIMIT_AMPS)

    def test_only_plans_at_or_below_the_limit_are_certified(self):
        for plan in self.result["plans"]:
            if plan["ok"]:
                self.assertLessEqual(plan["panel_amps"], PANEL_LIMIT_AMPS, plan["label"])
            else:
                self.assertTrue(plan["reason"] or plan["engine_reason"], plan["label"])
                self.assertIn(plan["vetoed_by"], {"panel_guard", "engine"})

    def test_the_certified_plan_keeps_the_car_charging(self):
        chosen = self.result["chosen"]
        self.assertIsNotNone(chosen)
        self.assertAlmostEqual(chosen["panel_amps"], 80.0, places=6)
        self.assertAlmostEqual(chosen["ev_amps"], 14.0, places=6)
        self.assertAlmostEqual(chosen["ev_duty"], 23.33, places=2)
        self.assertEqual(chosen["wh_relay"], "SHED_OPEN")

    def test_the_unchanged_plan_is_vetoed_by_the_guard(self):
        plans = {plan["label"]: plan for plan in self.result["plans"]}
        self.assertFalse(plans["keep_ev_full_32a"]["ok"])
        self.assertEqual(plans["keep_ev_full_32a"]["vetoed_by"], "panel_guard")


class AllostaticScenarioTests(unittest.TestCase):
    """Scenario 2: pre-charging raises the floor, and the gate exacts a price."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = load("allostatic_solar_island").run()

    def test_the_forecast_demands_less_than_the_gate_accepts(self):
        self.assertGreater(
            self.result["certified_at"], self.result["forecast"]["required_dusk_soc"]
        )

    def test_the_forecast_only_plan_is_refused_for_monotonicity(self):
        first = self.result["attempts"][0]
        self.assertFalse(first["safe"] and first["monotone"])
        self.assertTrue(
            any("is below tick" in issue for issue in first["issues"]), first["issues"]
        )

    def test_the_certified_plan_is_monotone_and_safe(self):
        plan = self.result["allostatic"]
        self.assertIsNotNone(plan)
        self.assertTrue(plan["safe"], plan["issues"])
        self.assertTrue(plan["monotone"])

    def test_pre_charging_beats_reactive_on_every_measure(self):
        self.assertGreater(self.result["min_h_gain"], 0.0)
        self.assertGreater(self.result["end_h_gain"], 0.0)
        self.assertGreater(self.result["battery_end_gain"], 0.0)
        self.assertEqual(self.result["better"], "allostatic_precharge")


class MeshScenarioTests(unittest.TestCase):
    """Scenario 3: sealed frames over the air, and no cascade on collapse."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = load("multisuite_lora_mesh").run()

    def test_frames_go_on_the_air_and_are_counted(self):
        self.assertEqual(len(self.result["frames"]), 2)
        self.assertGreater(self.result["radio"]["bytes_on_air"], 0)
        self.assertEqual(self.result["radio"]["frames_dropped"], 0)

    def test_every_node_judges_every_neighbour(self):
        self.assertEqual(self.result["decision_count"], 2)
        for item in self.result["decisions"]:
            self.assertIn(item["decision"]["action"], {"aid", "hold", "pinch"})
            self.assertTrue(item["decision"]["reasons"])

    def test_the_compact_refuses_to_sacrifice_the_donor(self):
        rows = {
            (row["local_h"], row["neighbour_h"]): row for row in self.result["compacts"]
        }
        starving = rows[(0.06, 0.03)]
        self.assertEqual(starving["action"], "hold")
        self.assertTrue(any("donor floor" in reason for reason in starving["reasons"]))
        healthy = rows[(0.30, 0.03)]
        self.assertEqual(healthy["action"], "aid")
        self.assertEqual(healthy["form"], "form_6")
        self.assertLessEqual(healthy["flux"], 0.05)

    def test_a_collapse_does_not_propagate(self):
        collapse = self.result["collapse"]
        unaffected = collapse["unaffected"]["main_house"]
        self.assertTrue(unaffected["stocks_identical"])
        self.assertEqual(unaffected["h_before"], unaffected["h_after"])
        self.assertEqual(collapse["aid_towards_collapsed"], [])

    def test_the_mesh_survives_radio_loss(self):
        cut = self.result["radio_cut"]
        self.assertEqual(cut["poll_returned"], 0)
        self.assertFalse(cut["link_up"])
        self.assertTrue(cut["nodes_unchanged"])
        self.assertGreater(cut["stats"]["frames_dropped"], 0)


class HvacScenarioTests(unittest.TestCase):
    """Scenario 4: a harsh command has no expression, so there is no jump."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.result = load("hvac_thermal_guardrail").run()

    def test_no_plan_exceeds_the_tick_budget(self):
        budget = self.result["coupling_budget"]
        self.assertFalse(self.result["jump_is_expressible"])
        for plan in self.result["plans"]:
            self.assertLessEqual(plan["max_flux"], budget + 1e-9, plan["label"])

    def test_the_harsh_ask_and_the_staged_ask_are_the_same_profile(self):
        harsh, staged = self.result["plans"][0], self.result["plans"][1]
        self.assertEqual(harsh["flux"], staged["flux"])
        self.assertTrue(self.result["same_profile"])

    def test_a_binary_shutdown_moves_nothing(self):
        shutdown = [
            plan
            for plan in self.result["plans"]
            if plan["label"] == "binary_shutdown"
        ][0]
        self.assertEqual(max(shutdown["flux"]), 0.0)

    def test_comfort_never_drops_and_nothing_short_cycles(self):
        self.assertTrue(self.result["comfort_held"])
        self.assertTrue(self.result["no_short_cycle"])
        for plan in self.result["plans"]:
            self.assertGreaterEqual(
                plan["comfort_min"], self.result["comfort_floor"] - 1e-9
            )

    def test_something_is_certified_and_something_is_refused(self):
        self.assertTrue(self.result["certified"])
        refused = [
            plan["label"]
            for plan in self.result["plans"]
            if not (plan["safe"] and plan["monotone"])
        ]
        self.assertIn("staged_over_long_window", refused)


class RunnerAgreementTests(unittest.TestCase):
    """The runner a human uses and this suite must agree on every verdict."""

    def test_runner_passes_all_four(self):
        spec = importlib.util.spec_from_file_location(
            "run_all_scenarios", ROOT / "demo" / "smart_grid" / "run_all_scenarios.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name, runner, check in module.CASES:
            result = runner()
            passed, headline = check(result)
            self.assertTrue(passed, "%s failed in its own runner: %s" % (name, headline))


#: Facts the README quotes, each of which must appear in the scenario's own
#: output. Formatting may change; these strings may not.
README_FACTS = {
    "guard_100a_panel": (
        "80.00 A  (limit 80.0 A",
        "23.33 % J1772 duty",
        "0.667500",
        "116.75 A exceeds the 80.0 A continuous limit by 36.75 A",
    ),
    "allostatic_solar_island": (
        "dusk SOC must be 0.4541",
        "certified at dusk SOC : 0.6941",
        "gain vs reactive +0.209639",
    ),
    "multisuite_lora_mesh": (
        "bytes on the air       : 380",
        "stocks identical: True",
        "frames dropped : 2 of 4 sent",
    ),
    "hvac_thermal_guardrail": (
        "coupling budget : 0.050 per tick",
        "harsh command flux == staged ramp flux : True",
    ),
}


class ReadmeTruthTests(unittest.TestCase):
    """``demo/smart_grid/README.md`` quotes numbers; they must still be real."""

    def test_readme_facts_are_printed_by_the_scenarios(self):
        import contextlib
        import io

        missing = []
        for name, needles in README_FACTS.items():
            module = load(name)
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                module.main()
            produced = buffer.getvalue()
            for needle in needles:
                if needle not in produced:
                    missing.append("%s: %r" % (name, needle))
        self.assertEqual(missing, [], "README quotes numbers no scenario prints: %s" % missing)

    def test_readme_runner_table_matches(self):
        import contextlib
        import io

        spec = importlib.util.spec_from_file_location(
            "run_all_scenarios", ROOT / "demo" / "smart_grid" / "run_all_scenarios.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = module.main([])
        self.assertEqual(code, 0)
        self.assertIn("4/4 scenarios passed", buffer.getvalue())
        self.assertIn(
            "116.75 A peak -> 80.00 A certified, EV 14.00 A (duty 23.33 %)",
            buffer.getvalue(),
        )

class DashboardTests(unittest.TestCase):
    """The offline HTML page must be self-contained and reference real data.

    There is no JavaScript runtime on a bare checkout, so the page is checked
    statically: the embedded payload must parse, every ``DATA.<tab>`` path the
    script touches must exist in it, and every helper the renderers call must be
    defined. That catches the only realistic failure — a field renamed in a
    scenario but not in the page.
    """

    #: Property/method names that may follow a data path without being data.
    METHODS = {
        "map",
        "filter",
        "length",
        "join",
        "forEach",
        "concat",
        "reduce",
        "slice",
        "toFixed",
    }

    @classmethod
    def setUpClass(cls) -> None:
        import json
        import re

        spec = importlib.util.spec_from_file_location(
            "visualise", ROOT / "demo" / "smart_grid" / "visualise.py"
        )
        cls.visualise = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.visualise)
        cls.data = cls.visualise.collect()
        cls.html = cls.visualise.dashboard_page.build_html(cls.data)
        cls.json = json
        cls.re = re

    def test_payload_is_valid_json_with_every_scenario(self):
        match = self.re.search(
            r'<script id="payload" type="application/json">(.*?)</script>',
            self.html,
            self.re.S,
        )
        self.assertIsNotNone(match)
        payload = self.json.loads(match.group(1))
        self.assertEqual(sorted(payload), ["generated_by", "hvac", "mesh", "panel", "solar"])

    def test_page_is_self_contained(self):
        self.assertTrue(self.html.rstrip().endswith("</html>"))
        self.assertNotIn("http://", self.html.replace("http://www.w3.org", ""))
        self.assertNotIn("https://", self.html)
        self.assertEqual(self.html.count("<script"), self.html.count("</script>"))
        for element in ("id=\"play\"", "id=\"cursor\"", "id=\"tick\"", "tab-panel", "tab-solar",
                        "tab-mesh", "tab-hvac"):
            self.assertIn(element, self.html)

    def test_every_data_path_the_script_uses_exists(self):
        scripts = "\n".join(self.re.findall(r"<script>(.*?)</script>", self.html, self.re.S))
        missing = []
        # Each render function starts with ``const d = DATA.<tab>;``, so the
        # chunk after ``function render`` belongs to exactly one scenario.
        for chunk in scripts.split("function render")[1:]:
            found = self.re.search(r"DATA\.(panel|solar|mesh|hvac)", chunk)
            if not found:
                continue
            tab = found.group(1)
            for path in sorted(set(self.re.findall(r"\bd\.([A-Za-z0-9_\.]+)", chunk))):
                parts = [part for part in path.split(".") if part not in self.METHODS]
                cursor: Any = self.data[tab]
                for part in parts:
                    if isinstance(cursor, dict) and part in cursor:
                        cursor = cursor[part]
                    elif (
                        isinstance(cursor, list)
                        and part.isdigit()
                        and int(part) < len(cursor)
                    ):
                        cursor = cursor[int(part)]
                    else:
                        missing.append("%s.%s" % (tab, path))
                        break
        self.assertEqual(
            missing, [], "the page reads fields no scenario provides: %s" % missing
        )

    def test_every_helper_is_defined(self):
        for name in ("esc", "lineChart", "gauge", "bars", "card", "table", "badge",
                     "renderPanel", "renderSolar", "renderMesh", "renderHvac", "paint"):
            defined = self.re.search(
                r"function %s\b|const %s\s*=" % (name, name), self.html
            )
            self.assertIsNotNone(defined, "%s is called but never defined" % name)

    def test_the_page_quotes_the_measured_numbers(self):
        html = self.html
        for needle in ("116.75", "23.33", "0.694074", "380", "0.05"):
            self.assertIn(needle, html)

    def test_render_writes_a_file(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = self.visualise.render(Path(tmp) / "page.html")
            self.assertTrue(path.is_file())
            self.assertGreater(path.stat().st_size, 10000)


if __name__ == "__main__":
    unittest.main()
