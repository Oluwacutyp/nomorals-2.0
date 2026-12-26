"""Ceiling-pin audit trail: persistent append-only ledger envelope.

Stacked on PR #128's audit organ. These tests prove the ledger
seals the hash-chained trail into one persistable object: appends
preserve the exact prefix and never mutate input, refusals return
the ledger unchanged, replay/duplicate/out-of-order/wrong-plan
appends refuse by name, tamper (truncation, substitution, reorder,
length/head/plan/honesty edits, rehashed or not) refuses by name,
export/import round-trips digest-identically while duplicate JSON
keys refuse, and the CLI is read-only — no --apply/--write/--out,
nothing persisted by the organ, census byte-identical.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin_audit_trail import (
    append_audit_receipt,
    export_ledger,
    export_ledger_json,
    genesis_ledger,
    import_ledger,
    is_known_ledger_blocker,
    ledger_digest,
    main,
    render_ledger_verdict,
    verify_ledger,
)
from tests.test_ceiling_pin_audit import (
    _audit,
    _census_full,
    _receipt,
    _rehash_audit,
)


def _audit_one():
    return _audit().as_dict()


def _audit_two(prior):
    # A second, distinct audit on the same plan: the faithfully
    # blocked drifted-census receipt, chained after the first.
    drifted = _census_full().replace('"unknown": 9', '"unknown": 8')
    return _audit(receipt=_receipt(census=drifted), census=drifted,
                  prior_chain=[prior]).as_dict()


def _ledger_two():
    one = _audit_one()
    first = append_audit_receipt(genesis_ledger().ledger, one)
    assert first.ok, first.blockers
    second = append_audit_receipt(first.ledger, _audit_two(one))
    assert second.ok, second.blockers
    return second.ledger


def _reseal(body):
    body = {k: v for k, v in body.items() if k != "ledger_sha256"}
    canonical = json.dumps(body, sort_keys=True,
                           separators=(",", ":")).encode()
    body["ledger_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


class CeilingPinAuditTrailTests(unittest.TestCase):
    def test_genesis_verifies_empty_and_honest(self):
        result = genesis_ledger()
        self.assertTrue(result.ok)
        verdict = verify_ledger(result.ledger)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertEqual(verdict.length, 0)
        self.assertIsNone(verdict.head_audit_sha256)
        self.assertFalse(result.ledger["honesty"]
                         ["persisted_by_organ"])
        self.assertFalse(result.as_dict()["persisted_by_organ"])

    def test_genesis_plan_binding_and_malformed_plan(self):
        plan = _audit_one()["plan_sha256"]
        bound = genesis_ledger(plan)
        self.assertTrue(bound.ok)
        self.assertEqual(bound.ledger["plan_sha256"], plan)
        bad = genesis_ledger("not-a-digest")
        self.assertFalse(bad.ok)
        self.assertIn("genesis_plan_malformed", bad.blockers)

    def test_append_grows_by_one_preserving_prefix(self):
        one = _audit_one()
        first = append_audit_receipt(genesis_ledger().ledger, one)
        self.assertTrue(first.ok, first.blockers)
        self.assertEqual(first.appended_sequence, 1)
        second = append_audit_receipt(first.ledger,
                                      _audit_two(one))
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(second.ledger["length"], 2)
        self.assertEqual(second.ledger["entries"][0], one)
        self.assertEqual(second.ledger["head_audit_sha256"],
                         second.ledger["entries"][1]["audit_sha256"])
        self.assertEqual(second.ledger["plan_sha256"],
                         one["plan_sha256"])
        self.assertTrue(verify_ledger(second.ledger).ok)

    def test_append_never_mutates_input(self):
        ledger = genesis_ledger().ledger
        snapshot = copy.deepcopy(ledger)
        receipt = _audit_one()
        receipt_snapshot = copy.deepcopy(receipt)
        append_audit_receipt(ledger, receipt)
        self.assertEqual(ledger, snapshot)
        self.assertEqual(receipt, receipt_snapshot)

    def test_refused_append_returns_ledger_unchanged(self):
        ledger = _ledger_two()
        result = append_audit_receipt(ledger, _audit_one())
        self.assertFalse(result.ok)
        self.assertEqual(result.ledger, ledger)
        self.assertEqual(ledger_digest(result.ledger),
                         ledger_digest(ledger))

    def test_duplicate_audit_refused_by_name(self):
        one = _audit_one()
        ledger = append_audit_receipt(
            genesis_ledger().ledger, one).ledger
        result = append_audit_receipt(ledger, one)
        self.assertIn("ledger_duplicate_audit_refused",
                      result.blockers)
        self.assertIn("ledger_replay_of_receipt_refused",
                      result.blockers)

    def test_replay_of_same_receipt_refused(self):
        # A fresh audit (new sequence/head) of the *same* rehearsal
        # receipt is still a replay into the same trail.
        one = _audit_one()
        ledger = append_audit_receipt(
            genesis_ledger().ledger, one).ledger
        replay = _audit(prior_chain=[one]).as_dict()
        self.assertEqual(replay["sequence"], 2)
        result = append_audit_receipt(ledger, replay)
        self.assertFalse(result.ok)
        self.assertIn("ledger_replay_of_receipt_refused",
                      result.blockers)

    def test_sequence_not_next_refused(self):
        one = _audit_one()
        two = _audit_two(one)
        result = append_audit_receipt(genesis_ledger().ledger, two)
        self.assertIn("append_receipt_sequence_not_next",
                      result.blockers)
        self.assertIn("append_receipt_prev_not_head",
                      result.blockers)

    def test_prev_not_head_refused(self):
        ledger = _ledger_two()
        orphan = _audit_two(_audit_one())
        result = append_audit_receipt(ledger, orphan)
        self.assertFalse(result.ok)
        self.assertIn("append_receipt_prev_not_head",
                      result.blockers)

    def test_wrong_plan_append_refused(self):
        other_plan = "a" * 64
        ledger = genesis_ledger(other_plan).ledger
        result = append_audit_receipt(ledger, _audit_one())
        self.assertIn("append_receipt_plan_mismatch",
                      result.blockers)

    def test_append_receipt_tamper_refused(self):
        body = _audit_one()
        body["rehearsed_ceiling"] = 16
        result = append_audit_receipt(genesis_ledger().ledger, body)
        self.assertIn("append_receipt_hash_mismatch",
                      result.blockers)

    def test_append_receipt_smuggled_field_refused(self):
        body = _rehash_audit({**_audit_one(), "second_outcome": True})
        result = append_audit_receipt(genesis_ledger().ledger, body)
        self.assertIn("append_receipt_unknown_fields",
                      result.blockers)

    def test_append_receipt_safety_lie_refused(self):
        body = _audit_one()
        body["real_census_written"] = True
        result = append_audit_receipt(
            genesis_ledger().ledger, _rehash_audit(body))
        self.assertIn("append_receipt_safety_claim_refused",
                      result.blockers)

    def test_append_receipt_outcome_lie_refused(self):
        body = _audit_one()
        body["ok"] = False
        result = append_audit_receipt(
            genesis_ledger().ledger, _rehash_audit(body))
        self.assertIn("append_receipt_outcome_inconsistent",
                      result.blockers)

    def test_append_missing_and_non_dict_refused(self):
        ledger = genesis_ledger().ledger
        self.assertIn("append_receipt_missing",
                      append_audit_receipt(ledger, None).blockers)
        self.assertIn("append_receipt_not_a_dict",
                      append_audit_receipt(ledger, [1]).blockers)

    def test_broken_ledger_refuses_extension(self):
        ledger = _ledger_two()
        ledger["entries"] = ledger["entries"][:1]
        result = append_audit_receipt(ledger, _audit_one())
        self.assertFalse(result.ok)
        self.assertIn("ledger_hash_mismatch", result.blockers)

    def test_unrehashed_tamper_refused_by_ledger_hash(self):
        ledger = _ledger_two()
        ledger["length"] = 99
        verdict = verify_ledger(ledger)
        self.assertIn("ledger_hash_mismatch", verdict.blockers)
        self.assertIn("ledger_length_mismatch", verdict.blockers)

    def test_rehashed_truncation_still_refused(self):
        ledger = _ledger_two()
        ledger["entries"] = ledger["entries"][:1]
        verdict = verify_ledger(_reseal(ledger))
        self.assertNotIn("ledger_hash_mismatch", verdict.blockers)
        self.assertIn("ledger_length_mismatch", verdict.blockers)
        self.assertIn("ledger_head_mismatch", verdict.blockers)

    def test_rehashed_reorder_refused_by_chain(self):
        ledger = _ledger_two()
        ledger["entries"] = list(reversed(ledger["entries"]))
        ledger["head_audit_sha256"] = \
            ledger["entries"][-1]["audit_sha256"]
        verdict = verify_ledger(_reseal(ledger))
        self.assertFalse(verdict.ok)
        self.assertTrue(any("audit_chain" in b
                            for b in verdict.blockers),
                        verdict.blockers)

    def test_rehashed_entry_substitution_refused(self):
        ledger = _ledger_two()
        entry = dict(ledger["entries"][1])
        entry["rehearsed_ceiling"] = 0
        ledger["entries"][1] = entry
        verdict = verify_ledger(_reseal(ledger))
        self.assertIn("audit_chain_hash_mismatch", verdict.blockers)

    def test_rehashed_plan_swap_refused(self):
        ledger = _ledger_two()
        ledger["plan_sha256"] = "b" * 64
        verdict = verify_ledger(_reseal(ledger))
        self.assertIn("ledger_plan_mismatch", verdict.blockers)

    def test_rehashed_honesty_strip_refused(self):
        ledger = _ledger_two()
        ledger["honesty"] = {"hash": "trust_me"}
        verdict = verify_ledger(_reseal(ledger))
        self.assertIn("ledger_honesty_mismatch", verdict.blockers)

    def test_unknown_and_missing_fields_refused(self):
        ledger = _ledger_two()
        ledger["smuggled"] = True
        del ledger["kind"]
        verdict = verify_ledger(_reseal(ledger))
        self.assertIn("ledger_unknown_field:smuggled",
                      verdict.blockers)
        self.assertIn("ledger_missing_field:kind", verdict.blockers)

    def test_version_and_kind_refused(self):
        ledger = _ledger_two()
        ledger["version"] = 2
        ledger["kind"] = "something_else"
        verdict = verify_ledger(_reseal(ledger))
        self.assertIn("ledger_version_unknown", verdict.blockers)
        self.assertIn("ledger_kind_unknown", verdict.blockers)

    def test_bool_length_is_not_a_count(self):
        ledger = _ledger_two()
        ledger["length"] = True
        verdict = verify_ledger(_reseal(ledger))
        self.assertIn("ledger_field_type_invalid:length",
                      verdict.blockers)

    def test_missing_and_non_dict_ledger_refused(self):
        self.assertIn("ledger_missing",
                      verify_ledger(None).blockers)
        self.assertIn("ledger_not_a_dict",
                      verify_ledger([1, 2]).blockers)

    def test_export_bare_chain_seals_envelope(self):
        one = _audit_one()
        chain = [one, _audit_two(one)]
        result = export_ledger(chain)
        self.assertTrue(result.ok, result.blockers)
        self.assertEqual(result.ledger["length"], 2)
        self.assertEqual(result.ledger["plan_sha256"],
                         one["plan_sha256"])
        self.assertTrue(verify_ledger(result.ledger).ok)

    def test_export_broken_chain_refused(self):
        one = _audit_one()
        result = export_ledger([one, one])
        self.assertFalse(result.ok)
        self.assertIn("export_chain_invalid", result.blockers)

    def test_export_import_roundtrip_digest_identical(self):
        ledger = _ledger_two()
        payload = export_ledger_json(ledger)
        self.assertIsNotNone(payload)
        imported = import_ledger(payload)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(ledger_digest(imported.ledger),
                         ledger_digest(ledger))
        self.assertEqual(imported.ledger, ledger)

    def test_import_duplicate_json_keys_refused(self):
        payload = export_ledger_json(_ledger_two())
        smuggled = payload[:-1] + ',"length":0}'
        result = import_ledger(smuggled)
        self.assertIn("import_duplicate_json_keys", result.blockers)

    def test_import_non_json_and_non_object_refused(self):
        self.assertIn("import_not_json",
                      import_ledger("{nope").blockers)
        self.assertIn("import_not_an_object",
                      import_ledger("[1,2]").blockers)
        self.assertIn("import_not_an_object",
                      import_ledger(42).blockers)

    def test_import_tampered_ledger_refused(self):
        ledger = _ledger_two()
        ledger["entries"][0]["measured_tools"] = 0
        result = import_ledger(json.dumps(ledger))
        self.assertFalse(result.ok)
        self.assertIn("ledger_hash_mismatch", result.blockers)

    def test_blocker_vocabulary_closed(self):
        ledger = _ledger_two()
        ledger["entries"] = []
        for blocker in verify_ledger(ledger).blockers:
            self.assertTrue(is_known_ledger_blocker(blocker),
                            blocker)
        self.assertFalse(is_known_ledger_blocker("invented"))
        self.assertFalse(is_known_ledger_blocker(None))

    def test_render_names_honesty_and_non_persistence(self):
        text = render_ledger_verdict(verify_ledger(_ledger_two()))
        self.assertIn("hash_honesty=unkeyed_sha256", text)
        self.assertIn("persisted_by_organ=false", text)
        self.assertIn("real_census_written=false", text)

    def test_cli_verify_append_export_genesis(self):
        ledger = _ledger_two()
        with tempfile.TemporaryDirectory() as tmp:
            ledger_path = os.path.join(tmp, "ledger.json")
            with open(ledger_path, "w", encoding="utf-8") as fh:
                fh.write(export_ledger_json(ledger))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--verify-ledger-json", ledger_path])
            self.assertEqual(code, 0)
            self.assertIn("ceiling_pin_audit_trail_ok=true",
                          out.getvalue())
            # Append via CLI prints the new ledger, writes nothing.
            one = _audit_one()
            genesis_path = os.path.join(tmp, "genesis.json")
            receipt_path = os.path.join(tmp, "receipt.json")
            with open(genesis_path, "w", encoding="utf-8") as fh:
                fh.write(export_ledger_json(genesis_ledger().ledger))
            with open(receipt_path, "w", encoding="utf-8") as fh:
                json.dump(one, fh)
            before = sorted(os.listdir(tmp))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--ledger-json", genesis_path,
                             "--append-json", receipt_path,
                             "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(sorted(os.listdir(tmp)), before)
            printed = json.loads(out.getvalue())
            self.assertTrue(printed["ok"])
            self.assertFalse(printed["persisted_by_organ"])
            self.assertEqual(printed["ledger"]["length"], 1)
            # Replay via CLI refuses with exit 2.
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--ledger-json", ledger_path,
                             "--append-json", receipt_path])
            self.assertEqual(code, 2)
            self.assertIn("blocker=", out.getvalue())
            # Genesis + export-chain modes.
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["--genesis", "--json"]), 0)
            chain_path = os.path.join(tmp, "chain.json")
            with open(chain_path, "w", encoding="utf-8") as fh:
                json.dump(ledger["entries"], fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--export-chain-json", chain_path,
                             "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(
                json.loads(out.getvalue())["ledger"]
                ["ledger_sha256"], ledger["ledger_sha256"])

    def test_cli_has_no_write_flags_and_census_untouched(self):
        census_path = os.path.join("tests", "registry_census.py")
        before = None
        if os.path.exists(census_path):
            with open(census_path, "rb") as fh:
                before = fh.read()
        for flag in ("--apply", "--write", "--out"):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    main([flag])
            self.assertEqual(ctx.exception.code, 2)
        if before is not None:
            with open(census_path, "rb") as fh:
                self.assertEqual(fh.read(), before)


if __name__ == "__main__":
    unittest.main()
