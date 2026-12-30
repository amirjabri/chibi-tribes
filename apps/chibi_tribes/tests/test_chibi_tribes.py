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
from apps.chibi_tribes.sim_adapter import ChibiTribesSim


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


if __name__ == "__main__":
    unittest.main()
