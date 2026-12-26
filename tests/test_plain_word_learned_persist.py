"""Plain-word learned-store host persistence (PR104 successor).

Real filesystem proof in a scratch dir: atomic persist, reload
fingerprint round-trip, torn-write/corrupt/symlink/drift/lock
refusals. Local filesystem evidence only — not a production
host claim.
"""
import fcntl
import json
import os
import stat
import tempfile
import unittest

from nomorals.tools.plain_word import (
    apply_and_persist_learned_lifecycle, compile_intent,
    learned_chain_lifecycle, learned_store_fingerprint,
    load_learned_store, persist_learned_store, plain_word,
    verify_learned_persist_receipt)
from tests.test_plain_word import SPECS
from tests.test_plain_word_learned_audit import WORDS, entry

AS_OF = "2026-12-26T00:00:00Z"
FRESH = "2026-12-20T00:00:00Z"


class LearnedPersistTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-persist-")
        self.path = os.path.join(self.dir, "learned.json")

    def plan(self):
        return compile_intent(WORDS, SPECS)

    def approval(self, store):
        proposal = learned_chain_lifecycle(
            self.plan(), SPECS, learned_store=store,
            have=["text.query"], authorize=True, as_of=AS_OF)
        return {"approved": True,
                "lifecycle_id": proposal["lifecycle_id"],
                "approver": "host-brain",
                "store_fingerprint":
                    learned_store_fingerprint(store)}

    def persist_approval(self, store):
        return {"approved": True, "approver": "host-brain",
                "store_fingerprint":
                    learned_store_fingerprint(store)}

    def run_persist(self, store, **kw):
        kw.setdefault("have", ["text.query"])
        kw.setdefault("authorize", True)
        kw.setdefault("as_of", AS_OF)
        kw.setdefault("dry_run", False)
        if "approval" not in kw:
            kw["approval"] = self.approval(store)
        return apply_and_persist_learned_lifecycle(
            self.plan(), SPECS, learned_store=store,
            path=self.path, **kw)

    def kinds(self, out):
        return {b["kind"] for b in out["blockers"]}

    def test_apply_and_persist_round_trip_real_filesystem(self):
        store = [entry(last_success_at=FRESH)]
        out = self.run_persist(store)
        self.assertEqual(out["status"], "persisted", out)
        self.assertTrue(out["store_persisted"])
        self.assertFalse(out["executed"])
        self.assertNotIn("updated_store", out)
        self.assertNotIn(self.path, json.dumps(out))
        mode = stat.S_IMODE(os.stat(self.path).st_mode)
        self.assertEqual(mode, 0o600)
        loaded = load_learned_store(self.path)
        self.assertTrue(loaded["ok"], loaded)
        self.assertEqual(loaded["fingerprint"],
                         out["persisted_fingerprint"])
        self.assertEqual(
            loaded["store"][0]["lifecycle"]["status"],
            "preferred")
        verdict = verify_learned_persist_receipt(
            out, path=self.path)
        self.assertTrue(verdict["ok"], verdict)
        # No tmp promoted or left behind; lockfile retained named.
        names = os.listdir(self.dir)
        self.assertFalse([n for n in names if ".tmp-" in n], names)
        self.assertIn("learned.json.lock", names)

    def test_dry_run_and_preview_persist_nothing(self):
        store = [entry(last_success_at=FRESH)]
        out = self.run_persist(store, dry_run=True)
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertFalse(out["store_persisted"])
        self.assertEqual(os.listdir(self.dir), [])
        out = persist_learned_store(
            store, self.path, authorize=True,
            approval=self.persist_approval(store))
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertEqual(os.listdir(self.dir), [])
        # Tool surface stays preview-only; no path reaches it.
        out = plain_word(
            action="learned_apply", text=WORDS, specs=SPECS,
            have=["text.query"], authorize=True, as_of=AS_OF,
            learned_store=store, approval=self.approval(store))
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertEqual(os.listdir(self.dir), [])

    def test_gates_authorize_approval_path_strict(self):
        store = [entry(last_success_at=FRESH)]
        out = self.run_persist(store, authorize=False)
        self.assertEqual(out["status"], "blocked")
        self.assertFalse(os.path.exists(self.path))
        out = apply_and_persist_learned_lifecycle(
            self.plan(), SPECS, learned_store=store, path=None,
            have=["text.query"], authorize=True, as_of=AS_OF,
            approval=self.approval(store), dry_run=False)
        self.assertIn("path_invalid", self.kinds(out))
        out = persist_learned_store(
            store, self.path, authorize=True, dry_run=False,
            approval=self.persist_approval(
                [entry(last_success_at=FRESH, successes=9)]))
        self.assertIn("approval_store_mismatch", self.kinds(out))
        out = persist_learned_store(
            store, self.path, authorize="true", dry_run=False,
            approval=self.persist_approval(store))
        self.assertIn("not_authorized", self.kinds(out))
        self.assertFalse(os.path.exists(self.path))

    def test_idempotent_rerun_both_host_patterns(self):
        store = [entry(last_success_at=FRESH)]
        first = self.run_persist(store)
        self.assertEqual(first["status"], "persisted")
        # Host re-runs from the original store + approval.
        again = self.run_persist(store)
        self.assertEqual(again["status"], "already_persisted")
        # Host reloads, rebinds approval, re-runs.
        loaded = load_learned_store(self.path)["store"]
        third = self.run_persist(loaded)
        self.assertEqual(third["status"], "already_persisted")
        self.assertEqual(third["persisted_fingerprint"],
                         first["persisted_fingerprint"])

    def test_corrupt_existing_refused_never_overwritten(self):
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        before = open(self.path, "rb").read()
        store = [entry(last_success_at=FRESH)]
        out = self.run_persist(store)
        self.assertEqual(out["status"], "blocked")
        self.assertIn("store_file_corrupt", self.kinds(out))
        self.assertEqual(open(self.path, "rb").read(), before)
        loaded = load_learned_store(self.path)
        self.assertFalse(loaded["ok"])
        self.assertIn("store_file_corrupt", loaded["findings"])

    def test_tampered_envelope_and_partial_tmp_ignored(self):
        store = [entry(last_success_at=FRESH)]
        self.assertEqual(self.run_persist(store)["status"],
                         "persisted")
        # A torn tmp beside the store is never promoted/read.
        with open(os.path.join(
                self.dir, ".learned.json.tmp-1-deadbeef"),
                "wb") as fh:
            fh.write(b"partial")
        loaded = load_learned_store(self.path)
        self.assertTrue(loaded["ok"], loaded)
        # Tampering entries without the fingerprint refuses.
        envelope = json.load(open(self.path))
        envelope["entries"][0]["successes"] = 999
        with open(self.path, "w") as fh:
            json.dump(envelope, fh)
        loaded = load_learned_store(self.path)
        self.assertFalse(loaded["ok"])
        self.assertIn("store_file_fingerprint_mismatch",
                      loaded["findings"])
        out = persist_learned_store(
            store, self.path, authorize=True, dry_run=False,
            approval=self.persist_approval(store))
        self.assertIn("store_file_fingerprint_mismatch",
                      self.kinds(out))

    def test_symlink_store_and_parent_refused(self):
        target = os.path.join(self.dir, "elsewhere.json")
        with open(target, "w") as fh:
            fh.write("{}")
        os.symlink(target, self.path)
        store = [entry(last_success_at=FRESH)]
        out = self.run_persist(store)
        self.assertIn("store_symlink_refused", self.kinds(out))
        self.assertEqual(open(target).read(), "{}")
        self.assertFalse(load_learned_store(self.path)["ok"])
        link_dir = os.path.join(self.dir, "linkdir")
        os.symlink(self.dir, link_dir)
        out = persist_learned_store(
            store, os.path.join(link_dir, "s.json"),
            authorize=True, dry_run=False,
            approval=self.persist_approval(store))
        self.assertIn("parent_symlink_refused", self.kinds(out))

    def test_parent_missing_named_create_opt_in(self):
        store = [entry(last_success_at=FRESH)]
        nested = os.path.join(self.dir, "a", "b", "s.json")
        out = persist_learned_store(
            store, nested, authorize=True, dry_run=False,
            approval=self.persist_approval(store))
        self.assertIn("parent_missing", self.kinds(out))
        self.assertFalse(os.path.exists(os.path.join(
            self.dir, "a")))
        out = persist_learned_store(
            store, nested, authorize=True, dry_run=False,
            create_parent=True,
            approval=self.persist_approval(store))
        self.assertEqual(out["status"], "persisted", out)
        self.assertEqual(stat.S_IMODE(os.stat(
            os.path.join(self.dir, "a")).st_mode), 0o700)
        self.assertTrue(load_learned_store(nested)["ok"])

    def test_concurrent_writer_lock_refused(self):
        store = [entry(last_success_at=FRESH)]
        lock_path = self.path + ".lock"
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            out = self.run_persist(store)
            self.assertIn("concurrent_writer", self.kinds(out))
            self.assertFalse(os.path.exists(self.path))
        finally:
            os.close(fd)
        self.assertEqual(self.run_persist(store)["status"],
                         "persisted")

    def test_on_disk_drift_refused(self):
        store = [entry(last_success_at=FRESH)]
        other = [entry(last_success_at=FRESH, successes=7)]
        out = persist_learned_store(
            other, self.path, authorize=True, dry_run=False,
            approval=self.persist_approval(other))
        self.assertEqual(out["status"], "persisted")
        # Apply expects the before-store on disk; it drifted.
        out = self.run_persist(store)
        self.assertEqual(out["status"], "blocked")
        self.assertIn("store_drifted_on_disk", self.kinds(out))
        self.assertEqual(load_learned_store(self.path)
                         ["fingerprint"],
                         learned_store_fingerprint(other))

    def test_unroundtrippable_and_unserializable_refused(self):
        store = [{1: "int-key-becomes-str"}]
        out = persist_learned_store(
            store, self.path, authorize=True, dry_run=False,
            approval=self.persist_approval(store))
        self.assertIn("store_not_json_round_trippable",
                      self.kinds(out))
        store = [{"a": float("nan")}]
        out = persist_learned_store(
            store, self.path, authorize=True, dry_run=False,
            approval={"approved": True, "approver": "h",
                      "store_fingerprint":
                          learned_store_fingerprint(store)})
        # NaN is already unfingerprintable, so the approval
        # binding refuses it before serialization is reached.
        self.assertEqual(out["status"], "blocked")
        self.assertIn("approval_store_mismatch", self.kinds(out))
        self.assertFalse(os.path.exists(self.path))

    def test_verify_receipt_tamper_named(self):
        store = [entry(last_success_at=FRESH)]
        out = self.run_persist(store)
        forged = dict(out, persisted_fingerprint="0" * 64)
        self.assertFalse(verify_learned_persist_receipt(
            forged, path=self.path)["ok"])
        forged = dict(out, status="blocked")
        self.assertIn("persisted_flag_inconsistent",
                      verify_learned_persist_receipt(forged)
                      ["findings"])
        forged = dict(out, executed=True)
        self.assertIn("forged_authority_claim",
                      verify_learned_persist_receipt(forged)
                      ["findings"])
        other = os.path.join(self.dir, "other.json")
        self.assertIn("path_hash_mismatch",
                      verify_learned_persist_receipt(
                          out, path=other)["findings"])


if __name__ == "__main__":
    unittest.main()
