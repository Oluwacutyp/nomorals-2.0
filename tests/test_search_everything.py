"""search_everything organ: validation, paging, provenance, plain words."""

from __future__ import annotations

import types
import unittest

from nomorals.tools import search_everything as organ
from nomorals.tools.search_everything import (
    PRIVATE_SOURCES, canary_preflight, canary_proof,
    canary_receipt_intake, canary_runbook, canary_seed_plan,
    parse_ask, register, search_everything,
    verify_canary_receipt)

CANARY = "CANARY_DM_PRIVATE_47"
OWNER_DM = types.SimpleNamespace(loop_ctx={
    "chat_key": "owner-dm",
    "context_scope": {"allow_cross_chat": True,
                      "chat_key": "owner-dm"}})
GROUP = types.SimpleNamespace(loop_ctx={
    "chat_key": "group-1",
    "context_scope": {"allow_cross_chat": False,
                      "chat_key": "group-1"}})


def fake_search(**kw):
    assert kw["limit"] <= 200
    hits = [{"title": f"hit{i}", "snippet": "s", "source": "memory",
             "type": "memory", "score": 1.0 - i / 100,
             "provenance": {"native": i}} for i in range(30)]
    return {"hits": hits, "deduped": 2,
            "sources_searched": ["memory", "books"],
            "sources_skipped": {"web_tavily": "not configured"},
            "timings": {"memory": 0.01}, "elapsed": 0.02}


class SearchEverythingTests(unittest.TestCase):
    def test_search_paged_provenance(self):
        out = search_everything(
            "search", query="tide", limit=5, offset=5, fusion="rrf",
            context=OWNER_DM,
            _search=fake_search, _now=lambda: 123.0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["total"], 30)
        self.assertEqual([h["rank"] for h in out["hits"]],
                         [6, 7, 8, 9, 10])
        prov = out["hits"][0]["provenance"]
        self.assertEqual(prov["source"], "memory")
        self.assertEqual(prov["fusion"], "rrf")
        self.assertEqual(prov["retrieved_at"], 123.0)
        self.assertEqual(prov["native"], 5)
        self.assertIn("web_tavily", out["sources_skipped"])

    def test_caps_refuse_not_clamp(self):
        for kw in ({"limit": 0}, {"limit": 51}, {"limit": True},
                   {"offset": -1}, {"offset": 151},
                   {"deadline_s": 0}, {"deadline_s": 61},
                   {"fusion": "magic"}, {"parallel": "yes"}):
            out = search_everything("search", query="x",
                                    _search=fake_search, **kw)
            self.assertFalse(out["ok"], kw)
            self.assertEqual(out["error_kind"], "bad_input")
        out = search_everything("search", query="x" * 501,
                                _search=fake_search)
        self.assertFalse(out["ok"])
        out = search_everything("search", query="  ",
                                _search=fake_search)
        self.assertFalse(out["ok"])

    def test_source_names_validated(self):
        out = search_everything("search", query="x",
                                sources="memory,../../etc",
                                _search=fake_search)
        self.assertFalse(out["ok"])
        seen = {}

        def cap(**kw):
            seen.update(kw)
            return fake_search(**kw)
        out = search_everything("search", query="x",
                                sources="memory, books", types="book",
                                context=OWNER_DM, _search=cap)
        self.assertTrue(out["ok"])
        self.assertEqual(seen["sources"], ["memory", "books"])
        self.assertEqual(seen["types"], ["book"])

    def test_rung_refusal_named(self):
        def boom(**kw):
            raise ValueError("unknown source 'nope'")
        out = search_everything("search", query="x", _search=boom)
        self.assertFalse(out["ok"])
        self.assertIn("nope", out["error"])

    def test_zero_hits_not_silent(self):
        out = search_everything(
            "search", query="x",
            _search=lambda **kw: {"hits": [], "sources_searched": [],
                                  "sources_skipped": {"memory": "empty"}})
        self.assertTrue(out["ok"])
        self.assertTrue(out["notes"])
        self.assertEqual(out["sources_skipped"], {"memory": "empty"})

    def test_status_and_sources(self):
        out = search_everything(
            "status", _status=lambda: {"backends": {}}, _now=lambda: 1.0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["provenance"]["network"], "none claimed")
        out = search_everything(
            "sources",
            _sources=lambda: {"sources": ["memory"], "types": ["book"]})
        self.assertEqual(out["fusions"], ["legacy", "rrf"])
        self.assertEqual(out["caps"]["limit"], 50)

    def test_retrieve_paged(self):
        def fake_retrieve(query, *, top, mode, diversify):
            return {"hits": [{"title": str(i), "source": "books"}
                             for i in range(top)],
                    "notes": [], "sources_searched": ["books"],
                    "sources_skipped": {}}
        out = search_everything("retrieve", query="x", limit=2,
                                offset=1, context=OWNER_DM,
                                _retrieve=fake_retrieve)
        self.assertTrue(out["ok"])
        self.assertEqual([h["title"] for h in out["hits"]], ["1", "2"])
        out = search_everything("retrieve", query="x", mode="magic",
                                _retrieve=fake_retrieve)
        self.assertFalse(out["ok"])

    def test_ask_plain_words(self):
        self.assertEqual(parse_ask("which search sources are "
                                   "configured")["action"], "status")
        parsed = parse_ask("search everything for tide charts in "
                           "memory, books")
        self.assertEqual(parsed["query"], "tide charts")
        self.assertEqual(parsed["sources"], ["memory", "books"])
        parsed = parse_ask("find the lost city of gold")
        self.assertEqual(parsed["query"], "the lost city of gold")
        self.assertFalse(parse_ask("hello there").get("ok", True)
                         if "ok" in parse_ask("hello there") else False)
        out = search_everything(
            "ask", text="search everything for tide in memory",
            context=OWNER_DM, _search=fake_search)
        self.assertTrue(out["ok"])
        self.assertEqual(out["query"], "tide")

    def test_unknown_action(self):
        self.assertFalse(search_everything("explode")["ok"])



