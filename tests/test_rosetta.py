"""Tests for P7: serialization injectivity and the deterministic blind test.

Run with::

    python -m unittest discover -s tests -v

Nothing here touches the network; ``harvest_offline`` is asserted to be silent
by poisoning ``httpx.AsyncClient`` for the duration of the call.
"""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from backend.glyphlang import rosetta_harvester as rh
from backend.glyphlang.presets import PRESETS, get_preset
from backend.glyphlang.radical_grammar import GLYPHS, RADICALS, WAZN
from backend.glyphlang.serialize import (
    VESSEL_ORDER,
    quantise_stock,
    serialize_state,
    state_digest,
    state_tuple,
)

FORMS = ["form_8", "form_5", "form_10", "form_6"]


def corpus():
    """The full assertable corpus: roots + 39x3 lattice + traces + synthetics."""
    return (
        rh.preset_states()
        + rh.lattice_states()
        + rh.trace_states()
        + rh.synthetic_states()
    )


def retitled(triad, **fields):
    holons = {
        key: triad.holons[key].model_copy(update=fields) for key in VESSEL_ORDER
    }
    return triad.model_copy(update={"holons": holons})


class AlphabetTests(unittest.TestCase):
    def test_radical_and_operator_pictograms_are_disjoint(self):
        radicals = {glyph.pictogram for glyph in GLYPHS.values()}
        operators = {operator.pictogram for operator in WAZN.values()}
        self.assertEqual(radicals & operators, set())

    def test_quantise_stock_buckets_onto_one_percent(self):
        self.assertEqual(quantise_stock(0.3239), 32)
        self.assertEqual(quantise_stock(0.3261), 33)
        # Out-of-range values clamp onto the vessel bounds.
        self.assertEqual(quantise_stock(-5.0), int(round(0.05 * 100)))
        self.assertEqual(quantise_stock(5.0), int(round(0.98 * 100)))

    def test_state_tuple_has_the_documented_order(self):
        triad = get_preset("neighborhood")
        holon = triad.holons["A"]
        crown, wall, subject, bucket, affect, base, wazn = state_tuple(holon, triad.wazn)
        self.assertEqual(crown, holon.crown)
        self.assertEqual(wall, holon.wall)
        self.assertEqual(subject, holon.subject)
        self.assertEqual(bucket, quantise_stock(holon.stock))
        self.assertEqual(affect, holon.affect)
        self.assertEqual(base, holon.base)
        self.assertEqual(wazn, triad.wazn)


class InjectivityTests(unittest.TestCase):
    def test_corpus_covers_every_lattice_holon(self):
        states = rh.lattice_states()
        self.assertEqual(len(states), 39 * len(PRESETS))
        self.assertEqual(len(rh.trace_states()), 4 * len(PRESETS))

    def test_no_formula_or_digest_collisions_across_the_corpus(self):
        report = rh.collision_report(corpus())
        self.assertGreaterEqual(report["states"], 177)
        self.assertEqual(report["formula_collisions"], 0, report)
        self.assertEqual(report["digest_collisions"], 0, report)
        # Distinct pictures < states only where two states are genuinely equal.
        self.assertGreaterEqual(report["formulas"], 160)

    def test_every_slot_value_produces_a_distinct_picture(self):
        triad = get_preset("neighborhood")
        seen = {serialize_state(triad)}
        for slot in ("crown", "wall", "affect", "base"):
            current = getattr(triad.holons["A"], slot)
            for glyph in RADICALS[slot]:
                if glyph.key == current:
                    continue  # identical state, so identical picture by design
                holons = dict(triad.holons)
                holons["A"] = holons["A"].model_copy(update={slot: glyph.key})
                formula = serialize_state(triad.model_copy(update={"holons": holons}))
                self.assertNotIn(formula, seen, "%s=%s collided" % (slot, glyph.key))
                seen.add(formula)
        for operator in WAZN:
            if operator == triad.wazn:
                continue
            formula = serialize_state(triad, operator)
            self.assertNotIn(formula, seen, "operator %s collided" % operator)
            seen.add(formula)

    def test_stock_buckets_are_distinguishable(self):
        triad = get_preset("neighborhood")
        seen = set()
        for bucket in range(5, 99):
            holons = dict(triad.holons)
            holons["B"] = holons["B"].model_copy(update={"stock": bucket / 100.0})
            formula = serialize_state(triad.model_copy(update={"holons": holons}))
            self.assertNotIn(formula, seen, "bucket %d collided" % bucket)
            seen.add(formula)

    def test_encoding_is_blind_to_text_and_decoration(self):
        triad = get_preset("lab")
        base_formula = serialize_state(triad)
        base_digest = state_digest(triad)
        decorated = retitled(
            triad, title="Completely different words", color="#ff00aa"
        )
        self.assertEqual(serialize_state(decorated), base_formula)
        self.assertEqual(state_digest(decorated), base_digest)
        # ...while the whole-model digest does change, as documented.
        from backend.glyphlang.radical_grammar import triad_digest

        self.assertNotEqual(triad_digest(decorated), triad_digest(triad))


