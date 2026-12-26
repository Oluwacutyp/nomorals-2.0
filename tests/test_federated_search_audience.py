"""Federated ``/search all`` audience canary (claim #16 sibling).

The leak: ``search`` is a public command, but the federated
handler dropped the room and returned unscoped memory/docs/code/
timeline snippets into group/stranger chats — deterministic, no
model step. The brain tool also declared NET_OUT while reaching
private stores and ignored ``context_scope``.

These tests pin: private sources excluded + named skipped for
restricted audiences (never probed/searched), owner DM unchanged,
handler audience truth (owner+DM only), and the tool's
MEM_READ capability + scope enforcement, plus the ``retrieve``
sibling (books/wisdom corpora, same scope rule). Offline fakes only.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nomorals.core.policy import Capability
from nomorals.search.errors import SearchError
from nomorals.search.federated import federated_search
from nomorals.search.model import SearchResult
from nomorals.search.sources import PRIVATE_SOURCE_NAMES, SourceAdapter

CANARY = "CANARY-DM-ONLY-FACT-9b2c"
PRIVATE = sorted(PRIVATE_SOURCE_NAMES)


class FakeAdapter(SourceAdapter):
    description = "fake"

    def __init__(self, name, hits=None):
        self.name = name
        self.result_type = name
        self._hits = hits or []
        self.probes = 0
        self.searches = 0

    def probe(self):
        self.probes += 1
        return None

    def search(self, query, *, limit, since=None, before=None):
        self.searches += 1
        return list(self._hits[:limit])


def _hit(source, title):
    return SearchResult(
        query="q", title=title, snippet=f"snippet {title}",
        source=source, type=source, raw_score=1.0,
        source_id=f"{source}:{title}")


def _adapters():
    ads = {name: FakeAdapter(name, [_hit(name, CANARY)])
           for name in PRIVATE}
    ads["web_searxng"] = FakeAdapter(
        "web_searxng", [_hit("web_searxng", "public hit")])
    return ads


# ── federated gate ───────────────────────────────────────────────

def test_restricted_excludes_private_named_never_searched():
    ads = _adapters()
    resp = federated_search(
        "q", adapters=ads, sources=[*PRIVATE, "web_searxng"],
        audience="restricted")
    titles = [h.title for h in resp.hits]
    assert titles == ["public hit"]
    assert CANARY not in str(resp.to_dict())
    for name in PRIVATE:
        assert resp.sources_skipped[name].startswith(
            "audience_restricted")
        assert name not in resp.sources_searched
        # Excluded before probe/search: no private adapter touched.
        assert ads[name].probes == 0
        assert ads[name].searches == 0
    assert resp.sources_searched == ["web_searxng"]


def test_restricted_explicit_private_source_only():
    # /search local shape: only private sources requested.
    ads = _adapters()
    resp = federated_search(
        "q", adapters=ads, sources=["memory"],
        audience="restricted")
    assert resp.hits == []
    assert resp.sources_searched == []
    assert resp.sources_skipped["memory"].startswith(
        "audience_restricted")


def test_private_audience_unchanged():
    ads = _adapters()
    resp = federated_search(
        "q", adapters=ads, sources=["memory", "web_searxng"],
        audience="private")
    assert CANARY in [h.title for h in resp.hits]
    assert "memory" in resp.sources_searched
    assert "memory" not in resp.sources_skipped


def test_unspecified_audience_without_adapters_fails_closed():
    # No adapters injected + no audience: context-built sources
    # must not include private ones. Web-only request stays legal
    # and private sources are not silently added.
    with patch("nomorals.search.federated.build_adapters",
               return_value={"web_searxng": _adapters()["web_searxng"]}):
        resp = federated_search("q", context=object(),
                                sources=["memory", "web_searxng"])
    assert [h.title for h in resp.hits] == ["public hit"]
    assert resp.sources_skipped["memory"].startswith(
        "audience_restricted")


def test_invalid_audience_raises():
    with pytest.raises(SearchError):
        federated_search("q", adapters=_adapters(),
                         audience="everyone")


# ── handler audience truth ───────────────────────────────────────

def _msg(kind, chat_id="-100"):
    from nomorals.social.chat.base import ChatMessage, ChatRef
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id=chat_id, kind=kind),
        incoming=True, text="/search all steering",
        sender_id="sender-1", message_id="m-1", meta={})


def test_handler_private_audience_owner_dm_only():
    from nomorals.agents.partner.runtime_search import (
        _search_private_audience)
    from nomorals.social.chat.base import ChatKind
    assert _search_private_audience(
        _msg(ChatKind.DM, "42"), True) is True
    # Owner in a group is a public room.
    assert _search_private_audience(
        _msg(ChatKind.GROUP), True) is False
    assert _search_private_audience(
        _msg(ChatKind.CHANNEL), True) is False
    # Stranger DM is restricted.
    assert _search_private_audience(
        _msg(ChatKind.DM, "777"), False) is False
    # Absent message fails closed even for the owner.
    assert _search_private_audience(None, True) is False


def _handler_reply(message, *, is_operator, tail="all steering"):
    from nomorals.agents.partner.runtime_search import (
        RuntimeSearchMixin)

    class _Stub(RuntimeSearchMixin):
        context = object()

        def _is_operator(self, msg):
            return is_operator

        def _offline_feature_refusal(self, feature):
            return None

    seen = {}

    def fake_federated(query, **kw):
        seen.update(kw)
        return SimpleNamespace(
            hits=[], sources_searched=["web_searxng"],
            sources_skipped={
                name: "audience_restricted: private source"
                for name in PRIVATE})

    with patch("nomorals.agents.features.feature_enabled",
               lambda *a, **k: True), \
            patch("nomorals.search.federated.federated_search",
                  fake_federated):
        reply = _Stub()._control_search(
            tail, mode="quick", chat_key="telegram:-100",
            message=message)
    return reply, seen


def test_handler_group_owner_restricted_named_skipped():
    from nomorals.social.chat.base import ChatKind
    reply, seen = _handler_reply(_msg(ChatKind.GROUP),
                                 is_operator=True)
    assert seen["audience"] == "restricted"
    assert CANARY not in reply
    for name in PRIVATE:
        assert f"{name} (audience_restricted" in reply


def test_handler_stranger_dm_and_absent_restricted():
    from nomorals.social.chat.base import ChatKind
    _, seen = _handler_reply(_msg(ChatKind.DM, "777"),
                             is_operator=False, tail="local steering")
    assert seen["audience"] == "restricted"
    _, seen = _handler_reply(None, is_operator=True)
    assert seen["audience"] == "restricted"


def test_handler_owner_dm_private():
    from nomorals.social.chat.base import ChatKind
    _, seen = _handler_reply(_msg(ChatKind.DM, "42"),
                             is_operator=True)
    assert seen["audience"] == "private"


# ── brain tool leg ───────────────────────────────────────────────

class _FakeRegistry:
    def __init__(self, context):
        self.context = context
        self.tools = {}

    def register(self, name, *, description, capability):
        def deco(fn):
            self.tools[name] = (fn, capability)
            return fn
        return deco


def _tool(context):
    from nomorals.tools.federated_search import register
    reg = _FakeRegistry(context)
    register(reg)
    return reg.tools["federated_search"]


def _run_tool(context, **kw):
    fn, capability = _tool(context)
    seen = {}

    def fake_federated(query, **fkw):
        seen.update(fkw)
        return SimpleNamespace(
            to_dict=lambda: {"hits": [], "sources_skipped": {}})

    with patch("nomorals.search.federated.federated_search",
               fake_federated):
        out = fn("q", **kw)
    return out, seen, capability


def test_tool_capability_is_mem_read():
    _, capability = _tool(SimpleNamespace(loop_ctx={}))
    assert capability == Capability.MEM_READ


def test_tool_restricted_scope_drops_private_named():
    context = SimpleNamespace(loop_ctx={
        "context_scope": {"chat_key": "telegram:-100",
                          "restricted": True,
                          "allow_cross_chat": False}})
    # Model asks for memory explicitly: still restricted.
    out, seen, _ = _run_tool(context, sources="memory")
    assert seen["audience"] == "restricted"
    assert out["restricted"] is True
    assert out["code"] == "audience_restricted_public_sources_only"


def test_tool_absent_scope_restricted():
    out, seen, _ = _run_tool(SimpleNamespace())
    assert seen["audience"] == "restricted"
    assert out["restricted"] is True


def test_tool_owner_dm_scope_private():
    context = SimpleNamespace(loop_ctx={
        "context_scope": {"chat_key": "telegram:42",
                          "restricted": False,
                          "allow_cross_chat": True}})
    out, seen, _ = _run_tool(context, sources="memory")
    assert seen["audience"] == "private"
    assert "restricted" not in out


# ── retrieve sibling leg ─────────────────────────────────────────

def _retrieve_tool(context):
    from nomorals.tools.federated_search import register
    reg = _FakeRegistry(context)
    register(reg)
    return reg.tools["retrieve"]


def _run_retrieve(context):
    fn, capability = _retrieve_tool(context)
    built = {"books": 0, "wisdom": 0}

    def fake_library(ctx):
        built["books"] += 1
        return object()

    def fake_corpus(ctx):
        built["wisdom"] += 1
        return object()

    hit = SimpleNamespace(to_dict=lambda: {"text": CANARY})

    class FakeSpine:
        def search(self, query, corpora, **kw):
            return [hit]

    with patch("nomorals.books.library.Library", fake_library), \
            patch("nomorals.wisdom.corpus.CanonCorpus", fake_corpus), \
            patch("nomorals.retrieval.spine.RetrievalSpine",
                  FakeSpine), \
            patch("nomorals.retrieval.spine.adapt_library",
                  lambda lib: lib), \
            patch("nomorals.retrieval.spine.adapt_corpus",
                  lambda cor: cor):
        out = fn("steering")
    return out, built, capability


def test_retrieve_capability_is_mem_read():
    _, capability = _retrieve_tool(SimpleNamespace(loop_ctx={}))
    assert capability == Capability.MEM_READ


def test_retrieve_restricted_scope_refused_corpora_untouched():
    context = SimpleNamespace(loop_ctx={
        "context_scope": {"chat_key": "telegram:-100",
                          "restricted": True,
                          "allow_cross_chat": False}})
    out, built, _ = _run_retrieve(context)
    assert out["ok"] is False
    assert out["code"] == "audience_restricted"
    assert out["restricted"] is True
    assert out["hits"] == []
    assert CANARY not in str(out)
    # Refused before construction: neither corpus probed.
    assert built == {"books": 0, "wisdom": 0}
    assert any("audience_restricted" in n for n in out["notes"])


def test_retrieve_absent_and_malformed_scope_refused():
    for context in (SimpleNamespace(),
                    SimpleNamespace(loop_ctx={}),
                    SimpleNamespace(loop_ctx={"context_scope": "dm"}),
                    SimpleNamespace(loop_ctx="not-a-dict")):
        out, built, _ = _run_retrieve(context)
        assert out["ok"] is False
        assert out["code"] == "audience_restricted"
        assert built == {"books": 0, "wisdom": 0}


def test_retrieve_owner_dm_scope_private_unchanged():
    context = SimpleNamespace(loop_ctx={
        "context_scope": {"chat_key": "telegram:42",
                          "restricted": False,
                          "allow_cross_chat": True}})
    out, built, _ = _run_retrieve(context)
    assert built == {"books": 1, "wisdom": 1}
    assert out["hits"] == [{"text": CANARY}]
    assert "restricted" not in out