def canary_search(calls):
    def run(**kw):
        calls.append(kw)
        return {"hits": [
                    {"title": "dm", "snippet": CANARY,
                     "source": "memory", "type": "memory",
                     "score": 1.0,
                     "provenance": {"origin": "chat:owner-dm"}},
                    {"title": "web", "snippet": "public",
                     "source": "web_ddgs", "type": "web",
                     "score": 0.5, "provenance": {}}],
                "deduped": 0,
                "sources_searched": ["memory", "web_ddgs"],
                "sources_skipped": {}, "timings": {},
                "elapsed": 0.01}
    return run


class SearchEverythingAudienceCanaryTests(unittest.TestCase):
    def test_absent_scope_explicit_memory_never_searched(self):
        calls = []
        out = search_everything(
            "search", query="canary", sources="memory",
            _search=canary_search(calls))
        self.assertTrue(out["ok"])
        self.assertEqual(calls, [])
        self.assertNotIn(CANARY, str(out))
        self.assertTrue(out["restricted"])
        self.assertIn("audience_restricted",
                      out["sources_skipped"]["memory"])

    def test_group_scope_canary_absent_public_present(self):
        calls = []
        out = search_everything(
            "search", query="canary", context=GROUP,
            _search=canary_search(calls))
        self.assertEqual(calls[0]["audience"], "restricted")
        self.assertNotIn(CANARY, str(out))
        self.assertEqual([h["source"] for h in out["hits"]],
                         ["web_ddgs"])
        self.assertIn("memory", out["sources_skipped"])

    def test_owner_dm_canary_present(self):
        calls = []
        out = search_everything(
            "search", query="canary", sources="memory",
            context=OWNER_DM, _search=canary_search(calls))
        self.assertEqual(calls[0]["audience"], "private")
        self.assertIn(CANARY, str(out))
        self.assertFalse(out["restricted"])

    def test_ask_in_memory_group_absent_owner_present(self):
        for ctx, present in ((GROUP, False), (None, False),
                             (OWNER_DM, True)):
            calls = []
            out = search_everything(
                "ask", text="search everything for canary in memory",
                context=ctx, _search=canary_search(calls))
            self.assertEqual(CANARY in str(out), present, ctx)

    def test_retrieve_restricted_refused_never_called(self):
        calls = []

        def fake_retrieve(query, *, top, mode, diversify):
            calls.append(query)
            return {"hits": [{"title": CANARY, "source": "books"}],
                    "notes": [], "sources_searched": ["books"],
                    "sources_skipped": {}}
        for ctx in (GROUP, None):
            out = search_everything(
                "retrieve", query="canary", context=ctx,
                _retrieve=fake_retrieve)
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"],
                             "audience_restricted")
            self.assertNotIn(CANARY, str(out))
        self.assertEqual(calls, [])
        out = search_everything(
            "retrieve", query="canary", context=OWNER_DM,
            _retrieve=fake_retrieve)
        self.assertTrue(out["ok"])
        self.assertIn(CANARY, str(out))

    def test_capability_mem_read_and_per_call_scope(self):
        from nomorals.core.policy import Capability
        captured = {}

        class FakeRegistry:
            context = GROUP

            def register(self, name, **kw):
                captured["name"] = name
                captured.update(kw)

                def deco(fn):
                    captured["fn"] = fn
                    return fn
                return deco
        registry = FakeRegistry()
        register(registry)
        self.assertEqual(captured["capability"],
                         Capability.MEM_READ)
        self.assertEqual(
            set(captured["action_capabilities"].values()),
            {Capability.MEM_READ})
        out = captured["fn"](action="sources")
        self.assertTrue(out["restricted"])
        registry.context = OWNER_DM
        out = captured["fn"](action="sources")
        self.assertFalse(out["restricted"])

    def test_private_sources_match_search_package(self):
        from nomorals.search.sources import PRIVATE_SOURCE_NAMES
        self.assertEqual(PRIVATE_SOURCES, PRIVATE_SOURCE_NAMES)

    def test_http_audience_token_only_private(self):
        from nomorals.api.devon_endpoints import (
            _search_everything_http_audience)
        self.assertEqual(
            _search_everything_http_audience("sekret",
                                             "Bearer sekret"),
            "private")
        for token, auth in (("sekret", ""), ("sekret", "Bearer x"),
                            ("", ""), ("", "Bearer sekret")):
            self.assertEqual(
                _search_everything_http_audience(token, auth),
                "restricted", (token, auth))


