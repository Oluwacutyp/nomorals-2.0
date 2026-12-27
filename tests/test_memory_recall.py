import json
import unittest

from nomorals.tools.memory_recall import memory_recall

E = [
    {"id": "old", "text": "decision use sqlite memory store",
     "scope": "public", "kind": "decision", "session_id": "s1",
     "turn": 1, "timestamp": "2026-12-01"},
    {"id": "new", "text": "decision use lance memory store",
     "scope": "public", "kind": "decision", "session_id": "s2",
     "turn": 1, "timestamp": "2025-01-01", "supersedes": ["old"]},
    {"id": "dm1", "text": "memory secret plan dm only", "scope": "dm",
     "owner": "anu", "session_id": "s3", "turn": 1},
    {"id": "g1", "text": "memory group plan team", "scope": "group",
     "group_id": "team", "session_id": "s4", "turn": 1},
]


def call(**kw):
    kw.setdefault("entries", json.dumps(E))
    return memory_recall(**kw)


class MemoryRecallTests(unittest.TestCase):
    def test_status_gating_false(self):
        out = memory_recall()
        self.assertTrue(out["ok"])
        self.assertFalse(out["gating_authorized"])

    def test_graph_not_timestamp(self):
        out = call(action="graph", audience='{"kind":"public"}')
        self.assertEqual(out["graph"]["current"], ["new"])
        self.assertEqual(out["graph"]["superseded"], ["old"])
        self.assertEqual(out["graph"]["successor_chain"]["old"], ["new"])

    def test_recall_filters_superseded_default(self):
        out = call(action="recall", query="memory store",
                   audience='{"kind":"public"}')
        self.assertEqual([h["id"] for h in out["hits"]], ["new"])
        self.assertEqual(out["receipt"]["filtered_superseded"], 1)
        self.assertEqual(out["receipt"]["silent_drops"], 0)
        self.assertEqual(out["receipt"]["accounted"], 4)

    def test_include_superseded_ranked_below_current(self):
        out = call(action="recall", query="memory store",
                   audience='{"kind":"public"}',
                   include_superseded=True)
        self.assertEqual([h["id"] for h in out["hits"]], ["new", "old"])
        self.assertEqual(out["hits"][1]["status"], "superseded")

    def test_timestamp_shuffle_same_order(self):
        shuffled = [dict(e, timestamp="1999-01-01") for e in E]
        out = memory_recall(action="recall", query="memory store",
                            entries=json.dumps(shuffled),
                            audience='{"kind":"public"}',
                            include_superseded=True)
        self.assertEqual([h["id"] for h in out["hits"]], ["new", "old"])

    def test_dm_invisible_to_group(self):
        out = call(action="recall", query="memory plan",
                   audience='{"kind":"group","group_id":"team"}',
                   include_superseded=True)
        ids = [h["id"] for h in out["hits"]]
        self.assertIn("g1", ids)
        self.assertNotIn("dm1", ids)
        self.assertNotIn("dm1", json.dumps(out["receipt"]))

    def test_group_invisible_to_dm_and_dm_owner_sees_own(self):
        out = call(action="recall", query="memory plan",
                   audience='{"kind":"dm","owner":"anu"}',
                   include_superseded=True)
        ids = [h["id"] for h in out["hits"]]
        self.assertIn("dm1", ids)
        self.assertNotIn("g1", ids)

    def test_other_dm_owner_sees_nothing_private(self):
        out = call(action="get", entry_id="dm1",
                   audience='{"kind":"dm","owner":"other"}')
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_found")

    def test_get_current_with_provenance(self):
        out = call(action="get", entry_id="new",
                   audience='{"kind":"public"}')
        self.assertEqual(out["status"], "current")
        self.assertEqual(out["entry"]["session_id"], "s2")

    def test_stale_chain(self):
        out = call(action="stale", audience='{"kind":"public"}')
        self.assertEqual(out["stale"][0]["current_successor"], "new")

    def test_cycle_refused(self):
        bad = [dict(E[0], supersedes=["new"]), E[1]]
        out = memory_recall(action="ingest", entries=json.dumps(bad))
        self.assertFalse(out["ok"])

    def test_dangling_named(self):
        out = memory_recall(action="ingest", entries=json.dumps(
            [dict(E[1], supersedes=["ghost"])]))
        self.assertEqual(out["graph"]["dangling_supersedes"], ["ghost"])

    def test_secret_refused_no_echo(self):
        bad = [{"id": "x", "text": "api_key='supersecretvalue123'",
                "scope": "public"}]
        out = memory_recall(action="ingest", entries=json.dumps(bad))
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))

    def test_caps_refused_not_clamped(self):
        self.assertFalse(call(action="recall", query="memory",
                              limit=51)["ok"])
        many = [{"id": str(i), "text": "x", "scope": "public"}
                for i in range(501)]
        self.assertFalse(memory_recall(
            action="ingest", entries=json.dumps(many))["ok"])

    def test_canary_precision_recall_fixture(self):
        out = memory_recall(action="canary")
        self.assertTrue(out["fixture"])
        self.assertFalse(out["live"])
        self.assertEqual(out["stale_detection"]["precision"], 1.0)
        self.assertEqual(out["stale_detection"]["recall"], 1.0)
        self.assertEqual(out["scope_leaks"], [])
        self.assertFalse(out["gating_authorized"])

    def test_plain_words(self):
        out = memory_recall(query="run the memory canary")
        self.assertTrue(out["fixture"])
        out = call(query="memory store", audience='{"kind":"public"}')
        self.assertEqual(out["hits"][0]["id"], "new")

    def test_private_supersession_does_not_filter_group(self):
        entries = E + [{"id": "dm2", "text": "memory store dm override",
                        "scope": "dm", "owner": "anu",
                        "supersedes": ["new"]}]
        out = memory_recall(action="recall", query="memory store",
                            entries=json.dumps(entries),
                            audience='{"kind":"group","group_id":"team"}')
        self.assertIn("new", [h["id"] for h in out["hits"]])


