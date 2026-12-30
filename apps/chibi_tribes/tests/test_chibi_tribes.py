"""Verification suite for apps/chibi_tribes (pure stdlib unittest)."""
import unittest

from apps.chibi_tribes.comm_store import CommStore
from apps.chibi_tribes.glyph_ir import (
    CANONICAL_EMOJI,
    CODE_TO_ID,
    WireUtterance,
    pack_utterance_binary,
    parse_glyphlang,
    render_canonical,
    unpack_utterance_binary,
)
from apps.chibi_tribes.sim_adapter import ChibiTribesSim, CoreEngineBridge


class TestGlyphIR(unittest.TestCase):
    def test_lexicon_has_exact_64_slots(self):
        self.assertEqual(len(CANONICAL_EMOJI), 64)
        self.assertEqual(len(CODE_TO_ID), 64)

    def test_round_trip_and_synonym_folding(self):
        expr = "< 🧑 ❤ ⬇ <- 💞 ( 🍲 + 🏕️ ) 🙏 >"
        res1 = parse_glyphlang(expr)
        self.assertGreaterEqual(len(res1.synonym_folds), 3)
        canon = render_canonical(res1.nodes)
        res2 = parse_glyphlang(canon)
        self.assertEqual(res1.nodes, res2.nodes)
        self.assertIn("PLEA", res2.tone_tags)

    def test_binary_wire_frame_under_32_bytes(self):
        u = WireUtterance(
            lamport_clock=42,
            speaker_hash16=0x1A2B,
            target_hash16=0x3C4D,
            pose_id=3,
            eye=4,
            brow=3,
            mouth=2,
            accent=1,
            membrane_kind="OSMOTIC_VEIL",
            glyph_ids=(CODE_TO_ID["MEAL"], CODE_TO_ID["HEARTH"], CODE_TO_ID["CLOWN"]),
            world_pin_id=7,
        )
        raw = pack_utterance_binary(u)
        self.assertLessEqual(len(raw), 24)
        decoded = unpack_utterance_binary(raw)
        self.assertEqual(u, decoded)


class TestCommStoreAndSim(unittest.TestCase):
    def test_witness_fog_of_war_and_custom_glyph_dedup(self):
        store = CommStore(":memory:")
        store.record_event({
            "tick": 1,
            "speaker_id": "zor",
            "target_id": "kula",
            "witness_ids": ["zor", "mira"],
            "glyph_seq": ["HIDE", "KULA"],
            "membrane_kind": "ROOT_BARRIER",
            "outcome_tag": "SECRET_STASH",
        })
        self.assertEqual(len(store.query_recent(witness_id="mira")), 1)
        self.assertEqual(len(store.query_recent(witness_id="kael")), 0)

        pixels = [1 if i % 5 == 0 else 0 for i in range(256)]
        g1 = store.register_custom_glyph("Burnt Stew", "mira", 2, ["MEAL", "CLOWN"], pixels)
        g2 = store.register_custom_glyph("Burnt Stew", "zor", 3, ["MEAL", "CLOWN"], pixels)
        self.assertEqual(g1["content_hash"], g2["content_hash"])
        self.assertEqual(g2["adopt_count"], 2)
        store.close()

    def test_unified_crafting_burnt_stew_and_tending(self):
        sim = ChibiTribesSim()
        # Chaotic craft -> Burnt Stew motif + comedy highlight
        res = sim.handle_utterance(
            speaker_id="mira",
            glyph_seq=["CRAFT", "MEAL", "CLOWN"],
            pin_prop="campfire",
            items_used=["berry", "water"],
            face_spec={"eye": 4, "brow": 4, "mouth": 1, "accent": 3},
        )
        self.assertEqual(res["outcome_tag"], "CHAOTIC_CRAFT_BURNT_STEW")
        self.assertTrue(res["comedy_highlight"])
        self.assertGreaterEqual(len(res["npc_replies"]), 1)
        self.assertTrue(any(m["motif_id"] == "motif_burnt_stew" for m in sim.store.list_motifs()))

        # Craft biochar then terra-preta super-bloom berry bush
        r_bio = sim.handle_utterance("mira", ["CRAFT", "HEARTH"], pin_prop="campfire", items_used=["wood"])
        self.assertEqual(r_bio["outcome_tag"], "CRAFTED_BIOCHAR")
        r_tend = sim.handle_utterance("mira", ["GIVE", "SPROUT"], pin_prop="berry_bush", items_used=["biochar"])
        self.assertEqual(r_tend["outcome_tag"], "TERRA_PRETA_SUPER_BLOOM")
        self.assertTrue(sim.props["berry_bush"].enriched)


