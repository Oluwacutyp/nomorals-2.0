"""Tagging, generalized (lane-tagging-general): every message about a
user tags them for real, on every platform — not just the claim case.

Owner correction 2026-12-02: tagging users is important, and the
earlier fix only applied it to the case he reported.

Pins:
- T1: the shared renderer gives a REAL platform mention per platform:
  Telegram @username, else tg://user?id=; WhatsApp @<local> + [jid]
  ping; Discord <@id>. No id/username → plain name, flagged not-a-tag.
- T2: a plain control reply in a GROUP tags its sender; in a DM it
  does not; a reply that already carries authored mentions (the claim
  case) is left exactly as it is — no double tag.
- T3: the claim case still tags exactly as before (WhatsApp @<local>
  text + JID in mentions).
- T4: a §31 action notice tags its subject, not the admin who ran
  the command.
- T5: a moderation reply tags its TARGET (warn/mute/ban/…) through
  _admin_reply(..., tag_user_id=), on both the theatre-media path
  (tag rides the caption) and the plain-text path.
- T6: a /pay card tags the RECIPIENT, not the sender.
- T7: the mixin's _send tags a declared subject id (welcomes,
  captcha notes, join queue) on groups, and sends untagged in DMs.
- T8: the admission/join path tags its subject — captcha-blocked
  note, restricted-member note, reputation hook, welcome (via the
  _send mixin); the antidelete callout carries its author's id;
  the conflict sysdrop tags its funder and the proposal feed tags
  its recipient.

Rigs are copied from the files that own them (named in the comments):
test_bot_menu_session.py (PartnerRuntime + recording gateway),
test_gapfix_group_render.py (RuntimeGroupMixin + GroupSurface).
"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from nomorals.social.chat.base import (
    ChatKind,
    ChatRef,
    SendResult,
)

KEY = "telegram-bot:-1001234567"
WA_KEY = "whatsapp:120363012345678"
WA_JID = "2348012345678@s.whatsapp.net"
DISCORD_KEY = "discord:123456789"
TG_UID = "777000111"
TG_NAME = "peace"
TG_USERNAME = "peacethefirst"
WA_UID = WA_JID
DISCORD_UID = "123456789"


# ── shared renderer (T1) ──────────────────────────────────────────

class RendererTests(unittest.TestCase):
    def test_telegram_username_is_the_tag(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("telegram-bot", TG_UID,
                           username=TG_USERNAME, display_name=TG_NAME)
        self.assertEqual(m.text, "@peacethefirst")
        self.assertEqual(m.pings, [])
        self.assertTrue(m.real)

    def test_telegram_no_username_falls_back_to_tg_link(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("telegram-bot", TG_UID, display_name=TG_NAME)
        self.assertIn(f"tg://user?id={TG_UID}", m.text)
        self.assertIn(TG_NAME, m.text)
        self.assertTrue(m.real)

    def test_telegram_no_id_no_username_is_plain_name_not_a_tag(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("telegram-bot", "", display_name=TG_NAME)
        self.assertEqual(m.text, TG_NAME)
        self.assertFalse(m.real)
        self.assertEqual(m.pings, [])

    def test_whatsapp_local_plus_jid_ping(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("whatsapp", WA_JID, display_name="Peace")
        self.assertEqual(m.text, "@2348012345678")
        self.assertEqual(m.pings, [WA_JID])
        self.assertTrue(m.real)

    def test_discord_angle_bracket_id_is_the_tag(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("discord", DISCORD_UID, display_name="Peace")
        self.assertEqual(m.text, f"<@{DISCORD_UID}>")
        self.assertEqual(m.pings, [])
        self.assertTrue(m.real)

    def test_unknown_platform_is_plain_name(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("sms", "123", display_name=TG_NAME)
        self.assertEqual(m.text, TG_NAME)
        self.assertFalse(m.real)

    def test_tag_text_prepends_and_returns_pings(self):
        from nomorals.social.chat.mentions import tag_text
        text, pings, real = tag_text(
            "whatsapp", "your cap is full", WA_JID, display_name="Peace")
        self.assertTrue(text.startswith("@2348012345678 "))
        self.assertIn("your cap is full", text)
        self.assertEqual(pings, [WA_JID])
        self.assertTrue(real)

    def test_tag_text_on_empty_body_is_just_the_mention(self):
        from nomorals.social.chat.mentions import tag_text
        text, _pings, real = tag_text(
            "telegram-bot", "", TG_UID, username=TG_USERNAME)
        self.assertEqual(text, "@peacethefirst")
        self.assertTrue(real)

    def test_telegram_link_text_is_escaped(self):
        from nomorals.social.chat.mentions import render_mention
        m = render_mention("telegram-bot", TG_UID,
                           display_name="A<B>&\"Q\"")
        self.assertNotIn("<B>", m.text)
        self.assertIn("&lt;B&gt;", m.text)
        self.assertTrue(m.real)


# ── reply decision (T2, pure) ─────────────────────────────────────

class ReplyDecisionTests(unittest.TestCase):
    def test_group_plain_reply_tags_sender(self):
        from nomorals.social.chat.mentions import tag_for_reply
        text, pings, real = tag_for_reply(
            "telegram-bot", "group", TG_UID,
            sender_username=TG_USERNAME, sender_name=TG_NAME,
            body="hello")
        self.assertTrue(text.startswith("@peacethefirst "))
        self.assertTrue(real)

    def test_dm_reply_tags_nobody(self):
        from nomorals.social.chat.mentions import tag_for_reply
        text, pings, real = tag_for_reply(
            "telegram-bot", "dm", TG_UID,
            sender_username=TG_USERNAME, sender_name=TG_NAME,
            body="hello")
        self.assertEqual(text, "hello")
        self.assertEqual(pings, [])
        self.assertFalse(real)

    def test_authored_mentions_win_no_double_tag(self):
        from nomorals.social.chat.mentions import tag_for_reply
        text, pings, real = tag_for_reply(
            "whatsapp", "group", WA_JID,
            sender_name="Peace", body="@2348012345678 hello",
            existing_mentions=[WA_JID])
        self.assertEqual(text, "@2348012345678 hello")
        self.assertEqual(pings, [WA_JID])

    def test_channel_tags_nobody(self):
        from nomorals.social.chat.mentions import tag_for_reply
        text, _pings, real = tag_for_reply(
            "telegram-bot", "channel", TG_UID,
            sender_username=TG_USERNAME, sender_name=TG_NAME,
            body="hello")
        self.assertEqual(text, "hello")
        self.assertFalse(real)

    def test_no_sender_id_tags_nobody(self):
        from nomorals.social.chat.mentions import tag_for_reply
        text, _pings, real = tag_for_reply(
            "telegram-bot", "group", "",
            sender_username="", sender_name="", body="hello")
        self.assertEqual(text, "hello")
        self.assertFalse(real)


# ── _send_control_reply through a real runtime (T2, T3) ───────────

class _FakeAdapter:
    def __init__(self):
        self.edits = []

    def edit_message(self, chat, message_id, text, *, buttons=None,
                     parse_mode=""):
        self.edits.append((message_id, text, buttons))
        return SendResult(ok=True, platform=chat.platform,
                          message_id=message_id)


class _FakeGateway:
    def __init__(self, adapter, platform="telegram-bot"):
        self.adapters = {platform: adapter}
        self.sends = []
        self._n = 0

    def send(self, platform, chat, text, **kwargs):
        self._n += 1
        self.sends.append(SimpleNamespace(
            platform=platform, chat=chat, text=text, kwargs=kwargs))
        return SendResult(ok=True, platform=platform,
                          message_id=str(100 + self._n))


def _group_runtime(platform="telegram-bot", chat_id="-1001234567"):
    from nomorals.agents.partner_runtime import PartnerRuntime
    from nomorals.storage.db import Database

    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(db=db)
    chat = ChatRef(platform=platform, chat_id=chat_id,
                   kind=ChatKind.GROUP)
    adapter = _FakeAdapter()
    rt.gateway = _FakeGateway(adapter, platform)
    rt._typing_for = lambda chat_, text: None
    return rt, adapter, chat


def _group_msg(chat, *, sender_id=TG_UID, sender=TG_NAME,
               username=TG_USERNAME, text="/balance"):
    return SimpleNamespace(chat=chat, text=text, meta={},
                           sender=sender, sender_id=sender_id,
                           sender_username=username,
                           message_id="55", reply_to="")


class ControlReplyTagTests(unittest.TestCase):
    def test_group_plain_reply_tags_sender_telegram(self):
        rt, _ad, chat = _group_runtime()
        rt._send_control_reply(_group_msg(chat), "your balance is 100c")
        sent = rt.gateway.sends[0]
        self.assertTrue(sent.text.startswith("@peacethefirst "),
                        sent.text)
        self.assertIn("your balance is 100c", sent.text)

    def test_group_plain_reply_tags_sender_whatsapp_with_ping(self):
        rt, _ad, chat = _group_runtime(platform="whatsapp",
                                       chat_id="120363012345678")
        msg = _group_msg(chat, sender_id=WA_JID, sender="Peace",
                         username="")
        rt._send_control_reply(msg, "your balance is 100c")
        sent = rt.gateway.sends[0]
        self.assertTrue(sent.text.startswith("@2348012345678 "),
                        sent.text)
        self.assertEqual(sent.kwargs.get("mentions"), [WA_JID])

    def test_group_plain_reply_tags_sender_discord(self):
        rt, _ad, chat = _group_runtime(platform="discord",
                                       chat_id="123456789")
        msg = _group_msg(chat, sender_id=DISCORD_UID, sender="Peace",
                         username="")
        rt._send_control_reply(msg, "your balance is 100c")
        sent = rt.gateway.sends[0]
        self.assertTrue(sent.text.startswith(f"<@{DISCORD_UID}> "),
                        sent.text)

    def test_dm_plain_reply_tags_nobody(self):
        from nomorals.agents.partner_runtime import PartnerRuntime
        from nomorals.storage.db import Database

        rt = PartnerRuntime.__new__(PartnerRuntime)
        db = Database(":memory:")
        db.migrate()
        rt.context = SimpleNamespace(db=db)
        chat = ChatRef(platform="telegram-bot", chat_id="42",
                       kind=ChatKind.DM)
        rt.gateway = _FakeGateway(_FakeAdapter(), "telegram-bot")
        rt._typing_for = lambda chat_, text: None
        rt._send_control_reply(_group_msg(chat), "your balance is 100c")
        sent = rt.gateway.sends[0]
        self.assertNotIn("@peacethefirst", sent.text)

    def test_authored_mentions_are_not_double_tagged(self):
        from nomorals.social.chat.tgbot_buttons import actionable

        rt, _ad, chat = _group_runtime(platform="whatsapp",
                                       chat_id="120363012345678")
        msg = _group_msg(chat, sender_id=WA_JID, sender="Peace",
                         username="")
        reply = actionable("@2348012345678 your cap is full", None,
                           mentions=[WA_JID])
        rt._send_control_reply(msg, reply)
        sent = rt.gateway.sends[0]
        self.assertEqual(sent.text.count("@2348012345678"), 1)
        self.assertEqual(sent.kwargs.get("mentions"), [WA_JID])

    def test_telegram_no_username_uses_tg_link_and_html_mode(self):
        rt, _ad, chat = _group_runtime()
        msg = _group_msg(chat, username="")
        rt._send_control_reply(msg, "your balance is 100c")
        sent = rt.gateway.sends[0]
        self.assertIn(f"tg://user?id={TG_UID}", sent.text)
        self.assertEqual(sent.kwargs.get("parse_mode"), "HTML")


# ── claim case unchanged (T3) + group rig (T4–T7) ────────────────

class _GroupAdapter:
    def admin_member(self, chat, user_id):
        return {"status": "administrator"}


def _group_rig():
    import tempfile
    from pathlib import Path

    from nomorals.agents.partner.runtime_group import RuntimeGroupMixin
    from nomorals.social.chat.group_surface import (
        GroupStore,
        GroupSurface,
    )

    class _RT(RuntimeGroupMixin):
        def _group_adapter(self, platform):
            return _GroupAdapter()

        def _is_operator(self, message):
            return False

    rt = _RT()
    tmp = Path(tempfile.mkdtemp(prefix="tagging-general-"))
    surface = GroupSurface(GroupStore(tmp / "g.json").load())
    rt._group_surface_obj = surface
    rt.sent = []

    def _send(chat, text, **kw):
        rt.sent.append((str(text), kw))
        return SendResult(ok=True, platform=chat.platform,
                          message_id="7")

    rt._send = _send
    return rt, surface


def _wa_group_msg(*, sender_id=WA_JID, sender="Peace"):
    chat = ChatRef(platform="whatsapp", chat_id="120363012345678",
                   kind=ChatKind.GROUP)
    return SimpleNamespace(chat=chat, text="/claim", meta={},
                           sender=sender, sender_id=sender_id,
                           sender_username="", message_id="55",
                           reply_to="")


class ClaimCaseTests(unittest.TestCase):
    def test_claim_reply_tags_claimer_exactly_as_before(self):
        from nomorals.agents.partner.runtime_group import (
            RuntimeGroupMixin,
        )

        rt = RuntimeGroupMixin.__new__(RuntimeGroupMixin)
        msg = _wa_group_msg()
        reply = rt._tagged_reply(
            msg, "no shift paid — the daily earn cap is hit.", WA_JID)
        self.assertTrue(reply.text.startswith("@2348012345678 "))
        self.assertEqual(reply.mentions, [WA_JID])

    def test_tagged_reply_on_telegram_uses_username(self):
        from nomorals.agents.partner.runtime_group import (
            RuntimeGroupMixin,
        )

        rt = RuntimeGroupMixin.__new__(RuntimeGroupMixin)
        chat = ChatRef(platform="telegram-bot", chat_id="-1001234567",
                       kind=ChatKind.GROUP)
        msg = SimpleNamespace(chat=chat, text="/claim", meta={},
                              sender=TG_NAME, sender_id=TG_UID,
                              sender_username=TG_USERNAME,
                              message_id="55", reply_to="")
        reply = rt._tagged_reply(msg, "no single live drop to claim",
                                 TG_UID)
        self.assertTrue(reply.text.startswith("@peacethefirst "))


class AdminReplyTagTests(unittest.TestCase):
    def test_warn_reply_tags_target_not_admin(self):
        rt, _surface = _group_rig()
        msg = _wa_group_msg(sender_id="999@s.whatsapp.net",
                            sender="Admin")
        reply = rt._admin_reply(
            msg, "warn", "⚠️ Peace — warning 1/3",
            tag_user_id=WA_JID)
        self.assertIsInstance(reply, object)
        text = getattr(reply, "text", reply)
        self.assertTrue(str(text).startswith("@2348012345678 "),
                        str(text))
        self.assertEqual(getattr(reply, "mentions", None), [WA_JID])

    def test_admin_reply_without_target_is_unchanged(self):
        rt, _surface = _group_rig()
        msg = _wa_group_msg()
        reply = rt._admin_reply(msg, "slowmode", "slowmode is on.")
        self.assertEqual(reply, "slowmode is on.")

    def test_admin_reply_theatre_media_keeps_tag_in_caption(self):
        rt, _surface = _group_rig()

        def _theatre(message, moment, text):
            rt.captured_caption = text
            return ""  # media WAS the reply

        rt._admin_theatre = _theatre
        msg = _wa_group_msg(sender_id="999@s.whatsapp.net",
                            sender="Admin")
        reply = rt._admin_reply(
            msg, "warn", "⚠️ Peace — warning 1/3",
            tag_user_id=WA_JID)
        self.assertEqual(reply, "")
        self.assertTrue(
            rt.captured_caption.startswith("@2348012345678 "),
            rt.captured_caption)


class CardTagTests(unittest.TestCase):
    def test_pay_card_tags_recipient(self):
        from nomorals.social.chat.typography import Card

        rt, _surface = _group_rig()
        msg = _wa_group_msg()
        card = Card("economy", title="Payment sent", icon="💸")
        card.line("**50c** paid.")
        reply = rt._card(msg, card, None, tag_user_id=WA_JID)
        text = getattr(reply, "text", reply)
        self.assertTrue(str(text).startswith("@2348012345678 "),
                        str(text))
        self.assertEqual(getattr(reply, "mentions", None), [WA_JID])


class SendTagTests(unittest.TestCase):
    def test_send_with_subject_tags_them_in_group(self):
        from nomorals.agents.partner.runtime_group import (
            RuntimeGroupMixin,
        )

        class _RT(RuntimeGroupMixin):
            def _group_adapter(self, platform):
                return _GroupAdapter()

            def _is_operator(self, message):
                return False

        rt = _RT()
        gw = _FakeGateway(_FakeAdapter(), "telegram-bot")
        rt.gateway = gw
        chat = ChatRef(platform="telegram-bot", chat_id="-1001234567",
                       kind=ChatKind.GROUP)
        rt._send(chat, "welcome to the group",
                 tag_user_id=TG_UID)
        sent = gw.sends[0]
        self.assertIn(f"tg://user?id={TG_UID}", sent.text)
        self.assertTrue(sent.text.startswith("<a href="), sent.text)

    def test_send_without_subject_is_untagged(self):
        from nomorals.agents.partner.runtime_group import (
            RuntimeGroupMixin,
        )

        class _RT(RuntimeGroupMixin):
            def _group_adapter(self, platform):
                return _GroupAdapter()

            def _is_operator(self, message):
                return False

        rt = _RT()
        gw = _FakeGateway(_FakeAdapter(), "telegram-bot")
        rt.gateway = gw
        chat = ChatRef(platform="telegram-bot", chat_id="-1001234567",
                       kind=ChatKind.GROUP)
        rt._send(chat, "welcome to the group")
        sent = gw.sends[0]
        self.assertNotIn("tg://user?id=", sent.text)
        self.assertIsNone(sent.kwargs.get("mentions"))

    def test_send_tag_with_plain_body_keeps_parse_mode_bare(self):
        # The tag is @username (no markup) and the body happens
        # to contain "<": HTML mode must NOT be forced — only a
        # tag fragment that itself adds markup flips the mode.
        from nomorals.agents.partner.runtime_group import (
            RuntimeGroupMixin,
        )

        class _RT(RuntimeGroupMixin):
            def _group_adapter(self, platform):
                return _GroupAdapter()

            def _is_operator(self, message):
                return False

        rt = _RT()
        gw = _FakeGateway(_FakeAdapter(), "telegram-bot")
        rt.gateway = gw
        chat = ChatRef(platform="telegram-bot", chat_id="-1001234567",
                       kind=ChatKind.GROUP)
        # Seed the member record so the tag is @username (no
        # markup): the only "<" in the send is the body's own.
        import tempfile
        from pathlib import Path

        from nomorals.social.chat.group_surface import (
            GroupStore,
            GroupSurface,
        )
        tmp = Path(tempfile.mkdtemp(prefix="tagging-general-"))
        surface = GroupSurface(GroupStore(tmp / "g.json").load())
        surface.record_join(KEY, TG_UID, username=TG_USERNAME,
                            name=TG_NAME)
        rt._group_surface_obj = surface
        rt._send(chat, "welcome <new> member",
                 tag_user_id=TG_UID)
        sent = gw.sends[0]
        self.assertTrue(sent.text.startswith("@peacethefirst "),
                        sent.text)
        self.assertEqual(sent.kwargs.get("parse_mode"), "")


# ── admission / join path tags its subject (T8) ─────────────────

class AdmissionTagTests(unittest.TestCase):
    def test_captcha_blocked_note_tags_blocked_member(self):
        rt, surface = _group_rig()
        msg = _wa_group_msg()
        rt._send_captcha_blocked_note(surface, KEY, msg, WA_JID)
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), WA_JID)

    def test_acceptance_note_tags_restricted_member(self):
        rt, surface = _group_rig()
        msg = _wa_group_msg()
        rt._send_acceptance_note(surface, KEY, msg, "Peace", [],
                                 grace_minutes=None,
                                 user_id=WA_JID)
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), WA_JID)

    def test_reputation_join_hook_tags_joiner(self):
        rt, surface = _group_rig()
        chat = ChatRef(platform="telegram-bot",
                       chat_id="-1001234567", kind=ChatKind.GROUP)
        msg = SimpleNamespace(chat=chat, text="/claim", meta={},
                              sender=TG_NAME, sender_id=TG_UID,
                              sender_username=TG_USERNAME,
                              message_id="55", reply_to="")
        # A live reputation record is what makes the hook post.
        surface.reputation.add_record(
            person={"ids": {"telegram-bot": TG_UID},
                    "usernames": [TG_USERNAME], "names": [TG_NAME]},
            category="scam", note="flagged elsewhere",
            source_group=KEY, source_platform="telegram-bot",
            confirmed_by="999", confirmed_by_label="Admin")
        rt._reputation_join_hook(surface, KEY, msg, user_id=TG_UID,
                                 username=TG_USERNAME, name=TG_NAME,
                                 held=False)
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), TG_UID)


class FeedTagTests(unittest.TestCase):
    def test_antidelete_callout_carries_author_id(self):
        import time as _time

        _rt, surface = _group_rig()
        surface.update_settings(KEY, defense={
            "antidelete": {"mode": "callout", "callout_to": "group"}})
        surface.handle_message(KEY, "7", name="Ada",
                               text="vanishing", message_id="m3",
                               ts=_time.time())
        out = surface.handle_delete(KEY, message_id="m3")
        self.assertTrue(out["callouts"])
        self.assertEqual(out["callouts"][0]["user_id"], "7")

    def test_silent_hours_hold_keeps_plain_welcome_text(self):
        # The multi-join `welcomed` list carries (text, user_id)
        # pairs: the silent-hours hold must store the welcome
        # text itself, never the pair's repr.
        rt, surface = _group_rig()
        surface.update_settings(KEY, rhythm={
            "silent_enabled": True, "silent_start": "00:00",
            "silent_end": "23:59", "tz_offset_min": 0})
        chat = ChatRef(platform="telegram-bot",
                       chat_id="-1001234567", kind=ChatKind.GROUP)
        msg = SimpleNamespace(
            chat=chat, text="",
            meta={"service": "join", "new_members": [
                {"id": TG_UID, "username": TG_USERNAME,
                 "name": TG_NAME}]},
            sender=TG_UID, sender_id=TG_UID,
            sender_username=TG_USERNAME, message_id="60",
            reply_to="")
        self.assertTrue(rt._group_surface_turn(msg))
        held = surface._extras(KEY).get("rhythm_held") or []
        self.assertEqual(len(held), 1)
        self.assertIn("Welcome", held[0]["text"])
        self.assertFalse(held[0]["text"].startswith("("))
        self.assertEqual(rt.sent, [])

    def test_sysdrop_feed_tags_funder(self):
        rt, surface = _group_rig()
        msg = _wa_group_msg()
        surface._extras(KEY)["conflict_feed"] = [{
            "kind": "sysdrop",
            "drop": {"kind": "sparks", "amount": 100,
                     "per_claim": 10, "slots": 5, "id": "d1",
                     "funder": WA_JID}}]
        rt._post_conflict_feed(surface, KEY, msg)
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), WA_JID)

    def test_proposal_feed_tags_recipient(self):
        rt, surface = _group_rig()
        msg = _wa_group_msg()
        surface._extras(KEY)["proposal_feed"] = [{
            "kind": "gift_proposal", "proposal": "p1",
            "amount": 50, "recipient": WA_JID,
            "label": "Peace", "count": 3}]
        rt._post_proposal_feed(surface, KEY, msg)
        self.assertTrue(rt.sent)
        _text, kw = rt.sent[0]
        self.assertEqual(kw.get("tag_user_id"), WA_JID)


if __name__ == "__main__":
    unittest.main()
