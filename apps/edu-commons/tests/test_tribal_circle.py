"""Three-organism cybernetic tribal circle: shared world, isolated minds.

Covers:
1. Isolated per-organism KIPU/JEPA/archives plus mutual peer-decree observation.
2. Glyphlang barrier rules, thermal CBF, Fallow zero-LLM invariant, legacy map.
3. Kula conservation and anti-hoarding demurrage.
4. Kuramoto over-synchronization -> Seat-6 negative-coupling audit preemption.
5. Broker rotation, divergent dream consolidation, prior injection, determinism.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.glyph_bus import (  # noqa: E402
    GLYPH_OPCODES,
    GLYPH_SCOPES,
    GLYPH_TO_LEGACY_ACTION,
    LEGACY_ACTION_TO_GLYPH,
    GlyphBus,
    GlyphDecree,
    glyph_for_legacy_action,
    verify_glyph_decree,
)
from edu_commons.game_gateway import (  # noqa: E402
    DIRECTOR_ACTIONS,
    MAX_DIRECTOR_TOKENS,
)
from edu_commons.manifest_schema import (  # noqa: E402
    DEFAULT_MANIFEST_PATH,
    load_manifest,
)
from edu_commons.server_mount import create_app  # noqa: E402
from edu_commons.sim_archive import SimArchive  # noqa: E402
from edu_commons.tribal_circle import (  # noqa: E402
    BROKER_ROTATION,
    ORGANISM_ROSTER,
    SOFT_CAP,
    TOTAL_KULA,
    KulaLedger,
    TribalCircle,
    organism_save_dir,
)
from edu_sdk import GameBridge  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


class FakeWorker:
    def __init__(self, content: str | None = None, error: Exception | None = None):
        self.content = content
        self.error = error
        self.calls: list[tuple[list, int]] = []

    def complete(self, messages, *, max_tokens: int = MAX_DIRECTOR_TOKENS):
        self.calls.append(([dict(message) for message in messages], max_tokens))
        if self.error is not None:
            raise self.error
        return self.content or "", "fake-tribe-worker"


class ScriptedTransport:
    """Deterministic fake OpenAI-chat transport; one call per broker turn."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, url, payload, timeout_s):
        self.calls.append(dict(payload))
        if url.endswith("/api/game/event"):
            return {"ok": True, "kipu": {"heat": 0.5, "reserves": 0.5}}
        return {
            "choices": [{"message": {"content": self.reply_for(payload)}}],
            "model": "tribe-fake",
        }

    @staticmethod
    def reply_for(payload) -> str:
        messages = payload.get("messages") if isinstance(payload, dict) else None
        text = "\n".join(
            str(message.get("content", ""))
            for message in (messages or [])
            if isinstance(message, dict)
        )
        if "You are tide_weaver" in text:
            action = "FISH_DROP"
        elif "You are seat6_trickster" in text:
            action = "TRICKSTER_BUMP"
        else:
            action = "TAILWIND"
        return json.dumps(
            {
                "action": action,
                "mood": "steady",
                "belief_update": "hold steady and keep observing",
                "expected_delta": {
                    "cadence": "up",
                    "speed": "up",
                    "wobble": "down",
                },
                "line": "Spin steady.",
            }
        )


def _prompt_text(payload: dict) -> str:
    messages = payload.get("messages") if isinstance(payload, dict) else None
    return "\n".join(
        str(message.get("content", ""))
        for message in (messages or [])
        if isinstance(message, dict)
    )


