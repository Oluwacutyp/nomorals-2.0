"""Gateway owner-sender exemption + honest rate-limit replies.

The inbound rate limiter used to key the owner exemption on the CHAT
(``owner_chats`` + a db flag derived from the same set) and never on the
SENDER — so the owner's game commands were dropped at the cap in any
group (a group chat key is never in owner_chats) and on any button tap
(which carries no owner stamp), whenever ``partner.owner_chats`` did
not list the DM. The drop was silent: only a log line.

Covered here: the owner is exempt by sender id on every path (typed,
tap, DM, group — even with owner_chats empty), a stranger is still
limited, and a limited sender hears WHY exactly once per hour per chat.
"""

from __future__ import annotations

import time
import unittest

from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway

OWNER_ID = "5478650254"
GROUP_ID = "-1004381594376"


class _FakeAdapter(ChatAdapter):
    name = "tg"

    def __init__(self):
        self.sends: list[tuple[str, str]] = []

    def run(self, handler):
        pass

    def send(self, chat: ChatRef, text: str, **kw) -> SendResult:
        self.sends.append((chat.key, text))
        return SendResult(ok=True, platform=self.name)


def _msg(chat_id: str, *, kind: str = ChatKind.DM, text: str = "/game stats",
         sender_id: str = OWNER_ID, callback: bool = False) -> ChatMessage:
    meta = {}
    if callback:
        meta = {"callback_query": True, "tapped_message_id": "99",
                "partner_context": True, "bot_role": "gated"}
    return ChatMessage(
        chat=ChatRef(platform="tg", chat_id=chat_id, kind=kind),
        incoming=True, text=text, sender="owner" if sender_id == OWNER_ID else "stranger",
        sender_id=sender_id, media=[], reply_to="", mentioned=False,
        ts=time.time(), message_id="m1", meta=meta,
    )


class _Clock:
    def __init__(self, now: float = 1000000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def _gateway(adapter, **kw):
    kw.setdefault("adapters", {"tg": adapter})
    kw.setdefault("max_per_hour", 5)
    kw.setdefault("clock", _Clock())
    return ChatGateway(**kw)


class OwnerSenderTests(unittest.TestCase):
    def test_owner_sender_dm_typed_never_limited_with_empty_owner_chats(self):
        adapter = _FakeAdapter()
        gw = _gateway(adapter, owner_chats=set(),
                      owner_sender_ids={OWNER_ID})
        seen = []
        gw._inbound = seen.append
        for _ in range(12):  # >2x the hourly cap
            gw._on_inbound(_msg(OWNER_ID))
        self.assertEqual(len(seen), 12)
        self.assertEqual(gw.stats["dropped_rate_limited"], 0)

    def test_owner_sender_group_typed_never_limited(self):
        adapter = _FakeAdapter()
        gw = _gateway(adapter, owner_chats={OWNER_ID},
                      owner_sender_ids={OWNER_ID})
        seen = []
        gw._inbound = seen.append
        for _ in range(12):
            gw._on_inbound(_msg(GROUP_ID, kind=ChatKind.GROUP))
        self.assertEqual(len(seen), 12)
        self.assertEqual(gw.stats["dropped_rate_limited"], 0)

    def test_owner_sender_callback_taps_never_limited(self):
        adapter = _FakeAdapter()
        gw = _gateway(adapter, owner_chats=set(),
                      owner_sender_ids={OWNER_ID})
        seen = []
        gw._inbound = seen.append
        for _ in range(12):
            gw._on_inbound(_msg(OWNER_ID, callback=True))
        for _ in range(12):
            gw._on_inbound(_msg(GROUP_ID, kind=ChatKind.GROUP,
                                callback=True))
        self.assertEqual(len(seen), 24)
        self.assertEqual(gw.stats["dropped_rate_limited"], 0)

    def test_owner_sender_verdict_stashed_on_message(self):
        adapter = _FakeAdapter()
        gw = _gateway(adapter, owner_chats=set(),
                      owner_sender_ids={OWNER_ID})
        seen = []
        gw._inbound = seen.append
        gw._on_inbound(_msg(GROUP_ID, kind=ChatKind.GROUP))
        self.assertTrue(seen[0].meta["is_owner"])

    def test_stranger_still_limited_and_hears_why_once(self):
        adapter = _FakeAdapter()
        clock = _Clock()
        gw = _gateway(adapter, owner_chats={OWNER_ID},
                      owner_sender_ids={OWNER_ID}, clock=clock)
        seen = []
        gw._inbound = seen.append
        for _ in range(12):
            gw._on_inbound(_msg("999", sender_id="999"))
        self.assertEqual(len(seen), 5)
        self.assertEqual(gw.stats["dropped_rate_limited"], 7)
        # Exactly one honest reply, naming the limit — not one per drop.
        self.assertEqual(len(adapter.sends), 1)
        self.assertIn("message limit", adapter.sends[0][1])
        # A second burst inside the same hour: still limited, no second reply.
        for _ in range(12):
            gw._on_inbound(_msg("999", sender_id="999"))
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(adapter.sends), 1)

    def test_stranger_hears_why_again_after_an_hour(self):
        adapter = _FakeAdapter()
        clock = _Clock()
        gw = _gateway(adapter, owner_chats={OWNER_ID},
                      owner_sender_ids={OWNER_ID}, clock=clock)
        seen = []
        gw._inbound = seen.append
        for _ in range(12):
            gw._on_inbound(_msg("999", sender_id="999"))
        self.assertEqual(len(adapter.sends), 1)
        clock.now += 3601.0
        for _ in range(12):
            gw._on_inbound(_msg("999", sender_id="999"))
        self.assertEqual(len(adapter.sends), 2)


if __name__ == "__main__":
    unittest.main()
