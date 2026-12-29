"""2D spatial tribal clearing: survival, distance gates, hearing, reputation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "src"
for _path in (str(ROOT), str(SRC)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from edu_commons.edu_kipu_reducer import POSTURE_FALLOW  # noqa: E402
from edu_commons.glyph_bus import GlyphDecree, verify_glyph_decree  # noqa: E402
from edu_commons.manifest_schema import (  # noqa: E402
    DEFAULT_MANIFEST_PATH,
    load_manifest,
)
from edu_commons.server_mount import create_app  # noqa: E402
from edu_commons.sim_archive import SimArchive  # noqa: E402
from edu_commons.tribal_circle import (  # noqa: E402
    ARENA_RADIUS,
    HANDOFF_RADIUS,
    HARVEST_RADIUS,
    HEARING_RADIUS,
    HEARTH_RADIUS,
    ORGANISM_ROSTER,
    TOTAL_KULA,
    TribalCircle,
    consolidate_tribe,
    organism_root,
    organism_save_dir,
)
from fastapi.testclient import TestClient  # noqa: E402


def _set_vitals(
    organism,
    *,
    reserves: float | None = None,
    heat: float | None = None,
    fallow: bool | None = None,
) -> None:
    state = organism.kipu_state
    if reserves is not None:
        for name in ("solar_plant", "memory_jar"):
            state.nodes[name] = round(float(reserves), 6)
    if heat is not None:
        for name in ("thermal_core", "lora_radio"):
            state.nodes[name] = round(float(heat), 6)
    if fallow is True:
        state.posture = POSTURE_FALLOW
    elif fallow is False:
        state.posture = state._evaluate_posture()


class ScriptedTransport:
    """Deterministic fake OpenAI-chat transport (no network)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, url, payload, timeout_s):
        self.calls.append(dict(payload))
        if url.endswith("/api/game/event"):
            return {"ok": True, "kipu": {"heat": 0.5, "reserves": 0.5}}
        return {
            "choices": [{"message": {"content": self.reply_for(payload)}}],
            "model": "spatial-fake",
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
                "belief_update": "hold steady and observe",
                "expected_delta": {
                    "cadence": "up",
                    "speed": "up",
                    "wobble": "down",
                },
                "line": "Spin steady.",
            }
        )


