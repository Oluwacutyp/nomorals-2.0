"""The /lookup deep dig (slice 1, 2026-12-02): the dossier digs.

Failing-first: the dossier tests assert a "Deep dig" board, live
message hits, stories, sweep hits, number intel and local detail.
On pristine there is no board at all — the dossier stops at the
Telegram surface + the ledger — so every one of those asserts fails
before the slice lands.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.group_surface import GroupStore, GroupSurface

KEY = "telegram-bot:-100123"
NOW = 1_790_000_000.0


def _chat_message(text, sender, sender_id, chat_title="Devon",
                  ts=NOW):
    return ChatMessage(
        chat=ChatRef(platform="telegram", chat_id="-100123",
                     kind=ChatKind.GROUP, title=chat_title),
        incoming=True, text=text, sender=sender,
        sender_id=sender_id, ts=ts, message_id="99")


class FakeDigAdapter:
    """Userbot stand-in: search + stories, armed per test."""

    def __init__(self, **armed):
        self._armed = armed

    def search_global(self, query, limit=20):
        return self._armed.get("search_global")

    def fetch_active_stories(self):
        return self._armed.get("fetch_active_stories") or []


# ── module fetchers ─────────────────────────────────────────────


class MessageDigTests(unittest.TestCase):
    def test_found_marks_hits_from_the_target(self):
        from nomorals.agents.lookup_deepdig import message_dig

        adapter = FakeDigAdapter(search_global={
            "ok": True,
            "messages": [
                _chat_message("hello all", "Ada Lovelace", "7"),
                _chat_message("@ada_one did it", "Bob", "8"),
            ],
            "total": 2})
        found = message_dig(adapter, username="ada_one",
                            target_id="7")
        assert found["status"] == "found"
        assert len(found["hits"]) == 2
        assert found["hits"][0]["from_target"] is True
        assert found["hits"][1]["from_target"] is False
        assert "2 hits" in found["tried"]

    def test_no_mentions_is_a_status_not_a_crash(self):
        from nomorals.agents.lookup_deepdig import message_dig

        adapter = FakeDigAdapter(search_global={
            "ok": True, "messages": [], "total": 0})
        found = message_dig(adapter, username="ada_one",
                            target_id="7")
        assert found["status"] == "not_found"
        assert "no mentions" in found["tried"]

    def test_userbot_down_is_a_status(self):
        from nomorals.agents.lookup_deepdig import message_dig

        found = message_dig(None, username="ada_one", target_id="7")
        assert found["status"] == "down"
        assert "userbot down" in found["tried"]

    def test_no_handle_or_name_cannot_search(self):
        from nomorals.agents.lookup_deepdig import message_dig

        found = message_dig(FakeDigAdapter(), target_id="7")
        assert found["status"] == "not_found"
        assert "no handle" in found["tried"]


class StoriesTests(unittest.TestCase):
    def test_filters_to_the_target_poster(self):
        from nomorals.agents.lookup_deepdig import stories_now

        adapter = FakeDigAdapter(fetch_active_stories=[
            {"poster_id": "7", "poster_name": "Ada",
             "story_id": "11", "path": "", "kind": "photo",
             "ts": NOW},
            {"poster_id": "8", "poster_name": "Bob",
             "story_id": "12", "path": "", "kind": "video",
             "ts": NOW},
        ])
        found = stories_now(adapter, "7")
        assert found["status"] == "found"
        assert len(found["stories"]) == 1
        assert found["stories"][0]["story_id"] == "11"
        assert "1 live" in found["tried"]

    def test_userbot_down_is_a_status(self):
        from nomorals.agents.lookup_deepdig import stories_now

        found = stories_now(None, "7")
        assert found["status"] == "down"


class SweepTests(unittest.TestCase):
    def _hit(self, site, url):
        from nomorals.search.model import SearchResult

        return SearchResult(
            query="ada_one", title=f"ada_one on {site}",
            snippet=f"Public profile found for 'ada_one' on {site}.",
            source="osint_username", type="profile",
            provenance={"url": url, "confidence": "medium",
                        "engine": "hand-sweep"})

    def test_found_names_site_url_and_engine(self):
        from nomorals.agents.lookup_deepdig import username_sweep

        fake = mock.Mock()
        fake.return_value.search.return_value = [
            self._hit("github", "https://github.com/ada_one"),
            self._hit("kaggle", "https://www.kaggle.com/ada_one"),
        ]
        with mock.patch(
                "nomorals.search.osint.UsernameSweepAdapter",
                fake):
            found = username_sweep("ada_one")
        assert found["status"] == "found"
        assert len(found["hits"]) == 2
        assert found["hits"][0]["site"] == "github"
        assert found["hits"][0]["url"] == "https://github.com/ada_one"
        assert found["engine"] == "hand-sweep"
        assert "2 sites" in found["tried"]

    def test_no_handle_cannot_sweep(self):
        from nomorals.agents.lookup_deepdig import username_sweep

        found = username_sweep("")
        assert found["status"] == "not_found"


class NumverifyTests(unittest.TestCase):
    def test_found_carries_carrier_and_line_type(self):
        from nomorals.agents.lookup_deepdig import numverify_lookup

        def opener(url):
            assert "api.numverify.com" in url
            assert "number=%2B2348012345678" in url
            return {"valid": True, "carrier": "MTN Nigeria",
                    "line_type": "mobile", "country_name": "Nigeria",
                    "location": "Lagos"}

        found = numverify_lookup("+2348012345678",
                                 api_key="key-1", opener=opener)
        assert found["status"] == "found"
        assert found["detail"]["carrier"] == "MTN Nigeria"
        assert found["detail"]["line_type"] == "mobile"
        assert "MTN Nigeria" in found["tried"]

    def test_missing_key_skips_honestly(self):
        from nomorals.agents.lookup_deepdig import numverify_lookup

        with mock.patch.dict(os.environ, {}, clear=True):
            found = numverify_lookup("+2348012345678")
        assert found["status"] == "skipped"
        assert "NM_NUMVERIFY_API_KEY" in found["tried"]

    def test_dead_api_is_blocked_not_a_crash(self):
        from nomorals.agents.lookup_deepdig import numverify_lookup

        def opener(url):
            raise RuntimeError("no network")

        found = numverify_lookup("+2348012345678",
                                 api_key="key-1", opener=opener)
        assert found["status"] == "blocked"


class LocalDepthTests(unittest.TestCase):
    def _surface(self):
        surface = SimpleNamespace(
            member=lambda key, uid: {
                # warns are stored in append order (oldest first);
                # the newest warn is the last one written.
                "warns": [
                    {"ts": NOW - 86400, "by": "admin",
                     "reason": "links"},
                    {"ts": NOW, "by": "admin", "reason": "spam"},
                ],
                "message_count": 12},
            strikes_for=lambda key, uid: {
                "count": 1,
                "strikes": [{"ts": NOW, "rule": "manual_warn",
                             "action": "warn"}]},
            reputation_view=lambda key, uid: {
                "records": [{"text": "helpful member", "ts": NOW}]})
        return surface

    def test_warn_strike_and_activity_detail(self):
        from nomorals.agents.lookup_deepdig import local_depth

        groups = [{"key": KEY, "title": "Devon"},
                  {"key": "telegram-bot:-100456", "title": "Other"}]
        found = local_depth(self._surface(), KEY, "7",
                            groups=groups)
        assert len(found["warns"]) == 2
        assert found["warns"][0]["reason"] == "spam"
        assert found["warns"][0]["by"] == "admin"
        assert len(found["strikes"]) == 1
        assert found["strikes"][0]["rule"] == "manual_warn"
        assert found["activity"][0]["title"] == "Devon"
        assert found["activity"][0]["count"] == 12
        assert found["reputation"][0]["text"] == "helpful member"


class RenderTests(unittest.TestCase):
    def test_render_names_every_section(self):
        from nomorals.agents.lookup_deepdig import render_deepdig

        text = render_deepdig({
            "messages": {"status": "found", "hits": [{
                "chat": "Devon", "sender": "Ada Lovelace",
                "from_target": True, "text": "hello all",
                "date": "2026-12-02"}], "total": 1},
            "stories": {"status": "found", "stories": [{
                "story_id": "11", "kind": "photo",
                "date": "2026-12-02"}]},
            "sweep": {"status": "found", "hits": [{
                "site": "github",
                "url": "https://github.com/ada_one"}]},
            "numverify": {"status": "found", "detail": {
                "carrier": "MTN Nigeria", "line_type": "mobile",
                "country": "Nigeria", "location": "Lagos"}},
            "local": {"warns": [{"reason": "spam", "by": "admin",
                                 "date": "2026-12-02"}],
                      "strikes": [], "activity": [], "reputation": []},
        })
        assert "hello all" in text
        assert "from them" in text
        # lookup-format lane 2026-12-03: the deep-dig board wears
        # the design system — the Stories count is double-struck.
        assert "𝟙 live" in text
        assert "github" in text
        assert "MTN Nigeria" in text
        assert "spam" in text


# ── the dossier ─────────────────────────────────────────────────


class DeepDigRuntimeTests(unittest.TestCase):
    def setUp(self):
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.storage.db import Database

        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-dig-")
        rt = PartnerRuntime.__new__(PartnerRuntime)
        rt.context = SimpleNamespace(
            db=Database(":memory:"),
            settings=SimpleNamespace(
                community_dir=self._tmp.name,
                home=self._tmp.name),
        )
        rt._owner_chats = {"5478650254"}
        rt._owner_sender_ids = {"5478650254"}
        self.rt = rt
        surface = GroupSurface(
            GroupStore(Path(self._tmp.name) / "g.json").load())
        surface.record_join(KEY, "7", username="ada_one",
                            name="Ada Lovelace", ts=NOW)
        surface.store.save()
        self.surface = surface
        self.rt._group_surface_obj = surface
        self.rt._group_adapter = lambda platform: None
        self.rt._lookup_bot_session = lambda: None
        self.rt._lookup_tme = lambda username: None
        self.rt._lookup_wa_me = lambda number: {}
        self.rt._lookup_fragment = lambda username: {}
        self.rt._lookup_tme_preview = lambda slug: {}
        # the dig rungs, armed per test (miss by default)
        self.rt._lookup_deepdig_message = lambda *a, **k: {
            "status": "not_found", "hits": [], "query": "@ada_one",
            "tried": "message dig: no mentions of @ada_one"}
        self.rt._lookup_deepdig_stories = lambda *a, **k: {
            "status": "not_found", "stories": [],
            "tried": "stories: none live for this account"}
        self.rt._lookup_deepdig_sweep = lambda *a, **k: {
            "status": "not_found", "hits": [], "engine": "",
            "tried": "username sweep: no public profiles for "
                     "@ada_one"}
        self.rt._lookup_deepdig_numverify = lambda *a, **k: {
            "status": "skipped", "detail": {},
            "tried": "numverify: skipped — no key "
                     "(NM_NUMVERIFY_API_KEY)"}
        self.rt._lookup_deepdig_local = lambda *a, **k: {
            "warns": [], "strikes": [], "activity": [],
            "reputation": []}
        # slice-2 rungs, miss by default (stubbed here so these
        # tests never hit the network)
        self.rt._lookup_deepdig_breach = lambda *a, **k: {
            "status": "not_found", "rungs": [],
            "tried": "breach: no breach found"}
        self.rt._lookup_deepdig_carrier = lambda *a, **k: {
            "status": "skipped", "detail": {},
            "tried": "carrier: skipped — phonenumbers lib not "
                     "installed"}
        self.rt._lookup_deepdig_callerid = lambda *a, **k: {
            "status": "skipped", "detail": {},
            "tried": "caller id: skipped — no key "
                     "(NM_TRUECALLER_TOKEN)"}

    def tearDown(self):
        self._tmp.cleanup()

    def _dm(self, sender_id, text):
        chat = SimpleNamespace(key=f"telegram:{sender_id}",
                               platform="telegram", kind=ChatKind.DM,
                               chat_id=sender_id)
        return SimpleNamespace(chat=chat, text=text, meta={},
                               sender="someone", sender_id=sender_id)

    def _lookup(self, sender_id, tail):
        out = self.rt.handle_control(
            f"/lookup {tail}", f"telegram:{sender_id}",
            self._dm(sender_id, f"/lookup {tail}"))
        return getattr(out, "text", out)

    def test_dossier_carries_deep_dig_board(self):
        self.rt._lookup_deepdig_message = lambda *a, **k: {
            "status": "found",
            "hits": [{"chat": "Devon", "sender": "Ada Lovelace",
                      "from_target": True, "text": "hello all",
                      "date": "2026-12-02"}],
            "query": "@ada_one", "total": 1,
            "tried": "message dig: 1 hit"}
        self.rt._lookup_deepdig_stories = lambda *a, **k: {
            "status": "found",
            "stories": [{"story_id": "11", "kind": "photo",
                         "date": "2026-12-02"}],
            "tried": "stories: 1 live"}
        self.rt._lookup_deepdig_sweep = lambda *a, **k: {
            "status": "found",
            "hits": [{"site": "github",
                      "url": "https://github.com/ada_one"}],
            "engine": "hand-sweep",
            "tried": "username sweep: 1 site (hand-sweep)"}
        self.rt._lookup_deepdig_numverify = lambda *a, **k: {
            "status": "found",
            "detail": {"carrier": "MTN Nigeria",
                       "line_type": "mobile", "country": "Nigeria",
                       "location": "Lagos"},
            "tried": "numverify: MTN Nigeria, mobile, Nigeria"}
        out = self._lookup("5478650254", "7")
        # lookup-format lane 2026-12-03: the dossier wears the design system — section titles in monospace, key numbers in double-struck digits. The facts are unchanged; only the presentation is styled.
        assert "𝙳𝙴𝙴𝙿 𝙳𝙸𝙶" in out
        assert "hello all" in out
        assert "from them" in out
        assert "𝟙 live" in out
        assert "github" in out
        assert "https://github.com/ada_one" in out
        assert "MTN Nigeria" in out
        assert "message dig: 1 hit" in out
        assert "stories: 1 live" in out
        assert "username sweep: 1 site" in out
        assert "numverify: MTN Nigeria" in out
        # Rescored 2026-12-03 for deep-dig slice 2 (breach /
        # carrier / shared-WhatsApp-groups joined the table and
        # the old weights were trimmed): tg_exists 22 + sweep 7
        # + message_dig 6 + stories 3 = 38 (was 44).
        assert "𝟛𝟠/𝟙𝟘𝟘" in out

    def test_dossier_renders_with_every_dig_rung_missing(self):
        out = self._lookup("5478650254", "7")
        assert "𝙳𝙴𝙴𝙿 𝙳𝙸𝙶" in out
        assert "no mentions found" in out
        assert "none live right now" in out
        assert "no public profiles" in out
        assert "skipped — no key" in out
        assert "nothing beyond the dossier rows" in out
        assert "message dig: no mentions" in out
        assert "stories: none live" in out
        assert "username sweep: no public profiles" in out
        assert "numverify: skipped" in out

    def test_warn_then_lookup_shows_live_count_and_reason(self):
        # corrected brief item 3: the pasted output ran BEFORE the
        # warn, so 0 was right then.  A lookup AFTER a warn must
        # show the live count — and the reason, which the dossier
        # never showed before.  The local rung runs REAL here
        # (the setUp stub is removed) so it reads the live ledger.
        del self.rt._lookup_deepdig_local
        self.surface.record_warn(KEY, "7", by="admin",
                                 reason="spam in chat")
        out = self._lookup("5478650254", "7")
        assert "Warnings" in out
        assert "spam in chat" in out


if __name__ == "__main__":
    unittest.main()
