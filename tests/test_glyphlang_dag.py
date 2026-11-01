"""Multi-branch DAG algebra: split/merge conservation and the compositional gate.

The interesting tests are not "does it run" but:

* a cycle is refused before any physics happens;
* a split and a merge conserve stock exactly across four ticks;
* the weakest link decides — one starved branch rejects the whole network even
  when every other branch ends safe;
* the planner's embedded JSON example is itself accepted by the engine.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend.glyphlang import llm_plan, store
from backend.glyphlang.cot import TARGET_H, plan_steps
from backend.glyphlang.dag import (
    BUILTIN_DAGS,
    COUPLING_BUDGET,
    DAGEdge,
    DAGNode,
    GlyphDAG,
    run_dag_trace,
    validate_dag,
)
from backend.glyphlang.radical_grammar import WAZN
from backend.server import app
from backend.settings import LLMSettings

BUILTIN = "watershed_split_merge"
STUDIO = Path(__file__).resolve().parent.parent / "frontend" / "studio"


def dag_plan_json(dag, node_ids=None, forms=None):
    """Render a schema-valid graph reply from the engine's own plan."""
    steps = plan_steps()
    node_ids = node_ids if node_ids is not None else [node.id for node in dag.nodes]
    forms = forms if forms is not None else {edge.id: edge.form for edge in dag.edges}
    return json.dumps(
        {
            "node_steps": {
                node_id: [
                    {
                        "form": step.form,
                        "name": step.name,
                        "slots": step.slots,
                        "draw": step.draw,
                    }
                    for step in steps
                ]
                for node_id in node_ids
            },
            "edge_forms": forms,
        }
    )


def two_node_dag():
    return GlyphDAG(
        key="probe",
        title="probe",
        nodes=[
            DAGNode(id="headwaters", preset="watershed"),
            DAGNode(id="agri_branch", preset="lab"),
        ],
        edges=[
            DAGEdge(
                id="split_agri",
                src_node="headwaters",
                dst_node="agri_branch",
                form="form_5",
                weight=0.5,
            )
        ],
    )


class DAGValidationTests(unittest.TestCase):
    def test_cycle_is_rejected(self):
        cyclic = GlyphDAG(
            key="loop",
            title="loop",
            nodes=[
                DAGNode(id="n_one", preset="lab"),
                DAGNode(id="n_two", preset="lab"),
                DAGNode(id="n_three", preset="lab"),
            ],
            edges=[
                DAGEdge(id="e1", src_node="n_one", dst_node="n_two", form="form_5"),
                DAGEdge(id="e2", src_node="n_two", dst_node="n_three", form="form_5"),
                DAGEdge(id="e3", src_node="n_three", dst_node="n_one", form="form_5"),
            ],
        )
        issues = validate_dag(cyclic)
        self.assertTrue(any("cycle" in issue for issue in issues), issues)

    def test_illegal_wazn_form_is_rejected_at_the_schema(self):
        with self.assertRaises(Exception):
            DAGEdge(id="e1", src_node="n_one", dst_node="n_two", form="form_9")

    def test_unknown_endpoint_is_reported(self):
        broken = GlyphDAG(
            key="dangling",
            title="dangling",
            nodes=[DAGNode(id="n_one", preset="lab"), DAGNode(id="n_two", preset="lab")],
            edges=[
                DAGEdge(id="e1", src_node="n_one", dst_node="ghost", form="form_5")
            ],
        )
        issues = validate_dag(broken)
        self.assertTrue(any("unknown dst_node" in issue for issue in issues), issues)

    def test_a_source_cannot_overdraw_its_budget(self):
        greedy = GlyphDAG(
            key="greedy",
            title="greedy",
            nodes=[
                DAGNode(id="n_one", preset="lab"),
                DAGNode(id="n_two", preset="lab"),
                DAGNode(id="n_three", preset="lab"),
            ],
            edges=[
                DAGEdge(id="e1", src_node="n_one", dst_node="n_two", form="form_5", weight=0.8),
                DAGEdge(id="e2", src_node="n_one", dst_node="n_three", form="form_5", weight=0.8),
            ],
        )
        issues = validate_dag(greedy)
        self.assertTrue(any("> 1.0" in issue for issue in issues), issues)