class TribalIsolationTests(unittest.TestCase):
    def test_three_organisms_have_isolated_kipu_jepa_archives_and_share_glyph_bus(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transport = ScriptedTransport()
            app = create_app(
                manifest=load_manifest(),
                archive=SimArchive(root / "sim_archive.jsonl"),
                transport=transport,
            )
            client = TestClient(app)
            client.post("/api/tribe/reset?student_id=demo")
            contexts = [
                {"speed": 5.0, "cadence": 1.2, "wobble": 0.05},
                {"speed": 3.5, "cadence": 0.8, "wobble": 0.35},
                {"speed": 6.0, "cadence": 1.5, "wobble": 0.15},
                {"speed": 4.0, "cadence": 1.0, "wobble": 0.30},
                {"speed": 5.5, "cadence": 1.3, "wobble": 0.10},
            ]
            snapshots = []
            for context in contexts:
                response = client.post(
                    "/api/tribe/step",
                    json={
                        "student_id": "demo",
                        "player_action": "cruising_steady",
                        "context": context,
                    },
                )
                self.assertEqual(response.status_code, 200, response.text)
                snapshots.append(response.json())

            # 1. Separate per-organism archives exist with equal turn counts.
            archives = {}
            for organism_id in ORGANISM_ROSTER:
                path = (
                    organism_save_dir(root, "demo", organism_id)
                    / "sim_archive.jsonl"
                )
                self.assertTrue(path.is_file(), "missing archive for %s" % organism_id)
                records = SimArchive(path).read_all()
                self.assertEqual(len(records), len(contexts))
                self.assertTrue(all(r["kind"] == "game.self_turn" for r in records))
                self.assertTrue(all(r["organism_id"] == organism_id for r in records))
                self.assertTrue(any(r["was_broker"] for r in records))
                archives[organism_id] = records

            # 2. KIPU states and surprise trajectories genuinely diverge.
            kipu_sets = {}
            for organism_id in ORGANISM_ROSTER:
                latest = snapshots[-1]["organisms"][organism_id]["kipu"]
                kipu_sets[organism_id] = (
                    latest["heat"],
                    latest["reserves"],
                    latest["posture"],
                )
            self.assertEqual(len(set(kipu_sets.values())), 3, kipu_sets)
            trajectories = {}
            for organism_id in ORGANISM_ROSTER:
                trajectories[organism_id] = tuple(
                    snapshot["organisms"][organism_id]["surprise_l2"]
                    for snapshot in snapshots
                )
            self.assertGreaterEqual(
                len(set(trajectories.values())), 2, trajectories
            )
            self.assertTrue(
                any(value > 0.0 for value in trajectories[ORGANISM_ROSTER[0]])
            )

            # 3. Shared Glyphlang bus: peer decrees reach every self_node.
            latest_state = client.get(
                "/api/tribe/state", params={"student_id": "demo"}
            ).json()
            self.assertEqual(latest_state["kula"]["total"], TOTAL_KULA)
            for organism_id in ORGANISM_ROSTER:
                organism = latest_state["organisms"][organism_id]
                peer = organism["self_node"].get("peer_decree")
                self.assertIsNotNone(peer, "no peer decree for %s" % organism_id)
                self.assertIn(peer["glyph"], GLYPH_OPCODES)
                self.assertNotEqual(peer["issuer"], organism_id)
                self.assertIn("peer_decree", organism)
            self.assertTrue(
                any(
                    record["peer_decree"] is not None
                    for records in archives.values()
                    for record in records
                )
            )
            self.assertEqual(len(transport.calls), len(contexts))
            for snapshot in snapshots:
                self.assertEqual(snapshot["kula"]["total"], TOTAL_KULA)
                self.assertLessEqual(len(snapshot["recent_decrees"]), 8)


class TribalGlyphBarrierTests(unittest.TestCase):
    def test_glyph_decree_verification_barriers_and_legacy_action_mapping(self):
        self.assertEqual(set(GLYPH_TO_LEGACY_ACTION), set(GLYPH_OPCODES))
        self.assertTrue(
            all(value in DIRECTOR_ACTIONS for value in GLYPH_TO_LEGACY_ACTION.values())
        )
        self.assertTrue(
            all(scope.startswith("world.") for scope in GLYPH_SCOPES.values())
        )
        self.assertEqual(set(LEGACY_ACTION_TO_GLYPH), set(DIRECTOR_ACTIONS))
        self.assertTrue(
            all(value in GLYPH_OPCODES for value in LEGACY_ACTION_TO_GLYPH.values())
        )
        for organism_id in ORGANISM_ROSTER:
            for action in DIRECTOR_ACTIONS:
                glyph = glyph_for_legacy_action(action, organism_id=organism_id)
                self.assertIn(glyph, GLYPH_OPCODES)
                self.assertIn(GLYPH_TO_LEGACY_ACTION[glyph], DIRECTOR_ACTIONS)

        healthy = {
            "fallow_locked": False,
            "heat": 0.4,
            "posture": "NOMINAL",
            "reserves": 0.6,
        }

        def make(**overrides):
            data = {
                "seq": 0,
                "glyph": "FLOW_TAILWIND",
                "issuer": "harbor_keeper",
                "target": "player",
                "scope": "world.wind",
                "params": {"coupling": 0.25, "kula_delta": 0.0, "intensity": 0.5},
                "shamanic_role": "STEWARD",
                "cbf_proof": "PASS",
                "cbf_reason": "",
                "legacy_action": "",
            }
            data.update(overrides)
            return GlyphDecree(**data)

        valid = verify_glyph_decree(make(), healthy, 3.0)
        self.assertEqual(valid.cbf_proof, "PASS")
        self.assertEqual(valid.glyph, "FLOW_TAILWIND")
        self.assertEqual(valid.legacy_action, "TAILWIND")
        self.assertEqual(valid.scope, "world.wind")

        unknown = verify_glyph_decree(make(glyph="DROP_TABLE"), healthy, 3.0)
        self.assertEqual(unknown.cbf_proof, "REJECTED")
        self.assertEqual(unknown.glyph, "PACE_CHEER")
        self.assertEqual(unknown.legacy_action, "CHEER")

        clamped = verify_glyph_decree(
            make(params={"coupling": 9.0, "kula_delta": 0.0, "intensity": -2.0}),
            healthy,
            3.0,
        )
        self.assertEqual(clamped.cbf_proof, "CLAMPED")
        self.assertEqual(clamped.params["coupling"], 0.75)
        self.assertEqual(clamped.params["intensity"], 0.0)

        overdraft = verify_glyph_decree(
            make(
                glyph="KULA_OFFER",
                scope="world.kula",
                params={"coupling": 0.1, "kula_delta": 5.0, "intensity": 0.5},
            ),
            healthy,
            1.0,
        )
        self.assertEqual(overdraft.cbf_proof, "CLAMPED")
        self.assertEqual(overdraft.params["kula_delta"], 1.0)
        self.assertEqual(overdraft.cbf_reason, "kula_overdraft_prevented")

        negative = verify_glyph_decree(
            make(
                glyph="KULA_CIRCULATE",
                params={"coupling": 0.1, "kula_delta": -1.0, "intensity": 0.5},
            ),
            healthy,
            3.0,
        )
        # Negative transfers clamp to 0.0, never a payout, and conserve Kula.
        self.assertEqual(negative.params["kula_delta"], 0.0)
        self.assertEqual(negative.cbf_proof, "CLAMPED")
        self.assertEqual(negative.cbf_reason, "kula_negative_clamped")
        tiny_negative = verify_glyph_decree(
            make(
                glyph="KULA_OFFER",
                scope="world.kula",
                params={"coupling": 0.1, "kula_delta": -0.5, "intensity": 0.5},
            ),
            healthy,
            3.0,
        )
        self.assertEqual(tiny_negative.params["kula_delta"], 0.0)
        self.assertEqual(tiny_negative.cbf_proof, "CLAMPED")
        self.assertEqual(tiny_negative.cbf_reason, "kula_negative_clamped")
        clamp_ledger = KulaLedger()
        self.assertEqual(
            clamp_ledger.transfer("harbor_keeper", "player", -0.5), 0.0
        )
        self.assertEqual(clamp_ledger.total(), TOTAL_KULA)
        self.assertEqual(clamp_ledger.transfer("player", "player", 0.0), 0.0)
        self.assertEqual(clamp_ledger.total(), TOTAL_KULA)

        hot = verify_glyph_decree(
            make(),
            {"fallow_locked": False, "heat": 0.8, "posture": "NOMINAL", "reserves": 0.5},
            3.0,
        )
        self.assertEqual(hot.glyph, "CROSSWIND_GUST")
        self.assertEqual(hot.legacy_action, "GUST")
        self.assertEqual(hot.cbf_proof, "CLAMPED")
        self.assertEqual(hot.cbf_reason, "thermal_cbf_blocked_tailwind")

        fallow = verify_glyph_decree(
            make(),
            {"fallow_locked": True, "heat": 0.2, "posture": "FALLOW_LOCK", "reserves": 0.2},
            3.0,
        )
        self.assertEqual(fallow.glyph, "FALLOW_HUSH")
        self.assertEqual(fallow.scope, "world.hush")
        self.assertEqual(fallow.shamanic_role, "FALLOW_GUARD")
        self.assertEqual(
            dict(fallow.params),
            {"coupling": 0.0, "kula_delta": 0.0, "intensity": 0.3},
        )
        self.assertEqual(fallow.cbf_proof, "CLAMPED")
        self.assertEqual(fallow.cbf_reason, "fallow_locked forces FALLOW_HUSH")
        self.assertEqual(fallow.legacy_action, "FALLOW_BREEZE")

        bus = GlyphBus()
        for index in range(10):
            published = bus.publish(valid)
            self.assertEqual(published.seq, index + 1)
        recent = bus.recent(8)
        self.assertEqual(len(recent), 8)
        self.assertEqual([decree.seq for decree in recent], list(range(3, 11)))
        self.assertIsNone(bus.last_peer_decree("harbor_keeper"))
        bus.publish(
            make(
                glyph="TIDE_DROP",
                issuer="tide_weaver",
                scope="world.kula",
                shamanic_role="BROKER",
            )
        )
        peer = bus.last_peer_decree("harbor_keeper")
        self.assertIsNotNone(peer)
        self.assertEqual(peer.issuer, "tide_weaver")
        bus.reset()
        self.assertEqual(bus.recent(), [])

        # Fallow zero-LLM invariant (context flag and reducer posture).
        with tempfile.TemporaryDirectory() as tmp:
            circle = TribalCircle(student_id="demo", saves_dir=tmp)
            worker = FakeWorker(json.dumps({"action": "TAILWIND", "line": "nope"}))
            snapshot = circle.step(
                context={
                    "fallow_locked": True,
                    "speed": 4.0,
                    "cadence": 1.0,
                    "wobble": 0.1,
                },
                player_action="cruise",
                llm_worker=worker,
                saves_dir=tmp,
                student_id="demo",
            )
            self.assertEqual(worker.calls, [], "fallow must never ask the LLM")
            self.assertEqual(snapshot["decree"]["glyph"], "FALLOW_HUSH")
            self.assertEqual(snapshot["decree"]["legacy_action"], "FALLOW_BREEZE")
            self.assertEqual(snapshot["decree"]["cbf_proof"], "CLAMPED")
            self.assertEqual(snapshot["decree"]["params"]["kula_delta"], 0.0)
            self.assertEqual(snapshot["decree"]["shamanic_role"], "FALLOW_GUARD")

            circle2 = TribalCircle(student_id="demo2", saves_dir=tmp)
            for organism in circle2.organisms.values():
                for _ in range(6):
                    organism.kipu_state.apply(
                        {"kind": "tinker_step", "magnitude": 1.0}
                    )
                self.assertTrue(organism.fallow_locked)
            worker2 = FakeWorker(json.dumps({"action": "CHEER", "line": "nope"}))
            snapshot2 = circle2.step(
                context={"speed": 4.0, "cadence": 1.0, "wobble": 0.1},
                player_action="cruise",
                llm_worker=worker2,
                saves_dir=tmp,
                student_id="demo2",
            )
            self.assertEqual(worker2.calls, [])
            self.assertEqual(snapshot2["decree"]["glyph"], "FALLOW_HUSH")
            self.assertEqual(snapshot2["decree"]["params"]["kula_delta"], 0.0)


class TribalKulaTests(unittest.TestCase):
    def test_kula_conservation_and_demurrage_prevents_hoarding(self):
        ledger = KulaLedger()
        self.assertEqual(ledger.total(), TOTAL_KULA)
        self.assertAlmostEqual(ledger.hoard_share()[1], 0.25, places=4)
        self.assertEqual(ledger.transfer("player", "harbor_keeper", 3.0), 3.0)
        self.assertEqual(ledger.balances["player"], 0.0)
        self.assertEqual(ledger.balances["harbor_keeper"], 6.0)
        self.assertEqual(ledger.total(), TOTAL_KULA)
        self.assertGreater(ledger.balances["harbor_keeper"], SOFT_CAP)

        share_before = ledger.hoard_share()[1]
        events = ledger.apply_demurrage()
        self.assertTrue(events)
        self.assertEqual(events[0]["from"], "harbor_keeper")
        self.assertEqual(events[0]["to"], "world_commons")
        self.assertLess(ledger.balances["harbor_keeper"], 6.0)
        self.assertLess(ledger.hoard_share()[1], share_before)
        self.assertEqual(ledger.total(), TOTAL_KULA)

        # Overdraft clamps to sender's balance; self/negative transfers are 0.
        self.assertEqual(ledger.transfer("tide_weaver", "player", 99.0), 3.0)
        self.assertEqual(ledger.total(), TOTAL_KULA)
        self.assertEqual(ledger.transfer("player", "player", 1.0), 0.0)
        self.assertEqual(ledger.transfer("harbor_keeper", "player", -2.0), 0.0)
        self.assertEqual(ledger.total(), TOTAL_KULA)

        # Full circle: gifts + repeated ticks conserve Kula and drain the hoard.
        with tempfile.TemporaryDirectory() as tmp:
            circle = TribalCircle(student_id="demo", saves_dir=tmp)
            worker = FakeWorker(
                json.dumps(
                    {
                        "action": "TAILWIND",
                        "mood": "steady",
                        "belief_update": "hold steady",
                        "expected_delta": {"speed": "up"},
                        "line": "Spin.",
                    }
                )
            )
            snapshot = circle.step(
                context={"speed": 5.0, "cadence": 1.2, "wobble": 0.05},
                player_action="cruise",
                llm_worker=worker,
                saves_dir=tmp,
                student_id="demo",
                kula_gift_to="harbor_keeper",
                kula_gift_amount=3.0,
            )
            self.assertEqual(snapshot["kula"]["total"], TOTAL_KULA)
            self.assertTrue(snapshot["kula"]["demurrage_events"])
            harbor_balances = [snapshot["kula"]["balances"]["harbor_keeper"]]
            shares = [snapshot["kula"]["hoard_share"]["share"]]
            for _ in range(3):
                snapshot = circle.step(
                    context={"speed": 5.0, "cadence": 1.2, "wobble": 0.05},
                    player_action="cruise",
                    llm_worker=worker,
                    saves_dir=tmp,
                    student_id="demo",
                )
                self.assertEqual(snapshot["kula"]["total"], TOTAL_KULA)
                self.assertAlmostEqual(
                    sum(snapshot["kula"]["balances"].values()),
                    TOTAL_KULA,
                    places=4,
                )
                harbor_balances.append(
                    snapshot["kula"]["balances"]["harbor_keeper"]
                )
                shares.append(snapshot["kula"]["hoard_share"]["share"])
            self.assertGreater(harbor_balances[0], SOFT_CAP)
            self.assertLess(harbor_balances[-1], harbor_balances[0])
            self.assertLess(shares[-1], shares[0])
            self.assertTrue(
                all(value >= 0.0 for value in snapshot["kula"]["balances"].values())
            )


class TribalKuramotoTests(unittest.TestCase):
    def test_kuramoto_over_sync_triggers_seat6_negative_coupling_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            clustered = {organism_id: 0.05 for organism_id in ORGANISM_ROSTER}
            circle = TribalCircle(
                student_id="demo",
                saves_dir=tmp,
                initial_phases=clustered,
                player_phase=0.05,
            )
            self.assertGreaterEqual(circle.order_param_R, 0.90)
            worker = FakeWorker(
                json.dumps(
                    {
                        "action": "GUST",
                        "mood": "wary",
                        "belief_update": "ease off to break the lock",
                        "expected_delta": {"speed": "down", "wobble": "up"},
                        "line": "Break the lock.",
                    }
                )
            )
            orders = []
            for _ in range(5):
                snapshot = circle.step(
                    context={"speed": 5.0, "cadence": 1.0, "wobble": 0.1},
                    player_action="rest",
                    llm_worker=worker,
                    saves_dir=tmp,
                    student_id="demo",
                )
                orders.append(snapshot["order_param_R"])
                self.assertTrue(snapshot["seat6_audit_active"])
                self.assertTrue(snapshot["preempted_by_seat6"])
                self.assertEqual(snapshot["active_broker"], "seat6_trickster")
                decree = snapshot["decree"]
                self.assertEqual(decree["glyph"], "SEAT6_DAMP")
                self.assertEqual(decree["params"]["coupling"], -0.65)
                self.assertEqual(decree["legacy_action"], "TRICKSTER_BUMP")
                self.assertEqual(decree["scope"], "world.phase")
            self.assertLess(orders[0], 1.0)
            for earlier, later in zip(orders, orders[1:]):
                self.assertLess(later, earlier, orders)
            self.assertEqual(len(worker.calls), 5, "one LLM call per step")


class TribalDreamTests(unittest.TestCase):
    CONTEXTS = [
        {"speed": 4.5, "cadence": 1.1, "wobble": 0.05, "heat": 0.35, "reserves": 0.65},
        {"speed": 5.5, "cadence": 1.4, "wobble": 0.10, "heat": 0.40, "reserves": 0.60},
        {"speed": 3.5, "cadence": 0.8, "wobble": 0.35, "heat": 0.45, "reserves": 0.55},
        {"speed": 6.0, "cadence": 1.5, "wobble": 0.15, "heat": 0.40, "reserves": 0.60},
        {"speed": 4.0, "cadence": 1.0, "wobble": 0.30, "heat": 0.45, "reserves": 0.55},
        {"speed": 5.2, "cadence": 1.3, "wobble": 0.20, "heat": 0.50, "reserves": 0.50},
    ]

    def _run_session(self, root: Path) -> dict:
        manifest = load_manifest()
        transport = ScriptedTransport()
        app = create_app(
            manifest=manifest,
            archive=SimArchive(root / "sim_archive.jsonl"),
            transport=transport,
        )
        client = TestClient(app)
        client.post("/api/tribe/reset?student_id=demo")

        def post_step(context):
            return client.post(
                "/api/tribe/step",
                json={
                    "student_id": "demo",
                    "player_action": "cruising_steady",
                    "context": context,
                },
            )

        brokers = []
        for context in self.CONTEXTS:
            before = len(transport.calls)
            response = post_step(context)
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            self.assertEqual(
                len(transport.calls) - before,
                1,
                "exactly one cortical LLM call per tribal turn",
            )
            self.assertEqual(snapshot["kula"]["total"], TOTAL_KULA)
            self.assertFalse(snapshot["seat6_audit_active"])
            brokers.append(snapshot["active_broker"])
        self.assertEqual(brokers, list(BROKER_ROTATION) * 2)

        response = client.post("/api/tribe/dream", json={"student_id": "demo"})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        chronicle_path = Path(report["chronicle_path"])
        self.assertTrue(chronicle_path.is_file())
        chronicle = chronicle_path.read_text(encoding="utf-8")
        for organism_id in ORGANISM_ROSTER:
            self.assertIn(organism_id, chronicle)
        self.assertNotIn("timestamp", chronicle.lower())
        self.assertEqual(report["auto_merge"], False)

        priors_by_org = {}
        files = {}
        for organism_id in ORGANISM_ROSTER:
            organism_report = report["organisms"][organism_id]
            journal_path = Path(organism_report["paths"]["journal"])
            priors_path = Path(organism_report["paths"]["priors"])
            self.assertTrue(journal_path.is_file())
            self.assertTrue(priors_path.is_file())
            self.assertEqual(journal_path.name, "MY_FIELD_JOURNAL.md")
            self.assertEqual(priors_path.name, "organism_priors.json")
            priors_doc = json.loads(priors_path.read_text(encoding="utf-8"))
            self.assertIs(priors_doc["auto_merge"], False)
            self.assertEqual(
                priors_doc["learned_priors"],
                organism_report["learned_priors"],
            )
            self.assertTrue(organism_report["learned_priors"])
            priors_by_org[organism_id] = list(organism_report["learned_priors"])
            files[organism_id] = {
                "journal": journal_path.read_bytes(),
                "priors": priors_path.read_bytes(),
                "archive": (
                    organism_save_dir(root, "demo", organism_id)
                    / "sim_archive.jsonl"
                ).read_bytes(),
            }
            records = SimArchive(
                organism_save_dir(root, "demo", organism_id) / "sim_archive.jsonl"
            ).read_all()
            self.assertEqual(len(records), len(self.CONTEXTS))

        # Each organism's isolated priors are injected only into its own prompt.
        for expected_broker in BROKER_ROTATION:
            response = post_step(self.CONTEXTS[0])
            self.assertEqual(response.status_code, 200, response.text)
            snapshot = response.json()
            self.assertEqual(snapshot["active_broker"], expected_broker)
            prompt = _prompt_text(transport.calls[-1])
            self.assertIn("You are %s" % expected_broker, prompt)
            self.assertTrue(
                any(
                    prior in prompt
                    for prior in priors_by_org[expected_broker]
                ),
                "learned priors for %s missing from prompt" % expected_broker,
            )

        state = client.get(
            "/api/tribe/state", params={"student_id": "demo"}
        ).json()
        for organism_id in ORGANISM_ROSTER:
            self.assertIn(
                state["organisms"][organism_id]["learned_priors"][0],
                priors_by_org[organism_id],
            )
            self.assertTrue(state["organisms"][organism_id]["active_belief"])
            self.assertIn("kipu", state["organisms"][organism_id])
            self.assertIn("jepa", state["organisms"][organism_id])

        journal_blobs = {files[o]["journal"] for o in ORGANISM_ROSTER}
        self.assertEqual(len(journal_blobs), 3, "journals must be divergent")
        return {
            "archives": [files[o]["archive"] for o in ORGANISM_ROSTER],
            "priors": [files[o]["priors"] for o in ORGANISM_ROSTER],
            "journals": [files[o]["journal"] for o in ORGANISM_ROSTER],
            "chronicle": chronicle_path.read_bytes(),
        }

    def test_broker_rotation_and_divergent_dream_consolidation_deterministic(self):
        manifest_bytes = DEFAULT_MANIFEST_PATH.read_bytes()
        with tempfile.TemporaryDirectory() as first_tmp, tempfile.TemporaryDirectory() as second_tmp:
            first = self._run_session(Path(first_tmp))
            second = self._run_session(Path(second_tmp))
        self.assertEqual(first, second)
        self.assertEqual(DEFAULT_MANIFEST_PATH.read_bytes(), manifest_bytes)
        self.assertTrue(any(b"TRIBAL_CHRONICLE" in blob for blob in [first["chronicle"]]))
        # Deterministic pure-stdlib SDK mock helpers agree across instances.
        bridge_first = GameBridge(student_id="demo", mock_mode=True)
        bridge_second = GameBridge(student_id="demo", mock_mode=True)
        snapshot_first = bridge_first.step_tribe(
            context={"speed": 4.0, "cadence": 1.0, "wobble": 0.1},
            player_action="cruise",
        )
        snapshot_second = bridge_second.step_tribe(
            context={"speed": 4.0, "cadence": 1.0, "wobble": 0.1},
            player_action="cruise",
        )
        self.assertEqual(snapshot_first, snapshot_second)
        self.assertEqual(snapshot_first["kula"]["total"], TOTAL_KULA)
        self.assertIn(snapshot_first["active_broker"], BROKER_ROTATION)
        self.assertEqual(
            bridge_first.tribe_state()["kula"]["total"], TOTAL_KULA
        )
        bridge_first.close()
        bridge_second.close()


if __name__ == "__main__":
    unittest.main()