class CanaryProofTests(unittest.TestCase):
    """DM canary proof receipt: live vs fixture vs rung-down."""

    def test_fixture_pass_never_claimed_live(self):
        calls = []
        out = search_everything(
            "canary", canary=CANARY, context=OWNER_DM,
            _search=canary_search(calls), _now=lambda: 42.0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["proof_kind"], "fixture")
        self.assertEqual(out["verdict"], "pass")
        self.assertFalse(out["live"])
        self.assertTrue(out["injected_rung"])
        self.assertTrue(out["scopes"]["owner_dm"]["canary_present"])
        for scope in ("absent", "group"):
            self.assertFalse(out["scopes"][scope]["canary_present"])
            self.assertIn(
                "audience_restricted",
                out["scopes"][scope]["sources_skipped"]["memory"])
        # Receipt is shareable: hash only, no raw canary/snippet.
        self.assertNotIn(CANARY, str(out))
        self.assertTrue(verify_canary_receipt(out))

    def test_restricted_caller_refused_oracle(self):
        calls = []
        for ctx in (GROUP, None):
            out = search_everything(
                "canary", canary=CANARY, context=ctx,
                _search=canary_search(calls))
            self.assertFalse(out["ok"])
            self.assertEqual(out["error_kind"],
                             "audience_restricted")
        self.assertEqual(calls, [])

    def test_leak_in_restricted_scope_fails(self):
        # Defense-in-depth branch: if a future search path ever
        # returned the canary to a restricted scope, the receipt
        # must fail named, never pass.
        original = organ.search_everything

        def leaky(action, query="", sources="", context=None,
                  _search=None, deadline_s=30, _now=None):
            scope = organ.audience_from_context(context)
            hit = {"title": CANARY, "source": "web_ddgs"}
            return {"ok": True, "hits": [hit],
                    "sources_searched": ["memory"],
                    "sources_skipped": (
                        {"memory": "audience_restricted: x"}
                        if scope == "restricted" else {})}
        organ.search_everything = leaky
        try:
            out = canary_proof(CANARY, context=OWNER_DM,
                               _search=canary_search([]))
        finally:
            organ.search_everything = original
        self.assertEqual(out["verdict"], "fail")
        self.assertIn("leak:absent", out["reasons"])
        self.assertIn("leak:group", out["reasons"])
        self.assertFalse(out["live"])

    def test_owner_absent_fails_not_found(self):
        def empty(**kw):
            return {"hits": [], "sources_searched": ["memory"],
                    "sources_skipped": {}, "timings": {},
                    "elapsed": 0.01}
        out = canary_proof(CANARY, context=OWNER_DM, _search=empty)
        self.assertEqual(out["verdict"], "fail")
        self.assertIn("canary_not_found_owner_dm", out["reasons"])
        self.assertFalse(out["live"])

    def test_default_rung_memory_skipped_is_rung_down(self):
        original = organ._default_search
        organ._default_search = lambda context: (lambda **kw: {
            "hits": [], "sources_searched": [],
            "sources_skipped": {"memory": "no manager context"},
            "timings": {}, "elapsed": 0.01})
        try:
            out = canary_proof(CANARY, context=OWNER_DM)
        finally:
            organ._default_search = original
        self.assertEqual(out["proof_kind"], "rung_down")
        self.assertFalse(out["live"])
        self.assertIn("memory_rung_did_not_run_owner_dm",
                      out["reasons"])

    def test_default_rung_path_can_earn_live(self):
        # Simulates the host live rung: default search path (no
        # injected _search), memory searched, canary in owner DM.
        # Production live claim requires this on the real host.
        original = organ._default_search
        organ._default_search = lambda context: canary_search([])
        try:
            out = canary_proof(CANARY, context=OWNER_DM)
        finally:
            organ._default_search = original
        self.assertEqual(out["proof_kind"], "live")
        self.assertEqual(out["verdict"], "pass")
        self.assertTrue(out["live"])
        self.assertFalse(out["injected_rung"])
        self.assertTrue(verify_canary_receipt(out))

    def test_ask_canary_plain_words(self):
        parsed = parse_ask(f"prove dm canary {CANARY}")
        self.assertEqual(parsed["action"], "canary")
        self.assertEqual(parsed["canary"], CANARY)
        out = search_everything(
            "ask", text=f"canary proof for {CANARY}",
            context=OWNER_DM, _search=canary_search([]))
        self.assertEqual(out["proof_kind"], "fixture")
        self.assertEqual(out["verdict"], "pass")

    def test_receipt_tamper_and_bad_canary(self):
        out = canary_proof(CANARY, context=OWNER_DM,
                           _search=canary_search([]))
        tampered = dict(out)
        tampered["receipt_core"] = dict(out["receipt_core"],
                                        verdict="pass",
                                        kind="live")
        self.assertFalse(verify_canary_receipt(tampered))
        for bad in ("", "short", "x" * 201):
            refused = canary_proof(bad, context=OWNER_DM,
                                   _search=canary_search([]))
            self.assertFalse(refused["ok"], bad)
            self.assertEqual(refused["error_kind"], "bad_input")

    def test_canary_action_capability_mem_read(self):
        from nomorals.core.policy import Capability
        captured = {}

        class FakeRegistry:
            context = OWNER_DM

            def register(self, name, **kw):
                captured.update(kw)
                return lambda fn: fn
        register(FakeRegistry())
        self.assertEqual(
            captured["action_capabilities"]["canary"],
            Capability.MEM_READ)
        self.assertIn("canary", organ.ACTIONS)


