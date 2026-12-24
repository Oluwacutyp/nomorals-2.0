"""Duplicate sends: bots vs userbot — one test per path.

The rule (user, 2026-12-13): where the Telegram bots and the
userbot both exist in a chat, ONLY the bots reply. The userbot is
a fallback only — it answers only when the bots are REALLY down
(genuinely unavailable, not slow, not busy, not one missed reply)
and stands down again the moment they recover.

Paths (see docs/DUPLICATE_SENDS_FIX.md):
 1. Notifier fan-out on a bare owner id (bot + userbot + Discord).
 2. Notifier redelivery re-fan-out (same mechanism, same fix).
 3. Bot answers Devon's own userbot reply in a group (Devon
    answering Devon) — the owner-reply ledger keyed by
    platform-scoped ChatRef.key.
 4. Dead-but-member bot swallows group commands (verified-present
    stand-down, no failover) — the stand-down must lift when the
    bots are proven down.
 5. Same room under two Telegram platform keys (broadcast).
 6. Degraded arbitration — the down-detector feeds the same
    stand-down gates; fail-open preserved.
 7. DM loop when the companion set is empty — boot already warns;
    the detector adds a live signal (no new fix here).

Plus the down-detector itself: sustained multi-signal verdicts,
never a single timeout; slow bot != down; instant recovery.
"""
from __future__ import annotations

import contextlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.notifier import Notifier
from nomorals.agents.partner.owner_replies import OwnerReplyLedger
from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.core.config import load_settings
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    SendResult,
)
from nomorals.social.chat.bot_down import BotDownDetector, pick_telegram_targets
from nomorals.social.chat.gateway import ChatGateway, OwnerTarget
from nomorals.social.chat.group_broadcast import broadcast_targets

BOT_TG_ID = "8133295902"
OWNER_TG_ID = "5478650254"
MEMBER_TG_ID = "111222333"
TG_GROUP_ID = "-1001234567890"
TG_GROUP_KEY_BOT = f"telegram-bot:{TG_GROUP_ID}"
TG_GROUP_KEY_USER = f"telegram:{TG_GROUP_ID}"


def _target(platform: str, chat_id: str = OWNER_TG_ID,
            source: str = OWNER_TG_ID) -> OwnerTarget:
    return OwnerTarget(platform, chat_id, source=source,
                       note="test")


# ── path 1/2 helpers: single-sender selection ─────────────────────────

class PickTelegramTargetsTests(unittest.TestCase):
    def test_bot_and_userbot_collapse_to_bot(self) -> None:
        targets = [_target("telegram-bot"), _target("telegram"),
                   _target("discord")]
        picked = pick_telegram_targets(
            targets, running={"telegram-bot", "telegram", "discord"})
        plats = [t.platform for t in picked]
        self.assertEqual(plats.count("telegram-bot"), 1)
        self.assertNotIn("telegram", plats)
        self.assertIn("discord", plats)
        self.assertEqual(len(picked), 2)

    def test_userbot_fallback_when_bots_proven_down(self) -> None:
        targets = [_target("telegram-bot"), _target("telegram")]
        picked = pick_telegram_targets(
            targets, running={"telegram-bot", "telegram"},
            bots_down=True)
        self.assertEqual([t.platform for t in picked], ["telegram"])

    def test_userbot_when_bot_not_running(self) -> None:
        targets = [_target("telegram-bot"), _target("telegram")]
        picked = pick_telegram_targets(
            targets, running={"telegram"})
        self.assertEqual([t.platform for t in picked], ["telegram"])

    def test_userbot_when_no_bot_target(self) -> None:
        picked = pick_telegram_targets(
            [_target("telegram")], running={"telegram"})
        self.assertEqual([t.platform for t in picked], ["telegram"])

    def test_explicit_platform_target_untouched(self) -> None:
        # An explicit "telegram:<id>" entry is the owner's
        # deliberate choice — it is not collapsed away even
        # though the bot also has a target for the same chat.
        targets = [_target("telegram-bot"),
                   _target("telegram", source=f"telegram:{OWNER_TG_ID}")]
        picked = pick_telegram_targets(
            targets, running={"telegram-bot", "telegram"})
        self.assertEqual(
            sorted(t.platform for t in picked),
            ["telegram", "telegram-bot"])

    def test_personal_bot_preferred_over_userbot(self) -> None:
        targets = [_target("telegram-personal"), _target("telegram")]
        picked = pick_telegram_targets(
            targets, running={"telegram-personal", "telegram"})
        self.assertEqual([t.platform for t in picked],
                         ["telegram-personal"])

    def test_two_owner_ids_collapse_independently(self) -> None:
        targets = [_target("telegram-bot", "111", source="111"),
                   _target("telegram", "111", source="111"),
                   _target("telegram-bot", "222", source="222"),
                   _target("telegram", "222", source="222")]
        picked = pick_telegram_targets(
            targets, running={"telegram-bot", "telegram"})
        self.assertEqual(
            [(t.platform, t.chat_id) for t in picked],
            [("telegram-bot", "111"), ("telegram-bot", "222")])


