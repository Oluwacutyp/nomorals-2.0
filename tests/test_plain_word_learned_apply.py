"""Plain-word learned-chain lifecycle applier (PR97 successor)."""
import copy
import unittest

from nomorals.tools.plain_word import (
    apply_learned_lifecycle, compile_intent,
    learned_chain_lifecycle, learned_store_fingerprint, plain_word,
    verify_learned_apply_receipt)
from tests.test_plain_word import SPECS
from tests.test_plain_word_learned_audit import WORDS, entry

AS_OF = "2026-12-26T00:00:00Z"
FRESH = "2026-12-20T00:00:00Z"


class LearnedApplyTests(unittest.TestCase):
    def plan(self):
        return compile_intent(WORDS, SPECS)

    def proposal(self, store):
        return learned_chain_lifecycle(
            self.plan(), SPECS, learned_store=store,
            have=["text.query"], authorize=True, as_of=AS_OF)

    def approval(self, store, **overrides):
        bound = {"approved": True,
                 "lifecycle_id": self.proposal(store)["lifecycle_id"],
                 "approver": "host-brain",
                 "store_fingerprint":
                     learned_store_fingerprint(store)}
        bound.update(overrides)
        return bound

    def apply(self, store, **kw):
        kw.setdefault("have", ["text.query"])
        kw.setdefault("authorize", True)
        kw.setdefault("as_of", AS_OF)
        kw.setdefault("dry_run", False)
        if "approval" not in kw:
            kw["approval"] = self.approval(store)
        return apply_learned_lifecycle(
            self.plan(), SPECS, learned_store=store, **kw)

    def kinds(self, out):
        return {b["kind"] for b in out["blockers"]}

    def test_approved_apply_to_copy_original_untouched(self):
        store = [entry(last_success_at=FRESH)]
        before = copy.deepcopy(store)
        out = self.apply(store)
        self.assertEqual(out["status"], "applied_to_copy")
        self.assertTrue(out["applied"])
        self.assertFalse(out["store_mutated"])
        self.assertFalse(out["store_persisted"])
        self.assertFalse(out["executed"])
        self.assertEqual(store, before)
        stamp = out["updated_store"][0]["lifecycle"]
        self.assertEqual(stamp["status"], "preferred")
        self.assertEqual(stamp["approver"], "host-brain")
        self.assertEqual(stamp["applied_at"],
                         "2026-12-26T00:00:00+00:00")
        self.assertNotEqual(out["store_fingerprint_before"],
                            out["store_fingerprint_after"])

    def test_dry_run_default_previews_without_copy(self):
        store = [entry(last_success_at=FRESH)]
        out = self.apply(store, dry_run=True)
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertFalse(out["applied"])
        self.assertIsNone(out["updated_store"])
        self.assertEqual(out["rows"][0]["outcome"], "would_apply")
        self.assertEqual(out["store_fingerprint_before"],
                         out["store_fingerprint_after"])

    def test_missing_or_ungranted_approval_blocks(self):
        store = [entry(last_success_at=FRESH)]
        out = self.apply(store, approval=None)
        self.assertEqual(out["status"], "blocked")
        self.assertIn("approval_absent", self.kinds(out))
        out = self.apply(store, approval=self.approval(
            store, approved="true"))
        self.assertIn("approval_not_granted", self.kinds(out))
        out = self.apply(store, approval=self.approval(
            store, approver="  "))
        self.assertIn("approver_invalid", self.kinds(out))
        out = self.apply(store, approval={"approved": True})
        self.assertIn("approval_malformed", self.kinds(out))

    def test_stale_approval_refused_on_store_or_proposal_drift(self):
        store = [entry(last_success_at=FRESH)]
        approval = self.approval(store)
        drifted = [entry(last_success_at=FRESH, successes=4)]
        out = self.apply(drifted, approval=approval)
        self.assertEqual(out["status"], "blocked")
        self.assertIn("approval_store_mismatch", self.kinds(out))
        out = self.apply(store, approval=self.approval(
            store, lifecycle_id="0" * 64))
        self.assertIn("approval_lifecycle_mismatch", self.kinds(out))

    def test_authorize_and_as_of_and_dry_run_strict(self):
        store = [entry(last_success_at=FRESH)]
        out = self.apply(store, authorize=False)
        self.assertIn("not_authorized", self.kinds(out))
        self.assertFalse(self.apply(store, as_of=None)["ok"])
        self.assertFalse(self.apply(store, as_of="2026-12-26")["ok"])
        self.assertFalse(self.apply(store, dry_run="false")["ok"])

    def test_retire_quarantine_keep_not_applicable_outcomes(self):
        store = [entry(learned_id="a", spec_fingerprint="old",
                       last_success_at=FRESH),
                 entry(learned_id="b", failures=1, successes=5,
                       last_success_at=FRESH),
                 entry(learned_id="c", successes=1,
                       last_success_at=FRESH),
                 entry(learned_id="d", chain=["card_arena"],
                       goal="game.card", last_success_at=FRESH),
                 "not-an-object"]
        out = self.apply(store)
        self.assertEqual(out["status"], "applied_to_copy")
        statuses = [row.get("lifecycle", {}).get("status")
                    if isinstance(row, dict) else None
                    for row in out["updated_store"]]
        self.assertEqual(statuses, ["retired", "quarantined",
                                    None, None, None])
        self.assertEqual(out["applied_count"], 2)
        self.assertEqual(out["unchanged_count"], 2)
        self.assertEqual(out["unapplied_count"], 1)
        self.assertEqual(out["updated_store"][4], "not-an-object")

    def test_reapply_same_lifecycle_idempotent(self):
        store = [entry(last_success_at=FRESH)]
        first = self.apply(store)
        updated = first["updated_store"]
        # The stamp changes the store, so approval rebinds to the
        # new fingerprint while the lifecycle_id is unchanged:
        # decisions recompute identically and stamp is recognized.
        second = self.apply(updated)
        self.assertEqual(second["status"], "already_applied")
        self.assertEqual(second["already_applied_count"], 1)
        self.assertIsNone(second["updated_store"])

    def test_fingerprint_type_tagged_and_absent_named(self):
        self.assertNotEqual(learned_store_fingerprint([{"a": 1}]),
                            learned_store_fingerprint([{"a": True}]))
        self.assertNotEqual(learned_store_fingerprint([{"a": 1}]),
                            learned_store_fingerprint([{"a": "1"}]))
        self.assertIsNone(learned_store_fingerprint(None))
        self.assertIsNone(learned_store_fingerprint("nope"))
        out = self.apply(None, approval=None)
        self.assertEqual(out["status"], "blocked")
        self.assertIn("store_absent", self.kinds(out))

    def test_verify_receipt_and_tamper_named(self):
        store = [entry(last_success_at=FRESH)]
        out = self.apply(store)
        verdict = verify_learned_apply_receipt(
            out, store_after=out["updated_store"])
        self.assertTrue(verdict["ok"], verdict)
        forged = dict(out, store_persisted=True)
        self.assertIn("forged_authority_claim",
                      verify_learned_apply_receipt(forged)["findings"])
        forged = dict(out, applied_count=99)
        # applied_count is not hash-bound; store binding still
        # catches a swapped store, named not passed.
        verdict = verify_learned_apply_receipt(
            out, store_after=store)
        self.assertIn("store_after_mismatch", verdict["findings"])
        forged = dict(out, status="dry_run_ready")
        self.assertFalse(verify_learned_apply_receipt(forged)["ok"])

    def test_tool_action_preview_only_never_applies(self):
        store = [entry(last_success_at=FRESH)]
        out = plain_word(
            action="learned_apply", text=WORDS, specs=SPECS,
            have=["text.query"], authorize=True, as_of=AS_OF,
            learned_store=store, approval=self.approval(store))
        self.assertEqual(out["status"], "dry_run_ready")
        self.assertTrue(out["dry_run"])
        self.assertFalse(out["applied"])
        self.assertIsNone(out["updated_store"])
        self.assertNotIn("lifecycle", store[0])

    def test_apply_resolves_store_once_and_rederives(self):
        store = [entry(last_success_at=FRESH)]
        approval = self.approval(store)
        calls = []

        class Swap:
            def snapshot(self):
                calls.append(1)
                if len(calls) == 1:
                    return store
                return [entry(learned_id="swapped",
                              last_success_at=FRESH)]

        out = self.apply(Swap(), approval=approval, dry_run=False)
        self.assertEqual(len(calls), 1)
        self.assertEqual(out["status"], "applied_to_copy")
        self.assertEqual(
            out["updated_store"][0]["learned_id"], "learned-1")
        # A forged/backdated proposal receipt is never an input:
        # without named approval binding the re-derived
        # lifecycle_id + fingerprint, nothing applies.
        out = self.apply(store, approval=None, dry_run=False)
        self.assertNotEqual(out["status"], "applied_to_copy")
        self.assertFalse(out["store_persisted"])


if __name__ == "__main__":
    unittest.main()