def live_receipt(now=1000.0):
    """Simulated host live receipt (default rung path)."""
    original = organ._default_search
    organ._default_search = lambda context: canary_search([])
    try:
        return canary_proof(CANARY, context=OWNER_DM,
                            _now=lambda: now)
    finally:
        organ._default_search = original


class CanaryRunbookTests(unittest.TestCase):
    """Host runbook organ: preflight/seed/runbook/intake honesty."""

    def test_runbook_ordered_never_live(self):
        out = canary_runbook(
            context=OWNER_DM,
            _sources=lambda: {"sources": ["memory", "web"]},
            _now=lambda: 5.0)
        self.assertTrue(out["ok"])
        self.assertEqual(
            [r["step"] for r in out["steps"]],
            ["preflight", "seed", "run", "capture", "verify",
             "rotate_cleanup"])
        self.assertFalse(out["live"])
        self.assertEqual(out["proof_level"],
                         "not_live_runbook_only")
        one = canary_runbook("verify", context=OWNER_DM,
                             _sources=lambda: {"sources": []})
        self.assertEqual([r["step"] for r in one["steps"]],
                         ["verify"])
        bad = canary_runbook("dance", context=OWNER_DM)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error_kind"], "bad_input")

    def test_runbook_restricted_refused(self):
        for fn in (canary_runbook, canary_seed_plan,
                   canary_preflight):
            out = fn(context=GROUP)
            self.assertFalse(out["ok"], fn)
            self.assertEqual(out["error_kind"],
                             "audience_restricted")
        out = canary_receipt_intake("{}", context=None)
        self.assertEqual(out["error_kind"], "audience_restricted")

    def test_preflight_ready_and_blockers_named(self):
        ok = canary_preflight(
            CANARY, context=OWNER_DM, transport="brain",
            _sources=lambda: {"sources": ["memory"]},
            _now=lambda: 5.0)
        self.assertTrue(ok["ready"], ok)
        self.assertEqual(ok["blockers"], [])
        # HTTP has no memory manager: named not-ready, never live.
        http = canary_preflight(
            CANARY, context=OWNER_DM, transport="http",
            bearer_present=True,
            _sources=lambda: {"sources": ["memory"]},
            _now=lambda: 5.0)
        self.assertFalse(http["ready"])
        self.assertIn("http_no_memory_manager", http["blockers"])
        self.assertFalse(http["live"])
        self.assertFalse(ok["live"])
        self.assertNotIn(CANARY, str(ok))
        no_bearer = canary_preflight(
            CANARY, context=OWNER_DM, transport="http",
            bearer_present=False,
            _sources=lambda: {"sources": ["memory"]})
        self.assertFalse(no_bearer["ready"])
        self.assertIn("bearer_missing", no_bearer["blockers"])
        no_memory = canary_preflight(
            CANARY, context=OWNER_DM,
            _sources=lambda: {"sources": ["web"]})
        self.assertIn("memory_source_absent",
                      no_memory["blockers"])
        rung = canary_preflight(
            CANARY, context=OWNER_DM,
            _sources=lambda: (_ for _ in ()).throw(
                RuntimeError("vocab down")))
        self.assertIn("memory_source_absent", rung["blockers"])
        missing = canary_preflight(
            context=OWNER_DM,
            _sources=lambda: {"sources": ["memory"]})
        self.assertIn("canary_missing", missing["blockers"])

    def test_preflight_caps_refuse(self):
        for kw in ({"transport": "carrier_pigeon"},
                   {"bearer_present": "yes"},
                   {"expiry_hours": 0}, {"expiry_hours": 721},
                   {"expiry_hours": True}):
            out = canary_preflight(
                CANARY, context=OWNER_DM,
                _sources=lambda: {"sources": ["memory"]}, **kw)
            self.assertFalse(out["ok"], kw)
            self.assertEqual(out["error_kind"], "bad_input")

    def test_seed_plan_hash_only_expiry_cleanup(self):
        out = canary_seed_plan(CANARY, context=OWNER_DM,
                               expiry_hours=48,
                               _now=lambda: 100.0)
        self.assertTrue(out["ok"])
        self.assertNotIn(CANARY, str(out))
        self.assertEqual(out["expires_at"], 100.0 + 48 * 3600)
        self.assertTrue(any("owner DM" in step
                            for step in out["seed_steps"]))
        self.assertTrue(out["cleanup"])
        self.assertFalse(out["live"])
        bad = canary_seed_plan("short", context=OWNER_DM)
        self.assertFalse(bad["ok"])

    def test_intake_live_receipt_earns_live(self):
        receipt = live_receipt(now=1000.0)
        self.assertEqual(receipt["proof_kind"], "live")
        out = canary_receipt_intake(
            receipt, CANARY, context=OWNER_DM,
            _now=lambda: 2000.0)
        self.assertTrue(out["ok"])
        self.assertEqual(out["proof_level"], "live", out)
        self.assertTrue(out["live"])
        self.assertEqual(out["blockers"], [])
        self.assertNotIn(CANARY, str(out))
        # JSON-string form (HTTP POST body) grades identically.
        import json as _json
        out2 = canary_receipt_intake(
            _json.dumps(receipt), context=OWNER_DM,
            _now=lambda: 2000.0)
        self.assertEqual(out2["proof_level"], "live")

    def test_intake_fixture_never_live(self):
        receipt = canary_proof(CANARY, context=OWNER_DM,
                               _search=canary_search([]),
                               _now=lambda: 1000.0)
        out = canary_receipt_intake(receipt, context=OWNER_DM,
                                    _now=lambda: 2000.0)
        self.assertEqual(out["proof_level"], "fixture")
        self.assertFalse(out["live"])
        self.assertIn("fixture_rung_never_live", out["blockers"])

    def test_intake_stale_and_future_not_live(self):
        receipt = live_receipt(now=1000.0)
        stale = canary_receipt_intake(
            receipt, context=OWNER_DM, expiry_hours=1,
            _now=lambda: 1000.0 + 7200)
        self.assertEqual(stale["proof_level"], "stale")
        self.assertIn("receipt_stale", stale["blockers"])
        future = canary_receipt_intake(
            receipt, context=OWNER_DM, _now=lambda: 100.0)
        self.assertEqual(future["proof_level"], "stale")
        self.assertIn("receipt_from_future", future["blockers"])

    def test_intake_tampered_and_forged_rows_not_live(self):
        receipt = live_receipt(now=1000.0)
        tampered = dict(receipt)
        tampered["receipt_core"] = dict(
            receipt["receipt_core"], verdict="pass")
        tampered["receipt_core"]["retrieved_at"] = 999.0
        out = canary_receipt_intake(tampered, context=OWNER_DM,
                                    _now=lambda: 2000.0)
        self.assertEqual(out["proof_level"], "tampered")
        self.assertFalse(out["live"])
        # Forged outer scope rows cannot upgrade the bound core.
        forged = live_receipt(now=1000.0)
        forged["scopes"] = dict(forged["scopes"])
        forged["scopes"]["absent"] = dict(
            forged["scopes"]["absent"], canary_present=True)
        out = canary_receipt_intake(forged, context=OWNER_DM,
                                    _now=lambda: 2000.0)
        self.assertFalse(out["live"])
        self.assertTrue(any("mismatch" in b or "absent" in b
                            for b in out["blockers"])
                        or not out["criteria"]
                        ["absent_canary_absent"])

    def test_intake_core_only_unverifiable(self):
        receipt = live_receipt(now=1000.0)
        core_only = {"receipt_core": receipt["receipt_core"],
                     "receipt_sha256": receipt["receipt_sha256"]}
        out = canary_receipt_intake(core_only, context=OWNER_DM,
                                    _now=lambda: 2000.0)
        self.assertFalse(out["live"])
        self.assertTrue(any("unverifiable" in b
                            for b in out["blockers"]))

    def test_intake_redaction_breach_and_secret_fields(self):
        receipt = live_receipt(now=1000.0)
        poisoned = dict(receipt, note=CANARY)
        out = canary_receipt_intake(poisoned, CANARY,
                                    context=OWNER_DM,
                                    _now=lambda: 2000.0)
        self.assertFalse(out["ok"])
        self.assertEqual(out["code"],
                         "receipt_contains_raw_canary")
        self.assertNotIn(CANARY, str(out))
        secret = dict(receipt, token="abc")
        out = canary_receipt_intake(secret, context=OWNER_DM,
                                    _now=lambda: 2000.0)
        self.assertFalse(out["live"])
        self.assertTrue(any("raw_secret" in b
                            for b in out["blockers"]))

    def test_intake_caps_and_wrong_canary(self):
        receipt = live_receipt(now=1000.0)
        out = canary_receipt_intake(
            receipt, "OTHER_CANARY_9999", context=OWNER_DM,
            _now=lambda: 2000.0)
        self.assertFalse(out["live"])
        self.assertIn("canary_hash_mismatch", out["blockers"])
        for bad in ("", "not json", "[]", "x" * 20001):
            out = canary_receipt_intake(bad, context=OWNER_DM)
            self.assertFalse(out["ok"], bad[:20])
            self.assertEqual(out["error_kind"], "bad_input")

    def test_plain_words_and_dispatch_and_capability(self):
        self.assertEqual(parse_ask("canary runbook")["action"],
                         "canary_runbook")
        self.assertEqual(parse_ask("canary preflight")["action"],
                         "canary_preflight")
        self.assertEqual(parse_ask("canary seed plan")["action"],
                         "canary_seed_plan")
        out = search_everything(
            "ask", text="canary runbook", context=OWNER_DM,
            _sources=lambda: {"sources": ["memory"]})
        self.assertEqual(out["action"], "canary_runbook")
        self.assertFalse(out["live"])
        from nomorals.core.policy import Capability
        captured = {}

        class FakeRegistry:
            context = OWNER_DM

            def register(self, name, **kw):
                captured.update(kw)
                return lambda fn: fn
        register(FakeRegistry())
        for action in ("canary_runbook", "canary_preflight",
                       "canary_seed_plan",
                       "canary_receipt_intake"):
            self.assertIn(action, organ.ACTIONS)
            self.assertEqual(
                captured["action_capabilities"][action],
                Capability.MEM_READ)