class MemoryRecallAuditWatchTests(unittest.TestCase):
    def fresh(self):
        return call(action="recall", query="memory store",
                    audience='{"kind":"public"}',
                    include_superseded=True)

    def audit(self, claimed, **kw):
        kw.setdefault("query", "memory store")
        kw.setdefault("audience", '{"kind":"public"}')
        kw.setdefault("include_superseded", True)
        return call(action="audit", receipt=json.dumps(claimed), **kw)

    def test_audit_pass_on_true_receipt(self):
        out = self.audit(self.fresh())
        self.assertEqual(out["audit"]["verdict"], "pass")
        self.assertEqual(out["audit"]["findings"], [])
        self.assertFalse(out["audit"]["live_proven"])
        self.assertFalse(out["gating_authorized"])

    def test_audit_self_when_no_receipt(self):
        out = call(action="audit", query="memory store",
                   audience='{"kind":"public"}')
        self.assertTrue(out["audit"]["self_audit"])
        self.assertEqual(out["audit"]["verdict"], "pass")

    def test_tampered_receipt_and_hash_named(self):
        claimed = self.fresh()
        claimed["receipt"]["returned"] = 99
        claimed["receipt"]["silent_drops"] = 2
        out = self.audit(claimed)
        kinds = out["audit"]["finding_kinds"]
        self.assertIn("receipt_mismatch", kinds)
        self.assertIn("receipt_hash_mismatch", kinds)
        self.assertIn("silent_drops_nonzero", kinds)

    def test_scope_leak_counted_never_echoed(self):
        claimed = self.fresh()
        claimed["hits"] = claimed["hits"] + [
            {"id": "dm1", "status": "current"}]
        out = self.audit(claimed)
        self.assertIn("scope_leak", out["audit"]["finding_kinds"])
        self.assertNotIn("dm1", json.dumps(out["audit"]))

    def test_stale_above_current_and_gating_live_claims(self):
        claimed = self.fresh()
        claimed["hits"] = list(reversed(claimed["hits"]))
        claimed["gating_authorized"] = True
        claimed["live"] = True
        kinds = self.audit(claimed)["audit"]["finding_kinds"]
        self.assertIn("stale_ranked_above_current", kinds)
        self.assertIn("gating_claimed", kinds)
        self.assertIn("live_claimed_unproven", kinds)

    def test_watch_streak_alert_dedupe_ack_not_fixed(self):
        bad = self.fresh()
        bad["receipt"]["returned"] = 99
        state = {"consecutive_failures": 2, "threshold": 3,
                 "acknowledged": True}
        out = call(action="watch", query="memory store",
                   audience='{"kind":"public"}',
                   include_superseded=True,
                   receipt=json.dumps(bad), watch=json.dumps(state))
        self.assertTrue(out["alert"])
        self.assertFalse(out["external_send"])
        self.assertTrue(out["ack_is_not_fixed"])
        again = call(action="watch", query="memory store",
                     audience='{"kind":"public"}',
                     include_superseded=True,
                     receipt=json.dumps(bad),
                     watch=json.dumps(out["watch_state"]))
        self.assertTrue(again["deduped"])
        self.assertFalse(again["alert"])
        self.assertEqual(
            again["watch_state"]["consecutive_failures"], 3)

    def test_watch_pass_resets_and_threshold_cap(self):
        state = {"consecutive_failures": 5, "threshold": 3}
        out = call(action="watch", query="memory store",
                   audience='{"kind":"public"}',
                   include_superseded=True,
                   receipt=json.dumps(self.fresh()),
                   watch=json.dumps(state))
        self.assertEqual(out["watch_state"]["consecutive_failures"], 0)
        bad = call(action="watch", query="memory store",
                   audience='{"kind":"public"}',
                   watch='{"threshold": 99}')
        self.assertFalse(bad["ok"])

    def test_receipt_secret_refused_no_echo_and_plain_words(self):
        out = call(action="audit", query="memory store",
                   audience='{"kind":"public"}',
                   receipt='{"api_key": "supersecretvalue123"}')
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(out))
        plain = call(query="audit memory store",
                     audience='{"kind":"public"}')
        self.assertEqual(plain["audit"]["verdict"], "pass")
        self.assertIn("audit", memory_recall()["actions"])
        self.assertIn("watch", memory_recall()["actions"])


if __name__ == "__main__":
    unittest.main()