class BuiltinDAGTests(unittest.TestCase):
    def test_diamond_starts_unsafe_and_resolves(self):
        dag = BUILTIN_DAGS[BUILTIN]
        self.assertEqual(validate_dag(dag), [])
        trace = run_dag_trace(dag)
        self.assertLess(trace.h_series[0], -1.2)
        self.assertTrue(trace.monotone, trace.issues)
        self.assertTrue(trace.safe, trace.issues)
        self.assertGreaterEqual(trace.h_series[-1], TARGET_H)

    def test_split_and_merge_conserve_stock_exactly(self):
        trace = run_dag_trace(BUILTIN_DAGS[BUILTIN])
        drift = (trace.total_stock_end - trace.total_stock_start) - trace.created_total
        self.assertLessEqual(abs(drift), 1e-6)
        flows = [flow for frame in trace.frames for flow in frame.flows]
        self.assertTrue(any(f["edge"] == "split_agri" and f["moved"] > 0 for f in flows))
        self.assertTrue(any(f["edge"] == "merge_urban" and f["moved"] > 0 for f in flows))

    def test_a_tick_never_moves_more_than_the_budget_per_source(self):
        trace = run_dag_trace(BUILTIN_DAGS[BUILTIN])
        for frame in trace.frames[1:]:
            split = sum(f["moved"] for f in frame.flows if f["edge"].startswith("split_"))
            self.assertLessEqual(split, COUPLING_BUDGET + 1e-9)

    def test_pinch_closes_a_coupling(self):
        trace = run_dag_trace(BUILTIN_DAGS[BUILTIN], edge_forms={"split_agri": "form_8"})
        blocked = [
            flow
            for frame in trace.frames
            for flow in frame.flows
            if flow["edge"] == "split_agri"
        ]
        self.assertTrue(blocked)
        self.assertTrue(all(flow["blocked"] for flow in blocked))


class CompositionalGateTests(unittest.TestCase):
    def starved_dag(self):
        """Two healthy nodes and one starved branch that cannot be topped up."""
        return GlyphDAG(
            key="starved",
            title="starved",
            nodes=[
                DAGNode(id="source_node", preset="watershed"),
                DAGNode(id="healthy_node", preset="lab"),
                DAGNode(
                    id="starved_node",
                    preset="neighborhood",
                    override={
                        "A": {"stock": 0.05},
                        "M": {"stock": 0.05},
                        "B": {"stock": 0.05},
                    },
                ),
            ],
            edges=[
                DAGEdge(
                    id="e1", src_node="source_node", dst_node="healthy_node", form="form_5"
                ),
                DAGEdge(
                    id="e2", src_node="healthy_node", dst_node="starved_node", form="form_5"
                ),
            ],
        )

    def test_weakest_link_rejects_the_network(self):
        trace = run_dag_trace(self.starved_dag())
        final = trace.frames[-1]
        self.assertFalse(final.nodes["starved_node"]["safe"])
        self.assertAlmostEqual(
            final.h_dag, min(node["h"] for node in final.nodes.values()), places=9
        )
        self.assertLess(final.h_dag, TARGET_H)
        self.assertFalse(trace.safe)
        self.assertTrue(
            any("starved_node" in issue for issue in trace.issues)
            or trace.h_series[-1] < TARGET_H
        )

    def test_healthy_siblings_stay_safe(self):
        trace = run_dag_trace(self.starved_dag())
        self.assertTrue(trace.frames[-1].nodes["source_node"]["safe"])