# ── the down-detector ─────────────────────────────────────────────────

class _FakeBotAdapter:
    """A BotFather bot adapter with scripted probe signals."""

    def __init__(self, *, liveness=(True, "polling"),
                 getme=(True, "getMe ok"), gave_up: bool = False,
                 started: bool = True) -> None:
        self._liveness = liveness
        self._getme = getme
        self._gave_up = gave_up
        self._thread = object() if started else None
        self.stats = {"started_at": 1.0 if started else 0.0}

    def liveness(self) -> tuple[bool, str]:
        return self._liveness

    def probe_get_me(self) -> tuple[bool, str]:
        return self._getme


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _detector(adapters: dict[str, Any], *, probes: int = 2,
              clock: _Clock | None = None) -> BotDownDetector:
    # A 30 s probe interval (the production default) with a fake
    # clock: verdicts read the cached round until the test
    # advances the clock, so one probe() is exactly one round —
    # verdict()/is_down()/bots_down() never silently re-probe.
    clock = clock or _Clock()
    return BotDownDetector(lambda: dict(adapters), probes=probes,
                           probe_interval_s=30.0, clock=clock)


class BotDownDetectorTests(unittest.TestCase):
    def test_single_failed_round_is_suspect_not_down(self) -> None:
        ad = _FakeBotAdapter(liveness=(False, "stale"),
                             getme=(False, "unreachable"))
        det = _detector({"telegram-bot": ad})
        det.probe("telegram-bot")
        self.assertEqual(det.verdict("telegram-bot"), "suspect")
        self.assertFalse(det.is_down("telegram-bot"))
        self.assertFalse(det.bots_down())

    def test_sustained_failures_are_down(self) -> None:
        clock = _Clock()
        ad = _FakeBotAdapter(liveness=(False, "stale"),
                             getme=(False, "unreachable"))
        det = _detector({"telegram-bot": ad}, clock=clock)
        det.probe("telegram-bot")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertEqual(det.verdict("telegram-bot"), "down")
        self.assertTrue(det.is_down("telegram-bot"))
        self.assertTrue(det.bots_down())

    def test_one_success_recovers_instantly(self) -> None:
        clock = _Clock()
        ad = _FakeBotAdapter(liveness=(False, "stale"),
                             getme=(False, "unreachable"))
        det = _detector({"telegram-bot": ad}, clock=clock)
        det.probe("telegram-bot")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertTrue(det.is_down("telegram-bot"))
        ad._liveness = (True, "polling")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertEqual(det.verdict("telegram-bot"), "up")
        self.assertFalse(det.bots_down())

    def test_slow_bot_is_not_down(self) -> None:
        # Polls completing but getMe failing (or the reverse) is a
        # slow/busy bot, never a down one: a round fails only when
        # BOTH signals fail.
        for live, getme in (((True, "polling"),
                             (False, "unreachable")),
                            ((False, "stale"),
                             (True, "getMe ok"))):
            with self.subTest(live=live, getme=getme):
                clock = _Clock()
                ad = _FakeBotAdapter(liveness=live, getme=getme)
                det = _detector({"telegram-bot": ad}, clock=clock)
                for _ in range(3):
                    det.probe("telegram-bot")
                    clock.advance(31.0)
                self.assertEqual(det.verdict("telegram-bot"), "up")
                self.assertFalse(det.bots_down())

    def test_getme_401_with_stale_polls_is_down(self) -> None:
        clock = _Clock()
        ad = _FakeBotAdapter(liveness=(False, "stale"),
                             getme=(False, "token_invalid"))
        det = _detector({"telegram-bot": ad}, clock=clock)
        det.probe("telegram-bot")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertTrue(det.is_down("telegram-bot"))
        self.assertEqual(
            det.status()["telegram-bot"]["last"]["getme_reason"],
            "token_invalid")

    def test_never_started_adapter_is_unknown_not_down(self) -> None:
        clock = _Clock()
        ad = _FakeBotAdapter(started=False)
        det = _detector({"telegram-bot": ad}, clock=clock)
        for _ in range(3):
            det.probe("telegram-bot")
            clock.advance(31.0)
        self.assertEqual(det.verdict("telegram-bot"), "unknown")
        self.assertFalse(det.bots_down())

    def test_gave_up_adapter_counts_as_failed(self) -> None:
        # A gave-up adapter fails the liveness signal; with getMe
        # failing too the round fails, and sustained failures are
        # down. (Gave-up alone, with getMe answering, is NOT down
        # — the token is alive; the local adapter is between
        # restarts.)
        clock = _Clock()
        ad = _FakeBotAdapter(gave_up=True,
                             liveness=(True, "polling"),
                             getme=(False, "unreachable"))
        det = _detector({"telegram-bot": ad}, clock=clock)
        det.probe("telegram-bot")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertTrue(det.is_down("telegram-bot"))

    def test_gave_up_adapter_with_live_token_is_not_down(self) -> None:
        clock = _Clock()
        ad = _FakeBotAdapter(gave_up=True,
                             liveness=(True, "polling"),
                             getme=(True, "getMe ok"))
        det = _detector({"telegram-bot": ad}, clock=clock)
        for _ in range(3):
            det.probe("telegram-bot")
            clock.advance(31.0)
        self.assertEqual(det.verdict("telegram-bot"), "up")
        self.assertFalse(det.bots_down())

    def test_bots_down_requires_every_bot_down(self) -> None:
        clock = _Clock()
        down = _FakeBotAdapter(liveness=(False, "stale"),
                               getme=(False, "unreachable"))
        up = _FakeBotAdapter()
        det = _detector({"telegram-bot": down,
                         "telegram-personal": up}, clock=clock)
        det.probe("telegram-bot")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertTrue(det.is_down("telegram-bot"))
        self.assertFalse(det.is_down("telegram-personal"))
        self.assertFalse(det.bots_down())

    def test_bots_down_false_when_no_bot_configured(self) -> None:
        det = _detector({})
        self.assertFalse(det.bots_down())

    def test_status_reports_verdicts(self) -> None:
        ad = _FakeBotAdapter(liveness=(False, "stale"),
                             getme=(False, "unreachable"))
        det = _detector({"telegram-bot": ad})
        det.probe("telegram-bot")
        st = det.status()["telegram-bot"]
        self.assertEqual(st["verdict"], "suspect")
        self.assertEqual(st["failures"], 1)
        self.assertEqual(st["probes_needed"], 2)
        self.assertIn("stale", st["reason"])

    def test_probe_throttled_by_interval(self) -> None:
        clock = _Clock()
        ad = _FakeBotAdapter(liveness=(False, "stale"),
                             getme=(False, "unreachable"))
        det = BotDownDetector(lambda: {"telegram-bot": ad},
                              probes=2, probe_interval_s=30.0,
                              clock=clock)
        first = det.probe("telegram-bot")
        # A second probe inside the interval returns the cached
        # round instead of re-probing: no verdict change.
        second = det.probe("telegram-bot")
        self.assertIs(first, second)
        self.assertEqual(det.verdict("telegram-bot"), "suspect")
        clock.advance(31.0)
        det.probe("telegram-bot")
        self.assertEqual(det.verdict("telegram-bot"), "down")


