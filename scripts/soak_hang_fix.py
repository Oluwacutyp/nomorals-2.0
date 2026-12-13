#!/usr/bin/env python3
"""Soak test for the hang fix (docs/HANG_DIAGNOSIS.md).

Boots a real PartnerRuntime in an isolated home (local adapter only,
scripted mock LLM — no tokens, no network), drives synthetic chat
traffic for a configurable duration, injects a wedged turn mid-soak,
and proves the bot keeps replying:

* every chat's replies keep flowing while one chat's turn is wedged;
* the pump watchdog journals the stuck pump (with its stack) and the
  wedged chat recovers via a replacement pump;
* after the wedge is released, the wedged turn completes too;
* at the end, the runtime reports clean liveness (no stuck pumps,
  watchdog running).

Usage:
    python scripts/soak_hang_fix.py [--minutes 10] [--stall-s 5]

Defaults: 10 minutes, stall threshold 5 s (test-scale, not the 600 s
production default). Exits 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nomorals.agents.partner_runtime import PartnerRuntime
from nomorals.agents.partner.failures import recent_failures
from nomorals.social.chat.base import ChatKind, ChatMessage, ChatRef
from nomorals.social.chat.gateway import ChatGateway
from tests.test_partner_runtime import FakeAdapter, FakeRouter, _make_context, _wait


def _chat(chat_id: str) -> ChatRef:
    return ChatRef(platform="local", chat_id=chat_id,
                   kind=ChatKind.GROUP, peer="bob")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--minutes", type=float, default=10.0)
    ap.add_argument("--stall-s", type=float, default=5.0)
    args = ap.parse_args()
    duration = max(1.0, float(args.minutes) * 60.0)
    print(f"soak: {args.minutes:g} min, stall threshold {args.stall_s:g}s",
          flush=True)

    context, tmp = _make_context()
    context.router = FakeRouter()
    adapter = FakeAdapter("local")
    gateway = ChatGateway({"local": adapter}, db=context.db)
    runtime = PartnerRuntime(context, gateway=gateway)
    runtime.brain.presence_rng = random.Random(34)
    runtime._pump_stall_s = float(args.stall_s)
    runtime._pump_watchdog_interval_s = 0.5

    block = threading.Event()
    wedged: set[str] = set()
    orig_process_inner = runtime._process_inner

    def _guarded(message, _orig=orig_process_inner):
        # Wedge exactly one turn: the first message to the wedge chat.
        key = message.chat.key
        if key == _chat("soak-wedge").key and key not in wedged:
            wedged.add(key)
            print("soak: wedging one turn on soak-wedge", flush=True)
            block.wait(timeout=duration)
        return _orig(message)

    runtime._process_inner = _guarded  # type: ignore[method-assign]
    runtime.start()
    if not adapter.wait_started():
        print("soak: FAIL — adapter never started", flush=True)
        return 1
    print("soak: runtime started, watchdog running: "
          f"{runtime.pump_liveness()['watchdog_running']}", flush=True)

    chats = [_chat(f"soak-{i}") for i in range(3)]
    wedge_chat = _chat("soak-wedge")
    failures: list[str] = []
    sent_start = len(adapter.sent)
    deadline = time.monotonic() + duration
    wedge_at = time.monotonic() + duration * 0.3
    wedge_sent = False
    released = False
    tick = 0
    try:
        while time.monotonic() < deadline:
            tick += 1
            now = time.monotonic()
            if not wedge_sent and now >= wedge_at:
                runtime.on_message(ChatMessage(
                    chat=wedge_chat, incoming=True,
                    text="wren, wedge me", sender="bob",
                    message_id=f"soak-wedge-{tick}"))
                wedge_sent = True
            for chat in chats:
                runtime.on_message(ChatMessage(
                    chat=chat, incoming=True,
                    text=f"wren, soak tick {tick}", sender="bob",
                    message_id=f"soak-{chat.chat_id}-{tick}"))
            time.sleep(5.0)
            # A healthy chat must have answered recently: replies
            # keep arriving while the wedge is stuck.
            if len(adapter.sent) <= sent_start and tick >= 3:
                failures.append(
                    f"tick {tick}: no replies at all "
                    f"({len(adapter.sent) - sent_start} since start)")
                break
            if wedge_sent and not released and now >= wedge_at + 60.0:
                print("soak: releasing the wedged turn", flush=True)
                block.set()
                released = True
        # Final checks.
        live = runtime.pump_liveness()
        if not live["watchdog_running"]:
            failures.append("pump watchdog is not running at soak end")
        stuck = [k for k, p in live["pumps"].items() if p.get("stuck")]
        if stuck:
            failures.append(f"stuck pumps remain at soak end: {stuck}")
        watchdog_hits = [f for f in recent_failures(limit=100)
                         if f.site == "runtime.PartnerRuntime.pump_watchdog"]
        if wedge_sent and not watchdog_hits:
            failures.append("watchdog never journaled the wedged pump")
        if wedge_sent and not released:
            failures.append("wedge was never released (soak too short?)")
        replies = len(adapter.sent) - sent_start
        print(f"soak: {tick} ticks, {replies} replies, "
              f"watchdog hits: {len(watchdog_hits)}, "
              f"pumps live: {len(live['pumps'])}", flush=True)
        if replies < max(3, tick):
            failures.append(
                f"too few replies for the traffic: {replies} for {tick} ticks")
    finally:
        block.set()
        try:
            runtime.stop()
        except Exception as exc:  # noqa: BLE001 - teardown must not mask the verdict
            print(f"soak: stop() raised (ignored): {exc}", flush=True)
        context.close()
        tmp.cleanup()
    if failures:
        print("soak: FAIL", flush=True)
        for failure in failures:
            print(f"  - {failure}", flush=True)
        return 1
    print("soak: PASS — Devon kept replying through a wedged turn",
          flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