class MemoryRecallDeliveryTests(unittest.TestCase):
    def _fail_watch(self):
        return {"threshold": 1, "consecutive_failures": 0}
    def _tampered(self):
        r = call(action="recall", query="memory store",
                 audience=json.dumps({"kind": "public"}))
        r["receipt"]["returned"] = 99
        return json.dumps(r)
    def test_deliver_receipt_only_no_sender(self):
        out = call(action="deliver", query="memory store",
                   audience=json.dumps({"kind": "public"}),
                   receipt=self._tampered(),
                   watch=json.dumps(self._fail_watch()),
                   delivery=json.dumps({"target": "ops-channel"}))
        self.assertTrue(out["ok"], out)
        d = out["delivery"]
        self.assertTrue(d["needed"]); self.assertFalse(d["sent"])
        self.assertFalse(out["external_send"]); self.assertFalse(d["fixed"])
        self.assertNotIn("ops-channel", json.dumps(out))
        v = call(action="deliver_verify", delivery=json.dumps(d))
        self.assertEqual(v["verdict"], "pass")
    def test_deliver_dedupe_and_attempt_cap(self):
        kw = dict(action="deliver", query="memory store",
                  audience=json.dumps({"kind": "public"}),
                  receipt=self._tampered(),
                  watch=json.dumps(self._fail_watch()))
        first = call(delivery=json.dumps({"target": "ops"}), **kw)
        again = call(delivery=json.dumps(
            {"target": "ops",
             "previous_audit_sha256": first["audit"]["audit_sha256"]}), **kw)
        self.assertTrue(again["delivery"]["deduped"])
        self.assertFalse(again["delivery"]["needed"])
        bad = call(delivery=json.dumps({"target": "ops", "attempt": 99}), **kw)
        self.assertFalse(bad["ok"]); self.assertEqual(bad["error_kind"], "cap_exceeded")
    def test_verify_forged_sent_fixed_live(self):
        out = call(action="deliver", query="memory store",
                   audience=json.dumps({"kind": "public"}),
                   receipt=self._tampered(),
                   watch=json.dumps(self._fail_watch()),
                   delivery=json.dumps({"target": "ops"}))
        d = dict(out["delivery"]); d["sent"] = True; d["fixed"] = True
        v = call(action="deliver_verify", delivery=json.dumps(d))
        self.assertEqual(v["verdict"], "fail")
        self.assertIn("fixed_claimed_ack_is_not_fixed", v["findings"])
    def test_deliver_secret_target_refused_no_echo(self):
        out = call(action="deliver", query="memory store",
                   audience=json.dumps({"kind": "public"}),
                   delivery=json.dumps({"target": "api_key='supersecretvalue'"}))
        self.assertFalse(out["ok"])
        self.assertNotIn("supersecretvalue", json.dumps(out))
    def test_plain_word_deliver(self):
        out = call(query="deliver memory store",
                   audience=json.dumps({"kind": "public"}),
                   receipt=self._tampered(),
                   watch=json.dumps(self._fail_watch()),
                   delivery=json.dumps({"target": "ops"}))
        self.assertTrue(out["ok"], out); self.assertIn("delivery", out)


