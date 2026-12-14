"""Gateway rate-limit silence (2026-12-13, screenshot 23:25).

Reproduction of the live incident: the user's XAUUSD signal alert
bot posted 128 MT5 engine warmup lines into chat 8101548727 at
startup; Devon's gateway delivered each as chat inbound, filled the
chat's 60/hour per-chat window, and then dropped ALL inbound in that
chat — including the owner's own commands — with no registration
anywhere the owner could inspect (only a log warning per drop, no
durable record, nothing on the console mirror). The terminal froze
at the failure moment: alive but dead.

Covered here:
* warmup chatter is filtered before the window (log-only, counted);
* windows are per sender per chat — one sender's flood can never
  consume another sender's budget, so the owner's commands in the
  flooded chat still land;
* every drop is REGISTERED (in-memory ring + durable gateway_drops
  table) and visible in gateway.status();
* the owner is learned by sender id, so group commands stay exempt
  even with owner_sender_ids unconfigured;
* the window recovers on its own after the hour;
* real signal content from the same bot still flows.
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
from nomorals.social.chat.gateway import ChatGateway, is_machine_chatter
from nomorals.storage.db import Database

OWNER_ID = "5478650254"
SIGNAL_BOT_ID = "8101548727"  # the chat AND (here) the signal bot's sender id
CHAT_ID = "8101548727"

# The warmup lines from the user's screenshot, 23:25:18-19.
WARMUP_LINES = [
    "warmup rsi_50_hier_m1 done in 1s",
    "warmup stoch_hier_m1 done in 1s",
    "warmup cci_hier_m1 done in 1s",
    "warmup vwap_hier_m1 done in 1s",
    "warmup poc_hier_m1 done in 1s",
    "warmup keltner_hier_m1 done in 1s",
    "warmup bb_squeeze_hier_m1 done in 1s",
    "warmup donchian_hier_m1 done in 1s",
    "warmup adx_ha_hier done in 1s",
]


class _FakeAdapter(ChatAdapter):
    name = "tg"

    def __init__(self):
        super().__init__()
        self.sends: list[tuple[str, str]] = []

    def run(self, handler):
        pass

    def send(self, chat: ChatRef, text: str, **kw) -> SendResult:
        self.sends.append((chat.key, text))
        return SendResult(ok=True, platform=self.name)


class _Clock:
    def __init__(self, now: float = 1000000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def _gateway(adapter, clock, **kw):
    kw.setdefault("adapters", {"tg": adapter})
    kw.setdefault("max_per_hour", 60)
    kw.setdefault("clock", clock)
    return ChatGateway(**kw)


def _msg(chat_id: str, *, text: str = "hi", sender_id: str = "",
         sender: str = "someone", sender_username: str = "",
         sender_is_bot: bool = False, kind: str = ChatKind.GROUP) -> ChatMessage:
    meta = {"sender_is_bot": True} if sender_is_bot else {}
    return ChatMessage(
        chat=ChatRef(platform="tg", chat_id=chat_id, kind=kind),
        incoming=True, text=text, sender=sender, sender_id=sender_id,
        sender_username=sender_username, media=[], reply_to="",
        mentioned=False, ts=time.time(), message_id="m1", meta=meta,
    )


class ChatterFilterTests(unittest.TestCase):
    def test_screenshot_warmup_lines_are_chatter(self):
        for line in WARMUP_LINES:
            self.assertTrue(is_machine_chatter(line), line)
            self.assertTrue(
                is_machine_chatter(line, sender_is_bot=True), line)

    def test_real_signal_is_not_chatter(self):
        self.assertFalse(is_machine_chatter(
            "BUY XAUUSD @ 2650 SL 2640 TP 2670", sender_is_bot=True))
        self.assertFalse(is_machine_chatter("hello", sender_is_bot=True))
        self.assertFalse(is_machine_chatter(
            "warmup rsi_50_hier_m1 done in 1s".replace("warmup ", ""),
            sender_is_bot=False))

    def test_weak_patterns_need_a_bot_sender(self):
        line = "loading market data done"
        self.assertFalse(is_machine_chatter(line, sender_is_bot=False))
        self.assertTrue(is_machine_chatter(line, sender_is_bot=True))


class ScreenshotReproductionTests(unittest.TestCase):
    def test_128_warmup_burst_never_silences_owner_status(self):
        """The screenshot, replayed: 128 warmup lines + owner /status
        in the same chat. Before the fix the owner's /status was
        dropped (per-chat window full); now it lands."""
        adapter = _FakeAdapter()
        clock = _Clock()
        gw = _gateway(adapter, clock, db=Database(":memory:"))
        seen: list[ChatMessage] = []
        gw._inbound = seen.append
        for i in range(128):
            gw._on_inbound(_msg(
                CHAT_ID, text=WARMUP_LINES[i % len(WARMUP_LINES)],
                sender_id="999001", sender="Xauusd signal alert bot",
                sender_is_bot=True))
        # The owner's command in the SAME chat, with NO owner config
        # at all (no owner_chats, no owner_sender_ids): per-sender
        # windows mean his sender budget is untouched by the flood.
        gw._on_inbound(_msg(CHAT_ID, text="/status", sender_id=OWNER_ID,
                            sender="owner"))
        self.assertEqual([m.text for m in seen], ["/status"])
        self.assertEqual(gw.stats["machine_chatter_ignored"], 128)
        self.assertEqual(gw.stats["dropped_rate_limited"], 0)

    def test_flood_without_chatter_filter_still_isolates_owner(self):
        """Even flood text that is NOT warmup chatter (plain spam from
        one sender) must not silence another sender in the chat."""
        adapter = _FakeAdapter()
        clock = _Clock()
        gw = _gateway(adapter, clock, max_per_hour=5,
                      db=Database(":memory:"))
        seen: list[ChatMessage] = []
        gw._inbound = seen.append
        for _ in range(12):
            gw._on_inbound(_msg(CHAT_ID, text="spam", sender_id="111"))
        gw._on_inbound(_msg(CHAT_ID, text="/status", sender_id=OWNER_ID,
                            sender="owner"))
        self.assertEqual([m.text for m in seen],
                         ["spam"] * 5 + ["/status"])
        self.assertEqual(gw.stats["dropped_rate_limited"], 7)
        # Every drop is registered and inspectable.
        drops = gw.drops()
        self.assertEqual(len(drops), 7)
        self.assertEqual(drops[0]["chat_key"], "tg:8101548727")
        self.assertEqual(drops[0]["sender_id"], "111")
        self.assertEqual(drops[0]["reason"],
                         "over 5/h for this sender in this chat")
        rows = gw.db.query(
            "SELECT chat_key, sender_id, count FROM gateway_drops")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["count"], 7)
        st = gw.status()
        self.assertEqual(
            st["_rate_limits"]["dropped_rate_limited"], 7)
        self.assertEqual(len(st["_rate_limits"]["recent_drops"]), 7)
        self.assertTrue(any(w["window"].endswith("\x00111")
                            and w["limit"] == 5
                            for w in st["_rate_limits"]["windows"]))


class OwnerLearningTests(unittest.TestCase):
    def test_owner_learned_in_dm_stays_exempt_in_flooded_group(self):
        adapter = _FakeAdapter()
        clock = _Clock()
        # No owner config whatsoever.
        gw = _gateway(adapter, clock, max_per_hour=5)
        seen: list[ChatMessage] = []
        gw._inbound = seen.append
        # Owner's DM (chat key in owner_chats? no — but the DM chat
        # id IS the owner's id; teach via an owner_chat entry here
        # to simulate the first exempt contact, then clear it).
        gw2 = _gateway(adapter, clock, max_per_hour=5,
                       owner_chats={"tg:1"})
        gw2._inbound = seen.append
        gw2._on_inbound(_msg("1", text="hi", sender_id=OWNER_ID,
                             sender="owner", kind=ChatKind.DM))
        self.assertIn(OWNER_ID, gw2._learned_owner_senders)
        # Same gateway, flooded group: strangers fill their windows,
        # the learned owner still gets through.
        for _ in range(10):
            gw2._on_inbound(_msg("-1001", text="spam", sender_id="222"))
        gw2._on_inbound(_msg("-1001", text="/status", sender_id=OWNER_ID,
                             sender="owner"))
        self.assertEqual([m.text for m in seen],
                         ["hi"] + ["spam"] * 5 + ["/status"])
        self.assertEqual(gw2.stats["dropped_rate_limited"], 5)


class RecoveryTests(unittest.TestCase):
    def test_window_recovers_after_the_hour(self):
        adapter = _FakeAdapter()
        clock = _Clock()
        gw = _gateway(adapter, clock, max_per_hour=5)
        seen: list[ChatMessage] = []
        gw._inbound = seen.append
        for _ in range(6):
            gw._on_inbound(_msg("9", text="x", sender_id="333"))
        self.assertEqual(len(seen), 5)
        self.assertEqual(gw.stats["dropped_rate_limited"], 1)
        # 59 minutes later: still limited.
        clock.now += 59 * 60
        gw._on_inbound(_msg("9", text="x", sender_id="333"))
        self.assertEqual(len(seen), 5)
        # Past the hour: the chat comes back to life on its own.
        clock.now += 61
        gw._on_inbound(_msg("9", text="x", sender_id="333"))
        self.assertEqual(len(seen), 6)
        self.assertEqual(gw.stats["dropped_rate_limited"], 2)


if __name__ == "__main__":
    unittest.main()
