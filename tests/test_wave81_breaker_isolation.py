"""Wave 81 breaker slice A: another-chat isolation.

One chat must never tap/consume/advance another chat's page,
replay its button token as tap proof, eat its inbound id or
own-echo mark, dedupe against its queued/unconfirmed send, or
share its per-chat lane — while the SAME chat in any of its
honest addressing forms (bare phone / @c.us / @s.whatsapp.net /
device suffix) keeps working.  Namespaces never merge: a group
(@g.us), channel (@newsletter), broadcast or LID (@lid) whose
user part equals a DM's phone digits is a different chat.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest import mock

from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef, MediaRef
from nomorals.social.chat.whatsapp import Outbox, WhatsAppAdapter

# Runtime-assembled fixture ids (no literal account-shaped ids).
A = "234" + "801" + "0001"          # chat A's phone digits
B = "234" + "802" + "0002"          # chat B's phone digits
OWNER = "234" + "803" + "0003"
LID = "987" + "654" + "321"


def _dm(jid: str) -> ChatRef:
    return ChatRef(platform="whatsapp", chat_id=jid, kind=ChatKind.DM)


def _group(jid: str) -> ChatRef:
    return ChatRef(platform="whatsapp", chat_id=jid,
                   kind=ChatKind.GROUP)


def _keyboard(count: int) -> list:
    return [[(f"B{i}", f"cmd {i}")] for i in range(count)]


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("NM_WA_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def adapter(self):
        adapter = WhatsAppAdapter(
            outbox_dir=str(Path(self._tmp.name) / "outbox"))
        calls: list = []

        def fake_send_cmd(cmd, timeout=25.0):
            calls.append(dict(cmd))
            style = cmd.get("buttons_style")
            return {"ok": True, "message_id": "M1",
                    "buttons_form": style if style in ("list", "text")
                    else "interactive"}

        adapter._send_cmd = fake_send_cmd  # type: ignore[method-assign]
        adapter.connected.set()
        self.addCleanup(adapter.stop)
        return adapter, calls

    def open_menu(self, adapter, chat):
        self.assertTrue(adapter.send(
            chat, "shop", buttons=_keyboard(44)).ok)
        sessions = adapter._load_button_pages()
        self.assertEqual(len(sessions), 1, sessions)
        return next(iter(sessions))

    def tap(self, adapter, chat, key, page=2, sender_id="",
            meta=None):
        delivered: list = []
        adapter._deliver(delivered.append, ChatMessage(
            chat=chat, incoming=True, text=f"/wa_page {key} {page}",
            sender_id=sender_id, meta=dict(meta or {})))
        self.assertTrue(adapter._wait_nav_idle(timeout=5.0))
        return delivered


class NavChatIsolationTests(_Base):
    def test_honest_alias_forms_of_same_dm_tap(self):
        adapter, calls = self.adapter()
        key = self.open_menu(adapter, _dm(f"{A}@s.whatsapp.net"))
        for form in (f"{A}@s.whatsapp.net", f"{A}@c.us",
                     f"{A}:12@s.whatsapp.net", A, f"+{A}"):
            before = len(calls)
            delivered = self.tap(adapter, _dm(form), key)
            self.assertEqual(delivered, [], form)
            self.assertEqual(len(calls), before + 1, form)

    def test_same_digits_other_namespaces_cannot_tap(self):
        adapter, calls = self.adapter()
        key = self.open_menu(adapter, _dm(f"{A}@s.whatsapp.net"))
        for chat in (_group(f"{A}@g.us"), _dm(f"{A}@lid"),
                     _dm(f"{A}@newsletter"),
                     _dm("status@broadcast"),
                     _dm(f"{B}@s.whatsapp.net")):
            before = len(calls)
            delivered = self.tap(adapter, chat, key)
            self.assertEqual(len(delivered), 1, chat.chat_id)
            self.assertEqual(len(calls), before, chat.chat_id)

    def test_group_session_only_taps_from_that_group(self):
        adapter, calls = self.adapter()
        key = self.open_menu(adapter, _group(f"{A}@g.us"))
        for chat in (_dm(f"{A}@s.whatsapp.net"), _dm(f"{A}@lid"),
                     _group(f"{B}@g.us")):
            before = len(calls)
            self.assertEqual(len(self.tap(adapter, chat, key)), 1,
                             chat.chat_id)
            self.assertEqual(len(calls), before, chat.chat_id)
        before = len(calls)
        self.assertEqual(
            self.tap(adapter, _group(f"{A}@g.us"), key), [])
        self.assertEqual(len(calls), before + 1)

    def test_dm_sender_mismatch_cannot_tap(self):
        adapter, calls = self.adapter()
        adapter.user_jid = f"{OWNER}@s.whatsapp.net"
        key = self.open_menu(adapter, _dm(f"{A}@s.whatsapp.net"))
        # A frame addressed to chat A but sent by B is not A's tap.
        before = len(calls)
        delivered = self.tap(
            adapter, _dm(f"{A}@s.whatsapp.net"), key,
            sender_id=f"{B}@s.whatsapp.net")
        self.assertEqual(len(delivered), 1)
        self.assertEqual(len(calls), before)
        # The peer in an alias form, the owner, and the legacy
        # no-sender shape all still tap.
        for sender in (f"{A}@c.us", f"{OWNER}@c.us", ""):
            before = len(calls)
            delivered = self.tap(
                adapter, _dm(f"{A}@s.whatsapp.net"), key,
                sender_id=sender)
            self.assertEqual(delivered, [], sender)
            self.assertEqual(len(calls), before + 1, sender)

    def test_session_key_entropy_and_no_overwrite(self):
        adapter, _calls = self.adapter()
        key = self.open_menu(adapter, _dm(f"{A}@s.whatsapp.net"))
        self.assertGreaterEqual(len(key), 16)
        # A mint that keeps colliding must never overwrite the
        # existing session (another chat's menu) — it fails open.
        with mock.patch(
                "nomorals.social.chat.whatsapp.secrets.token_hex",
                return_value=key):
            minted = adapter._open_button_page_session(
                _dm(f"{B}@s.whatsapp.net"), "other",
                _keyboard(44), "list")
        self.assertEqual(minted, "")
        sessions = adapter._load_button_pages()
        self.assertEqual(list(sessions), [key])
        self.assertIn(A, sessions[key]["chat_id"])

    def test_cap_eviction_prefers_same_chat(self):
        with mock.patch.dict(os.environ,
                             {"NM_WA_BUTTON_PAGE_SESSIONS": "2"}):
            adapter, _calls = self.adapter()
            key_a = adapter._open_button_page_session(
                _dm(f"{A}@s.whatsapp.net"), "a", _keyboard(44),
                "list")
            key_b1 = adapter._open_button_page_session(
                _dm(f"{B}@s.whatsapp.net"), "b1", _keyboard(44),
                "list")
            key_b2 = adapter._open_button_page_session(
                _dm(f"{B}@c.us"), "b2", _keyboard(44), "list")
            sessions = adapter._load_button_pages()
            # B's second menu evicts B's first, not A's only menu.
            self.assertEqual(set(sessions), {key_a, key_b2})
            self.assertNotIn(key_b1, sessions)

    def test_nav_lane_key_alias_merges_namespaces_split(self):
        adapter, _calls = self.adapter()
        keys: list = []

        class _Lane:
            def submit(self, job, priority=0, key=""):
                keys.append(key)
                future: Future = Future()
                future.set_result(None)
                return future

        adapter._nav_lane = lambda: _Lane()  # type: ignore[method-assign]
        for chat in (_dm(f"{A}@s.whatsapp.net"), _dm(f"{A}@c.us"),
                     _group(f"{A}@g.us"), _dm(f"{A}@lid")):
            self.assertTrue(adapter._submit_nav(chat, lambda: None))
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], keys[2])
        self.assertNotEqual(keys[0], keys[3])
        self.assertNotEqual(keys[2], keys[3])


    def test_plain_word_alias_and_namespace(self):
        # Slice B's plain-word movement, same isolation law:
        # alias form of the DM moves its page; the group with
        # the same digits does not (and needs the owner).
        adapter, calls = self.adapter()
        self.open_menu(adapter, _dm(f"{A}@s.whatsapp.net"))
        delivered: list = []
        adapter._deliver(delivered.append, ChatMessage(
            chat=_group(f"{A}@g.us"), incoming=True, text="next"))
        self.assertTrue(adapter._wait_nav_idle(timeout=5.0))
        self.assertEqual(len(delivered), 1)
        before = len(calls)
        adapter._deliver(delivered.append, ChatMessage(
            chat=_dm(f"{A}@c.us"), incoming=True, text="next"))
        self.assertTrue(adapter._wait_nav_idle(timeout=5.0))
        self.assertEqual(len(delivered), 1)
        self.assertEqual(len(calls), before + 1)


class TapProofAndOriginTests(_Base):
    def test_button_data_replay_in_other_chat_is_not_tap_proof(self):
        adapter, _calls = self.adapter()
        self.assertTrue(adapter.send(
            _dm(f"{A}@s.whatsapp.net"), "menu",
            buttons=[[("Go", "cmd 0")]]).ok)
        adapter._buttons_form_proven = False
        adapter._buttons_unacked_interactive = 2
        adapter._buttons_unacked_list = 2
        # B typing A's callback data proves nothing about A's form.
        adapter._deliver(lambda _m: None, ChatMessage(
            chat=_dm(f"{B}@s.whatsapp.net"), incoming=True,
            text="/cmd 0"))
        self.assertFalse(adapter._buttons_form_proven)
        self.assertEqual(adapter._buttons_unacked_interactive, 2)
        # The same data back in A (alias form) is the honest tap.
        adapter._deliver(lambda _m: None, ChatMessage(
            chat=_dm(f"{A}@c.us"), incoming=True, text="/cmd 0"))
        self.assertTrue(adapter._buttons_form_proven)
        self.assertEqual(adapter._buttons_unacked_interactive, 0)

    def test_command_origin_keyed_by_chat_not_alias(self):
        adapter, _calls = self.adapter()
        for form in (f"{A}@s.whatsapp.net", f"{A}@c.us"):
            adapter._track_inbound(ChatMessage(
                chat=_dm(form), incoming=True, text="/help"))
        self.assertEqual(len(adapter._last_command), 1)
        self.assertEqual(
            list(adapter._last_command.values()), ["help"])
        adapter._track_inbound(ChatMessage(
            chat=_group(f"{A}@g.us"), incoming=True, text="/shop"))
        self.assertEqual(len(adapter._last_command), 2)


class EchoAndRedeliveryTests(_Base):
    def test_own_echo_mark_scoped_by_namespace(self):
        adapter, _calls = self.adapter()
        adapter._note_own_send(f"{A}@g.us", "hello there")
        self.assertFalse(adapter._was_own_reply(
            f"{A}@s.whatsapp.net", "hello there", ""))
        self.assertFalse(adapter._was_own_reply(
            f"{A}@lid", "hello there", ""))
        self.assertTrue(adapter._was_own_reply(
            f"{A}@g.us", "hello there", ""))
        adapter._note_own_send(f"{B}@s.whatsapp.net", "hi again")
        self.assertTrue(adapter._was_own_reply(
            f"{B}@c.us", "hi again", ""))

    def test_sent_id_echo_scoped_by_chat(self):
        adapter, _calls = self.adapter()
        adapter._note_sent_ids(
            {"message_id": "MID9"}, chat_id=f"{A}@g.us")
        # Stanza ids are only unique inside a chat: the same id
        # arriving in the DM is not our group send echoing.
        self.assertFalse(adapter._was_own_reply(
            f"{A}@s.whatsapp.net", "anything", "MID9"))
        self.assertTrue(adapter._was_own_reply(
            f"{A}@g.us", "anything", "MID9"))

    def test_redelivery_id_scoped_by_namespace(self):
        adapter, _calls = self.adapter()
        self.assertFalse(adapter._seen_inbound_redelivery(
            "MID1", f"{A}@g.us"))
        # Same stanza id in the DM / LID chat is a new message.
        self.assertFalse(adapter._seen_inbound_redelivery(
            "MID1", f"{A}@s.whatsapp.net"))
        self.assertFalse(adapter._seen_inbound_redelivery(
            "MID1", f"{A}@lid"))
        # Alias forms of the same DM still dedupe.
        self.assertTrue(adapter._seen_inbound_redelivery(
            "MID1", f"{A}@c.us"))
        self.assertTrue(adapter._seen_inbound_redelivery(
            "MID1", f"{A}:4@s.whatsapp.net"))

    def test_own_jid_namespaces(self):
        adapter, _calls = self.adapter()
        adapter.user_jid = f"{OWNER}@s.whatsapp.net"
        adapter.user_lid = f"{LID}@lid"
        self.assertTrue(adapter._is_own_jid(f"{OWNER}@c.us"))
        self.assertTrue(adapter._is_own_jid(OWNER))
        self.assertTrue(adapter._is_own_jid(f"{LID}@lid"))
        for jid in (f"{OWNER}@g.us", f"{OWNER}@newsletter",
                    f"{OWNER}@lid", f"{LID}@s.whatsapp.net",
                    "status@broadcast"):
            self.assertFalse(adapter._is_own_jid(jid), jid)

    def test_self_chat_proven_own_needs_dm_namespace(self):
        adapter, _calls = self.adapter()
        self.assertFalse(adapter._is_self_chat(
            f"{A}@broadcast", "dm", proven_own=True,
            sender_id=f"{A}@c.us"))
        self.assertTrue(adapter._is_self_chat(
            f"{A}@s.whatsapp.net", "dm", proven_own=True,
            sender_id=f"{A}@c.us"))
        self.assertFalse(adapter._is_self_chat(
            f"{A}@lid", "dm", proven_own=True,
            sender_id=f"{A}@c.us"))


class SendOnceIsolationTests(_Base):
    def _ambiguous(self, adapter):
        calls: list = []

        def fake(cmd, timeout=25.0):
            if cmd.get("cmd") == "history":
                return {"ok": True, "messages": []}
            calls.append(dict(cmd))
            return {"ok": False, "ambiguous": True,
                    "error": "bridge response timeout"}

        adapter._send_cmd = fake  # type: ignore[method-assign]
        return calls

    def test_unconfirmed_guard_alias_merges_namespace_splits(self):
        adapter, _calls = self.adapter()
        calls = self._ambiguous(adapter)
        first = adapter.send(_dm(f"{A}@s.whatsapp.net"), "ping",
                             buttons=[])
        self.assertTrue(first.delivery_unknown)
        # Alias form of the same chat: held, never re-dispatched.
        again = adapter.send(_dm(f"{A}@c.us"), "ping", buttons=[])
        self.assertTrue(again.delivery_unknown)
        self.assertEqual(len(calls), 1)
        # Same digits, different namespace: a different chat's
        # send is not held by A's guard.
        other = adapter.send(_group(f"{A}@g.us"), "ping", buttons=[])
        self.assertTrue(other.delivery_unknown)
        self.assertEqual(len(calls), 2)

    def test_unconfirmed_media_guard_alias_merges(self):
        adapter, _calls = self.adapter()
        calls = self._ambiguous(adapter)
        image = Path(self._tmp.name) / "card.png"
        image.write_bytes(b"\x89PNG")
        media = MediaRef(path=str(image), kind="image")
        first = adapter.send_media(
            _dm(f"{A}@s.whatsapp.net"), media, caption="card",
            buttons=[])
        self.assertTrue(first.delivery_unknown)
        again = adapter.send_media(
            _dm(f"{A}@c.us"), media, caption="card", buttons=[])
        self.assertTrue(again.delivery_unknown)
        self.assertEqual(len(calls), 1)

    def test_outbox_enqueue_once_alias_merges_namespace_splits(self):
        box = Outbox(str(Path(self._tmp.name) / "box.jsonl"))
        entry = {"kind": "text", "chat_id": f"{A}@s.whatsapp.net",
                 "chat_kind": "dm", "text": "hi"}
        self.assertEqual(box.enqueue_once(entry), "queued")
        self.assertEqual(box.enqueue_once(
            {**entry, "chat_id": f"{A}@c.us"}), "deduped")
        self.assertEqual(box.enqueue_once(
            {**entry, "chat_id": A}), "deduped")
        self.assertEqual(box.pending_count(), 1)
        self.assertEqual(box.enqueue_once(
            {**entry, "chat_id": f"{A}@g.us",
             "chat_kind": "group"}), "queued")
        self.assertEqual(box.enqueue_once(
            {**entry, "chat_id": f"{A}@lid"}), "queued")
        self.assertEqual(box.pending_count(), 3)

    def test_bridge_down_alias_reentry_one_row_same_handle(self):
        adapter, _calls = self.adapter()
        adapter.connected.clear()
        first = adapter.send(_dm(f"{A}@s.whatsapp.net"), "hello",
                             buttons=[])
        again = adapter.send(_dm(f"{A}@c.us"), "hello", buttons=[])
        self.assertTrue(first.queued and again.queued)
        self.assertEqual(again.message_id, first.message_id)
        self.assertEqual(len(adapter.outbox.pending()), 1)
        adapter.send(_group(f"{A}@g.us"), "hello", buttons=[])
        self.assertEqual(len(adapter.outbox.pending()), 2)


class GatewayLaneIsolationTests(_Base):
    def test_lane_key_alias_merges_namespaces_split(self):
        from nomorals.social.chat.gateway import ChatGateway

        key = ChatGateway._send_lane_key
        self.assertEqual(key(_dm(f"{A}@s.whatsapp.net")),
                         key(_dm(f"{A}@c.us")))
        self.assertEqual(key(_dm(f"{A}@s.whatsapp.net")), key(_dm(A)))
        self.assertNotEqual(key(_dm(f"{A}@s.whatsapp.net")),
                            key(_group(f"{A}@g.us")))
        self.assertNotEqual(key(_dm(f"{A}@s.whatsapp.net")),
                            key(_dm(f"{A}@lid")))

    def test_send_id_dedupe_across_alias_not_namespace(self):
        from nomorals.social.chat.base import ChatAdapter
        from nomorals.social.chat.gateway import ChatGateway

        class _Stub(ChatAdapter):
            name = "whatsapp"

            def run(self, handler):
                pass

            def send(self, chat, text, *, reply_to="",
                     buttons=None):
                raise AssertionError("lane test sends inline")

        gw = ChatGateway(adapters={"whatsapp": _Stub()},
                         durable_outbox=False)
        delivered: list = []

        from nomorals.social.chat.base import SendResult

        def deliver():
            delivered.append(1)
            return SendResult(ok=True, platform="whatsapp",
                              message_id="done")

        first = gw._submit_outbox_lane(
            _dm(f"{A}@s.whatsapp.net"), deliver, send_id="s1")
        alias = gw._submit_outbox_lane(
            _dm(f"{A}@c.us"), deliver, send_id="s1")
        self.assertIs(first, alias)
        self.assertEqual(first.result(timeout=5.0).message_id, "done")
        self.assertEqual(len(delivered), 1)
        other = gw._submit_outbox_lane(
            _group(f"{A}@g.us"), deliver, send_id="s1")
        self.assertIsNot(first, other)
        self.assertEqual(other.result(timeout=5.0).message_id, "done")
        self.assertEqual(len(delivered), 2)

    def test_owner_lane_priority_alias(self):
        from nomorals.social.chat.base import ChatAdapter
        from nomorals.social.chat.gateway import ChatGateway

        class _Stub(ChatAdapter):
            name = "whatsapp"

            def run(self, handler):
                pass

            def send(self, chat, text, *, reply_to="",
                     buttons=None):
                raise AssertionError("lane test sends inline")

        gw = ChatGateway(adapters={"whatsapp": _Stub()},
                         durable_outbox=False)
        gw.owner_chats = {f"whatsapp:{A}@s.whatsapp.net"}
        self.assertEqual(gw._lane_priority(_dm(f"{A}@c.us"), None), 0)
        self.assertNotEqual(
            gw._lane_priority(_group(f"{A}@g.us"), None), 0)


if __name__ == "__main__":
    unittest.main()
