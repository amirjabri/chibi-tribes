"""Verification suite for apps/chibi_tribes v5 (pure stdlib unittest)."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import struct
import threading
import unittest
from unittest import mock
import urllib.request
import zlib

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
from apps.chibi_tribes.sim_adapter import (
    ChibiTribesSim,
    PASSPORT_MAX_BYTES,
    _classify_embodied_tone,
    _derive_membrane_kind,
    _glyph_content_hash,
    _passport_hash,
)
from apps.chibi_tribes.server import relay as relay_mod
from apps.chibi_tribes.server.relay import (
    DIRECTOR_MAX_PROMPT_CHARS,
    DIRECTOR_SURPRISE_THRESHOLD,
    RoomBroadcaster,
    generate_director_beat,
    make_handler,
)


class TestGlyphIRv5(unittest.TestCase):
    def test_lexicon_exact_64_slots(self):
        self.assertEqual(len(CANONICAL_EMOJI), 64)
        self.assertEqual(len(CODE_TO_ID), 64)

    def test_round_trip_and_22_byte_wire_frame(self):
        expr = "< 🛶 + 🐟 ➡ ⚖️ > | 🤨 🫠 😤"
        res1 = parse_glyphlang(expr)
        res2 = parse_glyphlang(render_canonical(res1.nodes))
        self.assertEqual(res1.nodes, res2.nodes)

        u = WireUtterance(
            lamport_clock=305, speaker_hash16=0x1122, target_hash16=0x3344,
            pose_id=1, eye=2, brow=3, mouth=4, accent=5,
            membrane_kind="SANCTUARY_SHELL",
            glyph_ids=(CODE_TO_ID["FISH"], CODE_TO_ID["BOAT"], CODE_TO_ID["TRAP"], CODE_TO_ID["BARTER"]),
            world_pin_id=4,
        )
        raw = pack_utterance_binary(u)
        self.assertLessEqual(len(raw), 24)
        self.assertEqual(u, unpack_utterance_binary(raw))


class TestShamanicSandboxAndBonfireEnsembleV5(unittest.TestCase):
    def test_full_moon_bonfire_playable_instruments_anthem_and_grief_healing(self):
        sim = ChibiTribesSim()
        # Craft Cedar Flute and equip Bone Chimes to test instrument switching & diversity
        r_flute = sim.handle_utterance("mira", ["CRAFT", "BREATH"], items_used=["wood", "herb"])
        self.assertEqual(r_flute["outcome_tag"], "CRAFTED_CEDAR_FLUTE")
        sim.equip_instrument("mira", "bone_chimes")
        self.assertEqual(sim.actors["mira"].instrument, "bone_chimes")

        # Jam together around the Full Moon Bonfire until Kuramoto phase-lock >= 0.85
        locked_tag = None
        for _ in range(6):
            res = sim.play_bonfire_jam_beat("mira", instrument_id="bone_chimes", note_glyph="RESONANCE")
            if res["outcome_tag"] in ("BONFIRE_ANTHEM_HEALED_GRIEF", "FULL_MOON_BONFIRE_ANTHEM"):
                locked_tag = res["outcome_tag"]
                break
        self.assertEqual(locked_tag, "BONFIRE_ANTHEM_HEALED_GRIEF")
        self.assertGreaterEqual(sim.kuramoto_r, 0.85)
        self.assertIsNone(sim.store.get_disharmony_knot("lina"))
        stones = sim.store.list_petroglyphs()
        self.assertGreaterEqual(len(stones), 1)
        self.assertIn("bone_chimes", stones[0]["instruments_used"])

        # Trickster off-beat clunker triggers comedy highlight
        r_clunk = sim.play_bonfire_jam_beat("mira", note_glyph="CLOWN", is_trickster_clunker=True)
        self.assertEqual(r_clunk["outcome_tag"], "BONFIRE_TRICKSTER_SYNCOPATION")
        self.assertTrue(r_clunk["comedy_highlight"])

    def test_spirit_sight_dream_omens_and_ritual_healing_of_hubris(self):
        sim = ChibiTribesSim()
        # Enter Spirit-Sight via (* 🌙 + ✨ *)
        r_tr = sim.handle_utterance("mira", ["FALLOW", "SUMMON"], membrane_kind="SANCTUARY_SHELL", items_used=["calm_tea"])
        self.assertEqual(r_tr["outcome_tag"], "ENTERED_SPIRIT_SIGHT_OMEN")
        self.assertTrue(sim.spirit_sight_active)
        self.assertEqual(len(r_tr["state"]["dream_omen"]), 3)

        # Heal Kael's HUBRIS_BURNOUT via Osmotic Veil { } + calm_tea
        sim._add_item("calm_tea", 1)
        r_heal = sim.handle_utterance("mira", ["MEND", "BREATH"], membrane_kind="OSMOTIC_VEIL", target_id="kael", items_used=["calm_tea"])
        self.assertEqual(r_heal["outcome_tag"], "RITUAL_HEALED_HUBRIS_BURNOUT")
        self.assertIsNone(sim.store.get_disharmony_knot("kael"))

    def test_animistic_ecology_silencing_wildlife_and_winter_tribunal(self):
        sim = ChibiTribesSim()
        # Over-fishing without giving back shifts River Spirit to SILENT
        for _ in range(5):
            sim.handle_utterance("mira", ["FISH"], pin_prop="stream")
        r_silent = sim.handle_utterance("mira", ["FISH"], pin_prop="stream")
        self.assertEqual(r_silent["outcome_tag"], "RIVER_SPIRIT_SILENT_NEEDS_REST")

        # Thanking river restores reciprocity
        r_thx = sim.handle_utterance("mira", ["GIVE", "FLOW"], pin_prop="stream")
        self.assertEqual(r_thx["outcome_tag"], "RIVER_SPIRIT_THANKED")
        self.assertNotEqual(sim.store.ensure_ecology_domain("river")["mood"], "SILENT")

        # Offer berry to Gossip Crow -> Kula gift & blessing
        r_crow = sim.interact_wildlife("crow", offer_item="berry")
        self.assertEqual(r_crow["outcome_tag"], "WILDLIFE_CROW_KULA_GIFT")

        # Winter Fool's Tribunal clears notoriety & carves Petroglyph
        sim.store.adjust_notoriety("mira", 2)
        r_trib = sim.run_winter_fools_tribunal()
        self.assertEqual(r_trib["outcome_tag"], "WINTER_FOOLS_TRIBUNAL_CARVED")
        self.assertEqual(sim.store.get_actor_skills("mira")["notoriety_score"], 0)

    def test_social_storage_demurrage_hoarder_stink_and_payback(self):
        sim = ChibiTribesSim()
        placed = sim.place_item_in_world("mira", "fish", locked=True)
        r_sum = sim.advance_cycle()  # SPRING -> SUMMER (decay=2)
        self.assertEqual(sim.store.get_world_item(placed["item"]["item_id"])["recipe_id"], "spoiled_food")
        self.assertTrue(any(rep["outcome_tag"] == "HOARD_ROTTED_STINK_COMEDY" for rep in r_sum["npc_replies"]))

        # Share fresh fish -> Social Storage credit -> hard-times payback
        sim._add_item("fish", 1)
        r_sh = sim.handle_utterance("mira", ["GIVE", "FISH"], target_id="kael", items_used=["fish"])
        self.assertEqual(r_sh["outcome_tag"], "SHARED_FRESH_SURPLUS_SOCIAL_STORAGE")
        sim.actors["mira"].vitality = 0.25
        r_pay = sim.advance_cycle()
        self.assertTrue(any(rep["outcome_tag"] == "SOCIAL_STORAGE_PAYBACK" for rep in r_pay["npc_replies"]))

    def test_classless_6_skill_soft_cap_and_hearth_keeper_trade(self):
        sim = ChibiTribesSim()
        store = CommStore(":memory:")
        store.ensure_actor_skills("mira", {"botany": 80, "rivercraft": 80, "hunting_trapping": 80, "kiln_hearth": 60, "music_lore": 0, "craft_art": 0})
        for _ in range(15):
            rec = store.train_skill("mira", "craft_art", 5.0)
        self.assertLessEqual(rec["total"], 300.01)
        self.assertEqual(rec["reputation_title"], "Master Potter")
        store.close()

        sim.post_hearth_keeper_offer("mira", "clay", want_item="fish", want_qty=2)
        r_ov = sim.simulate_overnight_visitors()
        self.assertEqual(r_ov["outcome_tag"], "OVERNIGHT_TRADE_FILLED")


    def test_sustainable_outfit_crafting_wearing_mending_and_poaching_collapse(self):
        sim = ChibiTribesSim()
        # 1. Save custom 16x16 Outfit Pattern
        pat = sim.store.register_custom_glyph(
            label="Berry Weave", author_id="mira", created_tick=1,
            base_anchors=["SPROUT", "SUMMON"], pixels=[3 if i % 2 == 0 else 0 for i in range(256)],
            kind="OUTFIT_PATTERN",
        )
        sim.active_outfit_pattern_id = pat["custom_id"]

        # 2. Craft sustainable Woven Tunic -> STEWARD grade & visibly worn
        r_tunic = sim.handle_utterance("mira", ["CRAFT", "SPROUT"], items_used=["fiber", "berry"])
        self.assertEqual(r_tunic["outcome_tag"], "CRAFTED_WOVEN_TUNIC_STAMPED")
        self.assertEqual(sim.actors["mira"].worn_outfit_id, "woven_tunic")
        goods = sim.store.list_crafted_goods(owner_id="mira")
        tunic_good = next(g for g in goods if g["recipe_id"] == "woven_tunic")
        self.assertEqual(tunic_good["ecology_grade"], "STEWARD")

        # 3. Mend heirloom outfit with fiber
        sim._add_item("fiber", 1)
        r_mend = sim.mend_outfit("mira", tunic_good["good_id"])
        self.assertEqual(r_mend["outcome_tag"], "OUTFIT_MENDED_HEIRLOOM")

        # 4. Over-poach woods until carrying capacity collapses -> wildlife vanishes!
        sim.store.shift_herd_stock("woods", -0.60, tick=2)  # drops herd_stock < 0.25 -> COLLAPSED
        self.assertEqual(sim.snapshot()["wildlife"], [])
        r_no_game = sim.handle_utterance("mira", ["HIDE", "TRACK"], pin_prop="forest_trail")
        self.assertEqual(r_no_game["outcome_tag"], "WOODS_COLLAPSED_NO_GAME")

        # 5. Crafting Fur Parka from collapsed/poached stock stamps POACHED & triggers barter stigma!
        sim._add_item("pelt", 1)
        sim._add_item("hide", 1)
        sim.handle_utterance("mira", ["CRAFT", "ENCLAVE"], items_used=["pelt", "hide"])
        parka_good = next(g for g in sim.store.list_crafted_goods(owner_id="mira") if g["recipe_id"] == "fur_parka")
        self.assertEqual(parka_good["ecology_grade"], "POACHED")
        r_stig = sim.handle_utterance("mira", ["BARTER"], target_id="kael", items_used=["fur_parka"])
        self.assertEqual(r_stig["outcome_tag"], "BARTER_POACHED_OUTFIT_REJECTED")
        self.assertTrue(r_stig["comedy_highlight"])


    def test_two_phone_multiplayer_seats_state_rev_fishing_ripple_and_cold_hearth(self):
        sim = ChibiTribesSim()
        rev0 = sim.state_rev

        # Two phones join as Mira and Kael
        sim.join_seat("mira", "Phone1")
        sim.join_seat("kael", "Phone2")
        self.assertEqual(len(sim.connected_seats), 2)
        self.assertGreater(sim.state_rev, rev0)

        # Phone 2 (Kael) walks and plays Cedar Drone on Full Moon Bonfire
        rev_before = sim.state_rev
        sim.move_actor("kael", 0.55, 0.62)
        self.assertEqual(sim.actors["kael"].x, 0.55)
        self.assertGreater(sim.state_rev, rev_before)

        r_jam = sim.play_bonfire_jam_beat("kael", instrument_id="didgeridoo", note_glyph="RESONANCE")
        self.assertEqual(r_jam["instrument"], "didgeridoo")

        # Tactile fishing ripple golden catch yields +2 fish
        fish_before = sim.satchel.get("fish", 0)
        r_gold = sim.resolve_fishing_ripple("mira", golden_hit=True)
        self.assertEqual(r_gold["outcome_tag"], "GOLDEN_RIPPLE_FISH_CATCH")
        self.assertEqual(sim.satchel.get("fish", 0), fish_before + 2)

        # Progressive Cold Hearth 3-step onboarding completes cleanly
        sim.start_cold_hearth_intro()
        self.assertEqual(sim.cold_hearth_stage, 1)
        sim.handle_utterance("mira", ["TAKE", "BREAK"], pin_prop="woodpile")
        self.assertEqual(sim.cold_hearth_stage, 2)
        sim.handle_utterance("mira", ["CRAFT", "HEARTH"], pin_prop="campfire")
        self.assertEqual(sim.cold_hearth_stage, 3)
        sim.handle_utterance("mira", ["GIVE", "MEAL"], target_id="lina", items_used=["berry_stew"])
        self.assertEqual(sim.cold_hearth_stage, 0)


    def test_visual_ikaro_starter_lineage_and_hybrid_creole_braiding(self):
        sim = ChibiTribesSim()
        self.assertIsNotNone(sim.active_ikaro_id)
        starter = sim.store.get_custom_glyph(sim.active_ikaro_id)
        self.assertEqual(starter["kind"], "IKARO_PATTERN")
        self.assertEqual(starter["origin_tribe_id"], "home_hearth")

        # Register a second custom outfit pattern and lock Full Moon Bonfire -> braids Hybrid Creole Ikaro!
        pat = sim.store.register_custom_glyph(
            label="River Teal Weave", author_id="mira", created_tick=1,
            base_anchors=["FLOW", "RESONANCE"], pixels=[6 if i % 5 == 0 else 0 for i in range(256)],
            kind="OUTFIT_PATTERN", origin_tribe_id="clay_island",
        )
        sim.active_outfit_pattern_id = pat["custom_id"]

        old_ikaro_id = sim.active_ikaro_id
        for _ in range(6):
            res = sim.play_bonfire_jam_beat("mira", instrument_id="bone_chimes", note_glyph="RESONANCE")
            if res["outcome_tag"] in ("BONFIRE_ANTHEM_HEALED_GRIEF", "FULL_MOON_BONFIRE_ANTHEM"):
                break
        self.assertNotEqual(sim.active_ikaro_id, old_ikaro_id)
        hybrid = sim.store.get_custom_glyph(sim.active_ikaro_id)
        self.assertEqual(hybrid["kind"], "IKARO_PATTERN")
        self.assertEqual(hybrid["parent_hash"], starter["content_hash"])


    def test_cultural_shaman_norms_autonomous_npc_utility_and_hypocrisy_audit(self):
        sim = ChibiTribesSim()
        # 1. Shaman Mira sets FALLOW_WOODS via Glyphlang [ 🌙 ] on forest_trail
        r_norm = sim.handle_utterance("mira", ["FALLOW"], membrane_kind="ROOT_BARRIER", pin_prop="forest_trail")
        self.assertEqual(r_norm["outcome_tag"], "NORM_FALLOW_WOODS_SET")
        self.assertTrue(sim.store.is_norm_active("FALLOW_WOODS"))

        # 2. Second shaman (Lina) sets HEARTH_SHARING (multi-shaman tribe attribution)
        r_hs = sim.set_cultural_norm("lina", "HEARTH_SHARING", active=True)
        self.assertEqual(r_hs["norm"]["set_by"], "lina")

        # 3. Autonomous NPC utility heartbeat obeys active norms (Kael guards woods, Lina feeds hearth)
        outcomes = set()
        for _ in range(4):
            hb = sim.run_ambient_heartbeat()
            outcomes.add(hb["banter"]["outcome_tag"])
        self.assertIn("NPC_OBEYED_FALLOW_WOODS", outcomes)
        self.assertIn("NPC_OBEYED_HEARTH_SHARING", outcomes)

        # 4. Sacred Clown Hypocrisy Audit: Mira breaks her own FALLOW_WOODS taboo by hunting!
        r_hyp = sim.handle_utterance("mira", ["HIDE", "TRACK"], pin_prop="forest_trail")
        self.assertEqual(r_hyp["outcome_tag"], "TABOO_BROKEN_ZOR_HYPOCRISY_ROAST")
        self.assertTrue(r_hyp["comedy_highlight"])


class TestCoreEngineBridgeV9(unittest.TestCase):
    def test_fallow_hysteresis_and_standalone_fallback(self):
        sim = ChibiTribesSim()
        bridge = sim.core_bridge
        self.assertIn(bridge.backend, ("core.harness+edu_commons", "standalone"))
        self.assertEqual(bridge.total_kula(), 12.0)

        mira = sim.actors["mira"]
        mira.vitality, mira.thermal = 0.20, 0.85
        bridge.sync_actor(mira)
        self.assertTrue(mira.fallow_locked)
        # Hysteresis: partial recovery stays locked until both release gates pass.
        mira.vitality, mira.thermal = 0.50, 0.20
        bridge.sync_actor(mira)
        self.assertTrue(mira.fallow_locked)
        mira.vitality, mira.thermal = 0.80, 0.20
        bridge.sync_actor(mira)
        self.assertFalse(mira.fallow_locked)

        fallback = ChibiTribesSim(prefer_core=False)
        self.assertEqual(fallback.core_bridge.backend, "standalone")
        self.assertFalse(fallback.core_bridge.snapshot()["uses_core"])
        self.assertEqual(fallback.core_bridge.total_kula(), 12.0)

    def test_kula_conservation_demurrage_and_perishable_accounting(self):
        sim = ChibiTribesSim()
        bridge = sim.core_bridge
        self.assertEqual(bridge.total_kula(), 12.0)
        bridge.transfer_kula("zor", "mira", 3.0)  # Mira now holds 5 > soft cap 4
        bridge.sync_kula_actors(sim.actors)
        events = bridge.apply_kula_demurrage()
        self.assertTrue(events)
        self.assertEqual(bridge.total_kula(), 12.0)

        sim.interact_wildlife("crow", offer_item="berry")
        self.assertEqual(bridge.total_kula(), 12.0)
        self.assertEqual(
            round(sum(actor.kula for actor in sim.actors.values()), 4)
            + bridge.kula.balances["world_commons"],
            12.0,
        )

        sim.advance_cycle()
        self.assertEqual(bridge.perishable_events, 1)
        self.assertEqual(bridge.perishable_demurrage("SUMMER", 2), 2)
        self.assertEqual(bridge.total_kula(), 12.0)

    def test_seat6_trickster_audit_and_v9_tables_preserved(self):
        sim = ChibiTribesSim()
        bridge = sim.core_bridge
        r_hoard = sim.handle_utterance("mira", ["RED_FLAG"])
        self.assertEqual(r_hoard["outcome_tag"], "HOARD_CALLOUT")
        self.assertEqual(bridge.seat6_audits, 1)
        self.assertIsNotNone(bridge.seat6_last)

        r_clunk = sim.play_bonfire_jam_beat(
            "mira", note_glyph="CLOWN", is_trickster_clunker=True
        )
        self.assertEqual(r_clunk["outcome_tag"], "BONFIRE_TRICKSTER_SYNCOPATION")
        self.assertEqual(bridge.seat6_audits, 2)
        self.assertIn("core_engine", sim.snapshot())
        self.assertIsNotNone(bridge.snapshot()["kuramoto"]["samples"])

        tables = {
            row[0]
            for row in sim.store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for required in (
            "tribal_norms",
            "ecology_relations",
            "disharmony_knots",
            "petroglyphs",
            "custom_glyphs",
            "crafted_goods",
        ):
            self.assertIn(required, tables)


class TestEmbodiedUXMilestone15(unittest.TestCase):
    SHOCK_FACE = {"eye": 5, "brow": 1, "mouth": 1, "accent": 1}
    SMUG_FACE = {"eye": 0, "brow": 4, "mouth": 1, "accent": 3}
    NERVOUS_FACE = {"eye": 4, "brow": 1, "mouth": 3, "accent": 1}
    PLEA_FACE = {"eye": 2, "brow": 1, "mouth": 2, "accent": 1}

    def test_pose_auto_membrane_derivation_and_explicit_override(self):
        sim = ChibiTribesSim()
        expected = {
            "OPEN": "AURA_SKIN",
            "TOGETHER": "DASHED_SHELL",
            "BLOCK": "ROOT_BARRIER",
            "SOFTEN": "OSMOTIC_VEIL",
            "TRANCE": "SANCTUARY_SHELL",
        }
        for pose, membrane in expected.items():
            self.assertEqual(_derive_membrane_kind(pose, None), membrane)
            res = sim.handle_utterance("mira", ["WITNESS"], pose_id=pose)
            self.assertEqual(res["membrane_kind"], membrane)
            res_auto = sim.handle_utterance("mira", ["WITNESS"], pose_id=pose, membrane_kind="AUTO")
            self.assertEqual(res_auto["membrane_kind"], membrane)
        # Explicit overrides stay intact (protects the existing 14 tests)
        override = sim.handle_utterance("mira", ["WITNESS"], pose_id="BLOCK", membrane_kind="AURA_SKIN")
        self.assertEqual(override["membrane_kind"], "AURA_SKIN")
        # Legacy default pose still resolves to AURA_SKIN
        legacy = sim.handle_utterance("mira", ["WITNESS"])
        self.assertEqual(legacy["membrane_kind"], "AURA_SKIN")

    def test_embodied_tone_classification_and_bluff_surprise(self):
        reluctant = _classify_embodied_tone("BLOCK", self.NERVOUS_FACE)
        self.assertEqual(reluctant["tone"], "RELUCTANT_WARNING")
        self.assertTrue(reluctant["reluctant_warning"])
        bluff = _classify_embodied_tone("OPEN", self.SMUG_FACE)
        self.assertEqual(bluff["tone"], "TRICKSTER_BLUFF")
        self.assertTrue(bluff["trickster_bluff"])
        alarm = _classify_embodied_tone("BLOCK", self.SHOCK_FACE)
        self.assertEqual(alarm["tone"], "ALARM")
        self.assertTrue(alarm["alarm"])
        soft_plea = _classify_embodied_tone("SOFTEN", self.PLEA_FACE)
        self.assertEqual(soft_plea["tone"], "SOFT_PLEA")
        self.assertTrue(soft_plea["plea"])
        self.assertEqual(
            _classify_embodied_tone("OPEN", {"eye": 0, "brow": 0, "mouth": 0, "accent": 0})["tone"],
            "NEUTRAL",
        )

        sim = ChibiTribesSim()
        baseline = sim.handle_utterance("mira", ["WITNESS"], pose_id="OPEN")
        bluff_res = sim.handle_utterance(
            "mira", ["WITNESS"], pose_id="OPEN", face_spec=self.SMUG_FACE
        )
        self.assertEqual(bluff_res["embodied_tone"]["tone"], "TRICKSTER_BLUFF")
        self.assertGreater(bluff_res["jepa_surprise"], baseline["jepa_surprise"])

    def test_flare_expands_witnesses_spooks_wildlife_and_nudges_reciprocity(self):
        sim = ChibiTribesSim()
        baseline = sim.handle_utterance("mira", ["WITNESS"], pose_id="OPEN")
        self.assertEqual(sorted(baseline["witness_ids"]), sorted(["mira", "kael", "zor", "lina"]))

        # Seed high reciprocity: Mira shares fresh fish with Kael (credit 2.0)
        sim._add_item("fish", 1)
        share = sim.handle_utterance(
            "mira", ["GIVE", "FISH"], target_id="kael", items_used=["fish"]
        )
        self.assertEqual(share["outcome_tag"], "SHARED_FRESH_SURPLUS_SOCIAL_STORAGE")

        alarm_res = sim.handle_utterance(
            "mira", ["WITNESS"], pose_id="BLOCK", membrane_kind="AUTO",
            face_spec=self.SHOCK_FACE, is_flare=True,
        )
        self.assertTrue(alarm_res["is_flare"])
        self.assertEqual(alarm_res["embodied_tone"]["tone"], "ALARM")
        self.assertTrue(
            {"mira", "kael", "zor", "lina", "crow", "otter"}.issubset(set(alarm_res["witness_ids"]))
        )
        home_wildlife = [w for w in sim.wildlife if w["biome"] == "HOME_HEARTH"]
        self.assertEqual({w["id"] for w in home_wildlife}, {"crow", "otter"})
        self.assertTrue(all(w["mood"] == "SPOOKED" for w in home_wildlife))
        recent = sim.store.query_recent(limit=3)[-1]
        self.assertEqual(recent["pose_id"], "BLOCK")
        self.assertIn("crow", recent["witness_ids"])
        self.assertIn("spooked_wildlife", recent["speaker_state"])

        plea_res = sim.handle_utterance(
            "mira", ["PLEA", "HEARTH"], pose_id="SOFTEN", membrane_kind="AUTO",
            face_spec=self.PLEA_FACE, is_flare=True,
        )
        plea_replies = [
            r for r in plea_res["npc_replies"] if r.get("outcome_tag") == "FLARE_PLEA_ANSWERED"
        ]
        self.assertEqual(len(plea_replies), 1)
        self.assertEqual(plea_replies[0]["speaker_id"], "kael")
        # Idempotency guard: same-tick repeat does not spam duplicate plea replies
        self.assertTrue(sim._plea_nudge_already_emitted("mira", "kael"))
        self.assertEqual(sim.core_bridge.total_kula(), 12.0)

    def test_list_top_memes_orders_by_adopt_count_and_snapshot(self):
        sim = ChibiTribesSim()
        glyph_a = sim.store.register_custom_glyph(
            label="Meme A", author_id="mira", created_tick=2, base_anchors=["MEAL"],
            pixels=[3 if i % 3 == 0 else 0 for i in range(256)], kind="SLANG",
        )
        sim.store.register_custom_glyph(
            label="Meme B", author_id="mira", created_tick=3, base_anchors=["MEAL"],
            pixels=[5 if i % 4 == 0 else 0 for i in range(256)], kind="SLANG",
        )
        glyph_c = sim.store.register_custom_glyph(
            label="Meme C", author_id="mira", created_tick=4, base_anchors=["MEAL"],
            pixels=[6 if i % 5 == 0 else 0 for i in range(256)], kind="SLANG",
        )
        sim.store.adopt_custom_glyph(glyph_a["custom_id"])
        sim.store.adopt_custom_glyph(glyph_a["custom_id"])
        sim.store.adopt_custom_glyph(glyph_c["custom_id"])
        top = sim.store.list_top_memes(2)
        self.assertEqual([m["label"] for m in top], ["Meme A", "Meme C"])
        self.assertEqual(top[0]["adopt_count"], 3)
        self.assertEqual(len(top[0]["pixels"]), 256)
        self.assertTrue(all(64 <= m["atlas_slot"] <= 127 for m in top))
        self.assertEqual(sim.store.list_top_memes(0), [])
        snap = sim.snapshot()
        self.assertLessEqual(len(snap["top_memes"]), 4)
        self.assertEqual(snap["top_memes"][0]["label"], "Meme A")

    def test_pet_state_derived_and_pet_cue_persisted_in_comm_events(self):
        sim = ChibiTribesSim()
        snap = sim.snapshot()
        pet_state = snap["pet_state"]
        for key in ("gaze_target", "stance", "arousal", "last_cue_tick"):
            self.assertIn(key, pet_state)
        self.assertEqual(pet_state["gaze_target"], "kael")  # unresolved HUBRIS_BURNOUT knot
        self.assertEqual(pet_state["stance"], "ALERT")
        self.assertEqual(pet_state["last_cue_tick"], 0)
        self.assertIsNone(snap["pet_cue"])

        cue = sim.emit_pet_cue("mira")
        self.assertEqual(cue["outcome_tag"], "PET_CUE_SUGGESTED")
        self.assertEqual(cue["suggested_root"], "MEND")
        self.assertEqual(cue["suggested_pose"], "BLOCK")
        self.assertEqual(cue["pet_state"]["last_cue_tick"], cue["tick"])
        self.assertEqual(cue["state"]["pet_state"]["last_cue_tick"], cue["tick"])
        self.assertEqual(cue["state"]["pet_cue"]["pose_id"], "PET_CUE")
        self.assertEqual(cue["state"]["pet_cue"]["outcome_tag"], "PET_CUE_SUGGESTED")
        # Derived from persistent comm_events rows -> survives snapshot recomputation/restarts
        self.assertEqual(sim.snapshot()["pet_state"]["last_cue_tick"], cue["tick"])

    def test_milestone15_standalone_parity(self):
        runs = []
        for prefer_core in (True, False):
            sim = ChibiTribesSim(prefer_core=prefer_core)
            self.assertEqual(sim.core_bridge.total_kula(), 12.0)
            auto = sim.handle_utterance("mira", ["WITNESS"], pose_id="TOGETHER")
            bluff = sim.handle_utterance(
                "mira", ["WITNESS"], pose_id="OPEN", face_spec=self.SMUG_FACE
            )
            sim._add_item("fish", 1)
            sim.handle_utterance(
                "mira", ["GIVE", "FISH"], target_id="kael", items_used=["fish"]
            )
            flare = sim.handle_utterance(
                "mira", ["PLEA"], pose_id="SOFTEN", face_spec=self.PLEA_FACE, is_flare=True
            )
            cue = sim.emit_pet_cue("mira")
            sim.store.register_custom_glyph(
                label="Parity Meme", author_id="mira", created_tick=5,
                base_anchors=["MEAL"],
                pixels=[3 if i % 7 == 0 else 0 for i in range(256)], kind="SLANG",
            )
            runs.append({
                "auto": (auto["membrane_kind"], auto["embodied_tone"], auto["outcome_tag"]),
                "bluff": (bluff["jepa_surprise"], bluff["embodied_tone"]["tone"], bluff["outcome_tag"]),
                "flare": (flare["embodied_tone"]["tone"], flare["is_flare"], len(flare["npc_replies"])),
                "cue": (
                    cue["suggested_root"], cue["suggested_pose"], cue["pet_state"],
                    cue["pet_cue"]["outcome_tag"], cue["pet_cue"]["glyph_seq"],
                ),
                "memes": [(m["label"], m["adopt_count"]) for m in sim.store.list_top_memes(4)],
                "kula": sim.core_bridge.total_kula(),
                "uses_core": sim.core_bridge.snapshot()["uses_core"],
            })
        self.assertEqual(runs[0]["auto"], runs[1]["auto"])
        self.assertEqual(runs[0]["bluff"], runs[1]["bluff"])
        self.assertEqual(runs[0]["flare"], runs[1]["flare"])
        self.assertEqual(runs[0]["cue"], runs[1]["cue"])
        self.assertEqual(runs[0]["memes"], runs[1]["memes"])
        self.assertEqual(runs[0]["kula"], 12.0)
        self.assertEqual(runs[1]["kula"], 12.0)
        self.assertFalse(runs[1]["uses_core"])


class TestTribeCulturalPassportsMilestone3(unittest.TestCase):
    @staticmethod
    def _seed_camp_a(sim):
        slang_a = sim.store.register_custom_glyph(
            label="River Laugh", author_id="mira", created_tick=1,
            base_anchors=["FLOW", "KULA"],
            pixels=[3 if i % 2 == 0 else 0 for i in range(256)], kind="SLANG",
        )
        slang_b = sim.store.register_custom_glyph(
            label="Hearth Wink", author_id="mira", created_tick=2,
            base_anchors=["HEARTH", "CLOWN"],
            pixels=[5 if i % 3 == 0 else 0 for i in range(256)], kind="SLANG",
        )
        sim.store.adopt_custom_glyph(slang_a["custom_id"])
        ikaro = sim.store.register_custom_glyph(
            label="Island Weave", author_id="mira", created_tick=3,
            base_anchors=["RESONANCE", "FLOW"],
            pixels=[6 if i % 4 == 0 else 0 for i in range(256)], kind="IKARO_PATTERN",
        )
        sim.active_ikaro_id = ikaro["custom_id"]
        sim.store.carve_petroglyph(
            kind="ANTHEM", title="River Anthem",
            glyph_sig=["RESONANCE", "HEARTH", "FLOW"],
            season_stamp="D1 SPRING", tick=3,
            instruments_used=["bamboo_flute", "hand_drum"],
        )
        sim._add_item("woven_tunic", 1)
        offer = sim.post_hearth_keeper_offer("mira", "woven_tunic", want_item="fish", want_qty=2)
        return {"slang_a": slang_a, "slang_b": slang_b, "ikaro": ikaro, "offer": offer}

    @staticmethod
    def _minimal_passport(top_slang, active_ikaro=None, origin="clay_island"):
        packet = {
            "schema_version": 1,
            "origin_tribe_id": origin,
            "biome_id": "CLAY_ISLAND",
            "exported_at_tick": 4,
            "active_ikaro": active_ikaro,
            "top_slang": top_slang,
            "latest_anthem": None,
            "open_trade_offer": None,
        }
        packet["passport_hash"] = _passport_hash(packet)
        return packet

    def test_export_shape_budget_and_determinism(self):
        sim = ChibiTribesSim()
        seeds = self._seed_camp_a(sim)
        packet = sim.export_cultural_passport()
        raw = json.dumps(packet, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertLess(len(raw), PASSPORT_MAX_BYTES)
        self.assertEqual(packet["schema_version"], 1)
        self.assertEqual(packet["origin_tribe_id"], "home_hearth")
        self.assertEqual(packet["biome_id"], "HOME_HEARTH")
        self.assertEqual(packet["exported_at_tick"], sim.tick)
        self.assertEqual(len(packet["passport_hash"]), 12)
        self.assertEqual(packet["passport_hash"], _passport_hash(packet))
        self.assertEqual(packet["active_ikaro"]["custom_id"], seeds["ikaro"]["custom_id"])
        self.assertEqual(len(packet["active_ikaro"]["pixels"]), 256)
        self.assertTrue(set(packet["active_ikaro"]["pixels"]).issubset(set("01234567")))
        self.assertEqual(packet["active_ikaro"]["depth"], 0)
        self.assertTrue(packet["top_slang"])
        self.assertEqual(packet["top_slang"][0]["custom_id"], seeds["slang_a"]["custom_id"])
        self.assertTrue(packet.get("latest_anthem"))
        self.assertEqual(packet["latest_anthem"]["glyph_sig"][0], "RESONANCE")
        self.assertTrue(packet.get("open_trade_offer"))
        self.assertEqual(packet["open_trade_offer"]["offer_recipe_id"], "woven_tunic")
        self.assertEqual(packet["open_trade_offer"]["want_item"], "fish")
        self.assertEqual(packet, sim.export_cultural_passport())
        self.assertEqual(sim.core_bridge.total_kula(), 12.0)
    def test_round_trip_dock_lineage_braid_and_trade_mat(self):
        camp_a = ChibiTribesSim()
        self._seed_camp_a(camp_a)
        packet = camp_a.export_cultural_passport()
        camp_b = ChibiTribesSim()
        local_before = camp_b.store.get_custom_glyph(camp_b.active_ikaro_id)
        res = camp_b.import_cultural_passport(packet)
        self.assertEqual(res["outcome_tag"], "PASSPORT_IMPORTED_VISITOR_DOCKED")
        self.assertFalse(res["already_docked"])
        self.assertEqual(res["passport_hash"], packet["passport_hash"])
        self.assertEqual(res["visitor"]["origin_tribe_id"], "home_hearth")
        self.assertTrue(res["visitor"]["canoe"])
        glyphs = {g["custom_id"]: g for g in camp_b.store.list_custom_glyphs()}
        self.assertTrue(res["visitor"]["slang_ids"])
        for cid in res["visitor"]["slang_ids"]:
            self.assertEqual(glyphs[cid]["kind"], "SLANG")
            self.assertEqual(glyphs[cid]["origin_tribe_id"], "home_hearth")
        visitor_ikaro = glyphs[res["visitor"]["ikaro_id"]]
        self.assertEqual(visitor_ikaro["kind"], "IKARO_PATTERN")
        self.assertEqual(visitor_ikaro["origin_tribe_id"], "home_hearth")
        braided = res["braided_ikaro"]
        self.assertIsNotNone(braided)
        self.assertNotEqual(braided["custom_id"], local_before["custom_id"])
        self.assertNotEqual(braided["custom_id"], visitor_ikaro["custom_id"])
        self.assertEqual(braided["kind"], "IKARO_PATTERN")
        self.assertEqual(braided["parent_hash"], local_before["content_hash"])
        self.assertEqual(camp_b.active_ikaro_id, braided["custom_id"])
        self.assertEqual(glyphs[local_before["custom_id"]]["pixels"], local_before["pixels"])
        local_pix = local_before["pixels"]
        visitor_pix = visitor_ikaro["pixels"]
        braided_pix = braided["pixels"]
        for y in range(16):
            for x in range(16):
                idx = y * 16 + x
                expected = local_pix[idx] if y % 2 == 0 else (
                    visitor_pix[idx] if visitor_pix[idx] != 0 else local_pix[idx]
                )
                self.assertEqual(braided_pix[idx], expected)
        open_offers = camp_b.store.list_trade_offers(status="OPEN")
        visitor_offer = next(
            (o for o in open_offers
             if o["seller_id"] == res["visitor"]["visitor_id"]
             and o["offer_recipe_id"] == "woven_tunic"),
            None,
        )
        self.assertIsNotNone(visitor_offer)
        visitors = camp_b.snapshot()["visitors"]
        self.assertEqual(len(visitors), 1)
        self.assertEqual(visitors[0]["passport_hash"], packet["passport_hash"])
        self.assertEqual(camp_b.core_bridge.total_kula(), 12.0)
    def test_import_idempotent_and_rehydrated_from_comm_events(self):
        camp_a = ChibiTribesSim()
        self._seed_camp_a(camp_a)
        packet = camp_a.export_cultural_passport()
        camp_b = ChibiTribesSim()
        first = camp_b.import_cultural_passport(packet)
        glyphs_after_first = len(camp_b.store.list_custom_glyphs())
        offers_after_first = len(camp_b.store.list_trade_offers(status="OPEN"))
        tick_after_first = camp_b.tick
        rev_after_first = camp_b.state_rev
        second = camp_b.import_cultural_passport(packet)
        self.assertEqual(second["outcome_tag"], "PASSPORT_ALREADY_DOCKED")
        self.assertTrue(second["already_docked"])
        self.assertEqual(second["passport_hash"], first["passport_hash"])
        self.assertEqual(len(camp_b.store.list_custom_glyphs()), glyphs_after_first)
        self.assertEqual(len(camp_b.store.list_trade_offers(status="OPEN")), offers_after_first)
        self.assertEqual(camp_b.tick, tick_after_first)
        self.assertEqual(camp_b.state_rev, rev_after_first)
        self.assertEqual(len(camp_b.snapshot()["visitors"]), 1)
        self.assertEqual(camp_b.core_bridge.total_kula(), 12.0)
        # Restart rehydrates docked visitors from PASSPORT_IMPORT comm_events (no new table)
        restarted = ChibiTribesSim(store=camp_b.store)
        self.assertEqual(len(restarted.docked_visitors), 1)
        third = restarted.import_cultural_passport(packet)
        self.assertEqual(third["outcome_tag"], "PASSPORT_ALREADY_DOCKED")
        self.assertTrue(third["already_docked"])
        self.assertEqual(restarted.core_bridge.total_kula(), 12.0)

    def test_passport_self_parent_and_cycle_rejected_without_blocking_canoe(self):
        def make_pixels(seed):
            grid = [3 if i % seed == 0 else 0 for i in range(256)]
            return "".join(str(v) for v in grid), grid

        a_str, a_pix = make_pixels(2)
        b_str, b_pix = make_pixels(3)
        g_str, _ = make_pixels(5)
        ha, hb = _glyph_content_hash(a_pix), _glyph_content_hash(b_pix)
        cycle_packet = self._minimal_passport(
            top_slang=[
                {"custom_id": "usr_cyc_b", "label": "Cycle B", "origin_tribe_id": "clay_island",
                 "pixels": b_str, "parent_hash": ha, "depth": 1, "base_anchors": ["MEAL"]},
                {"custom_id": "usr_good", "label": "Clean", "origin_tribe_id": "clay_island",
                 "pixels": g_str, "parent_hash": "", "depth": 0, "base_anchors": ["MEAL"]},
            ],
            active_ikaro={
                "custom_id": "usr_cyc_a", "label": "Cycle A", "origin_tribe_id": "clay_island",
                "pixels": a_str, "parent_hash": hb, "depth": 1, "base_anchors": ["RESONANCE"],
            },
            origin="clay_island",
        )
        camp = ChibiTribesSim()
        res = camp.import_cultural_passport(cycle_packet)
        self.assertEqual(res["outcome_tag"], "PASSPORT_IMPORTED_VISITOR_DOCKED")
        reasons = {r["reason"] for r in res["rejected_items"]}
        self.assertEqual(reasons, {"lineage_cycle"})
        rejected_ids = {r["item_id"] for r in res["rejected_items"]}
        self.assertIn("usr_cyc_a", rejected_ids)
        self.assertIn("usr_cyc_b", rejected_ids)
        self.assertNotIn("usr_good", rejected_ids)
        labels = [g["label"] for g in camp.store.list_custom_glyphs()]
        self.assertIn("Clean", labels)
        self.assertNotIn("Cycle A", labels)
        self.assertNotIn("Cycle B", labels)
        self.assertIsNone(res["braided_ikaro"])
        self.assertEqual(camp.core_bridge.total_kula(), 12.0)
        again = camp.import_cultural_passport(cycle_packet)
        self.assertTrue(again["already_docked"])
        self.assertEqual(again["rejected_items"], res["rejected_items"])

        s_str, s_pix = make_pixels(7)
        hs = _glyph_content_hash(s_pix)
        self_packet = self._minimal_passport(
            top_slang=[
                {"custom_id": "usr_good2", "label": "Clean Two", "origin_tribe_id": "cedar_marsh",
                 "pixels": g_str, "parent_hash": "", "depth": 0, "base_anchors": ["MEAL"]},
            ],
            active_ikaro={
                "custom_id": "usr_self", "label": "Self Parent", "origin_tribe_id": "cedar_marsh",
                "pixels": s_str, "parent_hash": hs, "depth": 1, "base_anchors": ["RESONANCE"],
            },
            origin="cedar_marsh",
        )
        res2 = camp.import_cultural_passport(self_packet)
        self.assertEqual({r["reason"] for r in res2["rejected_items"]}, {"self_parent"})
        self.assertIsNone(res2["braided_ikaro"])
        self.assertEqual(camp.core_bridge.total_kula(), 12.0)
    def test_passport_lineage_depth_bounds_warn_and_strip(self):
        def make_pixels(seed):
            grid = [3 if i % seed == 0 else 0 for i in range(256)]
            return "".join(str(v) for v in grid), grid

        p1_str, _ = make_pixels(2)
        p2_str, _ = make_pixels(3)
        p3_str, _ = make_pixels(5)
        _p4_str, p4_pix = make_pixels(7)
        valid_parent = _glyph_content_hash(p4_pix)  # cross-camp ancestor need not exist locally
        packet = self._minimal_passport(
            top_slang=[
                {"custom_id": "usr_deep", "label": "Too Deep", "origin_tribe_id": "clay_island",
                 "pixels": p1_str, "parent_hash": valid_parent, "depth": 9, "base_anchors": ["MEAL"]},
                {"custom_id": "usr_badparent", "label": "Bad Parent", "origin_tribe_id": "clay_island",
                 "pixels": p2_str, "parent_hash": "zzzz-not-hex!", "depth": 1, "base_anchors": ["MEAL"]},
            ],
            active_ikaro={
                "custom_id": "usr_okdeep", "label": "Valid Deep", "origin_tribe_id": "clay_island",
                "pixels": p3_str, "parent_hash": valid_parent, "depth": 2, "base_anchors": ["RESONANCE"],
            },
            origin="clay_island",
        )
        camp = ChibiTribesSim()
        res = camp.import_cultural_passport(packet)
        self.assertEqual(res["rejected_items"], [])
        warnings = {w["item_id"]: w["reason"] for w in res["lineage_warnings"]}
        self.assertEqual(warnings.get("usr_deep"), "remix_depth_out_of_range")
        self.assertEqual(warnings.get("usr_badparent"), "malformed_parent_hash")
        by_label = {g["label"]: g for g in camp.store.list_custom_glyphs()}
        self.assertEqual(by_label["Too Deep"]["parent_hash"], "")
        self.assertEqual(by_label["Bad Parent"]["parent_hash"], "")
        self.assertEqual(by_label["Valid Deep"]["parent_hash"], valid_parent)
        self.assertEqual(camp.core_bridge.total_kula(), 12.0)

    def test_passport_packet_integrity_and_budget_guard(self):
        sim = ChibiTribesSim()
        base = sim.export_cultural_passport()
        bad_schema = dict(base, schema_version=2)
        bad_schema["passport_hash"] = _passport_hash(bad_schema)
        with self.assertRaises(ValueError):
            sim.import_cultural_passport(bad_schema)
        tampered = dict(base)
        tampered["passport_hash"] = "000000000000"
        with self.assertRaises(ValueError):
            sim.import_cultural_passport(tampered)
        bad_pixels = json.loads(json.dumps(base))
        bad_pixels["active_ikaro"]["pixels"] = "9" * 256
        bad_pixels.pop("passport_hash", None)
        bad_pixels["passport_hash"] = _passport_hash(bad_pixels)
        with self.assertRaises(ValueError):
            sim.import_cultural_passport(bad_pixels)
        oversized = json.loads(json.dumps(base))
        oversized["padding"] = "x" * 2000
        oversized.pop("passport_hash", None)
        oversized["passport_hash"] = _passport_hash(oversized)
        with self.assertRaises(ValueError):
            sim.import_cultural_passport(oversized)
        self.assertEqual(sim.snapshot()["visitors"], [])
        self.assertEqual(sim.tick, 0)
        self.assertEqual(sim.core_bridge.total_kula(), 12.0)
        sim.store.register_custom_glyph(
            label="L" * 200, author_id="mira", created_tick=1, base_anchors=["MEAL"],
            pixels=[3 if i % 2 == 0 else 0 for i in range(256)], kind="SLANG",
            meaning_hint="M" * 200,
        )
        packet = sim.export_cultural_passport()
        raw = json.dumps(packet, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertLess(len(raw), PASSPORT_MAX_BYTES)
    def test_passport_prefer_core_false_parity(self):
        results = []
        for prefer_core in (True, False):
            camp_a = ChibiTribesSim(prefer_core=prefer_core)
            self._seed_camp_a(camp_a)
            packet = camp_a.export_cultural_passport()
            camp_b = ChibiTribesSim(prefer_core=prefer_core)
            imp = camp_b.import_cultural_passport(packet)
            braided = imp["braided_ikaro"]
            results.append({
                "packet": packet,
                "hash": packet["passport_hash"],
                "outcome": imp["outcome_tag"],
                "origin": imp["visitor"]["origin_tribe_id"],
                "slang_count": len(imp["imported_slang"]),
                "braided_pixels": braided["pixels"] if braided else None,
                "parent_hash": braided["parent_hash"] if braided else None,
                "visitors": len(camp_b.snapshot()["visitors"]),
                "kula": camp_b.core_bridge.total_kula(),
                "uses_core": camp_b.core_bridge.snapshot()["uses_core"],
            })
        self.assertEqual(results[0]["packet"], results[1]["packet"])
        for key in ("hash", "outcome", "origin", "slang_count",
                    "braided_pixels", "parent_hash", "visitors"):
            self.assertEqual(results[0][key], results[1][key])
        self.assertEqual(results[0]["kula"], 12.0)
        self.assertEqual(results[1]["kula"], 12.0)
        self.assertFalse(results[1]["uses_core"])


class TestCampfireDirectorMilestone5(unittest.TestCase):
    @staticmethod
    def _boom(*args, **kwargs):
        raise AssertionError("director must not make a network call")

    def _beat(self, surprise=0.9, **overrides):
        beat = {
            "speaker_id": "mira",
            "target_id": "kael",
            "glyph_seq": ["RED_FLAG"],
            "pose_id": "BLOCK",
            "outcome_tag": "HOARD_CALLOUT",
            "jepa_surprise": surprise,
            "tick": 7,
        }
        beat.update(overrides)
        return beat

    def test_director_fallback_without_api_key(self):
        sim = ChibiTribesSim()
        rev_before = sim.state_rev
        tick_before = sim.tick
        res = generate_director_beat(sim, self._beat(), post_json=self._boom, api_key="", environ={})
        self.assertEqual(res["source"], "fallback")
        self.assertEqual(res["reason"], "no_api_key")
        self.assertTrue(1 <= len(res["glyph_seq"]) <= 3)
        for code in res["glyph_seq"]:
            self.assertIn(code, CODE_TO_ID)
        self.assertIn(res["pose_id"], relay_mod.DIRECTOR_ALLOWED_POSES)
        self.assertIn(res["face_preset"], relay_mod.DIRECTOR_ALLOWED_FACES)
        self.assertEqual(sim.state_rev, rev_before)
        self.assertEqual(sim.tick, tick_before)
        self.assertEqual(sim.core_bridge.total_kula(), 12.0)
        res_env = generate_director_beat(sim, self._beat(), post_json=self._boom, environ={})
        self.assertEqual((res_env["source"], res_env["reason"]), ("fallback", "no_api_key"))

    def test_director_gates_below_surprise_threshold(self):
        sim = ChibiTribesSim()
        self.assertEqual(DIRECTOR_SURPRISE_THRESHOLD, 0.7)
        low = generate_director_beat(
            sim, self._beat(surprise=0.69), post_json=self._boom, api_key="sk-test"
        )
        self.assertEqual(low["source"], "fallback")
        self.assertEqual(low["reason"], "below_threshold")
        self.assertEqual(sim.core_bridge.total_kula(), 12.0)
        calls = []

        def fake_post(url, body, headers, timeout):
            calls.append((url, body, headers, timeout))
            return {"choices": [{"message": {"content": (
                '{"glyph_seq":["CLOWN"],"pose_id":"OPEN","face_preset":"Smug","comedy_highlight":true}'
            )}}]}

        at_threshold = generate_director_beat(
            sim, self._beat(surprise=0.7), post_json=fake_post, api_key="sk-test", environ={}
        )
        self.assertEqual(at_threshold["source"], "openrouter")
        self.assertEqual(at_threshold["glyph_seq"], ["CLOWN"])
        self.assertEqual(len(calls), 1)
    def test_director_mocked_response_validation_and_lexicon(self):
        sim = ChibiTribesSim()
        captured = {}

        def fake_post(url, body, headers, timeout):
            captured.update({"url": url, "body": body, "headers": headers, "timeout": timeout})
            return {"choices": [{"message": {"content": json.dumps({
                "glyph_seq": ["side_eye", "CLOWN"],
                "pose_id": "block",
                "face_preset": "Smug",
                "comedy_highlight": True,
            })}}]}

        ok = generate_director_beat(sim, self._beat(), post_json=fake_post, api_key="sk-test", environ={})
        self.assertEqual(ok["source"], "openrouter")
        self.assertEqual(ok["glyph_seq"], ["SIDE_EYE", "CLOWN"])
        self.assertEqual(ok["pose_id"], "BLOCK")
        self.assertEqual(ok["face_preset"], "Smug")
        self.assertTrue(ok["comedy_highlight"])
        self.assertEqual(ok["speaker_id"], "kael")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer sk-test")
        prompt_msg = captured["body"]["messages"][1]["content"]
        self.assertLessEqual(len(prompt_msg), DIRECTOR_MAX_PROMPT_CHARS)
        self.assertGreater(captured["timeout"], 0.0)
        self.assertLessEqual(captured["timeout"], 8.0)

        def fake_reply(content):
            return lambda *args, **kwargs: {"choices": [{"message": {"content": content}}]}

        bogus = generate_director_beat(
            sim, self._beat(), post_json=fake_reply('{"glyph_seq":["NOT_A_GLYPH"]}'),
            api_key="sk-test", environ={},
        )
        self.assertEqual((bogus["source"], bogus["reason"]), ("fallback", "invalid_glyph_codes"))
        four = generate_director_beat(
            sim, self._beat(),
            post_json=fake_reply('{"glyph_seq":["CLOWN","HEARTH","MEND","FISH"]}'),
            api_key="sk-test", environ={},
        )
        self.assertEqual((four["source"], four["reason"]), ("fallback", "invalid_glyph_codes"))
        mal = generate_director_beat(
            sim, self._beat(), post_json=fake_reply("not json at all"),
            api_key="sk-test", environ={},
        )
        self.assertEqual((mal["source"], mal["reason"]), ("fallback", "malformed_response"))

        def fake_net_error(*args, **kwargs):
            raise OSError("offline")

        net = generate_director_beat(
            sim, self._beat(), post_json=fake_net_error, api_key="sk-test", environ={}
        )
        self.assertEqual((net["source"], net["reason"]), ("fallback", "network_error"))
        hostile = generate_director_beat(
            sim, self._beat(),
            post_json=fake_reply(json.dumps({
                "glyph_seq": ["HEARTH"], "pose_id": "DROP TABLE", "face_preset": "<script>",
            })),
            api_key="sk-test", environ={},
        )
        self.assertEqual(hostile["source"], "openrouter")
        self.assertEqual(hostile["pose_id"], "OPEN")
        self.assertEqual(hostile["face_preset"], "Neutral")
        self.assertEqual(sim.state_rev, 1)
        self.assertEqual(sim.tick, 0)
        self.assertEqual(sim.core_bridge.total_kula(), 12.0)

    def test_director_http_endpoint_fallback_offline(self):
        sim = ChibiTribesSim()
        hub = RoomBroadcaster()
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(sim, hub))
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            body = json.dumps({"beat": self._beat()}).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/director/beat",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}):
                with urllib.request.urlopen(req, timeout=5) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload["source"], "fallback")
            self.assertEqual(payload["reason"], "no_api_key")
            self.assertEqual(sim.state_rev, 1)
            self.assertEqual(sim.tick, 0)
            self.assertEqual(sim.core_bridge.total_kula(), 12.0)
        finally:
            server.shutdown()
            server.server_close()


class TestWireCodecParityMilestone6(unittest.TestCase):
    # Python-generated 22-byte vectors; must match web_client/wire_codec.js verbatim.
    VECTORS = [
        (
            "baseline_sanctuary",
            {
                "lamport_clock": 305, "speaker_hash16": 4386, "target_hash16": 13124,
                "pose_id": 1, "eye": 2, "brow": 3, "mouth": 4, "accent": 5,
                "membrane_kind": "SANCTUARY_SHELL",
                "glyph_ids": [52, 54, 55, 62], "world_pin_id": 4,
            },
            "010000013111223344012345443436373e04b83c4161",
        ),
        (
            "zeroed_aura",
            {
                "lamport_clock": 0, "speaker_hash16": 0, "target_hash16": 0,
                "pose_id": 0, "eye": 0, "brow": 0, "mouth": 0, "accent": 0,
                "membrane_kind": "AURA_SKIN", "glyph_ids": [], "world_pin_id": 0,
            },
            "01000000000000000000000000ffffffff00b194714e",
        ),
        (
            "custom_high_root",
            {
                "lamport_clock": 4294967295, "speaker_hash16": 43981, "target_hash16": 1,
                "pose_id": 255, "eye": 5, "brow": 5, "mouth": 5, "accent": 6,
                "membrane_kind": "ROOT_BARRIER",
                "glyph_ids": [0, 63, 64, 127], "world_pin_id": 200,
            },
            "01ffffffffabcd0001ff555624003f407fc8063634a7",
        ),
        (
            "dashed_boundary",
            {
                "lamport_clock": 42, "speaker_hash16": 3855, "target_hash16": 61680,
                "pose_id": 3, "eye": 1, "brow": 0, "mouth": 1, "accent": 2,
                "membrane_kind": "DASHED_SHELL",
                "glyph_ids": [0, 4], "world_pin_id": 255,
            },
            "010000002a0f0ff0f0031012120004ffffff2fc4e882",
        ),
        (
            "osmotic_veil_high_glyph",
            {
                "lamport_clock": 7, "speaker_hash16": 1, "target_hash16": 2,
                "pose_id": 2, "eye": 4, "brow": 1, "mouth": 3, "accent": 6,
                "membrane_kind": "OSMOTIC_VEIL",
                "glyph_ids": [200], "world_pin_id": 0,
            },
            "01000000070001000202413631c8ffffff00975c8ddf",
        ),
        (
            "mask_truncation_root",
            {
                "lamport_clock": 8589934591, "speaker_hash16": 74565, "target_hash16": 109517,
                "pose_id": 511, "eye": 31, "brow": 47, "mouth": 63, "accent": 79,
                "membrane_kind": "ROOT_BARRIER",
                "glyph_ids": [53], "world_pin_id": 511,
            },
            "01ffffffff2345abcdffffff2135ffffffffc188a933",
        ),
    ]

    @staticmethod
    def _masked(fields):
        f = dict(fields)
        f["lamport_clock"] = int(f.get("lamport_clock", 0)) & 0xFFFFFFFF
        f["speaker_hash16"] = int(f.get("speaker_hash16", 0)) & 0xFFFF
        f["target_hash16"] = int(f.get("target_hash16", 0)) & 0xFFFF
        f["pose_id"] = int(f.get("pose_id", 0)) & 0xFF
        f["eye"] = int(f.get("eye", 0)) & 0xF
        f["brow"] = int(f.get("brow", 0)) & 0xF
        f["mouth"] = int(f.get("mouth", 0)) & 0xF
        f["accent"] = int(f.get("accent", 0)) & 0xF
        f["world_pin_id"] = int(f.get("world_pin_id", 0)) & 0xFF
        f["glyph_ids"] = tuple(f.get("glyph_ids", []))
        return f

    def test_wire_vectors_match_python_and_js(self):
        js_text = (
            Path(__file__).resolve().parents[1] / "web_client" / "wire_codec.js"
        ).read_text(encoding="utf-8")
        for label, fields, hexstr in self.VECTORS:
            raw = pack_utterance_binary(WireUtterance(**fields))
            self.assertEqual(len(raw), 22, label)
            self.assertLessEqual(len(raw), 24, label)
            self.assertEqual(raw.hex(), hexstr, label)
            expected = WireUtterance(**self._masked(fields))
            self.assertEqual(unpack_utterance_binary(raw), expected, label)
            self.assertEqual(pack_utterance_binary(expected), raw, label)
            self.assertIn(hexstr, js_text, f"JS hex drift for {label}")
            self.assertIn(f'"{label}"', js_text)
            self.assertLessEqual(len(bytes.fromhex(hexstr)), 24)
    def test_wire_codec_error_bounds(self):
        base_fields = dict(self.VECTORS[0][1])
        raw = bytearray(pack_utterance_binary(WireUtterance(**base_fields)))
        corrupt_body = bytearray(raw)
        corrupt_body[17] ^= 0x01
        with self.assertRaises(ValueError):
            unpack_utterance_binary(bytes(corrupt_body))
        corrupt_crc = bytearray(raw)
        corrupt_crc[-1] ^= 0x80
        with self.assertRaises(ValueError):
            unpack_utterance_binary(bytes(corrupt_crc))
        with self.assertRaises(ValueError):
            unpack_utterance_binary(bytes(raw[:-1]))
        with self.assertRaises(ValueError):
            unpack_utterance_binary(bytes(raw) + b"\x00")
        bad_version = bytearray(raw)
        bad_version[0] = 2
        bad_version[18:22] = struct.pack("!I", zlib.crc32(bytes(bad_version[:18])) & 0xFFFFFFFF)
        with self.assertRaises(ValueError):
            unpack_utterance_binary(bytes(bad_version))
        bad_membrane = bytearray(raw)
        bad_membrane[12] = (5 << 4) | (bad_membrane[12] & 0x0F)
        bad_membrane[18:22] = struct.pack(
            "!I", zlib.crc32(bytes(bad_membrane[:18])) & 0xFFFFFFFF
        )
        with self.assertRaises((KeyError, ValueError)):
            unpack_utterance_binary(bytes(bad_membrane))
        with self.assertRaises(ValueError):
            pack_utterance_binary(
                WireUtterance(**dict(base_fields, glyph_ids=(0, 1, 2, 3, 4)))
            )
        with self.assertRaises(Exception):
            pack_utterance_binary(WireUtterance(**dict(base_fields, glyph_ids=(256,))))
        with self.assertRaises(Exception):
            pack_utterance_binary(
                WireUtterance(**dict(base_fields, membrane_kind="NO_SUCH_MEMBRANE"))
            )

    def test_p2p_scaffolds_present_and_default_transport_unchanged(self):
        root = Path(__file__).resolve().parents[1] / "web_client"
        wire_js = (root / "wire_codec.js").read_text(encoding="utf-8")
        transport_js = (root / "transport.js").read_text(encoding="utf-8")
        for token in (
            "WIRE_VERSION = 1", "WIRE_SIZE = 22", "0xEDB88320",
            "packUtteranceBinary", "unpackUtteranceBinary",
            "verifyWireParityVectors", "MEMBRANE_CODES", "WIRE_PARITY_VECTORS",
        ):
            self.assertIn(token, wire_js)
        for token in (
            "ENVELOPE_FIELDS", "Ed25519EnvelopeSigner", "isSupported",
            'exportKey("raw"', "importKey(", "prev_hash", "payload_b64",
            "author_pubkey", "event_id", "sig", "_postSignedEnvelope",
            "envelopeSigner = options.envelopeSigner || null",
            "envelopeStatus", "verifyEnvelope", "isEnvelope",
        ):
            self.assertIn(token, transport_js)
        # Default _post stays plain JSON; no envelope wrapping on the LAN path
        self.assertIn("body: JSON.stringify(payload)", transport_js)
        self.assertNotIn("JSON.stringify(envelope)", transport_js)
        for method in (
            "sendUtterance(payload)", "fetchPassport()", "emitPetCue(payload)",
            "subscribeSync(", "disconnectSync(",
        ):
            self.assertIn(method, transport_js)
        fallback = ChibiTribesSim(prefer_core=False)
        self.assertEqual(fallback.core_bridge.total_kula(), 12.0)
        self.assertFalse(fallback.core_bridge.snapshot()["uses_core"])


if __name__ == "__main__":
    unittest.main()
