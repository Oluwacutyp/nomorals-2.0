"""Command-progress funnel defects (owner, 2026-12-03): the ⏳
working message must never appear after its command's answer,
and the answer must follow in the SAME card — never a second
message. Every test here FAILS on pristine 13559567 and PASSES
with the fix.

* fast command: the armed timer is cancelled when the answer
  goes out, so no zombie ⏳ posts after it — and the turn state
  does not leak to block the next turn's arming.
* slow command: one message — the ⏳ post, then the final render
  editing it in place (now via the live-edit queue, so a queued
  tick can never land after the render and overwrite it).
* media-headed answer: one visible message — the ⏳ is deleted
  and the media goes out, or the ⏳ is edited to the text answer.
* tick cadence: the reporter's emit rides the queue and never
  blocks on the network edit (a sync edit that blocks forever
  must not stall the milestone call).
* slow-post race: a ⏳ send blocked on the network while the
  command finishes must never land after the answer.
* menu triggers: the menu home still lands, untouched.
"""

from __future__ import annotations

import time
import unittest
from types import SimpleNamespace

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.social.chat.base import SendResult
from nomorals.social.chat.live_edit import LiveEditQueue
from nomorals.social.chat.tgbot_buttons import ActionableMessage
from nomorals.storage.db import Database
from tests.test_commandbuttons import (
    DM_KEY,
    _chat,
    _FakeWorkspace,
    _msg,
    _SlowWorkspace,
)

PERSONAL_KEY = "telegram-personal:1"


class _QueueAdapter:
    """Bot-adapter verb surface on the real LiveEditQueue, with a
    slow network knob on the sync edit (the owner's slow box)."""

    def __init__(self, edit_delay: float = 0.0,
                 send_delay: float = 0.0):
        self.edits: list = []          # (ts, message_id, text)
        self.deletes: list = []        # (ts, message_id)
        self.media_sends: list = []    # (ts, caption)
        self.queued: list = []         # (ts, text) accepted by queue
        self.edit_delay = edit_delay
        self.send_delay = send_delay
        self._live_edit = LiveEditQueue(self._send_live_edit)

    def edit_message(self, chat, message_id, text, buttons=None,
                     parse_mode=""):
        if self.edit_delay:
            time.sleep(self.edit_delay)
        self.edits.append((time.monotonic(), str(message_id), text))
        return {"ok": True}

    def queue_live_edit(self, chat, message_id, text, **kwargs):
        chat_id = getattr(chat, "chat_id", "") or str(
            getattr(chat, "key", "1")).rsplit(":", 1)[-1]
        ok = self._live_edit.submit(
            str(chat_id), str(message_id), text,
            buttons=kwargs.get("buttons"),
            parse_mode=kwargs.get("parse_mode") or "",
            context=chat)
        if ok:
            self.queued.append((time.monotonic(), text))
        return bool(ok)

    def _send_live_edit(self, chat_id, message_id, item):
        if self.send_delay:
            time.sleep(self.send_delay)
        if item.buttons is not None or item.parse_mode:
            chat = item.context
            if chat is not None:
                return self.edit_message(
                    chat, message_id, item.text,
                    buttons=item.buttons,
                    parse_mode=item.parse_mode) is not None
        self.edits.append((time.monotonic(), str(message_id),
                           item.text))
        return True

    def delete_message(self, chat, message_id):
        self.deletes.append((time.monotonic(), str(message_id)))
        return {"ok": True}

    def send_media(self, chat, ref, *, caption="", parse_mode="",
                   buttons=None, reply_to=""):
        self.media_sends.append((time.monotonic(), caption))
        return SendResult(ok=True, platform="telegram-bot",
                          message_id="888")


class _QueueGateway:
    """gateway.send with incrementing ids + a slow ⏳ post knob."""

    def __init__(self, adapter, progress_send_delay: float = 0.0):
        self.adapters = {"telegram-bot": adapter,
                         "telegram-personal": adapter}
        self.sent: list = []           # (ts, text, message_id)
        self.progress_send_delay = progress_send_delay
        self._next_id = 700

    def send(self, platform, chat, text, **kw):
        if str(text or "").startswith("⏳") \
                and self.progress_send_delay:
            time.sleep(self.progress_send_delay)
        self._next_id += 1
        mid = str(self._next_id)
        self.sent.append((time.monotonic(), str(text or ""), mid))
        return SendResult(ok=True, platform=platform,
                          message_id=mid)