class DAGPlannerTests(unittest.TestCase):
    def test_prompt_names_only_legal_forms(self):
        named = set(re.findall(r"form_\d+", llm_plan.DAG_SYSTEM_PROMPT))
        self.assertTrue(named)
        self.assertEqual(named - set(WAZN), set())

    def test_prompt_satisfies_the_json_mode_contract(self):
        self.assertIn("json", llm_plan.DAG_SYSTEM_PROMPT)
        start = llm_plan.DAG_SYSTEM_PROMPT.index('{"node_steps"')
        example = llm_plan.DAG_SYSTEM_PROMPT[start:].splitlines()[0].strip()
        plans, forms = llm_plan.parse_dag_plan(example, two_node_dag())
        self.assertEqual(sorted(plans), ["agri_branch", "headwaters"])
        self.assertEqual(forms, {"split_agri": "form_5"})

    def test_prompt_never_teaches_illegal_vocabulary(self):
        for token in ("Subject", "StockBucket", "stock_delta", "_pinch", "_vortex"):
            self.assertNotIn(token, llm_plan.DAG_SYSTEM_PROMPT)

    def test_missing_node_and_wrong_step_count_are_refused(self):
        dag = BUILTIN_DAGS[BUILTIN]
        with self.assertRaises(ValueError):
            llm_plan.parse_dag_plan(dag_plan_json(dag, node_ids=["headwaters"]), dag)
        body = json.loads(dag_plan_json(dag))
        body["node_steps"]["headwaters"] = body["node_steps"]["headwaters"][:3]
        with self.assertRaises(ValueError):
            llm_plan.parse_dag_plan(json.dumps(body), dag)

    def test_banned_numeric_field_is_refused(self):
        dag = BUILTIN_DAGS[BUILTIN]
        body = json.loads(dag_plan_json(dag))
        body["node_steps"]["headwaters"][3]["h"] = 0.9
        with self.assertRaises(ValueError):
            llm_plan.parse_dag_plan(json.dumps(body), dag)

    def test_graph_plans_get_a_larger_token_budget(self):
        # A four-node plan does not fit the single-triad budget; truncation shows
        # up as invalid JSON, not as a schema error.
        self.assertGreater(llm_plan.DAG_MAX_TOKENS, llm_plan.MAX_TOKENS)
        body = llm_plan.request_body(
            [], LLMSettings(api_key="k", model="deepseek-flash"),
            max_tokens=llm_plan.DAG_MAX_TOKENS,
        )
        self.assertEqual(body["max_tokens"], llm_plan.DAG_MAX_TOKENS)

class DAGRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_list_and_detail(self):
        rows = self.client.get("/api/glyph/dags").json()
        self.assertIn(BUILTIN, [row["key"] for row in rows["dags"]])
        detail = self.client.get("/api/glyph/dags/%s" % BUILTIN).json()
        self.assertEqual(detail["source"], "builtin")
        self.assertEqual(detail["summary"]["validation"], [])

    def test_deterministic_trace_route(self):
        body = self.client.post(
            "/api/glyph/dags/trace", json={"key": BUILTIN}
        ).json()
        self.assertTrue(body["trace"]["safe"], body["trace"]["issues"])
        self.assertEqual(body["plan"]["source"], "deterministic")
        self.assertGreaterEqual(body["trace"]["h_dag"], TARGET_H)
        self.assertEqual(len(body["trace"]["frames"]), 5)

    def test_llm_trace_reports_source_attempts_and_provenance(self):
        dag = BUILTIN_DAGS[BUILTIN]
        payload = dag_plan_json(dag)

        async def fake_chat(messages, cfg_, client=None, max_tokens=None):
            self.assertEqual(max_tokens, llm_plan.DAG_MAX_TOKENS)
            return payload, "weighed both branches"

        cfg = LLMSettings(api_key="test-key", model="deepseek-flash")
        with mock.patch.object(llm_plan, "default_settings", cfg), mock.patch.object(
            llm_plan, "_chat", fake_chat
        ):
            body = self.client.post(
                "/api/glyph/dags/trace", json={"key": BUILTIN, "use_llm": True}
            ).json()
        self.assertEqual(body["plan"]["source"], "llm")
        self.assertEqual(body["plan"]["attempts"], 1)
        self.assertEqual(
            body["plan"]["provenance"]["reasoning_chars"],
            len("weighed both branches"),
        )
        self.assertTrue(body["trace"]["safe"], body["trace"]["issues"])

    def test_user_dag_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"URP_PRESET_DIR": tmp}):
                spec = BUILTIN_DAGS[BUILTIN].model_dump(mode="json")
                spec["key"] = "user_diamond"
                spec["title"] = "user diamond"
                created = self.client.post("/api/glyph/dags", json=spec)
                self.assertEqual(created.status_code, 201, created.text)
                listed = self.client.get("/api/glyph/dags").json()
                self.assertIn("user_diamond", [row["key"] for row in listed["dags"]])
                trace = self.client.post(
                    "/api/glyph/dags/trace", json={"key": "user_diamond"}
                )
                self.assertEqual(trace.status_code, 200, trace.text)
                self.assertEqual(
                    self.client.delete("/api/glyph/dags/user_diamond").status_code, 200
                )
                self.assertEqual(
                    self.client.delete("/api/glyph/dags/user_diamond").status_code, 404
                )

    def test_builtin_cannot_be_deleted_or_overwritten(self):
        self.assertEqual(
            self.client.delete("/api/glyph/dags/%s" % BUILTIN).status_code, 403
        )
        spec = BUILTIN_DAGS[BUILTIN].model_dump(mode="json")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"URP_PRESET_DIR": tmp}):
                response = self.client.post("/api/glyph/dags", json=spec)
        self.assertEqual(response.status_code, 422)
        self.assertIn("built-in", response.json()["detail"])

    def test_cycle_is_refused_by_the_api(self):
        cyclic = {
            "key": "loop_dag",
            "title": "loop",
            "nodes": [
                {"id": "n_one", "preset": "lab"},
                {"id": "n_two", "preset": "lab"},
            ],
            "edges": [
                {"id": "e1", "src_node": "n_one", "dst_node": "n_two", "form": "form_5"},
                {"id": "e2", "src_node": "n_two", "dst_node": "n_one", "form": "form_5"},
            ],
        }
        response = self.client.post("/api/glyph/dags", json=cyclic)
        self.assertEqual(response.status_code, 422)
        self.assertTrue(any("cycle" in str(issue) for issue in response.json()["detail"]))

    def test_unknown_dag_is_404(self):
        self.assertEqual(self.client.get("/api/glyph/dags/nope").status_code, 404)