class TestCoreEngineBridge(unittest.TestCase):
    def test_core_bridge_fallow_vitals_kula_and_seat6_hooks(self):
        sim = ChibiTribesSim()
        bridge = sim.core_bridge
        self.assertEqual(bridge.backend, "core.harness+edu_commons")
        self.assertTrue(bridge.uses_core)
        self.assertIn("core.harness", bridge.components)
        self.assertIn("edu_commons", bridge.components)
        self.assertEqual(bridge.kula_total(), 12.0)
        self.assertEqual(
            sum(bridge.kula_ledger.balances.values()),
            12.0,
        )
        self.assertIn("core_engine", sim.snapshot())

        # Core FallowThresholds hysteresis: enter -> deadband -> release.
        self.assertTrue(
            sim.set_actor_vitals("kael", vitality=0.20, thermal=0.20)[
                "posture"
            ]
            == "FALLOW_LOCK"
        )
        self.assertTrue(sim.actors["kael"].fallow_locked)
        self.assertEqual(
            sim.set_actor_vitals("kael", vitality=0.60, thermal=0.20)[
                "posture"
            ],
            "FALLOW_LOCK",
        )
        self.assertTrue(sim.actors["kael"].fallow_locked)
        self.assertEqual(
            sim.set_actor_vitals("kael", vitality=0.80, thermal=0.20)[
                "posture"
            ],
            "NOMINAL",
        )
        self.assertFalse(sim.actors["kael"].fallow_locked)

        # Kula transfer from GIVE_SHARED is conserved and reflected in actors.
        before = {actor_id: sim.actors[actor_id].kula for actor_id in sim.actors}
        res = sim.handle_utterance(
            "mira", ["GIVE", "MEAL"], target_id="lina"
        )
        self.assertEqual(res["outcome_tag"], "GIFT_SHARED")
        self.assertAlmostEqual(sim.actors["mira"].kula, before["mira"] - 0.5)
        self.assertAlmostEqual(sim.actors["lina"].kula, before["lina"] + 0.5)
        self.assertEqual(bridge.kula_total(), 12.0)
        self.assertEqual(bridge.last_kula_transfer["amount"], 0.5)
        self.assertEqual(bridge.last_kula_transfer["core_from"], "player")
        self.assertEqual(bridge.last_kula_transfer["core_to"], "tide_weaver")

        # Seat-6 trickster puncture publishes a verified SEAT6_DAMP decree.
        res2 = sim.handle_utterance(
            "mira", ["RED_FLAG", "KULA"], target_id="zor"
        )
        self.assertEqual(res2["outcome_tag"], "HOARD_CALLOUT")
        self.assertEqual(bridge.seat6_punctures, 1)
        self.assertEqual(bridge.last_seat6_decree["glyph"], "SEAT6_DAMP")
        self.assertEqual(bridge.last_seat6_decree["cbf_proof"], "PASS")
        self.assertEqual(
            res2["state"]["core_engine"]["seat6_punctures"], 1
        )
        self.assertEqual(bridge.kula_total(), 12.0)

    def test_core_bridge_standalone_fallback_when_core_disabled(self):
        sim = ChibiTribesSim(enable_core=False)
        bridge = sim.core_bridge
        self.assertEqual(bridge.backend, "standalone")
        self.assertFalse(bridge.uses_core)
        self.assertEqual(bridge.components, [])
        self.assertEqual(bridge.kula_total(), 12.0)
        self.assertEqual(
            sim.set_actor_vitals("kael", vitality=0.20, thermal=0.20)[
                "posture"
            ],
            "FALLOW_LOCK",
        )
        self.assertEqual(
            sim.set_actor_vitals("kael", vitality=0.60, thermal=0.20)[
                "posture"
            ],
            "FALLOW_LOCK",
        )
        self.assertEqual(
            sim.set_actor_vitals("kael", vitality=0.80, thermal=0.20)[
                "posture"
            ],
            "NOMINAL",
        )
        res = sim.handle_utterance(
            "mira",
            ["CRAFT", "MEAL", "CLOWN"],
            pin_prop="campfire",
            items_used=["berry", "water"],
            face_spec={"eye": 4, "brow": 4, "mouth": 1, "accent": 3},
        )
        self.assertEqual(res["outcome_tag"], "CHAOTIC_CRAFT_BURNT_STEW")
        res2 = sim.handle_utterance(
            "mira", ["GIVE", "MEAL"], target_id="lina"
        )
        self.assertEqual(res2["outcome_tag"], "GIFT_SHARED")
        self.assertEqual(bridge.kula_total(), 12.0)
        res3 = sim.handle_utterance(
            "mira", ["RED_FLAG"], target_id="zor"
        )
        self.assertEqual(res3["outcome_tag"], "HOARD_CALLOUT")
        self.assertEqual(bridge.seat6_punctures, 1)
        self.assertEqual(bridge.last_seat6_decree["glyph"], "SEAT6_DAMP")


if __name__ == "__main__":
    unittest.main()