def _rt(adapter, gateway, delay=0.05):
    rt = PartnerRuntime.__new__(PartnerRuntime)
    db = Database(":memory:")
    db.migrate()
    rt.context = SimpleNamespace(
        db=db,
        settings=SimpleNamespace(workspace_dir=".",
                                 typing_in_groups=False))
    rt.settings = SimpleNamespace(
        partner=SimpleNamespace(typing_in_groups=False))
    rt._typing_enabled = lambda chat: False
    rt._owner_chats = {DM_KEY}
    rt.gateway = gateway
    rt._command_progress_delay_s = delay
    rt.context.workspace = _SlowWorkspace()
    return rt


def _owner_msg(key=PERSONAL_KEY):
    return _msg(_chat(key, "telegram-personal"),
                meta={"is_owner": True})


def _zombies(adapter, gw, marker):
    """Sent ⏳ messages never replaced by the answer."""
    answered = {e[1] for e in adapter.edits if marker in e[2]}
    return [t for _, t, mid in gw.sent
            if t.startswith("⏳") and mid not in answered]


class FunnelDefectTests(unittest.TestCase):
    def test_fast_command_posts_no_zombie(self):
        # Warm the first-call lazy imports on a scratch runtime:
        # the first handle_control in a process takes ~1.7s, which
        # would fire the timer mid-dispatch and hide the zombie.
        warm_adapter = _QueueAdapter()
        warm_gw = _QueueGateway(warm_adapter)
        warm_rt = _rt(warm_adapter, warm_gw, delay=0.5)
        warm_msg = _owner_msg()
        warm_reply = warm_rt.handle_control(
            "/workspace", PERSONAL_KEY, message=warm_msg)
        warm_rt._send_control_reply(warm_msg, warm_reply)
        adapter = _QueueAdapter()
        gw = _QueueGateway(adapter)
        rt = _rt(adapter, gw, delay=0.5)
        msg = _owner_msg()
        reply = rt.handle_control("/workspace", PERSONAL_KEY,
                                  message=msg)
        rt._send_control_reply(msg, reply)
        time.sleep(0.9)  # well past the 0.5s timer
        self.assertEqual(_zombies(adapter, gw, "🖥 workspace"), [])
        self.assertEqual(rt._command_progress_turns(), {})
        from nomorals.social.chat.control import parse_control

        self.assertIsNotNone(rt._begin_command_progress(
            msg, PERSONAL_KEY, parse_control("/workspace scale 4")))
        rt._take_command_progress(PERSONAL_KEY)

    def test_slow_command_is_one_message_via_queue(self):
        adapter = _QueueAdapter(send_delay=0.3)
        gw = _QueueGateway(adapter)
        rt = _rt(adapter, gw, delay=0.05)
        msg = _owner_msg()
        reply = rt.handle_control("/workspace scale 4",
                                  PERSONAL_KEY, message=msg)
        self.assertTrue(any(t.startswith("⏳")
                            for _, t, _ in gw.sent))
        rt._send_control_reply(msg, reply)
        # The final render rides the queue: it has NOT landed
        # the instant the send returns — it lands after the
        # queue drains. A synchronous edit would already be
        # showing here.
        self.assertFalse(any("farm resized to 4" in e[2]
                             for e in adapter.edits))
        self.assertTrue(adapter._live_edit.flush(timeout=5.0))
        self.assertEqual(len(gw.sent), 1)
        progress_mid = gw.sent[0][2]
        self.assertTrue(any(e[1] == progress_mid
                            and "farm resized to 4" in e[2]
                            for e in adapter.edits))

    def test_media_answer_is_one_visible_message(self):
        from nomorals.social.chat.control import parse_control

        adapter = _QueueAdapter()
        gw = _QueueGateway(adapter)
        rt = _rt(adapter, gw, delay=0.05)
        msg = _owner_msg()
        state = rt._begin_command_progress(
            msg, PERSONAL_KEY, parse_control("/help"))
        deadline = time.monotonic() + 2.0
        while state.get("message_id") is None \
                and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(state.get("message_id"))
        reply = ActionableMessage(
            "MENU TEXT", [],
            media={"path": "/tmp/fake-banner.png",
                   "kind": "image"})
        rt._send_control_reply(msg, reply)
        time.sleep(0.3)
        visible = len(gw.sent) + len(adapter.media_sends) \
            - len(adapter.deletes)
        self.assertEqual(visible, 1)
        self.assertEqual(len(adapter.media_sends), 1)

    def test_long_media_answer_goes_photo_first_then_text(self):
        # The analysis chart's overflow branch (analysis-chart lane):
        # a long analysis text (> the 1024-char caption cap) with a
        # media headline must NOT drop the chart and must NOT let
        # the caption cap swallow the text — the photo goes first
        # with its one-line headline, then the full text follows
        # as the reply, buttons on the text. This is the house's
        # own price-chart pattern (runtime.py: the media rides with
        # a one-line caption; the full summary comes back as the
        # hook's text reply).
        from nomorals.social.chat.control import parse_control

        adapter = _QueueAdapter()
        gw = _QueueGateway(adapter)
        rt = _rt(adapter, gw, delay=0.05)
        msg = _owner_msg()
        state = rt._begin_command_progress(
            msg, PERSONAL_KEY, parse_control("/help"))
        deadline = time.monotonic() + 2.0
        while state.get("message_id") is None \
                and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(state.get("message_id"))
        headline = "📊 GAME ANALYSIS — Ada · 8W 4L · Brawler"
        long_text = "A" * 2000
        reply = ActionableMessage(
            long_text, [[("⬅️ Back", "game profile")]],
            media={"path": "/tmp/fake-chart.png", "kind": "image",
                   "caption": headline})
        rt._send_control_reply(msg, reply)
        time.sleep(0.3)
        # the photo went out with the short headline, not the text
        self.assertEqual(len(adapter.media_sends), 1)
        self.assertEqual(adapter.media_sends[0][1], headline)
        # and the full text followed as its own reply (the ⏳ working
        # message sits first in gw.sent; the text is the last send,
        # with the house footer appended by the gateway)
        self.assertTrue(gw.sent[-1][1].startswith(long_text))
        # the working message was deleted once, not left as a zombie
        self.assertEqual(len(adapter.deletes), 1)

    def test_tick_emit_never_blocks_on_the_network(self):
        from nomorals.social.chat.control import parse_control

        # The sync edit blocks for 5s: if the reporter's emit
        # took the synchronous path, the milestone call would
        # stall for the whole 5s. Through the queue it returns
        # at once and the tick lands via the sender thread.
        adapter = _QueueAdapter(edit_delay=5.0)
        gw = _QueueGateway(adapter)
        rt = _rt(adapter, gw, delay=0.05)
        msg = _owner_msg()
        state = rt._begin_command_progress(
            msg, PERSONAL_KEY, parse_control("/workspace scale 4"))
        deadline = time.monotonic() + 2.0
        while state.get("message_id") is None \
                and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIsNotNone(state.get("message_id"))
        started = time.monotonic()
        rt._note_command_progress(PERSONAL_KEY, "draining the farm")
        self.assertLess(time.monotonic() - started, 1.0,
                        "milestone blocked on the network edit")
        self.assertTrue(adapter.queued,
                        "tick never reached the queue")
        if state.get("reporter") is not None:
            state["reporter"].stop()
        rt._take_command_progress(PERSONAL_KEY)

    def test_slow_progress_post_never_lands_after_answer(self):
        adapter = _QueueAdapter()
        gw = _QueueGateway(adapter, progress_send_delay=1.0)
        rt = _rt(adapter, gw, delay=0.05)
        msg = _owner_msg()
        reply = rt.handle_control("/workspace scale 4",
                                  PERSONAL_KEY, message=msg)
        rt._send_control_reply(msg, reply)
        time.sleep(1.2)
        self.assertEqual(len(gw.sent), 1)
        self.assertTrue(any("farm resized to 4" in e[2]
                            for e in adapter.edits))
        self.assertEqual(rt._command_progress_turns(), {})

    def test_menu_triggers_still_work(self):
        adapter = _QueueAdapter()
        gw = _QueueGateway(adapter)
        rt = _rt(adapter, gw, delay=0.5)
        rt.context.workspace = _FakeWorkspace()
        for text in ("/help", "/menu", "/list", "/commands",
                     "/start"):
            msg = _msg(_chat(DM_KEY, "telegram-bot"), text=text,
                       meta={"is_owner": True})
            reply = rt.handle_control(text, DM_KEY, message=msg)
            rt._send_control_reply(msg, reply)
            time.sleep(0.2)
        time.sleep(0.8)
        delivered = " ".join(t for _, t, _ in gw.sent) + " " \
            + " ".join(e[2] for e in adapter.edits) + " " \
            + " ".join(c for _, c in adapter.media_sends)
        self.assertIn("tap a category", delivered)


if __name__ == "__main__":
    unittest.main()
