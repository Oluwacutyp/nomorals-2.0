"""Host sender-identity binding: the gateway-verified sender,
not a caller-supplied string, decides whose player/owner a
tool call acts as. No host turn = operator path unchanged;
live host turn + mismatched claim = refused, nothing executed.
"""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from nomorals.tools import devon_agent as devon_agent_mod
from nomorals.tools import economy as economy_mod
from nomorals.tools import septorch as septorch_mod
from nomorals.tools.registry import ToolRegistry


def _registry(loop_ctx=None):
    ctx = SimpleNamespace(loop_ctx=loop_ctx) if loop_ctx else None
    reg = ToolRegistry(ctx)
    septorch_mod.register(reg)
    devon_agent_mod.register(reg)
    economy_mod.register(reg)
    return reg


def _fn(reg, name):
    return reg._tools[name].fn


GROUP = {"platform": "whatsapp", "sender_id": "2348030000001",
         "person_id": "person-ada", "chat_kind": "group",
         "chat_key": "wa:group1", "owner_identity": False,
         "private_audience": False, "message_id": "msg-1"}
OWNER_DM = {"platform": "telegram", "sender_id": "4242",
            "person_id": "person-owner", "chat_kind": "dm",
            "chat_key": "tg:4242", "owner_identity": True,
            "private_audience": True, "message_id": "msg-9"}


class TestBindHelper(unittest.TestCase):
    def test_no_host_claim_passes_through(self):
        reg = _registry()
        bound, err, host = reg.bind_host_identity("Ada")
        self.assertEqual((bound, err, host), ("Ada", None, None))

    def test_absent_claim_fills_from_host(self):
        reg = _registry(GROUP)
        bound, err, _ = reg.bind_host_identity("")
        self.assertEqual(bound, "whatsapp:2348030000001")
        self.assertIsNone(err)

    def test_aliases_canonicalise(self):
        reg = _registry(GROUP)
        for claim in ("2348030000001", "person-ada",
                      "WhatsApp:2348030000001"):
            bound, err, _ = reg.bind_host_identity(claim)
            self.assertEqual(bound, "whatsapp:2348030000001")
            self.assertIsNone(err)

    def test_mismatch_refused_claim_not_echoed(self):
        reg = _registry(GROUP)
        bound, err, _ = reg.bind_host_identity("victim-name")
        self.assertEqual(bound, "")
        self.assertEqual(err["error"], "host_sender_mismatch")
        self.assertNotIn("victim-name", str(err))

    def test_devon_only_owner_private(self):
        reg = _registry(GROUP)
        _, err, _ = reg.bind_host_identity("devon",
                                           allow_devon=True)
        self.assertEqual(err["error"], "host_sender_mismatch")
        reg = _registry(OWNER_DM)
        bound, err, _ = reg.bind_host_identity("devon",
                                               allow_devon=True)
        self.assertEqual((bound, err), ("devon", None))

    def test_live_turn_without_sender_fails_closed(self):
        reg = _registry({"platform": "whatsapp", "sender_id": "",
                         "chat_kind": "group"})
        _, err, host = reg.bind_host_identity("Ada")
        self.assertEqual(err["error"], "host_sender_unverified")
        self.assertTrue(host["invalid"])


class TestSeptorchBinding(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "NM_SEPTORCH_STORE": os.path.join(self.td.name,
                                              "sept.json")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def test_group_member_cannot_act_as_other_player(self):
        fn = _fn(_registry(GROUP), "septorch")
        out = fn(action="join", player="victim")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "host_sender_mismatch")
        # State unchanged: the victim was never joined, and the
        # sender joining as themselves works.
        out = fn(action="join")
        self.assertTrue(out["ok"], out)
        out = fn(action="balance", player="victim")
        self.assertFalse(out["ok"])

    def test_redelivered_write_replays_not_reapplies(self):
        fn = _fn(_registry(GROUP), "septorch")
        self.assertTrue(fn(action="join")["ok"])
        first = fn(action="deposit", amount=1000)
        second = fn(action="deposit", amount=1000)
        self.assertTrue(first["ok"], first)
        self.assertTrue(second.get("deduped"), second)
        other = fn(action="deposit", amount=2000)
        self.assertTrue(other["ok"], other)
        self.assertFalse(other.get("deduped"))

    def test_public_reads_stay_public(self):
        fn = _fn(_registry(GROUP), "septorch")
        self.assertTrue(fn(action="catalog")["ok"])
        self.assertTrue(fn(action="leaderboard")["ok"])


class TestDevonAgentBinding(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "NM_DEVON_AGENT_STORE": os.path.join(self.td.name,
                                                 "devon.json")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.td.cleanup()

    def test_group_member_cannot_read_other_owner_memory(self):
        fn = _fn(_registry(GROUP), "devon_agent")
        out = fn(action="remember", owner="victim",
                 text="remember my pin is blue")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "host_sender_mismatch")
        out = fn(action="remember",
                 text="remember my dentist is Dr Ada")
        self.assertTrue(out["ok"], out)
        out = fn(action="recall", owner="victim", query="dentist")
        self.assertFalse(out["ok"])


class TestEconomyBinding(unittest.TestCase):
    def test_group_empty_player_is_member_not_devon(self):
        fn = _fn(_registry(GROUP), "economy")
        out = fn(action="wallet")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "host_sender_mismatch")
        out = fn(action="buy", player="devon", item="hint-scroll")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "host_sender_mismatch")


if __name__ == "__main__":
    unittest.main()
