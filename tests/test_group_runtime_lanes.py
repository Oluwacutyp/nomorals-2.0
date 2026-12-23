"""Multi-group lanes: many Telegram + WhatsApp groups, fast, isolated.

Simulated locally — no platform traffic.  Proves per-group FIFO with
parallelism across groups/platforms, owner reserve jump, redelivery
dedupe, per-group fairness/backpressure, and context-scope isolation
(group A cannot enter group B, owner-private cannot enter a group,
same user in two groups keeps separate group context).
"""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from nomorals.agents.partner.group_runtime import (
    GroupBackpressure,
    GroupTurnRuntime,
    canonical_chat_key,
    context_scope,
    scoped_lines,
)


def _msg(platform, gid, n, sender="u1", kind="group"):
    if platform == "whatsapp":
        chat_id = f"{gid}@g.us"
        key = f"whatsapp:{chat_id}"
    else:
        chat_id = f"-{gid}"
        key = f"{platform}:{chat_id}"
    chat = SimpleNamespace(platform=platform, chat_id=chat_id, kind=kind,
                           thread_id="", key=key)
    return SimpleNamespace(chat=chat, sender_id=sender,
                           message_id=f"{gid}-{n}", text=f"turn {n}",
                           meta={})


def test_twenty_groups_parallel_ordered_owner_jumps_no_leak():
    records = [
        {"chat_key": "telegram:-1", "text": "TG1-SECRET"},
        {"chat_key": "whatsapp:2@g.us", "text": "WA2-SECRET"},
        {"chat_key": "telegram:-1", "text": "OWNER-PRIVATE",
         "owner_private": True},
        {"chat_key": "telegram:-3", "text": "TG3-NOTE"},
    ]
    order: dict[str, list[int]] = {}
    seen_lines: dict[str, set[str]] = {}
    lock = threading.Lock()

    def handler(message):
        scope = context_scope(message)
        lines = scoped_lines(records, scope)
        with lock:
            order.setdefault(scope["chat_key"], []).append(
                int(message.text.split()[1]))
            seen_lines.setdefault(scope["chat_key"], set()).update(lines)
        time.sleep(0.05)  # slow turn: LLM-shaped wait
        return scope["chat_key"]

    runtime = GroupTurnRuntime(workers=16)
    try:
        start = time.monotonic()
        futures = []
        for gid in range(1, 11):
            for n in range(3):
                # Same user id in every group: group context must
                # still stay per-group.
                futures.append(runtime.submit(
                    _msg("telegram-bot", gid, n, sender="same-user"),
                    handler))
                futures.append(runtime.submit(
                    _msg("whatsapp", gid, n, sender="same-user"),
                    handler))
        owner_chat = SimpleNamespace(
            platform="telegram-personal", chat_id="42", kind="dm",
            thread_id="", key="telegram-personal:42")
        owner_msg = SimpleNamespace(chat=owner_chat, sender_id="42",
                                    message_id="owner-1", text="now",
                                    meta={})
        owner_start = time.monotonic()
        owner_fut = runtime.submit(owner_msg, lambda m: "owner-done",
                                   owner=True)
        assert owner_fut.result(timeout=5) == "owner-done"
        owner_wait = time.monotonic() - owner_start
        [f.result(timeout=10) for f in futures]
        elapsed = time.monotonic() - start
    finally:
        runtime.shutdown()

    serial = 60 * 0.05
    assert elapsed < serial / 3, f"{elapsed:.2f}s vs {serial:.1f}s serial"
    assert owner_wait < 0.5, f"owner waited {owner_wait:.2f}s"
    assert len(order) == 20
    assert all(v == [0, 1, 2] for v in order.values()), order
    # Isolation: only the owning room ever saw its secret; the
    # owner-private line reached no group at all.
    for chat_key, lines in seen_lines.items():
        if chat_key != "telegram:-1":
            assert "TG1-SECRET" not in lines
        if chat_key != "whatsapp:2@g.us":
            assert "WA2-SECRET" not in lines
        assert "OWNER-PRIVATE" not in lines
    assert seen_lines["telegram:-1"] == {"TG1-SECRET"}
    assert seen_lines["whatsapp:2@g.us"] == {"WA2-SECRET"}


def test_redelivery_dedupes_and_telegram_views_are_one_room():
    calls = []
    runtime = GroupTurnRuntime(workers=4)
    try:
        def handler(message):
            calls.append(message.message_id)
            return "done"

        first = runtime.submit(_msg("telegram-bot", 7, 0), handler)
        # Same group seen via userbot, same platform message id:
        # one room, one turn.
        dupe = runtime.submit(_msg("telegram", 7, 0), handler)
        assert first.result(timeout=5) == "done"
        assert dupe.result(timeout=5) == "done"
        assert calls == ["7-0"]
        assert runtime.stats()["stats"]["deduped"] == 1
    finally:
        runtime.shutdown()
    assert canonical_chat_key(_msg("telegram-personal", 7, 0).chat) == \
        "telegram:-7"


def test_noisy_group_backpressures_itself_not_others():
    release = threading.Event()
    runtime = GroupTurnRuntime(workers=4, max_pending_per_group=3)
    try:
        def slow(message):
            release.wait(timeout=5)
            return message.chat.key

        futures = [runtime.submit(_msg("telegram-bot", 1, n), slow)
                   for n in range(3)]
        with pytest.raises(GroupBackpressure):
            runtime.submit(_msg("telegram-bot", 1, 99), slow)
        # Another group, another platform: unaffected.
        other = runtime.submit(_msg("whatsapp", 1, 0),
                               lambda m: "wa-ok")
        release.set()
        assert other.result(timeout=5) == "wa-ok"
        [f.result(timeout=5) for f in futures]
    finally:
        release.set()
        runtime.shutdown()


def test_context_scope_owner_dm_vs_public_surfaces():
    owner_dm = _msg("telegram-personal", 42, 0, kind="dm")
    owner_dm.chat.chat_id = "42"
    owner_dm.chat.key = "telegram-personal:42"
    scope = context_scope(owner_dm, is_owner_chat=True)
    assert scope["allow_owner_private"] and scope["allow_cross_chat"]
    assert not scope["restricted"]

    # Owner DM on the public bot: private audience, owner room
    # (identity + audience, 2026-12-22 — no surface veto).
    gated = _msg("telegram-bot", 42, 0, kind="dm")
    gated.chat.chat_id = "42"
    gated.chat.key = "telegram-bot:42"
    scope = context_scope(gated, is_owner_chat=True)
    assert scope["allow_owner_private"] and scope["allow_cross_chat"]
    assert not scope["restricted"]

    # A group is restricted even if flagged owner chat.
    group = _msg("whatsapp", 9, 0)
    scope = context_scope(group, is_owner_chat=True)
    assert scope["restricted"] and not scope["allow_cross_chat"]
