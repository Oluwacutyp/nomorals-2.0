"""Reproduction: concurrent users across chats/groups + owner /help mid-burst.

The incident (2026-12-19, user's box): after ~6 days offline, the
WhatsApp reconnect backlog dropped in at once; every message cost a
full brain turn; the farm saturated; an owner /help on the public bot
starved until the backlog drained. Serial by-turn processing is not
an acceptable architecture: many users across groups/channels (and
different users inside one group) must be handled concurrently, every
message fully handled — no skipping, no downgrading.

The fix (branch feat/whatsapp-starvation-fix): per-(chat, sender)
lanes, owner/cheap-command overtake, router-driven farm growth to
outstanding turns, the understand step (every inbound recorded with
its original timestamp before any turn runs), hot-burst coalescing,
the cheap deterministic command path with escalation to the brain,
the pre-send already-answered check, live-first backlog priority,
backpressure that slows intake instead of dropping, parallel tool
calls, and a presence-aware working message (status only with the
owner — `_is_owner_pump` is the boundary; the public-bot owner DM
is outside it by design).

The tests measure, not just assert: each prints a LATENCY table
(time to first signal + time to full reply) for the live command,
the backlog case, and a group discussion. Thresholds are set from
measured fixed values with headroom that still proves concurrency
against the serial bounds (burst ~34s, group ~11.4s at ~1.9s/turn).
"""
from __future__ import annotations

import json
import os
import random
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from nomorals.agents.context import build_context
from nomorals.agents.partner_runtime import PartnerBrain, PartnerRuntime
from nomorals.agents.partner.runtime import _NeedsBrain
from nomorals.core.config import load_settings
from nomorals.llm.base import LLMResponse, Message, SamplingParams
from nomorals.social.chat.base import (
    ChatAdapter,
    ChatKind,
    ChatMessage,
    ChatRef,
    MediaRef,
    SendResult,
)
from nomorals.social.chat.gateway import ChatGateway
from nomorals.workspace import Workspace
from nomorals.workspace.spawn import ConversationRouter
from tests.frozen_clock import MIDDAY_TS

# Slow fake LLM: one brain turn costs this long, like the free-tier
# provider on the user's box. A turn is ~1.9s wall (reply + memory
# distillation + intake calls), not 0.35s — thresholds are set from
# that measured cost, not from the per-call sleep.
SLOW_TURN_S = 0.35

# Process-narration phrases: a system telling on itself. Forbidden
# everywhere Devon is a person in the room (public surface, groups,
# other people's DMs). Allowed ONLY with the owner — so the scan
# applies to public/group sends, never to owner-chat sends.
TELL_PHRASES = (
    "⏳", "still working", "working on this", " on it ", "processing",
    "as an ai", "my brain", "please wait", "one moment",
)


def _find_tells(text: str) -> list[str]:
    hay = " " + text.lower() + " "
    return [p.strip() or p for p in TELL_PHRASES if p in hay]


def _assert_no_tells(case: unittest.TestCase,
                     sends: list[tuple[float, str, str, str]],
                     where: str) -> None:
    for _t, _key, text, _reply_to in sends:
        tells = _find_tells(text)
        case.assertEqual(
            tells, [], f"system-tell in {where}: {tells!r} in {text[:120]!r}")


def _latency_table(name: str, rows: list[tuple[str, float, float]]) -> None:
    print(f"LATENCY {name}:")
    for label, ttfb, full in rows:
        print(f"  {label}: ttfb={ttfb:.2f}s full={full:.2f}s")


def _dump_diagnostics(case: "ConcurrencyReproTest") -> None:
    """Router + metrics state for a failing test. Never raises."""
    try:
        router = case.runtime._conversation_router()
        print("DIAG router:", router.status() if router is not None else None)
    except Exception as exc:  # noqa: BLE001 - diagnostics never break a test
        print("DIAG router failed:", exc)
    try:
        from nomorals.workspace.spawn import spawn_metrics_summary
        print("DIAG metrics:", spawn_metrics_summary())
    except Exception as exc:  # noqa: BLE001 - diagnostics never break a test
        print("DIAG metrics failed:", exc)


class SlowRouter:
    """Fake LLM router with a slow turn, like the free-tier provider.

    Marker echo: when the prompt history contains a marker token the
    reply names it — that proves the reply's context included the
    earlier message that carried the marker (the discussion test and
    the reply-to-old test both rely on it). The distillation reply is
    checked first so a marker in history never breaks its JSON.
    """

    def __init__(self) -> None:
        self.calls: list[list[Message]] = []
        self.call_times: list[float] = []
        self.responses: list[tuple[str, str]] = []  # (prompt blob, reply)

    def chat(self, messages: list[Message], params: SamplingParams | None = None,
             **kw: Any) -> LLMResponse:
        self.calls.append(list(messages))
        self.call_times.append(time.monotonic())
        time.sleep(SLOW_TURN_S)
        text_blob = " ".join(m.content for m in messages)
        if "memory-distillation" in text_blob:
            reply = json.dumps({
                "summary": "They talked about a work win.",
                "facts": [],
                "milestone": "",
                "mood_after": "happy",
            })
        elif "blue widget" in text_blob:
            reply = ("the blue widget — yes, I remember you mentioning it "
                     "broke. Let's sort it.")
        elif "red bicycle" in text_blob:
            reply = ("the red bicycle — yes, the one still at mine. "
                     "I'll bring it round.")
        else:
            reply = "got it — noted."
        self.responses.append((text_blob, reply))
        return LLMResponse(text=reply, model="fake-7b")