class GraphCanvasTests(unittest.TestCase):
    """The camera and graph canvas, without adding a single runtime text call."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)

    def test_engine_has_a_world_camera_and_graph_view(self):
        source = (STUDIO / "engine.js").read_text()
        for needle in (
            "function setCamera(",
            "function fitWorld(",
            "function zoomAt(",
            "function setDag(",
            "function setDagIssues(",
            "function drawDagWorld(",
            "function nodeAt(",
            "overridden",
            "1.2 + 3.4 * weight",
            "camera.scale",
        ):
            self.assertIn(needle, source)
        # The mute invariant: two rasterisation/gate call sites, nothing new.
        self.assertEqual(source.count("fillText"), 2)

    def test_graph_view_is_wired_to_url_and_panel(self):
        script = (STUDIO / "studio.js").read_text()
        for needle in (
            'params.get("dag")',
            'params.set("dag"',
            "function bindDag(",
            "/api/glyph/dags/trace",
            "Engine.setDag(",
            "Engine.fitWorld(",
            "Engine.setDagIssues(",
            "function openNode(",
            "function setNodeOverride(",
            'data-node-id',
            '"dblclick"',
        ):
            self.assertIn(needle, script)
        html = (STUDIO / "index.html").read_text()
        for needle in (
            'id="dag-builder"',
            'id="dag-select"',
            'id="btn-dag-node"',
            'id="btn-dag-edge"',
            'id="btn-dag-run"',
            'id="btn-dag-llm"',
        ):
            self.assertIn(needle, html)

    def test_lod_follows_the_camera(self):
        source = (STUDIO / "engine.js").read_text()
        for needle in (
            "function smoothstep(",
            "function lodWeights(",
            "function lodFromScale(",
            "function lodOf(",
            "state.alpha = lodWeights(factor);",
            "holon.micro",
        ):
            self.assertIn(needle, source)
        # Layers cross-fade: a boolean threshold would make alpha.root a step
        # function.  The old constants are gone on purpose.
        self.assertNotIn("const LOD_RING", source)
        script = (STUDIO / "studio.js").read_text()
        self.assertIn("Engine.lodOf().organs", script)
        self.assertIn("Engine.zoomAt(", script)

    def test_macro_frame_budget_is_declared_separately(self):
        from backend.glyphlang import routes

        self.assertEqual(routes.FRAME_BUDGET_MS, 6.0)
        self.assertEqual(routes.FRAME_BUDGET_MACRO_MS, 12.0)
        body = self.client.get("/api/glyph/selftest-report").json()
        self.assertEqual(body["macro_budget_ms"], 12.0)

    def test_node_override_round_trips_through_save_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"URP_PRESET_DIR": tmp}):
                spec = BUILTIN_DAGS[BUILTIN].model_dump(mode="json")
                spec["key"] = "override_graph"
                target_node = spec["nodes"][1]
                target_node["override"] = {
                    "A": {"crown": "iso_lock", "stock": 0.9},
                    "B": {"affect": "calm"},
                }
                created = self.client.post("/api/glyph/dags", json=spec)
                self.assertEqual(created.status_code, 201, created.text)

                detail = self.client.get("/api/glyph/dags/override_graph").json()
                stored = next(
                    node for node in detail["dag"]["nodes"] if node["id"] == target_node["id"]
                )
                self.assertEqual(stored["override"]["A"]["crown"], "iso_lock")
                self.assertAlmostEqual(stored["override"]["A"]["stock"], 0.9, places=6)

                node = self.client.get(
                    "/api/glyph/dags/override_graph/nodes/%s" % target_node["id"]
                ).json()
                self.assertEqual(node["triad"]["holons"]["A"]["crown"], "iso_lock")
                self.assertEqual(node["triad"]["holons"]["B"]["affect"], "calm")
                self.assertAlmostEqual(node["triad"]["holons"]["A"]["stock"], 0.9, places=6)
                self.assertEqual(node["overridden"]["A"], ["crown", "stock"])
                self.assertEqual(node["overridden"]["M"], [])

    def test_node_endpoint_refuses_unknown_node(self):
        self.assertEqual(
            self.client.get("/api/glyph/dags/%s/nodes/ghost" % BUILTIN).status_code, 404
        )

    def test_invalid_override_is_refused_by_the_graph_validator(self):
        spec = BUILTIN_DAGS[BUILTIN].model_dump(mode="json")
        spec["key"] = "bad_override"
        spec["nodes"][0]["override"] = {"A": {"crown": "not_a_glyph"}}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"URP_PRESET_DIR": tmp}):
                response = self.client.post("/api/glyph/dags", json=spec)
        self.assertEqual(response.status_code, 422)
        self.assertTrue(
            any("not_a_glyph" in str(issue) for issue in response.json()["detail"])
            or "node" in str(response.json()["detail"])
        )

    def test_override_changes_a_node_score_and_its_barrier(self):
        base = self.client.get(
            "/api/glyph/dags/%s/nodes/agri_branch" % BUILTIN
        ).json()
        spec = BUILTIN_DAGS[BUILTIN].model_dump(mode="json")
        spec["key"] = "override_scores"
        for node in spec["nodes"]:
            if node["id"] == "agri_branch":
                node["override"] = {"A": {"crown": "iso_lock", "affect": "inspired"}}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"URP_PRESET_DIR": tmp}):
                self.client.post("/api/glyph/dags", json=spec)
                boosted = self.client.get(
                    "/api/glyph/dags/%s/nodes/agri_branch" % spec["key"]
                ).json()
        self.assertGreater(boosted["physics"]["cbf_hx"], base["physics"]["cbf_hx"])


if __name__ == "__main__":
    unittest.main()