class MemoryRecallLedgerTests(unittest.TestCase):
    def _receipt(self, attempt=1, **over):
        kw = dict(action="deliver", query="memory store",
                  audience=json.dumps({"kind": "public"}),
                  receipt=MemoryRecallDeliveryTests()._tampered(),
                  watch=json.dumps({"threshold": 1,
                                    "consecutive_failures": 0}),
                  delivery=json.dumps({"target": "ops",
                                       "attempt": attempt}))
        d = dict(call(**kw)["delivery"]); d.update(over)
        return d
    def _ledger(self, receipts):
        return call(action="deliver_ledger",
                    ledger=json.dumps(receipts))
    def test_ledger_retry_named_sends_nothing(self):
        out = self._ledger([self._receipt(1)])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["next_action"], "retry_attempt_2")
        self.assertFalse(out["external_send"])
        self.assertFalse(out["live_proven"])
        self.assertTrue(out["fixture_is_not_live"])
        self.assertNotIn('"ops"', json.dumps(out))
    def test_ledger_exhausted_escalates_host(self):
        out = self._ledger([self._receipt(a) for a in (1, 2, 3)])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["next_action"], "exhausted_escalate_host")
    def test_ledger_duplicate_and_sequence_broken(self):
        r = self._receipt(1)
        out = self._ledger([r, r, self._receipt(3)])
        self.assertEqual(out["verdict"], "fail")
        self.assertTrue(any("duplicate_receipt" in f
                            for f in out["findings"]))
        self.assertTrue(any("attempt_sequence_broken" in f
                            for f in out["findings"]))
        self.assertEqual(out["next_action"], "ledger_invalid_fix_records")
    def test_ledger_forged_sent_and_cap_and_secret(self):
        forged = self._receipt(1, sent=True, external_send=True,
                               sender_injected=False)
        out = self._ledger([forged])
        self.assertEqual(out["verdict"], "fail")
        big = self._ledger([self._receipt(1)] * 101)
        self.assertFalse(big["ok"])
        self.assertEqual(big["error_kind"], "cap_exceeded")
        secret = call(action="deliver_ledger",
                      ledger='[{"api_key": "supersecretvalue123"}]')
        self.assertFalse(secret["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(secret))
    def test_plain_word_ledger_and_status(self):
        out = call(query="delivery ledger",
                   ledger=json.dumps([self._receipt(1)]))
        self.assertEqual(out["verdict"], "pass", out)
        self.assertIn("deliver_ledger", memory_recall()["actions"])


class MemoryRecallLedgerWatchTests(unittest.TestCase):
    def _receipt(self, attempt=1):
        return MemoryRecallLedgerTests()._receipt(attempt)
    def _watch(self, previous, current, watch=None):
        return call(action="deliver_ledger_watch",
                    ledger=json.dumps({"previous": previous,
                                       "current": current,
                                       "watch": watch or {}}))
    def test_watch_growth_passes_sends_nothing(self):
        out = self._watch([self._receipt(1)],
                          [self._receipt(1), self._receipt(2)])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["new_entries"], 1)
        self.assertEqual(out["removed_count"], 0)
        self.assertEqual(out["next_action"], "retry_attempt_3")
        self.assertFalse(out["external_send"])
        self.assertFalse(out["live_proven"])
        self.assertTrue(out["fixture_is_not_live"])
        self.assertFalse(out["alert"])
    def test_watch_removed_receipt_is_history_rewrite(self):
        out = self._watch([self._receipt(1), self._receipt(2)],
                          [self._receipt(1)])
        self.assertEqual(out["verdict"], "fail")
        self.assertIn("receipt_removed", out["findings"])
        self.assertIn("ledger_shrunk", out["findings"])
        self.assertIn("attempt_regressed", out["findings"])
        self.assertEqual(out["next_action"],
                         "ledger_invalid_fix_records")
    def test_watch_streak_alert_ack_not_fixed_dedupe(self):
        bad_prev = [self._receipt(1), self._receipt(2)]
        bad_cur = [self._receipt(1)]
        out = self._watch(bad_prev, bad_cur,
                          {"threshold": 2, "consecutive_failures": 1,
                           "acknowledged": True})
        self.assertTrue(out["alert"], out)
        self.assertEqual(out["next_action"],
                         "escalate_host_ledger_watch")
        self.assertTrue(out["ack_is_not_fixed"])
        self.assertFalse(out["fixed"])
        again = self._watch(bad_prev, bad_cur,
                            {"threshold": 2,
                             "consecutive_failures":
                                 out["watch_state"]
                                    ["consecutive_failures"],
                             "last_ledger_sha256":
                                 out["ledger_sha256"]})
        self.assertTrue(again["deduped"])
        self.assertFalse(again["alert"])
        self.assertEqual(again["watch_state"]["consecutive_failures"],
                         out["watch_state"]["consecutive_failures"])
    def test_watch_pass_resets_streak_and_caps_refused(self):
        out = self._watch([], [self._receipt(1)],
                          {"threshold": 1, "consecutive_failures": 5})
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["watch_state"]["consecutive_failures"], 0)
        over = self._watch([], [], {"threshold": 99})
        self.assertFalse(over["ok"])
        self.assertEqual(over["error_kind"], "cap_exceeded")
        secret = call(action="deliver_ledger_watch",
                      ledger='{"previous": [], "current": '
                             '[{"api_key": "supersecretvalue123"}]}')
        self.assertFalse(secret["ok"])
        self.assertNotIn("supersecretvalue123", json.dumps(secret))
    def test_plain_word_ledger_watch_and_status(self):
        out = call(query="delivery ledger watch",
                   ledger=json.dumps({"previous": [],
                                      "current": [self._receipt(1)]}))
        self.assertEqual(out["verdict"], "pass", out)
        self.assertIn("deliver_ledger_watch",
                      memory_recall()["actions"])


