"""search_everything organ: validation, paging, provenance, plain words."""

from __future__ import annotations

import types
import unittest

from nomorals.tools.search_everything import (
    PRIVATE_SOURCES, parse_ask, register, search_everything)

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

if __name__ == "__main__":
    unittest.main()
