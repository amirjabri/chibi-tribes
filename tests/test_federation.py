"""Federation: tamper-evident frames, the non-sacrifice policy, and islanding.

The claims under test are the ones that make a mesh safe to run unattended:

* a frame modified in transit is refused, not averaged in;
* aid is clamped by the coupling budget *and* the donor's own safety margin, so
  a donor can never donate itself into breach;
* an islanded node stays sealed until it has genuinely recovered (hysteresis);
* when one settlement collapses, the others' barriers do not move at all.

Run with::

    python -m unittest tests.test_federation -v
"""

from __future__ import annotations

import unittest

from backend.glyphlang.federation import (
    DONOR_FLOOR,
    ISLAND_FLOOR,
    RECOVER_FLOOR,
    EnvelopeError,
    InMemoryTransport,
    MeshGateway,
    MeshNode,
    decide,
    open_frame,
    seal_frame,
)
from backend.glyphlang.presets import get_preset
from backend.glyphlang.radical_grammar import STOCK_MIN


def node(node_id: str, preset: str, transport=None) -> MeshNode:
    return MeshNode(node_id, get_preset(preset), transport)


def starve(mesh_node: MeshNode) -> None:
    mesh_node.set_stocks({"A": STOCK_MIN, "M": STOCK_MIN, "B": STOCK_MIN})


class EnvelopeTests(unittest.TestCase):
    def test_round_trip(self):
        frame = seal_frame({"node": "highland", "h": 0.31}, sender="highland")
        self.assertEqual(frame["v"], 1)
        self.assertEqual(open_frame(frame), {"node": "highland", "h": 0.31})

    def test_tampering_is_refused(self):
        frame = seal_frame({"node": "highland", "h": 0.31}, sender="highland")
        frame["payload"] = {"node": "highland", "h": 9.9}
        with self.assertRaises(EnvelopeError) as caught:
            open_frame(frame)
        self.assertIn("digest", str(caught.exception))

    def test_wrong_version_is_refused(self):
        frame = seal_frame({"node": "highland", "h": 0.31})
        frame["v"] = 99
        with self.assertRaises(EnvelopeError):
            open_frame(frame)

    def test_missing_payload_is_refused(self):
        with self.assertRaises(EnvelopeError):
            open_frame({"v": 1, "sender": "x", "digest": "0" * 64})

    def test_sealing_a_non_object_is_refused(self):
        with self.assertRaises(EnvelopeError):
            seal_frame(["not", "an", "object"])


class PolicyTests(unittest.TestCase):
    def test_a_breaching_neighbour_gets_help(self):
        decision = decide(0.50, 0.01)
        self.assertEqual(decision.action, "aid")
        self.assertEqual(decision.form, "form_6")
        self.assertAlmostEqual(decision.flux, 0.05, places=6)
        self.assertAlmostEqual(decision.weight, 1.0, places=6)
        self.assertFalse(decision.islanded)

    def test_aid_never_exceeds_the_request(self):
        self.assertAlmostEqual(decide(0.50, 0.01, requested=0.01).flux, 0.01, places=6)

    def test_a_thin_donor_refuses(self):
        self.assertEqual(decide(DONOR_FLOOR - 0.02, 0.01).action, "hold")

    def test_a_breaching_node_pinches_and_islands(self):
        decision = decide(ISLAND_FLOOR - 0.005, 0.50)
        self.assertEqual(decision.action, "pinch")
        self.assertEqual(decision.form, "form_8")
        self.assertEqual(decision.flux, 0.0)
        self.assertTrue(decision.islanded)

    def test_islanding_has_hysteresis(self):
        still = decide(RECOVER_FLOOR - 0.01, 0.50, islanded=True)
        self.assertTrue(still.islanded)
        self.assertEqual(still.action, "pinch")
        recovered = decide(RECOVER_FLOOR + 0.01, 0.50, islanded=True)
        self.assertFalse(recovered.islanded)

    def test_a_healthy_neighbour_is_left_alone(self):
        self.assertEqual(decide(0.50, 0.40).action, "hold")


class MeshTests(unittest.TestCase):
    def mesh(self, transport=None):
        transport = transport or InMemoryTransport()
        gateway = MeshGateway(
            [
                node("highland", "watershed", transport),
                node("valley", "lab", transport),
                node("estuary", "neighborhood", transport),
            ],
            transport,
        )
        return gateway, transport

    def test_region_gate_is_the_weakest_node(self):
        gateway, _ = self.mesh()
        values = [member.h() for member in gateway.nodes.values()]
        self.assertAlmostEqual(gateway.region_h(), min(values), places=9)
        self.assertEqual(gateway.safe(), gateway.region_h() >= 0.05)

    def test_every_frame_reaches_everyone_but_its_sender(self):
        gateway, _ = self.mesh()
        list(gateway.broadcast())
        delivered = gateway.poll()
        self.assertEqual(len(delivered), 6)  # 3 senders x 2 receivers
        for row in delivered:
            self.assertNotEqual(row["node"], row["from"])

    def test_a_collapsed_node_is_isolated(self):
        gateway, _ = self.mesh()
        starve(gateway.nodes["highland"])
        isolated = gateway.isolate_breached()
        self.assertIn("highland", isolated)
        self.assertTrue(gateway.nodes["highland"].islanded)
        self.assertFalse(gateway.safe())

    def test_collapse_does_not_propagate(self):
        gateway, _ = self.mesh()
        before = {key: member.h() for key, member in gateway.nodes.items()}
        starve(gateway.nodes["highland"])
        list(gateway.broadcast())
        gateway.poll()
        gateway.isolate_breached()
        after = {key: member.h() for key, member in gateway.nodes.items()}
        # The collapsed node falls; the survivors do not move at all.
        self.assertLess(after["highland"], before["highland"])
        self.assertAlmostEqual(after["valley"], before["valley"], places=9)
        self.assertAlmostEqual(after["estuary"], before["estuary"], places=9)

    def test_a_recovered_node_reopens_its_valves(self):
        gateway, _ = self.mesh()
        member = gateway.nodes["valley"]
        member.valves["highland"] = True
        starve(member)
        gateway.isolate_breached()
        self.assertTrue(member.islanded)
        self.assertFalse(member.valves["highland"])
        member.reopen()
        self.assertFalse(member.islanded)
        self.assertTrue(member.valves["highland"])

    def test_state_reports_the_region(self):
        gateway, _ = self.mesh()
        state = gateway.state()
        self.assertEqual(sorted(state["nodes"]), ["estuary", "highland", "valley"])
        self.assertIn("region_h", state)
        self.assertIn("safe", state)


if __name__ == "__main__":
    unittest.main()