class MemoryRecallLedgerWatchDeliveryTests(unittest.TestCase):
    def _receipt(self, attempt=1):
        return MemoryRecallLedgerTests()._receipt(attempt)
    def _alerting(self):
        # History rewrite at threshold: watch alerts.
        return {"previous": [self._receipt(1), self._receipt(2)],
                "current": [self._receipt(1)],
                "watch": {"threshold": 1, "consecutive_failures": 0}}
    def _deliver(self, payload, delivery=None):
        return call(action="deliver_ledger_watch_delivery",
                    ledger=json.dumps(payload),
                    delivery=json.dumps(delivery or
                                        {"target": "ops"}))
    def test_alert_needed_receipt_only_sends_nothing(self):
        out = self._deliver(self._alerting())
        self.assertTrue(out["watch"]["alert"], out)
        d = out["delivery"]
        self.assertTrue(d["needed"])
        self.assertFalse(d["sent"])
        self.assertFalse(out["external_send"])
        self.assertFalse(d["sender_injected"])
        self.assertTrue(d["retryable"])
        self.assertEqual(d["next_action"], "retry_attempt_2")
        self.assertFalse(d["live_proven"])
        self.assertTrue(d["fixture_is_not_live"])
        self.assertFalse(d["fixed"])
        self.assertNotIn('"ops"', json.dumps(out))
    def test_no_alert_no_delivery_needed(self):
        payload = {"previous": [], "current": [self._receipt(1)],
                   "watch": {"threshold": 1}}
        out = self._deliver(payload)
        self.assertEqual(out["watch"]["verdict"], "pass", out)
        self.assertFalse(out["delivery"]["needed"])
        self.assertEqual(out["delivery"]["next_action"],
                         "no_delivery_needed")
        self.assertFalse(out["external_send"])
    def test_dedupe_and_exhaustion_and_ack_not_fixed(self):
        first = self._deliver(self._alerting(),
                              {"target": "ops", "attempt": 3,
                               "acknowledged": True})
        d = first["delivery"]
        self.assertEqual(d["next_action"], "exhausted_escalate_host")
        self.assertFalse(d["retryable"])
        self.assertTrue(d["ack_is_not_fixed"])
        again = self._deliver(
            self._alerting(),
            {"target": "ops",
             "previous_ledger_sha256": d["ledger_sha256"]})
        self.assertTrue(again["delivery"]["deduped"])
        self.assertFalse(again["delivery"]["needed"])
        self.assertEqual(again["delivery"]["next_action"],
                         "no_delivery_needed")
    def test_receipt_verifies_and_appends_to_ledger(self):
        d = self._deliver(self._alerting())["delivery"]
        verified = call(action="deliver_verify",
                        delivery=json.dumps(d))
        self.assertEqual(verified["verdict"], "pass", verified)
        ledger = call(action="deliver_ledger",
                      ledger=json.dumps([d]))
        self.assertEqual(ledger["verdict"], "pass", ledger)
        self.assertEqual(ledger["next_action"], "retry_attempt_2")
        from nomorals.tools.memory_recall import (
            deliver_ledger_watch_alert)
        sent_to = []
        live = deliver_ledger_watch_alert(
            self._alerting(), {"target": "ops"},
            sender=sent_to.append)
        self.assertTrue(live["delivery"]["sent"])
        self.assertTrue(live["external_send"])
        self.assertEqual(len(sent_to), 1)
        self.assertEqual(live["delivery"]["next_action"],
                         "none_already_sent")
        def boom(_receipt):
            raise RuntimeError("down")
        failed = deliver_ledger_watch_alert(
            self._alerting(), {"target": "ops"}, sender=boom)
        self.assertFalse(failed["delivery"]["sent"])
        self.assertEqual(failed["delivery"]["sender_error"],
                         "RuntimeError")
        self.assertTrue(failed["delivery"]["retryable"])
        forged = dict(d, sent=True, external_send=True)
        bad = call(action="deliver_verify",
                   delivery=json.dumps(forged))
        self.assertEqual(bad["verdict"], "fail")
    def test_caps_secret_and_plain_word(self):
        over = self._deliver(self._alerting(),
                             {"target": "ops", "attempt": 99})
        self.assertFalse(over["ok"])
        self.assertEqual(over["error_kind"], "cap_exceeded")
        token = "ghp_" + "a" * 24
        secret = self._deliver(self._alerting(), {"target": token})
        self.assertFalse(secret["ok"])
        self.assertEqual(secret["error_kind"], "secret_refused")
        self.assertNotIn(token, json.dumps(secret))
        out = call(query="ledger watch delivery",
                   ledger=json.dumps(self._alerting()),
                   delivery=json.dumps({"target": "ops"}))
        self.assertTrue(out["delivery"]["needed"], out)
        self.assertIn("deliver_ledger_watch_delivery",
                      memory_recall()["actions"])


