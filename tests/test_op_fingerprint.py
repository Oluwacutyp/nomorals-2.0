"""Op-id replay fingerprint v2 (live=False).

v1 excluded symbols/kind/page/limit/setting/fill_slots/
value/sort and unknown kwargs: a replay naming a
different payload deduped ok, validation bypassed,
original receipt returned for a payload never executed,
and no intent_source on the deduped return. v2 binds
every dispatch param; legacy v1 ops dual-accept named.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nomorals.tools.septorch import (  # noqa: E402
    _op_fingerprint_legacy, septorch)


class T(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.real = self.dir / "s.json"
        self.store = str(self.real)
        for who in ("ada", "bob"):
            septorch("join", player=who,
                     store_path=self.store)

    def state(self):
        return json.loads(self.real.read_text())

    def save(self, st):
        self.real.write_text(json.dumps(st))

    def wallet(self, who="ada"):
        return self.state()["players"][who]["wallet_kobo"]

    def xfer(self, op, **kw):
        return septorch("transfer", player="ada",
                        target="bob", amount=100, op_id=op,
                        store_path=self.store, **kw)

    def test_symbols_replay_conflicts(self):
        r = self.xfer("op-sym")
        self.assertTrue(r.get("ok"), r)
        before = self.wallet()
        r = self.xfer("op-sym", symbols="deep")
        self.assertEqual(r.get("error_kind"), "conflict", r)
        self.assertEqual(self.wallet(), before)

    def test_each_excluded_param_conflicts(self):
        variants = ({"kind": "crypto"}, {"page": 2},
                    {"limit": 5}, {"setting": "gang"},
                    {"fill_slots": 3}, {"value": True},
                    {"sort": "price_asc"}, {"hours": 1},
                    {"query": "deep"})
        for i, kw in enumerate(variants):
            op = f"op-v{i}"
            self.assertTrue(self.xfer(op).get("ok"))
            before = self.wallet()
            r = self.xfer(op, **kw)
            self.assertEqual(r.get("error_kind"),
                             "conflict", (kw, r))
            self.assertEqual(self.wallet(), before)

    def test_unknown_kwarg_binds(self):
        r = self.xfer("op-zone", zone="deep")
        self.assertTrue(r.get("ok"), r)
        before = self.wallet()
        r = self.xfer("op-zone")
        self.assertEqual(r.get("error_kind"), "conflict", r)
        r = self.xfer("op-zone", zone="forest")
        self.assertEqual(r.get("error_kind"), "conflict", r)
        r = self.xfer("op-zone", zone="deep")
        self.assertTrue(r.get("deduped"), r)
        self.assertEqual(self.wallet(), before)

    def test_deduped_carries_intent_source(self):
        r = septorch("hunt_go", player="ada", op_id="op-hunt",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertEqual(r["intent_source"],
                         "default_savanna")
        before = self.wallet()
        r2 = septorch("hunt_go", player="ada",
                      op_id="op-hunt",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertEqual(r2["intent_source"],
                         "default_savanna")
        self.assertEqual(r2["receipt_hash"],
                         r["receipt_hash"])
        self.assertEqual(self.wallet(), before)
        # Different zone under same op conflicts, not dedupe.
        r3 = septorch("hunt_go", player="ada", item="deep",
                      op_id="op-hunt",
                      store_path=self.store)
        self.assertEqual(r3.get("error_kind"), "conflict", r3)
        self.assertEqual(self.wallet(), before)

    def test_numeric_and_default_equivalence_dedupes(self):
        self.assertTrue(self.xfer("op-num").get("ok"))
        r = septorch("transfer", player="ada", target="bob",
                     amount="100.0", qty=0.0, page="",
                     limit=None, sort="", value="",
                     op_id="op-num", store_path=self.store)
        self.assertTrue(r.get("deduped"), r)

    def test_symbols_equivalence_and_order(self):
        r = self.xfer("op-symbols", symbols="BTC,ETH")
        self.assertTrue(r.get("ok"), r)
        r = self.xfer("op-symbols", symbols=["btc", "eth"])
        self.assertTrue(r.get("deduped"), r)
        r = self.xfer("op-symbols", symbols="ETH,BTC")
        self.assertEqual(r.get("error_kind"), "conflict", r)

    def test_legacy_v1_dual_accept_named(self):
        r = septorch("hunt_go", player="ada", op_id="op-old",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        st = self.state()
        legacy = _op_fingerprint_legacy(
            "hunt_go", "ada", "", "", 0, 0, 1, "", "", "",
            24, "")
        st["ops"].pop("3:ada|hunt_go|op-old", None)
        st["ops"]["ada|hunt_go|op-old"] = {
            "hash": r["receipt_hash"], "fp": legacy}
        self.save(st)
        before = self.wallet()
        # symbols were never bound by v1: dedupes, but named.
        r2 = septorch("hunt_go", player="ada", symbols="deep",
                      op_id="op-old",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertTrue(r2.get("fingerprint_legacy_v1"), r2)
        self.assertEqual(r2["intent_source"],
                         "default_savanna")
        self.assertEqual(self.wallet(), before)
        # A v1-bound field differing still conflicts.
        r3 = septorch("hunt_go", player="ada", item="deep",
                      op_id="op-old",
                      store_path=self.store)
        self.assertEqual(r3.get("error_kind"), "conflict", r3)

    def test_legacy_string_and_no_fp_named(self):
        r = septorch("hunt_go", player="ada", op_id="op-str",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        st = self.state()
        st["ops"].pop("3:ada|hunt_go|op-str", None)
        st["ops"]["ada|hunt_go|op-str"] = r["receipt_hash"]
        self.save(st)
        r2 = septorch("hunt_go", player="ada", op_id="op-str",
                      store_path=self.store)
        self.assertTrue(r2.get("deduped"), r2)
        self.assertTrue(
            r2.get("fingerprint_unverified_legacy"), r2)
        self.assertEqual(r2["intent_source"],
                         "default_savanna")
        st = self.state()
        st["ops"]["ada|hunt_go|op-str"] = {
            "hash": r["receipt_hash"]}
        self.save(st)
        r3 = septorch("hunt_go", player="ada", op_id="op-str",
                      store_path=self.store)
        self.assertTrue(
            r3.get("fingerprint_unverified_legacy"), r3)

    def test_corrupt_op_record_named(self):
        self.assertTrue(self.xfer("op-bad").get("ok"))
        st = self.state()
        st["ops"]["3:ada|transfer|op-bad"] = 42
        self.save(st)
        before = self.wallet()
        r = self.xfer("op-bad")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)
        self.assertEqual(self.wallet(), before)

    def test_host_routing_replay_dedupes(self):
        self.assertTrue(self.xfer("op-route").get("ok"))
        r = self.xfer("op-route", actor="ada", scope="group",
                      surface="telegram", chat_key="chat-1")
        self.assertTrue(r.get("deduped"), r)

    def test_value_bool_distinct_from_int(self):
        self.assertTrue(
            self.xfer("op-val", value=True).get("ok"))
        r = self.xfer("op-val", value=1)
        self.assertEqual(r.get("error_kind"), "conflict", r)
        r = self.xfer("op-val", value=True)
        self.assertTrue(r.get("deduped"), r)

    def test_extra_canon_and_nan(self):
        r = self.xfer("op-extra", zone=["a"],
                      tier=float("nan"))
        self.assertTrue(r.get("ok"), r)
        r = self.xfer("op-extra", zone=("a",),
                      tier=float("nan"))
        self.assertTrue(r.get("deduped"), r)
        r = self.xfer("op-extra", zone=["b"],
                      tier=float("nan"))
        self.assertEqual(r.get("error_kind"), "conflict", r)
        r = self.xfer("op-extra", zone=["a"],
                      tier=float("inf"))
        self.assertEqual(r.get("error_kind"), "conflict", r)

    def test_breaker_crashes_named(self):
        r = septorch("transfer", player="ada", target="bob",
                     amount=10**400, op_id="op-big",
                     store_path=self.store)
        self.assertFalse(r.get("ok"), r)
        r = self.xfer("op-bigzone", zone=2**53)
        self.assertTrue(r.get("ok"), r)
        r = self.xfer("op-bigzone", zone=2**53 + 1)
        self.assertEqual(r.get("error_kind"), "conflict", r)
        d = {}
        d["self"] = d
        r = self.xfer("op-rec", zone=d)
        self.assertTrue(r.get("ok"), r)
        st = self.state()
        st["ops"] = []
        self.save(st)
        r = self.xfer("op-corrupt-ops")
        self.assertEqual(r.get("error_kind"),
                         "store_corrupt", r)

    def test_alias_retries_dedupe(self):
        r = septorch("hunt_go", player="ada",
                     item="savanna", op_id="op-alias",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        r = septorch("hunt_go", player="ada",
                     symbol="savanna", op_id="op-alias",
                     store_path=self.store)
        self.assertTrue(r.get("deduped"), r)
        r = septorch("settings_set", player="ada",
                     setting="gang", value=True,
                     op_id="op-set", store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        r = septorch("settings_set", player="ada",
                     query="gang", value="on",
                     op_id="op-set", store_path=self.store)
        self.assertTrue(r.get("deduped"), r)
        r = septorch("transfer", player="ada", target="bob",
                     amount="1e2", op_id="op-exp",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        r = self.xfer("op-exp")
        self.assertTrue(r.get("deduped"), r)

    def test_pipe_player_no_squat(self):
        septorch("join", player="a|transfer|b",
                 store_path=self.store)
        septorch("join", player="a", store_path=self.store)
        r = septorch("transfer", player="a", target="bob",
                     amount=100, op_id="b|transfer|c",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        r = septorch("transfer", player="a|transfer|b",
                     target="bob", amount=100, op_id="c",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        self.assertFalse(r.get("deduped"), r)

    def test_legacy_upgrade_expires_unbound(self):
        r = septorch("hunt_go", player="ada", op_id="op-up",
                     store_path=self.store)
        self.assertTrue(r.get("ok"), r)
        st = self.state()
        st["ops"].pop("3:ada|hunt_go|op-up", None)
        legacy = _op_fingerprint_legacy(
            "hunt_go", "ada", "", "", 0, 0, 1, "", "", "",
            24, "")
        st["ops"]["ada|hunt_go|op-up"] = {
            "hash": r["receipt_hash"], "fp": legacy}
        self.save(st)
        r2 = septorch("hunt_go", player="ada", op_id="op-up",
                      store_path=self.store)
        self.assertTrue(r2.get("fingerprint_legacy_v1"), r2)
        r3 = septorch("hunt_go", player="ada",
                      symbols="deep", op_id="op-up",
                      store_path=self.store)
        self.assertEqual(r3.get("error_kind"), "conflict", r3)


if __name__ == "__main__":
    unittest.main()