# ── probe_get_me on the real adapter ──────────────────────────────────

class ProbeGetMeTests(unittest.TestCase):
    def _adapter(self, tmp: str):
        from nomorals.social.chat.telegram import TelegramBotAdapter

        return TelegramBotAdapter(
            token="123456:TESTTOKEN", media_dir=tmp,
            lock_path=os.path.join(tmp, "bot.lock"),
            offset_path=os.path.join(tmp, "offset.json"))

    def test_ok(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ad = self._adapter(tmp)
            ad._api = lambda method, **kw: {  # type: ignore[method-assign]
                "id": 8133295902, "username": "Nomorals_bot"}
            ok, reason = ad.probe_get_me()
            self.assertTrue(ok)
            self.assertIn("@Nomorals_bot", reason)
            self.assertIsNotNone(ad._last_getme_ok_at)
            self.assertEqual(ad._last_getme_error, "")
            self.assertIsNotNone(ad.health()["last_getme_ok_age_s"])

    def test_401_is_token_invalid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ad = self._adapter(tmp)

            def _raise(method, **kw):
                raise RuntimeError("401 Unauthorized")

            ad._api = _raise  # type: ignore[method-assign]
            ok, reason = ad.probe_get_me()
            self.assertFalse(ok)
            self.assertEqual(reason, "token_invalid")
            self.assertEqual(ad._last_getme_error, "token_invalid")

    def test_409_is_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ad = self._adapter(tmp)

            def _raise(method, **kw):
                raise RuntimeError(
                    "409 Conflict: terminated by other getUpdates")

            ad._api = _raise  # type: ignore[method-assign]
            ok, reason = ad.probe_get_me()
            self.assertFalse(ok)
            self.assertEqual(reason, "conflict_409")

    def test_timeout_is_unreachable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ad = self._adapter(tmp)

            def _raise(method, **kw):
                raise TimeoutError("timed out")

            ad._api = _raise  # type: ignore[method-assign]
            ok, reason = ad.probe_get_me()
            self.assertFalse(ok)
            self.assertEqual(reason, "unreachable")

    def test_never_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ad = self._adapter(tmp)

            def _raise(method, **kw):
                raise ValueError("weird payload shape")

            ad._api = _raise  # type: ignore[method-assign]
            ok, reason = ad.probe_get_me()
            self.assertFalse(ok)
            self.assertTrue(reason.startswith("api_error:"))


# ── path 1/2: Notifier single-sender ──────────────────────────────────

class _FakeNotifierGateway:
    """A gateway-shaped double: running bot + userbot + discord."""

    def __init__(self, *, bots_down: bool = False,
                 bot_first: bool = True) -> None:
        self.sent: list[tuple[str, str]] = []
        self.adapters: dict[str, Any] = {}
        self._bots_down = bots_down
        self.bot_first = bot_first
        self.userbot_fallback = True
        self.bot_down = SimpleNamespace(
            bots_down=lambda: self._bots_down)
        self.owner_sender_ids = (OWNER_TG_ID,)

    def status(self) -> dict[str, Any]:
        return {
            "telegram-bot": {"running_in_session": True},
            "telegram": {"running_in_session": True},
            "discord": {"running_in_session": True},
        }

    def send(self, platform: str, chat: Any, text: str,
             **kwargs: Any) -> SimpleNamespace:
        self.sent.append((platform, str(getattr(chat, "chat_id", ""))))
        return SimpleNamespace(ok=True, error="",
                               message_id=f"m{len(self.sent)}")


def _notifier_context(home: str):
    settings = load_settings(overrides={
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.owner_chats": OWNER_TG_ID,
        "partner.owner_sender_ids": OWNER_TG_ID,
    })
    return build_context(settings, with_executor=False,
                         with_tools=False)


class NotifierSingleSenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-dup-sends-")
        self.context = _notifier_context(self.tmp.name)

    def tearDown(self) -> None:
        with contextlib.suppress(Exception):
            self.context.close()
        self.tmp.cleanup()

    def _deliver(self, gateway: _FakeNotifierGateway, **kw):
        notifier = Notifier(self.context, gateway=gateway)
        return notifier._deliver("ops", "test alert", "body text", **kw)

    def test_bot_only_one_telegram_send(self) -> None:
        # Wave-17 exactly-once law on top of single-sender: ONE
        # surface delivers (the bot), every other resolved surface
        # — userbot AND discord — stands down already-delivered.
        gw = _FakeNotifierGateway()
        outcome = self._deliver(gw)
        tg = [p for p, _ in gw.sent if p.startswith("telegram")]
        self.assertEqual(tg, ["telegram-bot"])
        self.assertEqual([p for p, _ in gw.sent], ["telegram-bot"])
        stood_down = [a for a in outcome.attempts
                      if a["platform"] == "telegram"]
        self.assertEqual(len(stood_down), 1)
        self.assertEqual(stood_down[0]["state"], "skipped")
        self.assertIn("stood down", stood_down[0]["error"])
        self.assertIn("telegram-bot owns this chat",
                      stood_down[0]["error"])
        discord = [a for a in outcome.attempts
                   if a["platform"] == "discord"]
        self.assertEqual(len(discord), 1)
        self.assertEqual(discord[0]["state"], "skipped")
        self.assertIn("already-delivered", discord[0]["error"])

    def test_userbot_fallback_when_bots_proven_down(self) -> None:
        gw = _FakeNotifierGateway(bots_down=True)
        # Telegram family only, so the election is bot-vs-userbot:
        # proven-down bots hand the one send to the userbot.
        self._deliver(gw, channels=["telegram"])
        tg = [p for p, _ in gw.sent if p.startswith("telegram")]
        self.assertEqual(tg, ["telegram"])

    def test_redelivery_no_fanout(self) -> None:
        gw = _FakeNotifierGateway()
        notifier = Notifier(self.context, gateway=gw)
        first = notifier._deliver("schedule", "✅ scheduled: nightly",
                                  "job done")
        self.assertEqual(first.delivered, 1)
        # Identical redelivery is the same event: exactly-once
        # suppresses it — no second copy on any surface.
        again = notifier._deliver("schedule", "✅ scheduled: nightly",
                                  "job done")
        self.assertEqual(again.delivered, 0)
        self.assertTrue(again.suppressed_already_delivered)
        # A distinct report is a distinct event and sends once.
        distinct = notifier._deliver("schedule", "✅ scheduled: nightly",
                                     "job done again, new run")
        self.assertEqual(distinct.delivered, 1)
        tg = [p for p, _ in gw.sent if p.startswith("telegram")]
        self.assertEqual(tg, ["telegram-bot", "telegram-bot"])

    def test_bot_first_off_still_exactly_once(self) -> None:
        # bot_first off removes the collapse, not the exactly-once
        # election: still one send total, the other Telegram
        # surface already-delivered (not bot-first stood down).
        gw = _FakeNotifierGateway(bot_first=False)
        outcome = self._deliver(gw)
        self.assertEqual(len(gw.sent), 1)
        self.assertIn(gw.sent[0][0], ("telegram", "telegram-bot"))
        tg_attempts = [a for a in outcome.attempts
                       if a["platform"].startswith("telegram")]
        self.assertEqual(
            sorted(a["state"] for a in tg_attempts),
            ["sent", "skipped"])
        skipped = [a for a in tg_attempts if a["state"] == "skipped"]
        self.assertIn("already-delivered", skipped[0]["error"])


# ── path 3: owner-reply ledger family collapse ────────────────────────

class OwnerReplyLedgerFamilyTests(unittest.TestCase):
    def test_userbot_reply_suppresses_bot_copy(self) -> None:
        ledger = OwnerReplyLedger()
        ledger.record_owner_reply(TG_GROUP_KEY_USER, reply_to="77")
        self.assertEqual(
            ledger.owner_answered(TG_GROUP_KEY_BOT, "77"),
            "owner-replied-target")
        self.assertEqual(
            ledger.owner_answered(TG_GROUP_KEY_BOT),
            "owner-replied-recent")

    def test_bot_reply_suppresses_userbot_copy(self) -> None:
        ledger = OwnerReplyLedger()
        ledger.record_owner_reply(TG_GROUP_KEY_BOT, reply_to="78")
        self.assertEqual(
            ledger.owner_answered(TG_GROUP_KEY_USER, "78"),
            "owner-replied-target")

    def test_other_rooms_unaffected(self) -> None:
        ledger = OwnerReplyLedger()
        ledger.record_owner_reply(TG_GROUP_KEY_USER, reply_to="77")
        self.assertEqual(
            ledger.owner_answered("telegram-bot:-1009999999999", "77"),
            "")

    def test_non_telegram_keys_untouched(self) -> None:
        ledger = OwnerReplyLedger()
        ledger.record_owner_reply("whatsapp:123@g.us", reply_to="1")
        self.assertEqual(
            ledger.owner_answered("whatsapp:123@g.us", "1"),
            "owner-replied-target")
        self.assertEqual(ledger.owner_answered("discord:123", "1"), "")


# ── path 5: broadcast dedupe ──────────────────────────────────────────

class _FakeSurface:
    def __init__(self, keys: list[str]) -> None:
        self.store = SimpleNamespace(
            data={k: {"title": k} for k in keys})

    def system_output_allowed(self, key: str) -> bool:
        return True

    def is_channel(self, key: str) -> bool:
        return False

    def channel_title(self, key: str) -> str:
        return key


class BroadcastDedupeTests(unittest.TestCase):
    def test_same_room_two_telegram_keys_sent_once(self) -> None:
        surface = _FakeSurface([TG_GROUP_KEY_BOT, TG_GROUP_KEY_USER,
                                "telegram-bot:-100555"])
        out = broadcast_targets(surface)
        keys = sorted(r["key"] for r in out["groups"])
        self.assertEqual(keys, ["telegram-bot:-1001234567890",
                                "telegram-bot:-100555"])

    def test_distinct_platforms_not_merged(self) -> None:
        surface = _FakeSurface(["telegram-bot:-1001234567890",
                                "whatsapp:120363123@g.us"])
        out = broadcast_targets(surface)
        self.assertEqual(len(out["groups"]), 2)


# ── gateway: detector wiring + platform trap ──────────────────────────

class _RecordingAdapter(ChatAdapter):
    def __init__(self, name: str) -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        self.sent: list[tuple[str, str]] = []

    def run(self, handler) -> None:
        pass

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: Any = None, reply_keyboard: Any = None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((str(chat.chat_id), text))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")


class GatewayBotDownTests(unittest.TestCase):
    def test_status_carries_bot_down(self) -> None:
        gw = ChatGateway({"telegram-bot": _RecordingAdapter("telegram-bot"),
                          "telegram": _RecordingAdapter("telegram")})
        st = gw.status()
        self.assertIn("_bot_down", st)
        self.assertIn("telegram-bot", st["_bot_down"])
        self.assertEqual(st["_bot_down"]["telegram-bot"]["verdict"],
                         "unknown")

    def test_send_warns_on_platform_mismatch(self) -> None:
        gw = ChatGateway({"telegram-bot": _RecordingAdapter("telegram-bot"),
                          "telegram": _RecordingAdapter("telegram")})
        with self.assertLogs("nomorals.social.chat.gateway",
                             level="WARNING") as logs:
            gw.send("telegram-bot",
                    ChatRef(platform="telegram", chat_id="123",
                            kind=ChatKind.DM),
                    "hi")
        self.assertTrue(
            any("disagrees with" in line for line in logs.output),
            logs.output)


# ── path 4/6: arbitration stand-down lifts when bots proven down ─────

class _TgBotAdapter(_RecordingAdapter):
    """Bot API surface with scripted liveness for the detector."""

    def __init__(self) -> None:
        super().__init__("telegram-bot")
        self._bot_id = BOT_TG_ID
        self._bot_username = "Nomorals_bot"
        # The detector's never-started check reads these: a live
        # adapter has a thread and a started_at stamp.
        self._thread = object()
        self.stats = {"started_at": time.time()}
        self.live = True

    def liveness(self) -> tuple[bool, str]:
        return ((True, "polling") if self.live
                else (False, "last successful poll 999s ago"))

    def probe_get_me(self) -> tuple[bool, str]:
        return ((True, "getMe ok") if self.live
                else (False, "unreachable"))


class _TgUserAdapter(_RecordingAdapter):
    def __init__(self) -> None:
        super().__init__("telegram")
        self._me_id = OWNER_TG_ID
        self._me_username = "Peacethefirst"


def _arb_context(home: str):
    settings = load_settings(overrides={
        "home": home,
        "partner.platforms": "local",
        "chat.local_enabled": "true",
        "partner.enabled": "false",
    })
    context = build_context(settings, with_executor=False,
                            with_tools=False)
    ws = Path(context.settings.workspace_dir)
    for marker in ("pulse_last_run.json",
                   "pulse_last_run_afternoon.json",
                   "pulse_last_run_evening.json",
                   "pulse_last_run_midnight.json"):
        (ws / marker).write_text("{}", encoding="utf-8")
    return context


class ArbitrationBotDownTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="nm-dup-arb-")
        self.context = _arb_context(self.tmp.name)
        self.bot_adapter = _TgBotAdapter()
        self.user_adapter = _TgUserAdapter()
        # One gateway holding BOTH adapters: the live shape, and
        # the shape the down-detector reads.
        self.gateway = ChatGateway(
            {"telegram-bot": self.bot_adapter,
             "telegram": self.user_adapter},
            db=self.context.db, bot_down_probes=1,
            bot_down_probe_interval_s=0.0)
        self.runtime = PartnerRuntime(self.context, gateway=self.gateway)
        self.runtime._group_surface().note_bot_admin(
            TG_GROUP_KEY_USER, True, bot_jid=BOT_TG_ID)
        state = self.runtime._group_surface().claim_state(
            TG_GROUP_KEY_USER)
        assert state["bot_admin"] is True, state

    def tearDown(self) -> None:
        with contextlib.suppress(Exception):
            self.runtime.stop()
        with contextlib.suppress(Exception):
            self.context.close()
        self.tmp.cleanup()

    def _arbitrate(self, text: str = "/help") -> str:
        from nomorals.social.chat.control import parse_control

        msg = ChatMessage(
            chat=ChatRef(platform="telegram", chat_id=TG_GROUP_ID,
                         kind=ChatKind.GROUP),
            incoming=True, text=text, sender="member",
            message_id="4242", meta={"is_owner": False})
        msg.sender_id = MEMBER_TG_ID
        command = parse_control(msg.text)
        assert command is not None, msg.text
        return self.runtime._command_arbitration(msg, command)

    def test_verified_present_bot_up_userbot_stands_down(self) -> None:
        self.bot_adapter.live = True
        self.assertFalse(self.gateway.bot_down.bots_down())
        self.assertEqual(self._arbitrate(), "down")

    def test_verified_present_bot_down_userbot_does_not_stand_down(
            self) -> None:
        self.bot_adapter.live = False
        self.assertTrue(self.gateway.bot_down.bots_down())
        verdict = self._arbitrate()
        self.assertNotEqual(verdict, "down")

    def test_claim_system_send_bot_down_does_not_stand_down(
            self) -> None:
        self.bot_adapter.live = False
        self.assertTrue(self.gateway.bot_down.bots_down())
        chat = ChatRef(platform="telegram", chat_id=TG_GROUP_ID,
                       kind=ChatKind.GROUP)
        ok = self.runtime._claim_system_send(
            chat, "notice", "test notice text",
            surface=self.runtime._group_surface(),
            group_key=TG_GROUP_KEY_USER, bot_wait_s=0.0)
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