class TimedAdapter(ChatAdapter):
    """Fake adapter that timestamps every send and typing signal."""

    def __init__(self, name: str = "local") -> None:
        super().__init__(media_dir="/tmp/nm-test-media")
        self.name = name
        # (t, chat_key, text, reply_to)
        self.sent: list[tuple[float, str, str, str]] = []
        # (t, chat_key, seconds) — the first signal the user sees.
        self.typing_at: list[tuple[float, str, float]] = []
        self._handler = None
        self.started_flag = False

    def run(self, handler) -> None:
        self._handler = handler
        self.started_flag = True
        while not self.stopped:
            time.sleep(0.01)

    def push(self, chat: ChatRef, text: str) -> None:
        self._deliver(self._handler, ChatMessage(chat=chat, incoming=True,
                                                  text=text, sender="you"))

    def typing(self, chat: ChatRef, seconds: float = 3.0,
               action: str = "typing") -> bool:
        self.typing_at.append((time.monotonic(), chat.key, seconds))
        return True

    def send(self, chat: ChatRef, text: str, *, reply_to: str = "",
             buttons: list[list[tuple[str, str]]] | None = None,
             parse_mode: str = "") -> SendResult:
        self.sent.append((time.monotonic(), chat.key, text, reply_to or ""))
        return SendResult(ok=True, platform=self.name,
                          message_id=f"m{len(self.sent)}")

    def wait_started(self, timeout: float = 5.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if getattr(self, "started_flag", False):
                return True
            time.sleep(0.01)
        return False


# The font pack, stocked once by warm_fontpack.py into a PERSISTENT
# home: /help renders through it, and a cold download in a fresh home
# costs ~5s — that is the download, not the queue. Every test home
# gets a copy of the stocked pack so the measured latency is the fix,
# not the network. Do NOT call ensure_font_pack here: it builds the
# full multi-GB pack with a no-timeout HTTPS fetch, and it hung two
# runs (a worker thread stuck in ssl read, main thread waiting on
# its future forever). The warmed pack (the 26 families /help needs)
# is the cache; if it is missing, skip loudly instead of hanging.
_FONT_HOME = "/home/hatch/workspace/whatsapp-starvation-fix/fontpack-home"


def setUpModule() -> None:
    lib = Path(_FONT_HOME) / "fonts" / "library.build"
    if not (lib.is_dir() and any(lib.iterdir())):
        raise unittest.SkipTest(
            "font pack not warmed — run "
            "workspace/whatsapp-starvation-fix/tmp/warm_fontpack.py first")


def tearDownModule() -> None:
    # The persistent pack is a cache shared by runs; never delete it.
    pass


def _cleanup_tmp(tmp: "tempfile.TemporaryDirectory") -> None:
    """Remove a test home, tolerating the shutdown race.

    Background threads (scheduler tick, triggers engine) can still
    be writing to the home's DB after context.close() returns — the
    product's shutdown does not wait for them. A rmtree that races
    one of those writes fails with "Directory not empty". Retry once
    after a short settle, then let the stray scratch dir stand
    rather than failing the test on a harness race.
    """
    for attempt in range(2):
        try:
            tmp.cleanup()
            return
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
    # Second attempt also failed: leave the scratch dir; it lives
    # under the workspace tmp and harms nothing.


def _make_context() -> tuple[Any, "tempfile.TemporaryDirectory"]:
    tmp = tempfile.TemporaryDirectory(prefix="nm-test-conc-")
    settings = load_settings(
        overrides={
            "home": tmp.name,
            "partner.platforms": "local",
            "chat.local_enabled": "true",
            "partner.enabled": "false",
        }
    )
    context = build_context(settings, with_executor=False, with_tools=False)
    _ws = Path(context.settings.workspace_dir)
    for _marker in ("pulse_last_run.json", "pulse_last_run_afternoon.json",
                    "pulse_last_run_evening.json",
                    "pulse_last_run_midnight.json"):
        (_ws / _marker).write_text(
            json.dumps({"ts": time.time(), "delivered_text": True}),
            encoding="utf-8")
    from nomorals.agents.morning_briefing import _today_str
    context.db.execute(
        "INSERT OR REPLACE INTO briefings (id, date, sections_json, generated_at)"
        " VALUES (?, ?, '[]', ?)",
        ("test-seed", _today_str(context), MIDDAY_TS),
    )
    return context, tmp


def _wait(predicate, timeout: float = 30.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class ConcurrencyReproTest(unittest.TestCase):
    """Backlog burst + owner /help mid-burst, discussion, backlog."""

    def setUp(self) -> None:
        self.context, self.tmp = _make_context()
        self.context.router = SlowRouter()
        # Small farm on purpose: the incident farm saturated. The fix
        # must grow it (or jump the queue) — a big farm would hide it.
        self.ws = Workspace(self.context, min_vcpus=2, max_vcpus=2,
                            autoscale=False)
        self.context.workspace = self.ws
        self.local = TimedAdapter("local")
        self.public = TimedAdapter("telegram-bot")
        # The owner's own (personal) Telegram bot: ungated, unlike the
        # public bot — the presence test's owner-chat case lives here.
        self.personal = TimedAdapter("telegram")
        self.gateway = ChatGateway(
            {"local": self.local, "telegram-bot": self.public,
             "telegram": self.personal},
            db=self.context.db)
        self.runtime = PartnerRuntime(self.context, gateway=self.gateway)
        self.brain: PartnerBrain = self.runtime.brain
        self.brain.presence_rng = random.Random(34)
        # The owner, as the public bot knows him: sender-id allowlist.
        self.runtime._owner_sender_ids = {"999"}
        # The presence gate is a separate product behaviour (Devon is
        # sometimes busy, or reads a low-stakes message and leaves
        # it) with its own tests. This file measures concurrency and
        # starvation, so the gate is bypassed here: every turn must
        # answer, or the test cannot tell a starved message from a
        # deliberately-left one.
        import nomorals.agents.partner.brain as _brain_mod
        from nomorals.partner.presence import Presence as _Presence
        self._orig_decide_presence = _brain_mod.decide_presence
        _brain_mod.decide_presence = (
            lambda *a, **k: _Presence(reply=True, reason="present"))
        self._media_file = Path(self.tmp.name) / "photo.jpg"
        self._media_file.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
        # Stocked font pack into this test's home (no cold download).
        # The render stocks into fonts/library.build, not
        # fonts/library (that is only the full-pack swap target) —
        # copy the whole fonts/ tree so the cache lands where the
        # render looks.
        if _FONT_HOME:
            src = Path(_FONT_HOME) / "fonts"
            dst = Path(self.tmp.name) / "fonts"
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
        self.runtime.start()
        self.assertTrue(self.local.wait_started())
        self.assertTrue(self.public.wait_started())
        self.assertTrue(self.personal.wait_started())
        # Warm the tool-registry first build (per-process, ~2.6s cold)
        # so the measured /help is the steady-state cost, not the
        # first-build AST walk. Then clear the record. The warm-up
        # MUST come from the owner (sender 999): the command dispatch
        # only runs for an operator, and a /help from anyone else
        # falls through to the brain turn and warms nothing.
        warm = ChatRef(platform="local", chat_id="warmup",
                       kind=ChatKind.DM, peer="owner")
        self.runtime.on_message(ChatMessage(
            chat=warm, incoming=True, text="/help",
            sender="owner", sender_id="999"))
        # The warm-up must have rendered the menu (handle_control),
        # not the brain's reply — only the menu warms the registry.
        # The runtime also delivers pulses (e.g. morning motivation)
        # on this adapter, so wait for the MENU send specifically,
        # not just the first send.
        self.assertTrue(_wait(
            lambda: any("Devon — help" in t for _, _, t, _
                        in self.local.sent),
            timeout=20.0),
            "warm-up /help never rendered the menu")
        self.local.sent.clear()
        self.public.sent.clear()
        self.personal.sent.clear()
        self.local.typing_at.clear()
        self.public.typing_at.clear()
        self.personal.typing_at.clear()

    def tearDown(self) -> None:
        os.environ.pop("NM_CHAT_COALESCE", None)
        import nomorals.agents.partner.brain as _brain_mod
        if getattr(self, "_orig_decide_presence", None) is not None:
            _brain_mod.decide_presence = self._orig_decide_presence
            self._orig_decide_presence = None
        try:
            self.runtime.stop()
        except Exception:
            pass
        try:
            self.ws.shutdown()
        except Exception:
            pass
        try:
            self.context.close()
        except Exception:
            pass
        _cleanup_tmp(self.tmp)

    def _burst(self):
        """Send the backlog: 6 DMs x 2 + 1 group x 3 users x 2."""
        t0 = time.monotonic()
        dm_keys = []
        for i in range(6):
            chat = ChatRef(platform="local", chat_id=f"dm{i}",
                           kind=ChatKind.DM, peer=f"user{i}")
            dm_keys.append(chat.key)
            media = ([MediaRef(path=str(self._media_file), kind="image",
                               mime="image/jpeg")]
                     if i < 2 else [])
            self.runtime.on_message(ChatMessage(
                chat=chat, incoming=True, text="hey, quick question",
                sender=f"user{i}", sender_id=f"u{i}", media=media))
            self.runtime.on_message(ChatMessage(
                chat=chat, incoming=True, text="and one more thing",
                sender=f"user{i}", sender_id=f"u{i}"))
        group = ChatRef(platform="local", chat_id="grp1",
                        kind=ChatKind.GROUP, title="mountain folks")
        for user in ("alice", "bob", "carol"):
            for n in (1, 2):
                self.runtime.on_message(ChatMessage(
                    chat=group, incoming=True,
                    text=f"devon, what do you think? ({user} {n})",
                    sender=user, sender_id=f"g-{user}", mentioned=True))
        return t0, dm_keys, group.key

    def _rows(self, key: str) -> list[dict[str, Any]]:
        return self.context.db.query(
            "SELECT role, created_at FROM messages WHERE conversation_id = ?",
            (key,))

    def test_burst_plus_owner_help(self):
        # Coalescing OFF here so the counts are deterministic (one
        # reply per message); merging is proven by its own test.
        os.environ["NM_CHAT_COALESCE"] = "0"
        t0, dm_keys, group_key = self._burst()
        # Owner /help on the public bot, mid-burst.
        help_chat = ChatRef(platform="telegram-bot", chat_id="owner-dm",
                            kind=ChatKind.DM, peer="owner")
        time.sleep(0.15)
        t_help = time.monotonic()
        self.runtime.on_message(ChatMessage(
            chat=help_chat, incoming=True, text="/help",
            sender="owner", sender_id="999"))
        # /help must answer promptly — long before the backlog drains.
        self.assertTrue(
            _wait(lambda: len(self.public.sent) >= 1, timeout=10.0),
            "owner /help on the public bot never answered")
        help_latency = self.public.sent[0][0] - t_help
        self.assertLess(
            help_latency, 2.0,
            f"/help took {help_latency:.2f}s — it starved behind the backlog")
        # No system-tell anywhere on the public surface: the public
        # bot is the outside case — speed, never narration.
        _assert_no_tells(self, self.public.sent, "public-bot /help")
        # Every backlog message gets its FULL handling: a reply each.
        # (A test that passes while messages are skipped is a false pass.)
        # Count only the burst chats: the scheduler's pulses also land
        # on this adapter on their own chat key.
        burst_keys = set(dm_keys + [group_key])
        handled = _wait(
            lambda: len([s for s in self.local.sent
                         if s[1] in burst_keys]) >= 18,
            timeout=30.0)
        _dump_diagnostics(self)
        self.assertTrue(
            handled,
            f"backlog not fully handled: "
            f"{len([s for s in self.local.sent if s[1] in burst_keys])}"
            f"/18 replies")
        # Only the burst chats count for the wall: the scheduler's
        # pulses (e.g. morning motivation) also land on this adapter
        # on their own chat key and must not inflate it.
        burst_sends = [s for s in self.local.sent if s[1] in burst_keys]
        t_last = max(t for t, _, _, _ in burst_sends)
        burst_wall = t_last - t0
        self.assertLess(
            burst_wall, 6.0,
            f"whole burst took {burst_wall:.2f}s — turns ran serially")
        # The group's turns ran concurrently, not one-for-one: the
        # group's last reply lands well before its serial bound
        # (6 turns x ~1.9s = ~11.4s, serial).
        group_times = [t for t, k, _, _ in self.local.sent if k == group_key]
        self.assertEqual(len(group_times), 6,
                         "group did not answer all six messages")
        group_span = max(group_times) - t0
        group_ttfb = (min(t for t, k, _ in self.local.typing_at
                          if k == group_key) - t0
                      if any(k == group_key for _, k, _
                             in self.local.typing_at) else group_span)
        # Print the latency table BEFORE the span assertion, so a
        # failure still reports the measured numbers.
        _latency_table("burst + public-bot /help", [
            ("live /help (public bot)", help_latency, help_latency),
            ("group discussion (6 turns)", group_ttfb, group_span),
            ("whole burst (18 turns)", group_ttfb, burst_wall),
        ])
        print("GROUP-REPLIES",
              [f"{t - t0:.2f}" for t in sorted(group_times)])
        # The serial bound is ~11.4s (6 turns x ~1.9s); the measured
        # span is 3.00–3.97s across runs (the farm needs ~1s to have
        # a worker ready for the group turns, submitted last after
        # 12 DMs, and a text turn costs ~1.6s; the range moves with
        # how busy the shared cell is). 5.0s keeps a wide margin
        # under serial while proving the turns ran concurrently.
        self.assertLess(
            group_span, 5.0,
            f"group turns took {group_span:.2f}s — serialized behind each other")
        # No system-tell anywhere in the group either.
        _assert_no_tells(
            self, [s for s in self.local.sent if s[1] == group_key],
            "group replies")
        # And the DB proves full handling per chat, not just sends.
        for key in dm_keys + [group_key]:
            roles = sorted(r["role"] for r in self._rows(key))
            self.assertIn("user", roles, f"{key}: user turn not persisted")
            self.assertIn("assistant", roles,
                          f"{key}: assistant turn not persisted")
        group_ttfb = (min(t for t, k, _ in self.local.typing_at
                          if k == group_key) - t0
                      if any(k == group_key for _, k, _
                             in self.local.typing_at) else group_span)
        # (Latency table already printed above, before the assertion.)

    def test_live_discussion_builds_on_previous(self):
        """A live discussion: bob's message builds on alice's — his
        reply must reflect her message, with no stale or double
        answers, and his turn must not serialize behind hers."""
        group = ChatRef(platform="local", chat_id="grp-disc",
                        kind=ChatKind.GROUP, title="discuss")
        t0 = time.monotonic()
        self.runtime.on_message(ChatMessage(
            chat=group, incoming=True,
            text="devon, the blue widget broke again",
            sender="alice", sender_id="g-alice", mentioned=True))
        # Wait until alice's turn has STARTED (first LLM call), then
        # send bob's — his turn must run in parallel with hers.
        self.assertTrue(
            _wait(lambda: len(self.context.router.calls) >= 1, timeout=10.0),
            "alice's turn never started")
        t_bob = time.monotonic()
        self.runtime.on_message(ChatMessage(
            chat=group, incoming=True,
            text="devon, what do we do about it?",
            sender="bob", sender_id="g-bob", mentioned=True))
        self.assertTrue(
            _wait(lambda: len([s for s in self.local.sent
                               if s[1] == group.key]) >= 2, timeout=15.0),
            "discussion did not get both replies")
        replies = sorted(s for s in self.local.sent if s[1] == group.key)
        self.assertEqual(len(replies), 2,
                         "exactly one reply per message — no doubles")
        # Bob's turn saw alice's message: the LLM call whose prompt
        # holds BOTH messages answered with the marker from hers.
        bob_calls = [(blob, resp) for blob, resp in self.context.router.responses
                     if "blue widget" in blob
                     and "what do we do about it?" in blob]
        self.assertTrue(bob_calls, "bob's turn never saw alice's message")
        self.assertIn("blue widget", bob_calls[0][1],
                      "bob's reply does not reflect alice's message")
        # And the reply that lands reflects it too (a person in the
        # room answers the discussion, not the void).
        self.assertTrue(any("blue widget" in text for _, _, text, _ in replies),
                        "no reply mentions the blue widget")
        # Concurrency, not queueing: bob's turn started while alice's
        # was still running (her turn is ~1.9s wall). A call belongs to
        # bob's turn when its prompt holds his message; to alice's when
        # it holds hers but not his.
        first_calls: dict[str, float] = {}
        for msgs, t_call in zip(self.context.router.calls,
                                self.context.router.call_times):
            blob = " ".join(m.content for m in msgs)
            who = ("bob" if "what do we do about it?" in blob else
                   "alice" if "blue widget" in blob else None)
            if who is not None and who not in first_calls:
                first_calls[who] = t_call
        self.assertIn("alice", first_calls, "alice's turn never called")
        self.assertIn("bob", first_calls, "bob's turn never called")
        self.assertLess(first_calls["bob"] - first_calls["alice"], 1.5,
                        "bob's turn waited for alice's to finish")
        _assert_no_tells(self, replies, "group discussion")
        last_reply = max(t for t, _, _, _ in replies)
        first_typing = (min(t for t, k, _ in self.local.typing_at
                            if k == group.key) - t0
                        if self.local.typing_at else last_reply - t0)
        _latency_table("live group discussion", [
            ("group discussion (alice + bob)", first_typing,
             last_reply - t0),
            ("bob's reply after his message", 0.0, last_reply - t_bob),
        ])

    def test_backlog_plus_reply_to_old(self):
        """A reconnect backlog plus an owner /help mid-burst, then a
        live reply to a 2-day-old backlog message: the backlog is
        context, not a second-class pile."""
        old_ts = time.time() - 2 * 24 * 3600
        dm1 = ChatRef(platform="local", chat_id="dm-old1",
                      kind=ChatKind.DM, peer="dave")
        dm2 = ChatRef(platform="local", chat_id="dm-old2",
                      kind=ChatKind.DM, peer="erin")
        group = ChatRef(platform="local", chat_id="grp-old",
                        kind=ChatKind.GROUP, title="old group")
        t0 = time.monotonic()
        self.runtime.on_message(ChatMessage(
            chat=dm1, incoming=True, ts=old_ts, message_id="old-q1",
            text="hey, the red bicycle is still at mine",
            sender="dave", sender_id="u-dave",
            meta={"stale_replay": True}))
        self.runtime.on_message(ChatMessage(
            chat=dm2, incoming=True, ts=old_ts, message_id="old-q2",
            text="just checking in", sender="erin", sender_id="u-erin",
            meta={"stale_replay": True}))
        self.runtime.on_message(ChatMessage(
            chat=group, incoming=True, ts=old_ts, message_id="old-q3",
            text="devon, anyone seen my notes?",
            sender="frank", sender_id="g-frank", mentioned=True,
            meta={"stale_replay": True}))
        # Owner /help on the public bot, mid-burst.
        help_chat = ChatRef(platform="telegram-bot", chat_id="owner-dm",
                            kind=ChatKind.DM, peer="owner")
        time.sleep(0.15)
        t_help = time.monotonic()
        self.runtime.on_message(ChatMessage(
            chat=help_chat, incoming=True, text="/help",
            sender="owner", sender_id="999"))
        self.assertTrue(
            _wait(lambda: len(self.public.sent) >= 1, timeout=10.0),
            "owner /help on the public bot never answered")
        help_latency = self.public.sent[0][0] - t_help
        self.assertLess(
            help_latency, 2.0,
            f"/help took {help_latency:.2f}s during the backlog")
        _assert_no_tells(self, self.public.sent, "public-bot /help")
        # Every backlog message was understood and stored, with its
        # ORIGINAL timestamp — the understand step, not the turn.
        self.assertTrue(
            _wait(lambda: any(r["role"] == "user"
                              for r in self._rows(dm1.key)), timeout=10.0),
            "backlog message never stored")
        for key in (dm1.key, dm2.key, group.key):
            rows = [r for r in self._rows(key) if r["role"] == "user"]
            self.assertEqual(len(rows), 1, f"{key}: backlog row missing")
            self.assertAlmostEqual(rows[0]["created_at"], old_ts, delta=5.0,
                                   msg=f"{key}: stored ts is not the original")
        # Stale messages are HELD (the standing law): understood and
        # recorded, no reply composed for them — until a live message
        # picks the thread up.
        self.assertEqual(
            [r for r in self._rows(dm2.key) if r["role"] == "assistant"], [],
            "stale backlog message got a reply it should not have")
        self.assertEqual(
            [r for r in self._rows(group.key) if r["role"] == "assistant"], [],
            "stale group backlog message got a reply it should not have")
        # Now a live message replies to the 2-day-old question, by id.
        # Reply-to context is resolved by the ADAPTER, which puts the
        # quoted message's text in meta["reply_to_text"] (brain.py
        # reads that, never a platform id) — so the test supplies it,
        # exactly as the WhatsApp adapter would on a real reply.
        t_live = time.monotonic()
        self.runtime.on_message(ChatMessage(
            chat=dm1, incoming=True, reply_to="old-q1",
            text="did you sort that thing out?",
            sender="dave", sender_id="u-dave",
            meta={"reply_to_text":
                  "hey, the red bicycle is still at mine",
                  "reply_to_sender": "dave"}))
        self.assertTrue(
            _wait(lambda: len([s for s in self.local.sent
                               if s[1] == dm1.key]) >= 1, timeout=15.0),
            "reply to the old question never answered")
        live_reply = [s for s in self.local.sent if s[1] == dm1.key][0]
        # Diagnostic: did the brain's LLM call see the old message?
        # The fake router records every prompt blob + reply — print
        # which calls carried the marker, so a lost-context failure
        # says WHERE it was lost (prompt assembly vs generation).
        for i, (blob, reply) in enumerate(self.context.router.responses):
            print(f"ROUTER-CALL {i}: marker={'red bicycle' in blob} "
                  f"reply={reply[:100]!r}")
        self.assertIn("red bicycle", live_reply[2],
                      "reply to the 2-day-old question lost its context")
        live_rows = [r for r in self._rows(dm1.key) if r["role"] == "user"]
        self.assertEqual(len(live_rows), 2,
                         "live reply did not store alongside the old one")
        _assert_no_tells(self, [live_reply], "reply-to-old")
        live_ttfb = (min(t for t, k, _ in self.local.typing_at
                         if k == dm1.key) - t_live
                     if any(k == dm1.key for _, k, _
                            in self.local.typing_at)
                     else live_reply[0] - t_live)
        _latency_table("backlog + reply-to-old", [
            ("live /help during backlog (public bot)", help_latency,
             help_latency),
            ("reply to 2-day-old question", live_ttfb,
             live_reply[0] - t_live),
        ])

    def test_presence_status_messages(self):
        """Presence-aware: the same slow command in an owner chat may
        show a status message; on the public surface and in a group
        it must never appear — speed is the fix there, not narration."""
        # Unit level: the gate arms only for the owner, in the owner's
        # own chats. _is_owner_pump is the boundary. (The owner DM is
        # on the personal bot: "telegram" is ungated and supports text
        # edit; "local" does not support text edit, so it can never
        # arm a working message on any chat.)
        cmd = SimpleNamespace(kind="help", tail="")
        owner_dm = ChatRef(platform="telegram", chat_id="owner-dm",
                           kind=ChatKind.DM, peer="owner")
        owner_msg = ChatMessage(chat=owner_dm, incoming=True, text="/help",
                                sender="owner", sender_id="999")
        state = self.runtime._begin_command_progress(owner_msg, owner_dm.key,
                                                     cmd)
        self.assertIsNotNone(state, "owner chat did not arm progress")
        try:
            if state is not None and state.get("timer") is not None:
                state["timer"].cancel()
            if state is not None:
                state["done"].set()
        finally:
            turns = self.runtime._command_progress_turns()
            turns.pop(owner_dm.key, None)
        public_dm = ChatRef(platform="telegram-bot", chat_id="owner-dm",
                            kind=ChatKind.DM, peer="owner")
        self.assertIsNone(
            self.runtime._begin_command_progress(
                ChatMessage(chat=public_dm, incoming=True, text="/help",
                            sender="owner", sender_id="999"),
                public_dm.key, cmd),
            "public-bot owner DM armed a status message (outside case)")
        group = ChatRef(platform="local", chat_id="grp-pres",
                        kind=ChatKind.GROUP, title="room")
        self.assertIsNone(
            self.runtime._begin_command_progress(
                ChatMessage(chat=group, incoming=True, text="/help",
                            sender="owner", sender_id="999", mentioned=True),
                group.key, cmd),
            "group armed a status message (outside case)")
        other_dm = ChatRef(platform="local", chat_id="dm-other",
                           kind=ChatKind.DM, peer="someone")
        self.assertIsNone(
            self.runtime._begin_command_progress(
                ChatMessage(chat=other_dm, incoming=True, text="/help",
                            sender="someone", sender_id="u-other"),
                other_dm.key, cmd),
            "another person's DM armed a status message (outside case)")
        # End to end, with the timer at zero so a slow command shows
        # its working message immediately in the owner chat — and
        # never on the public surface or in the group.
        self.runtime._command_progress_delay_s = 0.0
        self.runtime.on_message(ChatMessage(
            chat=owner_dm, incoming=True, text="/help",
            sender="owner", sender_id="999"))
        self.runtime.on_message(ChatMessage(
            chat=public_dm, incoming=True, text="/help",
            sender="owner", sender_id="999"))
        self.runtime.on_message(ChatMessage(
            chat=group, incoming=True, text="/help",
            sender="owner", sender_id="999", mentioned=True))
        self.assertTrue(
            _wait(lambda: len([s for s in self.personal.sent
                               if s[1] == owner_dm.key]) >= 1, timeout=10.0),
            "owner-chat /help never answered")
        self.assertTrue(
            _wait(lambda: len(self.public.sent) >= 1, timeout=10.0),
            "public-bot /help never answered")
        self.assertTrue(
            _wait(lambda: len([s for s in self.local.sent
                               if s[1] == group.key]) >= 1, timeout=10.0),
            "group /help never answered")
        owner_sends = [s for s in self.personal.sent
                       if s[1] == owner_dm.key]
        self.assertTrue(any("Devon — help" in t for _, _, t, _
                            in owner_sends),
                        "owner chat never got the help menu")
        self.assertTrue(any("⏳" in t for _, _, t, _ in owner_sends),
                        "owner chat never showed its working message")
        print("PRESENCE owner-chat sends:",
              [t[:40] for _, _, t, _ in owner_sends])
        _assert_no_tells(self, self.public.sent, "public-bot /help")
        _assert_no_tells(
            self, [s for s in self.local.sent if s[1] == group.key],
            "group /help")

    def test_command_escalates_to_brain(self):
        """A command misjudged as cheap escalates: the cheap path
        raises _NeedsBrain mid-command and the brain turn answers —
        the brain is a tool commands can call, not a gate."""
        orig = self.runtime.handle_control
        called: list[str] = []

        def _raising(text, chat_key, message=None, **kw):
            called.append(text)
            if text.strip().startswith("/ping"):
                raise _NeedsBrain("needs judgment")
            return orig(text, chat_key, message=message, **kw)

        self.runtime.handle_control = _raising
        try:
            # From the owner: the dispatch only runs for an operator,
            # and a /ping from anyone else would reach the brain
            # without ever touching the cheap path (vacuous pass).
            chat = ChatRef(platform="local", chat_id="dm-esc",
                           kind=ChatKind.DM, peer="owner")
            self.runtime.on_message(ChatMessage(
                chat=chat, incoming=True, text="/ping",
                sender="owner", sender_id="999"))
            self.assertTrue(
                _wait(lambda: len([s for s in self.local.sent
                                   if s[1] == chat.key]) >= 1, timeout=15.0),
                "escalated command never answered")
            self.assertTrue(called, "the cheap path never saw the command")
            reply = [s for s in self.local.sent if s[1] == chat.key][0][2]
            self.assertEqual(reply, "got it — noted.",
                             "escalation did not reach the brain turn")
        finally:
            self.runtime.handle_control = orig

    def test_coalesce_hot_burst(self):
        """A hot burst from one sender coalesces into one turn that
        answers the discussion — every message still understood and
        recorded, the reply just addresses them as one thing."""
        chat = ChatRef(platform="local", chat_id="dm-coal",
                       kind=ChatKind.DM, peer="you")
        self.runtime.on_message(ChatMessage(
            chat=chat, incoming=True, text="first thought",
            sender="you", sender_id="u0"))
        # Wait until the first turn is RUNNING, then send two more —
        # they queue behind it and must merge into one follow-up turn.
        self.assertTrue(
            _wait(lambda: len(self.context.router.calls) >= 1, timeout=10.0),
            "first turn never started")
        self.runtime.on_message(ChatMessage(
            chat=chat, incoming=True, text="second thought",
            sender="you", sender_id="u0"))
        self.runtime.on_message(ChatMessage(
            chat=chat, incoming=True, text="third thought",
            sender="you", sender_id="u0"))
        answered = _wait(lambda: len([s for s in self.local.sent
                                      if s[1] == chat.key]) >= 2, timeout=20.0)
        _dump_diagnostics(self)
        self.assertTrue(answered, "coalesced burst never answered")
        replies = [s for s in self.local.sent if s[1] == chat.key]
        self.assertEqual(len(replies), 2,
                         "three messages must be two turns, not three")
        rows = self._rows(chat.key)
        self.assertEqual(
            len([r for r in rows if r["role"] == "user"]), 3,
            "a coalesced message was not recorded")
        self.assertEqual(
            len([r for r in rows if r["role"] == "assistant"]), 2,
            "assistant rows do not match the turns")

    def test_help_reply_identical_fast_vs_serial(self):
        """A /help answered on the concurrent path is byte-identical to
        the serial (router-off) path: the cheap command is the same
        code, only the queueing differs. From the owner: a /help from
        anyone else falls through to the brain on both paths, which
        would make the comparison vacuous."""
        chat = ChatRef(platform="local", chat_id="dm-help",
                       kind=ChatKind.DM, peer="owner")
        self.runtime.on_message(ChatMessage(
            chat=chat, incoming=True, text="/help",
            sender="owner", sender_id="999"))
        # The runtime also delivers pulses (e.g. morning motivation)
        # on this adapter — wait for the HELP reply specifically,
        # not just any send.
        self.assertTrue(_wait(
            lambda: any("Devon — help" in t for _, _, t, _
                        in self.local.sent),
            timeout=10.0))
        fast_reply = next(t for _, _, t, _ in self.local.sent
                          if "Devon — help" in t)
        _assert_no_tells(self, self.local.sent, "fast-path /help")
        self.runtime.stop()
        # Serial path: router off, the old pump drains the chat.
        os.environ["NM_VCPU_ROUTER"] = "0"
        try:
            ctx2, tmp2 = _make_context()
            ctx2.router = SlowRouter()
            if _FONT_HOME:
                src2 = Path(_FONT_HOME) / "fonts"
                dst2 = Path(tmp2.name) / "fonts"
                if src2.is_dir():
                    shutil.copytree(src2, dst2, dirs_exist_ok=True)
            local2 = TimedAdapter("local")
            gw2 = ChatGateway({"local": local2}, db=ctx2.db)
            rt2 = PartnerRuntime(ctx2, gateway=gw2)
            rt2._owner_sender_ids = {"999"}
            rt2.brain.presence_rng = random.Random(34)
            try:
                rt2.start()
                self.assertTrue(local2.wait_started())
                rt2.on_message(ChatMessage(
                    chat=chat, incoming=True, text="/help",
                    sender="owner", sender_id="999"))
                self.assertTrue(_wait(
                    lambda: any("Devon — help" in t for _, _, t, _
                                in local2.sent),
                    timeout=10.0))
                serial_reply = next(t for _, _, t, _ in local2.sent
                                    if "Devon — help" in t)
            finally:
                try:
                    rt2.stop()
                except Exception:
                    pass
                try:
                    ctx2.close()
                except Exception:
                    pass
                tmp2.cleanup()
        finally:
            os.environ.pop("NM_VCPU_ROUTER", None)
        self.assertEqual(fast_reply, serial_reply,
                         "fast-path /help differs from the serial-path /help")


class RouterLanesTest(unittest.TestCase):
    """Unit level: the router's lanes, overtake, and coalescing."""

    def setUp(self) -> None:
        self.context, self.tmp = _make_context()
        self.ws = Workspace(self.context, min_vcpus=2, max_vcpus=2,
                            autoscale=False)
        self.router = ConversationRouter(workspace=self.ws)

    def tearDown(self) -> None:
        try:
            self.router.shutdown()
        except Exception:
            pass
        try:
            self.ws.shutdown()
        except Exception:
            pass
        try:
            self.context.close()
        except Exception:
            pass
        _cleanup_tmp(self.tmp)

    def test_owner_command_overtakes_queued_turn(self):
        """In one lane, an owner command jumps a queued non-command
        turn; commands never jump commands and never preempt a
        running turn."""
        order: list[str] = []

        def _rec(name: str) -> str:
            time.sleep(0.4)
            order.append(name)
            return name

        f1 = self.router.submit_turn(
            "c1", _rec, "t1", sender="owner", kind="text")
        f2 = self.router.submit_turn(
            "c1", _rec, "t2", sender="owner", kind="text")
        f3 = self.router.submit_turn(
            "c1", _rec, "cmd", sender="owner", kind="command",
            command=True, cheap=True, owner=True, priority=10)
        for f in (f1, f2, f3):
            f.result(timeout=15.0)
        self.assertEqual(order, ["t1", "cmd", "t2"],
                         "owner command did not overtake the queued turn")

    def test_same_sender_coalesces_into_one_turn(self):
        """Consecutive non-command turns from one sender behind the
        running head merge into one batch turn."""
        batches: list[list[str]] = []

        def _fn(arg: Any) -> int:
            time.sleep(0.4)
            batches.append(arg if isinstance(arg, list) else [arg])
            return len(batches[-1])

        f1 = self.router.submit_turn(
            "c1", _fn, "m1", sender="s", kind="text", coalesce=True)
        f2 = self.router.submit_turn(
            "c1", _fn, "m2", sender="s", kind="text", coalesce=True)
        f3 = self.router.submit_turn(
            "c1", _fn, "m3", sender="s", kind="text", coalesce=True)
        for f in (f1, f2, f3):
            f.result(timeout=15.0)
        self.assertEqual(batches, [["m1"], ["m2", "m3"]],
                         "same-sender turns did not coalesce")


if __name__ == "__main__":
    unittest.main()
