"""Devon canary: judge sabotage catch/repair/reexecute/receipts."""
import tempfile
import unittest
from pathlib import Path

from nomorals.tools.devon_canary import (
    devon_canary,
    devon_canary_is_write,
    format_devon_canary_query,
)


class TestDevonCanary(unittest.TestCase):
    def setUp(self):
        self.store = tempfile.mkdtemp()

    def run_(self, action, **kw):
        kw.setdefault("store_path", self.store)
        return devon_canary(action, **kw)

    def test_judge_flip_byte_full_loop(self):
        out = self.run_("judge", mode="flip_byte",
                        content="judge artifact alpha beta alpha\n")
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["caught"])
        self.assertIn("artifact_hash_mismatch", out["findings"])
        self.assertTrue(out["repaired"])
        self.assertTrue(out["identical"])
        self.assertFalse(out["fixture"])
        self.assertEqual(out["receipts"],
                         ["seal", "tamper_detected", "repair",
                          "reexecute"])
        self.assertTrue(out["chain"]["ok"])
        self.assertGreaterEqual(out["total_latency_ms"], 0)
        self.assertIn("detect", out["latency_ms"])

    def test_judge_each_sabotage_mode_caught(self):
        for mode in ("truncate", "swap", "delete",
                     "forge_manifest", "replay_receipt"):
            out = self.run_("judge", name=f"a-{mode}", mode=mode,
                            content="external bytes here\n")
            self.assertTrue(out["caught"], (mode, out))
            self.assertTrue(out["identical"], (mode, out))

    def test_tamper_vault_repair_refuses_poison(self):
        out = self.run_("judge", mode="tamper_vault",
                        content="vault guard\n")
        self.assertTrue(out["caught"])
        self.assertFalse(out["ok"])
        self.assertIn("vault", out["error"])

    def test_external_tamper_outside_process_caught(self):
        self.run_("seal", content="sealed external\n")
        p = Path(self.store) / "judge-artifact.artifact"
        p.write_bytes(b"judge edited this directly\n")
        v = self.run_("verify")
        self.assertTrue(v["tampered"])
        self.assertNotEqual(v["expected_sha256"],
                            v["actual_sha256"])
        r = self.run_("repair")
        self.assertTrue(r["identical"])
        self.assertEqual(p.read_bytes(), b"sealed external\n")

    def test_fixture_labelled_and_latency_budget(self):
        out = self.run_("judge", budget_ms=60000)
        self.assertTrue(out["fixture"])
        self.assertTrue(out["within_budget"])
        lat = self.run_("latency", budget_ms=60000)
        self.assertIn("reexecute", lat["stage_latency_ms"])
        self.assertTrue(lat["within_budget"])

    def test_op_id_dedupes_repair(self):
        self.run_("seal", content="once only\n")
        self.run_("sabotage", mode="swap")
        first = self.run_("repair", op_id="op-1")
        second = self.run_("repair", op_id="op-1")
        self.assertTrue(first["repaired"])
        self.assertTrue(second["deduped"])

    def test_chain_verify_and_receipts(self):
        self.run_("judge", content="chain me\n")
        vc = self.run_("verify_chain")
        self.assertTrue(vc["chain"]["ok"])
        self.assertEqual(vc["chain"]["receipts"], 4)
        rec = self.run_("receipts")
        stages = [r["stage"] for r in rec["receipts"]]
        self.assertEqual(stages[-1], "reexecute")
        for r in rec["receipts"]:
            self.assertIn("latency_ms", r)
            self.assertIn("receipt_hash", r)

    def test_caps_refuse_not_clamp(self):
        big = self.run_("seal", content="x" * 1_000_001)
        self.assertFalse(big["ok"])
        self.assertEqual(big["error_kind"], "refused")
        bad = self.run_("seal", name="../escape", content="x")
        self.assertFalse(bad["ok"])
        mode = self.run_("judge", mode="explode")
        self.assertFalse(mode["ok"])

    def test_secret_refused_not_echoed(self):
        secret = "ghp_" + "A" * 30
        out = self.run_("seal", content=f"key {secret}")
        self.assertFalse(out["ok"])
        self.assertNotIn(secret, str(out))

    def test_write_classification_and_format(self):
        self.assertTrue(devon_canary_is_write("judge"))
        self.assertTrue(devon_canary_is_write("seal"))
        self.assertFalse(devon_canary_is_write("verify"))
        out = self.run_("judge", content="format me\n")
        txt = format_devon_canary_query(out)
        self.assertIn("caught=True", txt)
        self.assertIn("identical=True", txt)

    def test_untampered_repair_is_noop_identical(self):
        self.run_("seal", content="clean\n")
        r = self.run_("repair")
        self.assertFalse(r["tampered"])
        self.assertTrue(r["identical"])

    def test_unknown_action_named(self):
        out = self.run_("dance")
        self.assertFalse(out["ok"])
        self.assertIn("judge", out["error"])

    def test_replay_receipt_repair_restores_chain(self):
        out = self.run_("judge", name="r", mode="replay_receipt",
                        content="x y\n")
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["chain"]["ok"], out)
        self.assertFalse(self.run_("verify", name="r")["tampered"])
        rec = self.run_("receipts", name="r")["receipts"]
        detect = next(r for r in rec
                      if r["stage"] == "tamper_detected")
        self.assertEqual(
            detect["detail"]["quarantine"]["quarantined_receipts"], 1)

    def test_reseal_tampered_refused_evidence_preserved(self):
        self.run_("seal", name="e", content="one\n")
        self.run_("sabotage", name="e", mode="swap")
        out = self.run_("seal", name="e", content="two\n")
        self.assertFalse(out["ok"])
        self.assertIn("evidence preserved", out["error"])
        self.assertTrue(self.run_("repair", name="e")["identical"])
        self.assertTrue(
            self.run_("seal", name="e", content="two\n")["ok"])
        stages = [r["stage"] for r in
                  self.run_("receipts", name="e")["receipts"]]
        self.assertEqual(stages, ["seal", "tamper_detected",
                                  "repair", "reexecute", "seal"])

    def test_garbage_types_refused_not_crash(self):
        for kw in ({"content": 123}, {"content_b64": 123},
                   {"name": 123, "content": "x"}):
            out = devon_canary("seal", store_path=self.store, **kw)
            self.assertFalse(out["ok"], kw)
            self.assertEqual(out["error_kind"], "bad_input")

    def test_garbage_manifest_and_empty_vault_named(self):
        self.run_("seal", name="m", content="m\n")
        (Path(self.store) / "m.manifest.json").write_text("[]")
        v = self.run_("verify", name="m")
        self.assertTrue(v["tampered"])
        self.assertIn("manifest_unreadable", v["findings"])
        self.run_("seal", name="v", content="v\n")
        (Path(self.store) / "v.vault").write_bytes(b"")
        out = self.run_("sabotage", name="v", mode="tamper_vault")
        self.assertFalse(out["ok"])

    def test_quarantine_retrieval_after_replay(self):
        self.run_("judge", name="q", mode="replay_receipt",
                  content="x y\n")
        out = self.run_("quarantine", name="q")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["total_quarantined"], 1)
        e = out["entries"][0]
        self.assertTrue(e["hash_verified"])
        self.assertEqual(e["receipts"][0]["stage"], "seal")
        self.assertFalse(devon_canary_is_write("quarantine"))

    def test_quarantine_append_only_and_empty_named(self):
        empty = self.run_("quarantine", name="none")
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["entries"], [])
        for _ in range(2):
            self.run_("judge", name="q2", mode="replay_receipt",
                      content="a b\n")
        out = self.run_("quarantine", name="q2")
        self.assertEqual(len(out["entries"]), 2)
        self.assertTrue(all(e["hash_verified"]
                            for e in out["entries"]))

    def test_quarantine_secret_redacted_corrupt_named(self):
        self.run_("seal", name="s", content="clean\n")
        led = Path(self.store) / "s.ledger.json"
        import json as _json
        rows = _json.loads(led.read_text())
        forged = dict(rows[0])
        forged["stage"] = "forged"
        forged["detail"] = {"note": "ghp_" + "A" * 24}
        rows.append(forged)
        led.write_text(_json.dumps(rows))
        self.assertTrue(self.run_("repair", name="s")["ok"])
        out = self.run_("quarantine", name="s")
        self.assertNotIn("ghp_" + "A" * 24, str(out))
        self.assertIn("[redacted]", str(out))
        (Path(self.store) / "s.quarantine.json").write_text("{bad")
        bad = self.run_("quarantine", name="s")
        self.assertFalse(bad["ok"])
        self.assertIn("unreadable", bad["error"])
        self.assertEqual(
            (Path(self.store) / "s.quarantine.json").read_text(),
            "{bad")

    def test_judge_garbage_mode_seals_nothing(self):
        out = self.run_("judge", name="g1", mode="explode",
                        content="x\n")
        self.assertFalse(out["ok"])
        self.assertIn("nothing sealed", out["error"])
        self.assertFalse(self.run_("status", name="g1")["sealed"])

    def test_judge_same_op_id_twice_never_false_green(self):
        for mode in ("flip_byte", "swap"):
            out = self.run_("judge", name="j2", mode=mode,
                            op_id="op-same", content="x y\n")
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["verdict"],
                             "caught_repaired_identical")
            self.assertTrue(out["repaired"])
            self.assertTrue(out["identical"])
        self.assertFalse(self.run_("verify", name="j2")["tampered"])

    def test_judge_verdict_and_format_surface(self):
        vault = self.run_("judge", name="j3", mode="tamper_vault",
                          content="x\n")
        self.assertEqual(vault["verdict"], "caught_repair_refused")
        txt = format_devon_canary_query(vault)
        self.assertIn("caught=True", txt)
        self.assertIn("vault_hash_mismatch", txt)
        self.run_("judge", name="j4", mode="replay_receipt",
                  content="x y\n")
        q = format_devon_canary_query(
            self.run_("quarantine", name="j4"))
        self.assertIn("1 quarantined", q)
        self.assertIn("hash-verified", q)
        self.assertNotIn("tampered=None", q)
        lat = format_devon_canary_query(
            self.run_("latency", name="j4", budget_ms=60000))
        self.assertIn("total", lat)
        self.assertNotIn("tampered=None", lat)
        rec = format_devon_canary_query(
            self.run_("receipts", name="j4"))
        self.assertIn("chain ok=True", rec)
        self.assertIn("reexecute", rec)

    def test_endpoint_advertises_quarantine_no_coercion(self):
        src = (Path(__file__).resolve().parents[1] / "nomorals"
               / "api" / "devon_endpoints.py").read_text()
        self.assertTrue("latency/quarantine reads" in src)
        self.assertTrue("devon_canary fields must be" in src)


    def test_budget_must_be_finite(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            out = self.run_("latency", budget_ms=bad)
            self.assertFalse(out["ok"], bad)
            self.assertIn("finite", out["error"])

    def test_secret_kv_refused_not_sealed_or_echoed(self):
        out = self.run_("seal", name="skv",
                        content="api_key=FAKESECRET123456 alpha")
        self.assertFalse(out["ok"])
        self.assertNotIn("FAKESECRET123456", str(out))
        self.assertFalse(self.run_("status", name="skv")["sealed"])


if __name__ == "__main__":
    unittest.main()