class SpatialTribalCircleTests(unittest.TestCase):
    def test_metabolic_drain_foraging_hearth_and_fallow_dormancy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            circle = TribalCircle(
                student_id="demo",
                saves_dir=root,
                spatial_mode=True,
            )
            placements = {
                "harbor_keeper": (6.0, 0.0),
                "tide_weaver": (0.0, 6.0),
                "seat6_trickster": (-6.0, 0.0),
            }
            for organism_id, (x, y) in placements.items():
                organism = circle.organisms[organism_id]
                organism.x, organism.y = x, y
                _set_vitals(
                    organism, reserves=0.40, heat=0.40, fallow=False
                )
            node_energy_before = {
                node_id: node.energy
                for node_id, node in circle.resource_nodes.items()
            }
            snapshot = circle.step(
                context={
                    "speed": 4.0,
                    "cadence": 1.0,
                    "wobble": 0.1,
                },
                player_action="cruise",
                saves_dir=root,
                student_id="demo",
                transport=ScriptedTransport(),
                spatial_mode=True,
                player_pos=[0.0, 0.0],
            )
            self.assertEqual(snapshot["kula"]["total"], TOTAL_KULA)
            self.assertEqual(snapshot["spatial"]["active"], True)
            for organism_id, (x, y) in placements.items():
                organism = circle.organisms[organism_id]
                self.assertEqual(organism.intent, "SEEK_RESOURCE")
                self.assertNotEqual(
                    (organism.x, organism.y),
                    (x, y),
                    "organism %s did not steer" % organism_id,
                )
                self.assertGreater(
                    organism.kipu_state.reserves,
                    0.40,
                    "organism %s did not recover reserves" % organism_id,
                )
            for node_id in ("node_E", "node_N", "node_W"):
                self.assertLess(
                    circle.resource_nodes[node_id].energy,
                    node_energy_before[node_id],
                    "node %s was not harvested" % node_id,
                )
            self.assertAlmostEqual(
                circle.resource_nodes["node_S"].energy,
                round(min(1.0, node_energy_before["node_S"] + 0.035), 4),
                places=4,
            )

            # Node regeneration is independent of further harvesting.
            circle.resource_nodes["node_E"].energy = 0.10
            for organism in circle.organisms.values():
                organism.x, organism.y = 0.0, 0.0
            circle.step(
                context={"speed": 4.0, "cadence": 1.0, "wobble": 0.1},
                player_action="cruise",
                saves_dir=root,
                student_id="demo",
                transport=ScriptedTransport(),
                spatial_mode=True,
                player_pos=[0.0, 0.0],
            )
            self.assertGreaterEqual(
                circle.resource_nodes["node_E"].energy, 0.135
            )

            # Forced Fallow freezes movement, harvests nothing and calls no LLM;
            # placement inside the Hearth still recovers reserves passively.
            fallow_circle = TribalCircle(
                student_id="demo",
                saves_dir=root,
                spatial_mode=True,
            )
            harbor = fallow_circle.organisms["harbor_keeper"]
            tide = fallow_circle.organisms["tide_weaver"]
            seat6 = fallow_circle.organisms["seat6_trickster"]
            harbor.x, harbor.y = 6.2, 0.0
            tide.x, tide.y = 0.5, 0.0
            seat6.x, seat6.y = -9.0, 0.0
            for organism in (harbor, tide, seat6):
                _set_vitals(
                    organism, reserves=0.25, heat=0.50, fallow=True
                )
            before_positions = {
                organism_id: (
                    fallow_circle.organisms[organism_id].x,
                    fallow_circle.organisms[organism_id].y,
                )
                for organism_id in ORGANISM_ROSTER
            }
            tide_reserves_before = tide.kipu_state.reserves
            node_before = fallow_circle.resource_nodes["node_E"].energy
            silent_transport = ScriptedTransport()
            fallow_snapshot = fallow_circle.step(
                context={
                    "speed": 4.0,
                    "cadence": 1.0,
                    "wobble": 0.1,
                },
                player_action="cruise",
                saves_dir=root,
                student_id="demo",
                transport=silent_transport,
                spatial_mode=True,
                player_pos=[0.0, 0.0],
            )
            self.assertEqual(len(silent_transport.calls), 0)
            self.assertEqual(fallow_snapshot["kula"]["total"], TOTAL_KULA)
            for organism_id in ORGANISM_ROSTER:
                organism = fallow_circle.organisms[organism_id]
                self.assertEqual(organism.intent, "DORMANT_FALLOW")
                self.assertEqual(
                    (organism.x, organism.y),
                    before_positions[organism_id],
                )
            self.assertTrue(tide.in_hearth)
            self.assertGreater(
                tide.kipu_state.reserves, tide_reserves_before
            )
            self.assertAlmostEqual(
                fallow_circle.resource_nodes["node_E"].energy,
                round(min(1.0, node_before + 0.035), 4),
                places=4,
            )

    def test_distance_gated_glyph_hearing_and_kula_handoff(self):
        healthy = {
            "fallow_locked": False,
            "heat": 0.40,
            "posture": "NOMINAL",
            "reserves": 0.60,
        }
        decree = GlyphDecree(
            seq=0,
            glyph="KULA_CIRCULATE",
            issuer="harbor_keeper",
            target="seat6_trickster",
            scope="world.kula",
            params={
                "coupling": 0.30,
                "kula_delta": 0.75,
                "intensity": 0.60,
            },
            shamanic_role="STEWARD",
            legacy_action="FISH_DROP",
        )
        blocked = verify_glyph_decree(
            decree,
            healthy,
            3.0,
            handoff_distance=8.5,
            max_handoff_radius=HANDOFF_RADIUS,
        )
        self.assertEqual(blocked.params["kula_delta"], 0.0)
        self.assertEqual(blocked.cbf_proof, "CLAMPED")
        self.assertEqual(
            blocked.cbf_reason, "kula_out_of_handoff_range"
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            circle = TribalCircle(
                student_id="demo",
                saves_dir=root,
                spatial_mode=True,
            )
            harbor = circle.organisms["harbor_keeper"]
            tide = circle.organisms["tide_weaver"]
            seat6 = circle.organisms["seat6_trickster"]
            harbor.x, harbor.y = 0.0, 0.0
            tide.x, tide.y = 2.0, 0.0
            seat6.x, seat6.y = 8.5, 0.0
            snapshot = circle.step(
                context={
                    "speed": 4.0,
                    "cadence": 1.0,
                    "wobble": 0.1,
                },
                player_action="cruise",
                saves_dir=root,
                student_id="demo",
                transport=ScriptedTransport(),
                spatial_mode=True,
                player_pos=[0.0, 0.0],
            )
            published = snapshot["decree"]
            self.assertEqual(published["issuer"], "harbor_keeper")
            self.assertIn("tide_weaver", published["heard_by"])
            self.assertNotIn(
                "seat6_trickster", published["heard_by"]
            )
            self.assertIsNotNone(
                snapshot["organisms"]["tide_weaver"]["peer_decree"]
            )
            self.assertEqual(
                snapshot["organisms"]["tide_weaver"][
                    "peer_decree"
                ]["issuer"],
                "harbor_keeper",
            )
            self.assertIsNone(
                snapshot["organisms"]["seat6_trickster"]["peer_decree"]
            )
            self.assertFalse(
                snapshot["organisms"]["seat6_trickster"][
                    "heard_last_decree"
                ]
            )

            # In-range peer handoff succeeds, aids reserves and boosts trust.
            tide.x, tide.y = 0.0, 0.0
            seat6.x, seat6.y = 2.0, 0.0
            _set_vitals(
                seat6, reserves=0.40, heat=0.40, fallow=False
            )
            seat6_before = seat6.kipu_state.reserves
            stored, transfer = circle._verify_and_publish(
                tide,
                SimpleNamespace(
                    action="FISH_DROP", target="seat6_trickster"
                ),
            )
            self.assertGreater(stored.params["kula_delta"], 0.0)
            self.assertIsNotNone(transfer)
            self.assertGreater(transfer["amount"], 0.0)
            self.assertGreater(
                seat6.kipu_state.reserves, seat6_before
            )
            self.assertGreater(
                seat6.peer_reputation["tide_weaver"], 0.50
            )
            self.assertEqual(circle.kula_ledger.total(), TOTAL_KULA)

            # Out-of-range peer handoff clamps to 0.0 with exact reason.
            seat6.x, seat6.y = 8.5, 0.0
            seat6_before = seat6.kipu_state.reserves
            stored_out, transfer_out = circle._verify_and_publish(
                tide,
                SimpleNamespace(
                    action="FISH_DROP", target="seat6_trickster"
                ),
            )
            self.assertEqual(stored_out.params["kula_delta"], 0.0)
            self.assertEqual(stored_out.cbf_proof, "CLAMPED")
            self.assertEqual(
                stored_out.cbf_reason, "kula_out_of_handoff_range"
            )
            self.assertEqual(transfer_out["amount"], 0.0)
            self.assertEqual(
                transfer_out["status"], "out_of_handoff_range"
            )
            self.assertEqual(
                seat6.kipu_state.reserves, seat6_before
            )
            self.assertEqual(circle.kula_ledger.total(), TOTAL_KULA)

            # Player gift is distance-gated the same way.
            circle.player_pos = [0.0, 0.0]
            blocked_snapshot = circle.step(
                context={
                    "speed": 4.0,
                    "cadence": 1.0,
                    "wobble": 0.1,
                },
                player_action="cruise",
                saves_dir=root,
                student_id="demo",
                transport=ScriptedTransport(),
                kula_gift_to="seat6_trickster",
                kula_gift_amount=0.8,
                spatial_mode=True,
                player_pos=[0.0, 0.0],
            )
            self.assertEqual(
                blocked_snapshot["kula_gift"]["amount"], 0.0
            )
            self.assertEqual(
                blocked_snapshot["player_gift_status"],
                "out_of_handoff_range",
            )
            self.assertEqual(blocked_snapshot["kula"]["total"], TOTAL_KULA)

    def test_peer_reputation_diverges_on_rescue_vs_hoarding_and_persists_to_chronicle(self):
        manifest_bytes = DEFAULT_MANIFEST_PATH.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            circle = TribalCircle(
                student_id="spatial",
                saves_dir=root,
                spatial_mode=True,
            )
            harbor = circle.organisms["harbor_keeper"]
            tide = circle.organisms["tide_weaver"]
            seat6 = circle.organisms["seat6_trickster"]
            harbor.x, harbor.y = 0.0, 0.0
            tide.x, tide.y = 2.0, 0.0
            seat6.x, seat6.y = 8.5, 0.0
            _set_vitals(
                tide, reserves=0.36, heat=0.40, fallow=False
            )
            snapshot = circle.step(
                context={
                    "speed": 4.0,
                    "cadence": 1.0,
                    "wobble": 0.1,
                },
                player_action="cruise",
                saves_dir=root,
                student_id="spatial",
                transport=ScriptedTransport(),
                kula_gift_to="tide_weaver",
                kula_gift_amount=0.8,
                spatial_mode=True,
                player_pos=[0.0, 0.0],
            )
            self.assertEqual(
                snapshot["player_gift_status"], "delivered"
            )
            self.assertEqual(snapshot["kula"]["total"], TOTAL_KULA)
            self.assertGreater(
                tide.peer_reputation["player"], 0.50
            )
            rescued_trust = tide.peer_reputation["player"]

            # A hoarding actor loses trust with peers while conservation holds.
            circle.kula_ledger.transfer(
                "harbor_keeper", "seat6_trickster", 2.0
            )
            circle.kula_ledger.transfer(
                "tide_weaver", "seat6_trickster", 2.0
            )
            circle.kula_ledger.transfer(
                "player", "seat6_trickster", 1.0
            )
            self.assertEqual(circle.kula_ledger.total(), TOTAL_KULA)
            circle._apply_hoard_reputation()
            self.assertLess(
                tide.peer_reputation["seat6_trickster"], 0.50
            )

            circle.consolidate()
            chronicle_path = (
                organism_root(root, "spatial") / "TRIBAL_CHRONICLE.md"
            )
            chronicle = chronicle_path.read_text(encoding="utf-8")
            self.assertIn("## Peer Reputation Matrix", chronicle)
            self.assertIn("| tide_weaver |", chronicle)
            self.assertIn(
                "%.4f"
                % (
                    tide.peer_reputation.get(
                        "player", rescued_trust
                    )
                ),
                chronicle,
            )
            for organism_id in ORGANISM_ROSTER:
                priors_path = (
                    organism_save_dir(root, "spatial", organism_id)
                    / "organism_priors.json"
                )
                priors_doc = json.loads(
                    priors_path.read_text(encoding="utf-8")
                )
                self.assertIs(priors_doc["auto_merge"], False)
                self.assertIn("peer_reputation", priors_doc)
                if organism_id == "tide_weaver":
                    self.assertGreater(
                        priors_doc["peer_reputation"]["player"], 0.50
                    )
            self.assertEqual(
                DEFAULT_MANIFEST_PATH.read_bytes(), manifest_bytes
            )

    def test_swarmalator_seat6_audit_disperses_clumped_tribe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            circle = TribalCircle(
                student_id="demo",
                saves_dir=root,
                spatial_mode=True,
            )
            for organism in circle.organisms.values():
                organism.x, organism.y = 1.0, 1.0
                organism.phase = 0.5
            circle.player_phase = 0.5
            initial_R = 1.0
            initial_seat6_distance = 0.0
            audit_seen = False
            order_values = []
            for _ in range(5):
                snapshot = circle.step(
                    context={
                        "speed": 4.0,
                        "cadence": 1.0,
                        "wobble": 0.1,
                    },
                    player_action="cruise",
                    saves_dir=root,
                    student_id="demo",
                    transport=ScriptedTransport(),
                    spatial_mode=True,
                    player_pos=[0.0, 0.0],
                )
                audit_seen = audit_seen or bool(
                    snapshot["seat6_audit_active"]
                )
                order_values.append(snapshot["order_param_R"])
            self.assertTrue(audit_seen)
            centroid_x = sum(
                organism.x
                for organism in circle.organisms.values()
            ) / len(ORGANISM_ROSTER)
            centroid_y = sum(
                organism.y
                for organism in circle.organisms.values()
            ) / len(ORGANISM_ROSTER)
            seat6 = circle.organisms["seat6_trickster"]
            seat6_distance = (
                (seat6.x - centroid_x) ** 2
                + (seat6.y - centroid_y) ** 2
            ) ** 0.5
            self.assertGreater(
                seat6_distance, initial_seat6_distance
            )
            self.assertLess(
                order_values[-1], initial_R
            )
            self.assertEqual(
                circle.kula_ledger.total(), TOTAL_KULA
            )

    def test_spatial_tribal_determinism_and_non_spatial_backward_compat(self):
        def run_spatial(root: Path) -> dict[str, bytes]:
            circle = TribalCircle(
                student_id="demo",
                saves_dir=root,
                spatial_mode=True,
            )
            transport = ScriptedTransport()
            for index in range(6):
                circle.step(
                    context={
                        "speed": 4.0 + 0.2 * index,
                        "cadence": 1.0 + 0.05 * index,
                        "wobble": 0.1 + 0.02 * index,
                    },
                    player_action="cruise",
                    saves_dir=root,
                    student_id="demo",
                    transport=transport,
                    spatial_mode=True,
                    player_pos=[
                        round(0.5 * index, 2),
                        round(-0.5 * index, 2),
                    ],
                    kula_gift_to=(
                        "tide_weaver" if index == 2 else None
                    ),
                    kula_gift_amount=0.4 if index == 2 else 0.0,
                )
            circle.consolidate()
            blobs: dict[str, bytes] = {}
            for organism_id in ORGANISM_ROSTER:
                slot = organism_save_dir(root, "demo", organism_id)
                blobs["archive:%s" % organism_id] = (
                    slot / "sim_archive.jsonl"
                ).read_bytes()
                blobs["priors:%s" % organism_id] = (
                    slot / "organism_priors.json"
                ).read_bytes()
            blobs["chronicle"] = (
                organism_root(root, "demo") / "TRIBAL_CHRONICLE.md"
            ).read_bytes()
            return blobs

        with tempfile.TemporaryDirectory() as first_tmp, tempfile.TemporaryDirectory() as second_tmp:
            first = run_spatial(Path(first_tmp))
            second = run_spatial(Path(second_tmp))
        self.assertEqual(first, second)
        for value in first.values():
            self.assertNotIn(b"timestamp", value.lower())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = load_manifest()
            manifest_bytes = DEFAULT_MANIFEST_PATH.read_bytes()
            app = create_app(
                manifest=manifest,
                archive=SimArchive(root / "sim_archive.jsonl"),
                transport=ScriptedTransport(),
                env={"EDU_SAVES_DIR": str(root)},
            )
            client = TestClient(app)
            plain = client.post(
                "/api/tribe/step",
                json={
                    "student_id": "plain",
                    "player_action": "cruise",
                    "context": {
                        "speed": 4.0,
                        "cadence": 1.0,
                        "wobble": 0.1,
                    },
                },
            )
            self.assertEqual(plain.status_code, 200, plain.text)
            plain_body = plain.json()
            self.assertEqual(plain_body["kula"]["total"], TOTAL_KULA)
            self.assertIn("spatial", plain_body)
            self.assertFalse(
                plain_body["spatial"]["active"]
            )

            spatial = client.post(
                "/api/tribe/step",
                json={
                    "student_id": "spatial_http",
                    "player_action": "cruise",
                    "context": {
                        "speed": 4.0,
                        "cadence": 1.0,
                        "wobble": 0.1,
                    },
                    "spatial_mode": True,
                    "player_pos": [1.0, 2.0],
                },
            )
            self.assertEqual(spatial.status_code, 200, spatial.text)
            spatial_body = spatial.json()
            self.assertEqual(
                spatial_body["spatial"]["active"], True
            )
            self.assertEqual(
                spatial_body["spatial"]["player_pos"], [1.0, 2.0]
            )
            self.assertEqual(spatial_body["kula"]["total"], TOTAL_KULA)
            for organism_id in ORGANISM_ROSTER:
                self.assertIn(
                    "peer_reputation",
                    spatial_body["organisms"][organism_id],
                )
            state = client.get(
                "/api/tribe/state",
                params={"student_id": "spatial_http"},
            )
            self.assertEqual(state.status_code, 200)
            state_body = state.json()
            self.assertTrue(state_body["spatial"]["active"])
            self.assertEqual(state_body["spatial"]["player_pos"], [1.0, 2.0])
            self.assertEqual(
                DEFAULT_MANIFEST_PATH.read_bytes(), manifest_bytes
            )


if __name__ == "__main__":
    unittest.main()