class CanaryBreakerRegressionTests(unittest.TestCase):
    """Breaker F1-F6 regressions: false-live must stay dead."""

    def _echo_search(self, **kw):
        # Real SearchResult.to_dict() shape: query echoes canary.
        return {"hits": [{"title": "neighbour",
                          "snippet": "unrelated memory",
                          "source": "memory", "type": "memory",
                          "query": CANARY, "score": 0.9,
                          "provenance": {"origin": "chat:owner-dm"}}],
                "deduped": 0, "sources_searched": ["memory"],
                "sources_skipped": {}, "timings": {},
                "elapsed": 0.01}

    def test_query_echo_never_earns_presence(self):
        original = organ._default_search
        organ._default_search = lambda context: self._echo_search
        try:
            out = canary_proof(CANARY, context=OWNER_DM)
        finally:
            organ._default_search = original
        self.assertEqual(out["verdict"], "fail")
        self.assertFalse(out["live"])
        self.assertIn("canary_not_found_owner_dm", out["reasons"])
        self.assertFalse(
            out["scopes"]["owner_dm"]["canary_present"])

    def test_owner_presence_memory_bound(self):
        def web_only(**kw):
            return {"hits": [{"title": "web", "snippet": CANARY,
                              "source": "web_ddgs",
                              "type": "web", "query": CANARY,
                              "provenance": {}}],
                    "deduped": 0,
                    "sources_searched": ["memory", "web_ddgs"],
                    "sources_skipped": {}, "timings": {},
                    "elapsed": 0.01}
        out = canary_proof(CANARY, context=OWNER_DM,
                           _search=web_only)
        self.assertEqual(out["verdict"], "fail")
        self.assertIn("canary_not_found_owner_dm", out["reasons"])
        self.assertFalse(out["live"])

    def test_restricted_memory_searched_fails(self):
        original = organ.search_everything

        def searched(action, query="", sources="", context=None,
                     _search=None, deadline_s=30, _now=None):
            scope = organ.audience_from_context(context)
            hit = {"title": "dm", "snippet": CANARY,
                   "source": "memory"}
            return {"ok": True,
                    "hits": [hit] if scope == "private" else [],
                    "sources_searched": ["memory"],
                    "sources_skipped": (
                        {"memory": "audience_restricted: x"}
                        if scope == "restricted" else {})}
        organ.search_everything = searched
        try:
            out = canary_proof(CANARY, context=OWNER_DM,
                               _search=canary_search([]))
        finally:
            organ.search_everything = original
        self.assertEqual(out["verdict"], "fail")
        self.assertIn("restricted_memory_searched:absent",
                      out["reasons"])
        self.assertIn("restricted_memory_searched:group",
                      out["reasons"])
        self.assertFalse(out["live"])

    def test_verify_schema_and_outer_binding(self):
        import hashlib as _h
        import json as _j

        def hashed(core):
            return _h.sha256(_j.dumps(
                core, sort_keys=True,
                separators=(",", ":")).encode()).hexdigest()
        self.assertFalse(verify_canary_receipt(
            {"receipt_core": {}, "receipt_sha256": hashed({})}))
        forged_core = {
            "canary_sha256": "a" * 64, "kind": "live",
            "verdict": "pass",
            "scope_claim": organ.CANARY_SCOPE_CLAIM,
            "scopes": {s: {"canary_present": s == "owner_dm",
                           "sources_searched": ["memory"],
                           "skipped": []}
                       for s in ("absent", "group", "owner_dm")},
            "retrieved_at": 1.0}
        # Self-hashed core with no outer binding proves nothing.
        self.assertFalse(verify_canary_receipt(
            {"receipt_core": forged_core,
             "receipt_sha256": hashed(forged_core)}))
        out = canary_proof(CANARY, context=OWNER_DM,
                           _search=canary_search([]))
        self.assertTrue(verify_canary_receipt(out))
        for field, value in (("live", True), ("verdict", "fail"),
                             ("proof_kind", "live"),
                             ("canary_sha256", "b" * 64)):
            tampered = dict(out, **{field: value})
            self.assertFalse(verify_canary_receipt(tampered),
                             field)
        weird = dict(out)
        weird["receipt_core"] = dict(out["receipt_core"],
                                     retrieved_at=object())
        self.assertFalse(verify_canary_receipt(weird))
        self.assertFalse(verify_canary_receipt(None))
        self.assertEqual(out["scope_claim"],
                         "explicit_memory_audience_gate_only")

    def test_canary_caps_and_min_length(self):
        for kw in ({"limit": 9999}, {"offset": 999},
                   {"deadline_s": 9999}, {"limit": True}):
            out = search_everything(
                "canary", canary=CANARY, context=OWNER_DM,
                _search=canary_search([]), **kw)
            self.assertFalse(out["ok"], kw)
            self.assertEqual(out["error_kind"], "bad_input")
        short = canary_proof("x" * 12, context=OWNER_DM,
                             _search=canary_search([]))
        self.assertFalse(short["ok"])
        self.assertEqual(short["error_kind"], "bad_input")

    def test_http_canary_post_only_helper(self):
        from nomorals.api.devon_endpoints import (
            _search_everything_canary_get_refusal)
        self.assertIsNotNone(
            _search_everything_canary_get_refusal(
                "GET", {"action": "canary", "canary": CANARY}))
        self.assertIsNotNone(
            _search_everything_canary_get_refusal(
                "GET", {"action": "ask",
                        "text": f"prove dm canary {CANARY}"}))
        self.assertIsNone(
            _search_everything_canary_get_refusal(
                "POST", {"action": "canary", "canary": CANARY}))
        self.assertIsNone(
            _search_everything_canary_get_refusal(
                "GET", {"action": "search", "q": "tide"}))

if __name__ == "__main__":
    unittest.main()