class MemoryRecallLedgerWatchDeliveryAuditWatchTests(unittest.TestCase):
    def _alerting(self):
        base = MemoryRecallLedgerWatchDeliveryTests()
        return base._alerting()
    def _receipt(self, attempt=1, sender=None, **delivery):
        from nomorals.tools.memory_recall import (
            deliver_ledger_watch_alert)
        delivery.setdefault("target", "ops")
        delivery["attempt"] = attempt
        return deliver_ledger_watch_alert(
            self._alerting(), delivery, sender=sender)["delivery"]
    def _audit(self, receipts):
        return call(
            action="deliver_ledger_watch_delivery_audit",
            ledger=json.dumps(receipts))
    def _watch(self, previous, current, watch=None):
        return call(
            action="deliver_ledger_watch_delivery_watch",
            ledger=json.dumps({"previous": previous,
                               "current": current,
                               "watch": watch or {"threshold": 1}}))
    def _rehashed(self, receipt, **over):
        import hashlib
        r = dict(receipt); r.update(over)
        body = {k: v for k, v in r.items()
                if k != "delivery_sha256"}
        r["delivery_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, default=str).encode()).hexdigest()
        return r
    def test_audit_clean_receipt_only_and_sent(self):
        out = self._audit([self._receipt(1)])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["next_action"], "retry_attempt_2")
        self.assertFalse(out["external_send"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["live_proven"])
        self.assertTrue(out["fixture_is_not_live"])
        sent = self._receipt(1, sender=lambda r: None)
        out = self._audit([sent])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["sent_count"], 1)
        self.assertEqual(out["next_action"], "none_already_sent")
    def test_audit_forged_claims_refused_rehashed(self):
        d = self._receipt(1, acknowledged=True)
        cases = [
            ({"sent": True, "external_send": True},
             "sent_without_injected_sender"),
            ({"fixed": True}, "ack_claimed_fixed"),
            ({"fixture": True, "live_proven": True},
             "fixture_claimed_live"),
            ({"gating_authorized": True}, "gating_claimed"),
            ({"needed": False}, "needed_not_alert_undeduplicated"),
            ({"next_action": "none_already_sent"},
             "next_action_mismatch"),
            ({"kind": "other"}, "kind_mismatch"),
            ({"finding_kinds": []},
             "verdict_findings_mismatch"),
            ({"target": "ops"}, "inline_payload_not_hash_only"),
            ({"sender_error": "RuntimeError"},
             "sender_error_without_send"),
        ]
        for over, needle in cases:
            out = self._audit([self._rehashed(d, **over)])
            self.assertEqual(out["verdict"], "fail", (over, out))
            self.assertTrue(any(needle in f
                                for f in out["findings"]),
                            (over, out))
            self.assertFalse(out["gating_authorized"])
    def test_audit_duplicate_sequence_attempt_after_sent(self):
        d = self._receipt(1)
        out = self._audit([d, d, self._receipt(3)])
        self.assertEqual(out["verdict"], "fail")
        self.assertTrue(any("duplicate_receipt" in f
                            for f in out["findings"]))
        self.assertTrue(any("attempt_sequence_broken" in f
                            for f in out["findings"]))
        sent = self._receipt(1, sender=lambda r: None)
        out = self._audit([sent, self._receipt(2)])
        self.assertTrue(any("attempt_after_sent" in f
                            for f in out["findings"]), out)
    def test_watch_removed_sent_and_streak_ack_not_fixed(self):
        sent = self._receipt(1, sender=lambda r: None)
        out = self._watch([sent], [],
                          {"threshold": 1, "acknowledged": True})
        self.assertEqual(out["verdict"], "fail", out)
        self.assertIn("sent_delivery_receipt_removed",
                      out["findings"])
        self.assertTrue(out["alert"])
        self.assertTrue(out["ack_is_not_fixed"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["external_send"])
        again = self._watch(
            [sent], [],
            {"threshold": 1, "consecutive_failures": 1,
             "last_subject_sha256": out["subject_sha256"],
             "acknowledged": True})
        self.assertTrue(again["deduped"])
        self.assertFalse(again["alert"])
        self.assertEqual(
            again["watch_state"]["consecutive_failures"], 1)
    def test_watch_pass_resets_caps_secret_refused(self):
        out = self._watch([], [self._receipt(1)],
                          {"threshold": 1,
                           "consecutive_failures": 2})
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(
            out["watch_state"]["consecutive_failures"], 0)
        big = self._audit([self._receipt(1)] * 101)
        self.assertFalse(big["ok"])
        self.assertEqual(big["error_kind"], "cap_exceeded")
        token = "api_" + "key"
        secret = call(
            action="deliver_ledger_watch_delivery_audit",
            ledger=json.dumps([{token: "supersecretvalue123"}]))
        self.assertFalse(secret["ok"])
        self.assertEqual(secret["error_kind"], "secret_refused")
        self.assertNotIn("supersecretvalue123", json.dumps(secret))
    def test_plain_words_and_status(self):
        d = self._receipt(1)
        out = call(query="audit ledger watch delivery",
                   ledger=json.dumps([d]))
        self.assertEqual(out["verdict"], "pass", out)
        out = call(query="watch ledger watch delivery",
                   ledger=json.dumps(
                       {"previous": [], "current": [d],
                        "watch": {"threshold": 1}}))
        self.assertEqual(out["verdict"], "pass", out)
        actions = memory_recall()["actions"]
        self.assertIn("deliver_ledger_watch_delivery_audit", actions)
        self.assertIn("deliver_ledger_watch_delivery_watch", actions)


class MemoryRecallLedgerWatchDeliveryWatchDeliveryTests(
        unittest.TestCase):
    def _receipt(self, attempt=1, sender=None):
        base = MemoryRecallLedgerWatchDeliveryAuditWatchTests()
        return base._receipt(attempt, sender=sender)
    def _alerting(self):
        # Sent receipt vanishes: audit/watch alerts at threshold.
        sent = self._receipt(1, sender=lambda r: None)
        return {"previous": [sent], "current": [],
                "watch": {"threshold": 1, "consecutive_failures": 0}}
    def _deliver(self, payload, delivery=None):
        return call(
            action="deliver_ledger_watch_delivery_watch_delivery",
            ledger=json.dumps(payload),
            delivery=json.dumps(delivery or {"target": "ops"}))
    def test_alert_needed_receipt_only_sends_nothing(self):
        out = self._deliver(self._alerting())
        self.assertTrue(out["watch"]["alert"], out)
        d = out["delivery"]
        self.assertEqual(
            d["kind"], "memory_ledger_watch_delivery_watch_alert")
        self.assertTrue(d["needed"])
        self.assertFalse(d["sent"])
        self.assertFalse(out["external_send"])
        self.assertFalse(d["sender_injected"])
        self.assertTrue(d["retryable"])
        self.assertEqual(d["next_action"], "retry_attempt_2")
        self.assertFalse(d["live_proven"])
        self.assertTrue(d["fixture_is_not_live"])
        self.assertFalse(d["fixed"])
        self.assertFalse(d["gating_authorized"])
        self.assertNotIn('"ops"', json.dumps(out))
    def test_no_alert_no_delivery_needed(self):
        payload = {"previous": [], "current": [self._receipt(1)],
                   "watch": {"threshold": 1}}
        out = self._deliver(payload)
        self.assertEqual(out["watch"]["verdict"], "pass", out)
        self.assertFalse(out["delivery"]["needed"])
        self.assertEqual(out["delivery"]["next_action"],
                         "no_delivery_needed")
        self.assertFalse(out["external_send"])
    def test_dedupe_exhaustion_ack_not_fixed(self):
        first = self._deliver(self._alerting(),
                              {"target": "ops", "acknowledged": True})
        again = self._deliver(
            self._alerting(),
            {"target": "ops", "acknowledged": True,
             "previous_subject_sha256":
                 first["delivery"]["subject_sha256"]})
        self.assertTrue(again["delivery"]["deduped"])
        self.assertFalse(again["delivery"]["needed"])
        self.assertFalse(again["delivery"]["fixed"])
        self.assertTrue(again["delivery"]["ack_is_not_fixed"])
        last = self._deliver(self._alerting(),
                             {"target": "ops", "attempt": 3})
        self.assertFalse(last["delivery"]["retryable"])
        self.assertEqual(last["delivery"]["next_action"],
                         "exhausted_escalate_host")
    def test_watch_deduped_alert_suppressed(self):
        payload = self._alerting()
        first = self._deliver(payload)
        payload["watch"] = {
            "threshold": 1, "consecutive_failures": 1,
            "last_subject_sha256":
                first["delivery"]["subject_sha256"],
            "acknowledged": True}
        out = self._deliver(payload)
        self.assertTrue(out["watch"]["deduped"], out)
        self.assertFalse(out["watch"]["alert"])
        self.assertFalse(out["delivery"]["needed"])
        self.assertFalse(out["delivery"]["fixed"])
    def test_receipt_verifies_ledger_and_injected_sender(self):
        d = self._deliver(self._alerting())["delivery"]
        verified = call(action="deliver_verify",
                        delivery=json.dumps(d))
        self.assertEqual(verified["verdict"], "pass", verified)
        ledger = call(action="deliver_ledger",
                      ledger=json.dumps([d]))
        self.assertEqual(ledger["verdict"], "pass", ledger)
        from nomorals.tools.memory_recall import (
            deliver_ledger_watch_delivery_watch_alert)
        sent_to = []
        live = deliver_ledger_watch_delivery_watch_alert(
            self._alerting(), {"target": "ops"},
            sender=sent_to.append)
        self.assertTrue(live["delivery"]["sent"])
        self.assertTrue(live["external_send"])
        self.assertEqual(len(sent_to), 1)
        self.assertEqual(live["delivery"]["next_action"],
                         "none_already_sent")
        def boom(_receipt):
            raise RuntimeError("down")
        failed = deliver_ledger_watch_delivery_watch_alert(
            self._alerting(), {"target": "ops"}, sender=boom)
        self.assertFalse(failed["delivery"]["sent"])
        self.assertEqual(failed["delivery"]["sender_error"],
                         "RuntimeError")
        self.assertTrue(failed["delivery"]["retryable"])
        forged = dict(d, sent=True, external_send=True)
        bad = call(action="deliver_verify",
                   delivery=json.dumps(forged))
        self.assertEqual(bad["verdict"], "fail")
    def test_caps_secret_plain_words_status(self):
        over = self._deliver(self._alerting(),
                             {"target": "ops", "attempt": 99})
        self.assertFalse(over["ok"])
        self.assertEqual(over["error_kind"], "cap_exceeded")
        token = "api_key" + '="supersecretvalue123"'
        secret = self._deliver(self._alerting(), {"target": token})
        self.assertFalse(secret["ok"])
        self.assertEqual(secret["error_kind"], "secret_refused")
        self.assertNotIn("supersecretvalue123", json.dumps(secret))
        out = call(query="deliver ledger watch delivery watch",
                   ledger=json.dumps(self._alerting()),
                   delivery=json.dumps({"target": "ops"}))
        self.assertTrue(out["delivery"]["needed"], out)
        self.assertIn(
            "deliver_ledger_watch_delivery_watch_delivery",
            memory_recall()["actions"])


class MemoryRecallLedgerWatchDeliveryWatchDeliveryAuditWatchTests(
        unittest.TestCase):
    def _receipt(self, attempt=1, sender=None, **delivery):
        from nomorals.tools.memory_recall import (
            deliver_ledger_watch_delivery_watch_alert)
        base = MemoryRecallLedgerWatchDeliveryWatchDeliveryTests()
        delivery.setdefault("target", "ops")
        delivery["attempt"] = attempt
        return deliver_ledger_watch_delivery_watch_alert(
            base._alerting(), delivery, sender=sender)["delivery"]
    def _audit(self, receipts):
        return call(
            action="deliver_ledger_watch_delivery_watch_"
                   "delivery_audit",
            ledger=json.dumps(receipts))
    def _watch(self, previous, current, watch=None):
        return call(
            action="deliver_ledger_watch_delivery_watch_"
                   "delivery_watch",
            ledger=json.dumps({"previous": previous,
                               "current": current,
                               "watch": watch or {"threshold": 1}}))
    def _rehashed(self, receipt, **over):
        import hashlib
        r = dict(receipt); r.update(over)
        body = {k: v for k, v in r.items()
                if k != "delivery_sha256"}
        r["delivery_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True, default=str).encode()).hexdigest()
        return r
    def test_audit_clean_receipt_only_and_sent(self):
        out = self._audit([self._receipt(1)])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["next_action"], "retry_attempt_2")
        self.assertEqual(out["distinct_subjects"], 1)
        self.assertFalse(out["external_send"])
        self.assertFalse(out["gating_authorized"])
        self.assertFalse(out["live_proven"])
        self.assertTrue(out["fixture_is_not_live"])
        sent = self._receipt(1, sender=lambda r: None)
        out = self._audit([sent])
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(out["sent_count"], 1)
        self.assertEqual(out["next_action"], "none_already_sent")
    def test_audit_forged_claims_refused_rehashed(self):
        d = self._receipt(1, acknowledged=True)
        cases = [
            ({"sent": True, "external_send": True},
             "sent_without_injected_sender"),
            ({"fixed": True}, "ack_claimed_fixed"),
            ({"fixture": True, "live_proven": True},
             "fixture_claimed_live"),
            ({"gating_authorized": True}, "gating_claimed"),
            ({"needed": False},
             "needed_not_alert_undeduplicated"),
            ({"next_action": "none_already_sent"},
             "next_action_mismatch"),
            ({"kind": "memory_ledger_watch_alert"},
             "kind_mismatch"),
            ({"finding_kinds": []},
             "verdict_findings_mismatch"),
            ({"finding_kinds": ["made_up"]},
             "finding_kinds_not_closed"),
            ({"ledger_sha256": "0" * 64},
             "subject_ledger_mismatch"),
            ({"subject_sha256": "0" * 64},
             "audit_binding_mismatch"),
            ({"target": "ops"}, "inline_payload_not_hash_only"),
            ({"sender_error": "RuntimeError"},
             "sender_error_without_send"),
        ]
        for over, needle in cases:
            out = self._audit([self._rehashed(d, **over)])
            self.assertEqual(out["verdict"], "fail", (over, out))
            self.assertTrue(any(needle in f
                                for f in out["findings"]),
                            (over, out))
            self.assertFalse(out["gating_authorized"])
            self.assertFalse(out["external_send"])
    def test_audit_duplicate_sequence_attempt_after_sent(self):
        d = self._receipt(1)
        out = self._audit([d, d, self._receipt(3)])
        self.assertEqual(out["verdict"], "fail")
        self.assertTrue(any("duplicate_receipt" in f
                            for f in out["findings"]))
        self.assertTrue(any("attempt_sequence_broken" in f
                            for f in out["findings"]))
        sent = self._receipt(1, sender=lambda r: None)
        out = self._audit([sent, self._receipt(2)])
        self.assertTrue(any("attempt_after_sent" in f
                            for f in out["findings"]), out)
    def test_watch_removed_sent_and_streak_ack_not_fixed(self):
        sent = self._receipt(1, sender=lambda r: None)
        out = self._watch([sent], [],
                          {"threshold": 1, "acknowledged": True})
        self.assertEqual(out["verdict"], "fail", out)
        self.assertIn("sent_delivery_receipt_removed",
                      out["findings"])
        self.assertTrue(out["alert"])
        self.assertTrue(out["ack_is_not_fixed"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["external_send"])
        self.assertFalse(out["gating_authorized"])
        again = self._watch(
            [sent], [],
            {"threshold": 1, "consecutive_failures": 1,
             "last_subject_sha256": out["subject_sha256"],
             "acknowledged": True})
        self.assertTrue(again["deduped"])
        self.assertFalse(again["alert"])
        self.assertEqual(
            again["watch_state"]["consecutive_failures"], 1)
    def test_watch_pass_resets_caps_secret_refused(self):
        out = self._watch([], [self._receipt(1)],
                          {"threshold": 1,
                           "consecutive_failures": 2})
        self.assertEqual(out["verdict"], "pass", out)
        self.assertEqual(
            out["watch_state"]["consecutive_failures"], 0)
        big = self._audit([self._receipt(1)] * 101)
        self.assertFalse(big["ok"])
        self.assertEqual(big["error_kind"], "cap_exceeded")
        token = "api" + "_key"
        secret = call(
            action="deliver_ledger_watch_delivery_watch_"
                   "delivery_audit",
            ledger=json.dumps([{token: "supersecretvalue123"}]))
        self.assertFalse(secret["ok"])
        self.assertEqual(secret["error_kind"], "secret_refused")
        self.assertNotIn("supersecretvalue123", json.dumps(secret))
    def test_plain_words_and_status(self):
        d = self._receipt(1)
        out = call(
            query="audit ledger watch delivery watch delivery",
            ledger=json.dumps([d]))
        self.assertEqual(out["verdict"], "pass", out)
        out = call(
            query="watch ledger watch delivery watch delivery",
            ledger=json.dumps(
                {"previous": [], "current": [d],
                 "watch": {"threshold": 1}}))
        self.assertEqual(out["verdict"], "pass", out)
        # Earlier plain words still route their own layers.
        out = call(query="audit ledger watch delivery",
                   ledger=json.dumps([d]))
        self.assertEqual(out["verdict"], "fail", out)
        actions = memory_recall()["actions"]
        self.assertIn(
            "deliver_ledger_watch_delivery_watch_delivery_audit",
            actions)
        self.assertIn(
            "deliver_ledger_watch_delivery_watch_delivery_watch",
            actions)
