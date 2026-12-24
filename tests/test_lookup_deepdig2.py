"""The /lookup deep dig, slice 2 (2026-12-03): the hidden half.

Slice 1 dug the surface.  Slice 2 digs what is hidden: breach
exposure (LeakCheck keyless + Hudson Rock username keyless +
Dehashed / IntelX keyed), the offline carrier parse, the
Truecaller-style caller name (keyed), the shared-groups count
the bot session already carries when the userbot list is empty,
and every WhatsApp group the contact appears in (the resolver
only ever showed the first hit).

Failing-first: the dossier tests assert board lines that do not
exist on pristine — no breach board, no carrier line, no caller
name, no shared-count fallback, no shared-WhatsApp-groups board
— so every one of them fails before the slice lands.  The unit
tests import fetchers that do not exist on pristine at all.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import urllib.error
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


class _Hit:
    def __init__(self, snippet):
        self.snippet = snippet


# ── breach fetchers ─────────────────────────────────────────────


class BreachCheckTests(unittest.TestCase):
    def test_leakcheck_hit_names_sources(self):
        from nomorals.agents.lookup_deepdig import breach_check

        out = breach_check(
            "john", "",
            leakcheck_search=lambda q: [_Hit(
                "Found in 67 breach(es): R2Games.com, Psu.com")],
            hudsonrock_fetch=lambda u: {"stealers": [],
                                        "total_corporate_services": 0,
                                        "total_user_services": 0})
        assert out["status"] == "found"
        leak = [r for r in out["rungs"]
                if r["rung"] == "leakcheck"][0]
        assert leak["status"] == "found"
        assert "R2Games.com" in leak["detail"]
        assert "leakcheck: Found in 67 breach" in out["tried"]

    def test_leakcheck_miss_is_a_real_negative(self):
        from nomorals.agents.lookup_deepdig import breach_check

        out = breach_check(
            "PRETONJosh10123", "+2347032882761",
            leakcheck_search=lambda q: [],
            hudsonrock_fetch=lambda u: {"stealers": [],
                                        "total_corporate_services": 0,
                                        "total_user_services": 0})
        assert out["status"] == "not_found"
        assert all(r["status"] in ("not_found", "skipped")
                   for r in out["rungs"])
        assert "no breach for username PRETONJosh10123" in out["tried"]

    def test_hudsonrock_hit_names_the_stealer(self):
        from nomorals.agents.lookup_deepdig import breach_check

        out = breach_check(
            "someone", "",
            leakcheck_search=lambda q: [],
            hudsonrock_fetch=lambda u: {
                "stealers": [{"computer_name": "DESKTOP-ABC"}],
                "total_corporate_services": 1,
                "total_user_services": 2})
        assert out["status"] == "found"
        hr = [r for r in out["rungs"]
              if r["rung"] == "hudsonrock"][0]
        assert hr["status"] == "found"
        assert "DESKTOP-ABC" in hr["detail"]

    def test_keyed_rungs_skip_honestly_without_keys(self):
        from nomorals.agents.lookup_deepdig import breach_check

        with mock.patch.dict(os.environ, {}, clear=True):
            out = breach_check(
                "someone", "",
                leakcheck_search=lambda q: [],
                hudsonrock_fetch=lambda u: {"stealers": [],
                                            "total_corporate_services": 0,
                                            "total_user_services": 0})
        skipped = [r for r in out["rungs"]
                   if r["status"] == "skipped"]
        assert {r["rung"] for r in skipped} == {"dehashed", "intelx",
                                                "leakcheck-pro"}
        assert "dehashed: skipped — no key" in out["tried"]
        assert "intelx: skipped — no key" in out["tried"]

    def test_dehashed_hit_with_stubbed_fetch(self):
        from nomorals.agents.lookup_deepdig import breach_check

        out = breach_check(
            "someone", "",
            leakcheck_search=lambda q: [],
            hudsonrock_fetch=lambda u: {"stealers": [],
                                        "total_corporate_services": 0,
                                        "total_user_services": 0},
            dehashed_fetch=lambda q: {
                "total": 2,
                "entries": [{"database_name": "Adobe"},
                            {"database_name": "LinkedIn"}]},
            dehashed_email="a@b.c", dehashed_key="k")
        dh = [r for r in out["rungs"]
              if r["rung"] == "dehashed"][0]
        assert dh["status"] == "found"
        assert dh["count"] == 2
        assert "Adobe" in dh["detail"]

    def test_intelx_hit_with_stubbed_fetch(self):
        from nomorals.agents.lookup_deepdig import breach_check

        out = breach_check(
            "", "+2347032882761",
            leakcheck_search=lambda q: [],
            intelx_fetch=lambda q: {
                "records": [{"bucket": "pastes"},
                            {"bucket": "leaks"}]},
            intelx_key="k")
        ix = [r for r in out["rungs"]
              if r["rung"] == "intelx"][0]
        assert ix["status"] == "found"
        assert ix["count"] == 2
        assert "pastes" in ix["detail"]

    def test_nothing_to_check(self):
        from nomorals.agents.lookup_deepdig import breach_check

        out = breach_check("", "")
        assert out["status"] == "not_found"
        assert "nothing to check" in out["tried"]


# ── caller id + carrier ─────────────────────────────────────────


class CallerIdTests(unittest.TestCase):
    def test_skipped_without_a_key(self):
        from nomorals.agents.lookup_deepdig import caller_id

        with mock.patch.dict(os.environ, {}, clear=True):
            out = caller_id("+2347032882761")
        assert out["status"] == "skipped"
        assert "NM_TRUECALLER_TOKEN" in out["tried"]

    def test_found_via_stubbed_opener(self):
        from nomorals.agents.lookup_deepdig import caller_id

        out = caller_id(
            "+2347032882761", api_key="tok",
            opener=lambda url, payload: {
                "data": [{"name": "Ada Lovelace"}]})
        assert out["status"] == "found"
        assert out["detail"]["name"] == "Ada Lovelace"
        assert "Ada Lovelace" in out["tried"]

    def test_rejected_token_is_blocked_not_found(self):
        from nomorals.agents.lookup_deepdig import caller_id

        def _raise(url, payload):
            raise urllib.error.HTTPError(url, 401, "unauthorized",
                                         {}, None)

        out = caller_id("+2347032882761", api_key="bad",
                        opener=_raise)
        assert out["status"] == "blocked"
        assert "token rejected" in out["tried"]

    def test_no_number(self):
        from nomorals.agents.lookup_deepdig import caller_id

        out = caller_id("", api_key="tok")
        assert out["status"] == "not_found"


class CarrierOfflineTests(unittest.TestCase):
    def test_mtn_nigeria_number(self):
        # phonenumbers is the optional `osint` extra; absent from
        # this venv the rung honestly skips (pinned by the sibling
        # below) instead of inventing carrier data.
        try:
            import phonenumbers  # noqa: F401
        except ImportError:
            self.skipTest(
                "phonenumbers (osint extra) not installed in venv")
        from nomorals.agents.lookup_deepdig import carrier_offline

        out = carrier_offline("+2347032882761")
        assert out["status"] == "found"
        assert out["detail"].get("carrier") == "MTN"
        assert out["detail"].get("region") == "Nigeria"
        assert "MTN" in out["tried"]

    def test_lib_missing_skips_honestly(self):
        import nomorals.agents.lookup_deepdig as deepdig
        from nomorals.agents.lookup_deepdig import carrier_offline

        # The lib is missing: Devon tries to self-provision it first;
        # when the install itself fails the rung skips and says so
        # (setup-from-chat lane — the old "not installed" text only
        # covered the no-attempt path). The install is stubbed so
        # the test stays offline and deterministic.
        with (mock.patch.dict(sys.modules, {"phonenumbers": None}),
              mock.patch.object(
                  deepdig, "_PHONENUMBERS_PROVISION_FAILED", False),
              mock.patch(
                  "nomorals.core.provision.ensure_package",
                  side_effect=RuntimeError("pip unavailable"))):
            out = carrier_offline("+2347032882761")
        assert out["status"] == "skipped"
        assert "phonenumbers install failed" in out["tried"]

    def test_no_number(self):
        from nomorals.agents.lookup_deepdig import carrier_offline

        out = carrier_offline("")
        assert out["status"] == "not_found"


# ── dossier (Telegram) ──────────────────────────────────────────


class DeepDig2RuntimeTests(unittest.TestCase):
    def setUp(self):
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.storage.db import Database

        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-dig2-")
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
        # slice-1 rungs, miss by default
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
        # slice-2 rungs, miss by default
        self.rt._lookup_deepdig_breach = lambda *a, **k: {
            "status": "not_found",
            "rungs": [
                {"rung": "leakcheck", "kind": "username",
                 "status": "not_found", "count": 0, "detail": "",
                 "tried": "leakcheck: no breach for username "
                          "ada_one"},
                {"rung": "hudsonrock", "kind": "username",
                 "status": "not_found", "count": 0, "detail": "",
                 "tried": "hudsonrock: no info-stealer hit for "
                          "this username"},
                {"rung": "dehashed", "kind": "both",
                 "status": "skipped", "count": 0, "detail": "",
                 "tried": "dehashed: skipped — no key "
                          "(NM_DEHASHED_EMAIL + "
                          "NM_DEHASHED_API_KEY)"},
                {"rung": "intelx", "kind": "both",
                 "status": "skipped", "count": 0, "detail": "",
                 "tried": "intelx: skipped — no key "
                          "(NM_INTELX_API_KEY)"}],
            "tried": "breach: leakcheck: no breach for username "
                     "ada_one"}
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

    def test_dossier_carries_slice2_boards(self):
        self.rt._lookup_deepdig_breach = lambda *a, **k: {
            "status": "found",
            "rungs": [
                {"rung": "leakcheck", "kind": "username",
                 "status": "found", "count": 2, "detail":
                 "Found in 2 breach(es): R2Games.com",
                 "tried": "leakcheck: Found in 2 breach(es): "
                          "R2Games.com"},
                {"rung": "hudsonrock", "kind": "username",
                 "status": "not_found", "count": 0, "detail": "",
                 "tried": "hudsonrock: no info-stealer hit"}],
            "tried": "breach: leakcheck: Found in 2 breach(es)"}
        self.rt._lookup_deepdig_carrier = lambda *a, **k: {
            "status": "found",
            "detail": {"carrier": "MTN", "region": "Nigeria",
                       "type": "1"},
            "tried": "carrier: Carrier: MTN, Region: Nigeria"}
        self.rt._lookup_deepdig_callerid = lambda *a, **k: {
            "status": "found", "detail": {"name": "Ada Lovelace"},
            "tried": "caller id: Ada Lovelace"}
        out = self._lookup("5478650254", "7")
        # lookup-format lane 2026-12-03: the dossier wears the design system — section titles in monospace, key numbers in double-struck digits. The facts are unchanged; only the presentation is styled.
        assert "𝙳𝙴𝙴𝙿 𝙳𝙸𝙶" in out
        assert "𝙱𝚁𝙴𝙰𝙲𝙷𝙴𝚂 — 𝙰𝙿𝙿𝙴𝙰𝚁𝚂 𝙸𝙽 𝙻𝙴𝙰𝙺𝙴𝙳 𝙳𝙰𝚃𝙰:" in out
        assert "R2Games.com" in out
        assert "𝙲𝙰𝚁𝚁𝙸𝙴𝚁 (𝙾𝙵𝙵𝙻𝙸𝙽𝙴) — MTN, Nigeria" in out
        assert "𝙲𝙰𝙻𝙻𝙴𝚁 𝙽𝙰𝙼𝙴 — Ada Lovelace" in out
        assert "𝙿𝙰𝚂𝚃 𝚄𝚂𝙴𝚁𝙽𝙰𝙼𝙴𝚂 — no keyless endpoint" in out
        assert "leakcheck: Found in 2 breach" in out
        # tg_exists 22 + breach 6 + carrier 3 = 31
        assert "𝟛𝟙/𝟙𝟘𝟘" in out

    def test_dossier_renders_with_every_slice2_rung_missing(self):
        out = self._lookup("5478650254", "7")
        assert "𝙳𝙴𝙴𝙿 𝙳𝙸𝙶" in out
        assert "𝙱𝚁𝙴𝙰𝙲𝙷𝙴𝚂 — no breach found" in out
        assert "dehashed: skipped — no key" in out
        assert "intelx: skipped — no key" in out
        assert "𝙲𝙰𝚁𝚁𝙸𝙴𝚁 (𝙾𝙵𝙵𝙻𝙸𝙽𝙴) — skipped" in out
        assert "phonenumbers lib not installed" in out
        assert "𝙲𝙰𝙻𝙻𝙴𝚁 𝙽𝙰𝙼𝙴 — skipped" in out
        assert "NM_TRUECALLER_TOKEN" in out
        assert "𝙿𝙰𝚂𝚃 𝚄𝚂𝙴𝚁𝙽𝙰𝙼𝙴𝚂 — no keyless endpoint" in out
        assert "telemetr/tgstat are keyed" in out

    def test_shared_count_fallback_when_userbot_list_empty(self):
        # the userbot list is empty (adapter None) but the bot
        # session's own GetFullUser carries the count — the
        # dossier shows the count, not silence.
        self.rt._lookup_user_full = lambda target_id: {
            "common_chats_count": 4}
        out = self._lookup("5478650254", "7")
        # lookup-format lane 2026-12-03: the Shared groups title
        # is monospace and the count is a double-struck digit.
        assert "𝚂𝙷𝙰𝚁𝙴𝙳 𝙶𝚁𝙾𝚄𝙿𝚂" in out
        assert "𝟜 shared group(s) — count only" in out
        assert "Shared with the userbot account" not in out


# ── shared WhatsApp groups ──────────────────────────────────────


WA_KEY = "whatsapp:120363@g.us"
WA_KEY_B = "whatsapp:120363@g2.us"
JID_ADA = "2348012345678@s.whatsapp.net"
PHONE_ADA = "2348012345678"
JID_BO = "2348098765432@s.whatsapp.net"


class _FakeWhatsApp:
    name = "whatsapp"

    def __init__(self, rosters, groups):
        self.rosters = rosters
        self.groups = groups

    def group_participants(self, chat, timeout=20):
        cid = getattr(chat, "chat_id", None) or str(chat)
        return list(self.rosters.get(cid, []))

    def group_list(self):
        return list(self.groups)


def _groups(rosters):
    out = []
    for cid in sorted(rosters):
        out.append({"id": cid, "subject": f"Group {cid[-4:]}",
                    "size": len(rosters[cid]),
                    "is_community": False, "linked_parent": ""})
    return out


class WaSharedGroupsTests(unittest.TestCase):
    def setUp(self):
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.storage.db import Database

        self._tmp = tempfile.TemporaryDirectory(prefix="nm-test-dig2wa-")
        rt = PartnerRuntime.__new__(PartnerRuntime)
        rt.context = SimpleNamespace(
            db=Database(":memory:"),
            settings=SimpleNamespace(
                community_dir=self._tmp.name),
        )
        rt._owner_chats = {"5478650254"}
        rt._owner_sender_ids = {"5478650254"}
        self.rt = rt
        self.wa = _FakeWhatsApp(
            rosters={
                "120363@g.us": [
                    {"jid": JID_ADA, "name": "Ada", "role": "admin"},
                    {"jid": "2348000000001@s.whatsapp.net",
                     "name": "Owner", "role": "superadmin"},
                ],
                "120363@g2.us": [
                    {"jid": JID_ADA, "name": "Ada", "role": ""},
                    {"jid": JID_BO, "name": "Bo", "role": ""},
                ],
            },
            groups=[],
        )
        self.wa.groups = _groups(self.wa.rosters)
        rt.gateway = SimpleNamespace(
            adapters={"whatsapp": self.wa})
        surface = GroupSurface(
            GroupStore(Path(self._tmp.name) / "g.json").load())
        surface.store.save()
        self.surface = surface
        self.rt._group_surface_obj = surface

    def tearDown(self):
        self._tmp.cleanup()

    def _msg(self, text, sender_id="5478650254",
             chat_id="120363@g.us"):
        chat = SimpleNamespace(key=f"whatsapp:{chat_id}",
                               platform="whatsapp", kind=ChatKind.GROUP,
                               chat_id=chat_id)
        return SimpleNamespace(chat=chat, text=text, meta={},
                               sender="Owner", sender_id=sender_id)

    def _lookup(self, tail, **kw):
        out = self.rt.handle_control(
            f"/lookup {tail}", "whatsapp:120363@g.us",
            self._msg(f"/lookup {tail}", **kw))
        return getattr(out, "text", out)

    def test_shared_whatsapp_groups_lists_every_group(self):
        # Ada is in BOTH served groups; the old scan only ever
        # named the first hit.  The board names both.
        out = self._lookup(PHONE_ADA)
        # lookup-format lane 2026-12-03: the Shared WhatsApp
        # groups title wears the design system (monospace).
        assert "𝚂𝙷𝙰𝚁𝙴𝙳 𝚆𝙷𝙰𝚃𝚂𝙰𝙿𝙿 𝙶𝚁𝙾𝚄𝙿𝚂" in out
        assert "Group g.us" in out
        assert "Group 2.us" in out
        assert "Telegram" not in out

    def test_contact_in_one_group_lists_one(self):
        out = self._lookup("2348098765432")
        # lookup-format lane 2026-12-03: the Shared WhatsApp
        # groups title wears the design system (monospace).
        assert "𝚂𝙷𝙰𝚁𝙴𝙳 𝚆𝙷𝙰𝚃𝚂𝙰𝙿𝙿 𝙶𝚁𝙾𝚄𝙿𝚂" in out
        assert "Group 2.us" in out
        assert "Group g.us" not in out


if __name__ == "__main__":
    unittest.main()