class BlindReconstructionTests(unittest.TestCase):
    def test_formula_round_trips_through_the_decoder(self):
        for name in PRESETS:
            triad = get_preset(name)
            formula = serialize_state(triad)
            decoded = rh.blind_decode(formula)
            self.assertEqual(decoded["wazn"], triad.wazn)
            for key in VESSEL_ORDER:
                vessel = decoded["vessels"][key]
                holon = triad.holons[key]
                self.assertEqual(vessel["crown"], holon.crown)
                self.assertEqual(vessel["wall"], holon.wall)
                self.assertEqual(vessel["affect"], holon.affect)
                self.assertEqual(vessel["base"], holon.base)
                self.assertEqual(vessel["subject"], holon.subject)
                self.assertEqual(vessel["bucket"], quantise_stock(holon.stock))

    def test_binding_party_is_recovered_from_the_picture_alone(self):
        for name in PRESETS:
            triad = get_preset(name)
            result = rh.reconstruction_cosine(triad)
            self.assertTrue(result["binding_agrees"], (name, result))
            self.assertLessEqual(result["h_delta"], rh.H_TOLERANCE, name)

    def test_operator_chain_is_recovered_from_trace_formulas(self):
        for name in PRESETS:
            formulas = [serialize_state(t) for _, _, t in rh.trace_states([name])]
            self.assertEqual(rh.recover_operator_sequence(formulas), FORMS, name)

    def test_semantic_reconstruction_clears_the_eighty_percent_bar(self):
        scores = []
        for name in PRESETS:
            scores.append(rh.reconstruction_cosine(get_preset(name))["cosine"])
        for _, _, triad in rh.trace_states():
            scores.append(rh.reconstruction_cosine(triad)["cosine"])
        self.assertGreaterEqual(
            min(scores), 0.80, "worst cosine %.4f" % min(scores)
        )

    def test_decoder_rejects_a_corrupt_formula(self):
        with self.assertRaises(ValueError):
            rh.blind_decode("not|a|formula")
        triad = get_preset("lab")
        broken = serialize_state(triad).replace(WAZN[triad.wazn].pictogram, "\u2620")
        with self.assertRaises(ValueError):
            rh.blind_decode(broken)


class PersistenceTests(unittest.TestCase):
    def test_memory_store_round_trip(self):
        store = rh.RosettaStore(":memory:")
        try:
            self.assertEqual(store.count(), 0)
            store.add(
                rh.RosettaEntry(
                    preset="lab",
                    step=0,
                    formula="x",
                    digest="y",
                    state="{}",
                    binding="A",
                    source="preset",
                    cosine=0.9,
                )
            )
            self.assertEqual(store.count(), 1)
            rows = store.recent(5)
            self.assertEqual(rows[0]["binding"], "A")
            self.assertAlmostEqual(rows[0]["cosine"], 0.9)
        finally:
            store.close()

    def test_harvest_persists_only_verified_states(self):
        store = rh.RosettaStore(":memory:")
        try:
            states = rh.preset_states(["neighborhood"]) + rh.trace_states(["neighborhood"])
            summary = rh.harvest(states, store)
            self.assertEqual(summary["stored"], len(states))
            self.assertEqual(summary["skipped"], 0)
            self.assertEqual(store.count(), len(states))
        finally:
            store.close()


class OfflineAndSpendTests(unittest.TestCase):
    def test_offline_harvest_never_constructs_an_http_client(self):
        store = rh.RosettaStore(":memory:")
        try:
            with mock.patch(
                "httpx.AsyncClient", side_effect=AssertionError("network attempted")
            ):
                summary = rh.harvest_offline(
                    store, presets=["neighborhood"], with_synthetic=False
                )
        finally:
            store.close()
        self.assertEqual(summary["mode"], "offline")
        self.assertGreater(summary["stored"], 0)
        self.assertGreaterEqual(summary["worst_cosine"], 0.80)

    def test_live_without_a_cap_is_refused_by_the_cli(self):
        with mock.patch("builtins.print"):
            self.assertEqual(rh.main(["--live", "--db", ":memory:"]), 2)

    def test_live_without_a_key_raises_instead_of_spending(self):
        store = rh.RosettaStore(":memory:")
        try:
            with mock.patch(
                "backend.settings.settings",
                mock.Mock(configured=False),
            ):
                with self.assertRaises(rh.SpendCapExceeded):
                    asyncio.run(rh.harvest_live(store, 1))
        finally:
            store.close()

    def test_spend_cap_charges_before_calling_out(self):
        store = rh.RosettaStore(":memory:")
        calls = []

        async def fake_propose(prompt, triad, **kwargs):
            calls.append(triad)
            return mock.Mock(source="deterministic", plans=[])

        try:
            with mock.patch(
                "backend.settings.settings", mock.Mock(configured=True)
            ), mock.patch(
                "backend.glyphlang.llm_plan.propose_plan", fake_propose
            ):
                summary = asyncio.run(rh.harvest_live(store, 3))
        finally:
            store.close()
        self.assertEqual(summary["calls"], 3)
        self.assertEqual(len(calls), 3)
        self.assertEqual(summary["stored"], 0)


if __name__ == "__main__":
    unittest.main()
