# Why Devon stops replying / hangs after hours — diagnosis

Date: 2026-12-13. Base: origin/main `e39a7b9`. Branch: `feat/hang-fix`.
Method: three parallel read-only censuses (event loop, connectors,
scheduler/watchdog/health) + targeted verification of each claim by
reading the code and, where stated, by running a probe. Nothing here
is a guess: every root cause names the file and the mechanism.

## The short answer

There is no single hang. There are four independent ways the bot goes
silent while the process stays alive, and **nothing in the system
detects any of them**, because every liveness probe in the codebase
checks "is the thread alive?" and a wedged thread is alive.

1. **Chat-pool starvation (primary — "stops replying").** The runtime
   answers chats on a `ThreadPoolExecutor` of 2 workers (phone) / 4
   (desktop) plus 1 owner worker (`nomorals/agents/partner/runtime.py:636-653`).
   One pump per chat runs `_process` synchronously with **no deadline**.
   A stuck turn (see §1.1) permanently eats one worker. Two to four
   stuck turns exhaust the pool and *every* chat stops replying, while
   the process, the adapters and the scheduler all still look healthy.
   The OSKernel supervisor cannot see it: pumps are not services and
   its health checks are thread-alive checks.
2. **Clean-disconnect adapter death ("stops working").** `ChatAdapter._run_guarded`
   (`nomorals/social/chat/base.py:601-649`) restarts on *exception* only.
   When `run()` returns cleanly — exactly what Telethon's
   `run_until_disconnected()` does after a network drop
   (`nomorals/social/chat/telegram.py:2278`) — the adapter is marked
   stopped forever. The Telegram userbot has no reconnect loop of its
   own; the only backstop is the OSKernel, and only when it attached
   successfully at boot (best-effort).
3. **No activity-based liveness anywhere.** Adapter `health()["running"]`
   (`base.py:1153`) is thread-alive. The boot-wired watchdog
   (`partner/runtime.py:5724`) probes `Scheduler.running()`, also
   thread-alive, and its restart is a no-op while the wedged thread
   lives (`start()` returns False if the thread is alive). Error
   Intelligence is exception-driven and has no hang/stuck category, so
   a hang produces no fingerprint, no group, no spike. There is no
   `last_message_processed_at` anywhere.
4. **User-scheduler sequential tick (latent).** `nomorals/scheduler/scheduler.py`
   runs one job at a time on a single thread; sync handlers run
   directly with no timeout (`_run_guarded`, ~L2944: "sync handler:
   run directly (no timeout available)"). A hung sync job stalls the
   whole tick and `_last_tick_at`. It is reachable in production via
   the triggers engine (`nomorals/triggers/engine.py:325-330`,
   `_ensure_scheduler`). The agent scheduler is NOT affected (pool +
   300 s silence-window abandonment + ghost gate).

## 1.1 What can wedge a pump turn (verified)

- `urllib.request.urlretrieve` with **no timeout** in
  `nomorals/agents/partner/runtime_group.py:4979` and `:6656`
  (WhatsApp profile-photo fetch, on a pool worker). A stalled server
  hangs that worker indefinitely — the only genuine no-timeout network
  call found on the hot path. All other sampled HTTP goes through
  `HttpClient` (default 30 s) or `urlopen(timeout=...)`.
- `_two_tier_llm` (`runtime.py:3598`) calls `brain.chat(...)` with no
  `timeout_s` — unbounded when two-tier memory is enabled.
- The 25 s interactive reply budget (`partner/responder.py:942`) and
  the tool-loop budgets (90 s/tool, 300 s total, 120 s/model) bound
  the *reply*, but `_process_inner` also does media/STT/TTS,
  downloads, harvest and housekeeping on the same worker, unbounded.
- Timeouts that exist are abandon-not-cancel (`llm/brain.py:386`
  `_call_bounded`): the caller returns, the provider call keeps
  running on an orphaned daemon thread. That is safe for the caller
  but leaks a thread per abandonment.
- The gateway per-chat send lock (`gateway.py:1400,1469`) wraps the
  whole chunked send *including* classified retries — a stalled
  adapter send serialises all later sends to that chat.
- No deadlock pattern found, no `asyncio.Lock`, no lock held across
  an await (there is no asyncio loop in the main path at all — the
  bot is threads + pool).

## 1.2 What does NOT cause it (checked, not assumed)

- The boot hang (slow provisioning, fontpack, 63 missed firings) is a
  different failure: boot-time, not after-hours. The "63 missed
  firings" has no literal source in the repo; it matches
  `len(catch_up_on_startup())` logged at boot — jobs due during
  downtime, coalesced per policy, not 63 executions.
- The agent scheduler survives a hung job. The WhatsApp TCP + bridge
  reconnect layers are real (jittered backoff, persisted state); the
  seam gap is Python-side only (no heartbeat; a bridge that stays
  TCP-alive with a dead WA session does not trigger a reconnect).
- Resource growth is slow-leak class, not the hang: gateway
  `_chat_locks` / `_limited_reply_at` grow one entry per chat forever
  (unlike `_windows`, pruned past 1000); the incidents journal INSERTs
  a row per scheduler tick with no retention; EI breadcrumbs are
  unbounded by default (`deque(maxlen=None)`).

## The fix (this branch)
   per-chat pump state (generation, thread, message-started-at);
   a daemon watchdog that, past a configurable stall threshold
   (`NM_PUMP_STALL_S`, default 600 s, 0 = off), dumps the stuck
   thread's stack to the failure ledger + log, bumps the pump
   generation and spawns a replacement pump on a dedicated daemon
   thread, so the chat recovers while the stuck worker is abandoned.
   The same watchdog rescues pumps queued behind a starved pool.
   Generation checks keep exactly one pump draining each chat.
2. **Clean-return restart** (`social/chat/base.py`): a clean `run()`
   return is treated like a crash — backoff restart under the same
   10-quick-deaths budget — instead of a permanent stop. The
   Telegram userbot (and Discord) now survive a clean disconnect.
3. **Activity-based liveness** (`social/chat/base.py`,
   `telegram.py`, `scripts/run_chat_bot.py`): `ChatAdapter.liveness()`
   (thread alive + fresh activity where the adapter has a signal:
   last successful Bot API poll, Telethon `is_connected()`); the
   OSKernel adapter probe uses it instead of thread-alive alone.
4. **Bounded photo download** (`partner/runtime_group.py`):
   `urlretrieve` replaced by a timeout + size-capped download.
5. **User-scheduler tick-stall detection** (`scheduler/scheduler.py`):
   a watchdog thread that stack-dumps + journals a tick stuck past
   the threshold. No default wall-clock cap is imposed — the
   scheduler's stated no-cap doctrine is respected; detection makes
   the wedge visible instead of silent.
6. **Leak fixes**: gateway `_chat_locks` / `_limited_reply_at`
   pruned with the `_windows` pattern; incidents journal retention
   prune (90 days, at most once a day, opportunistic); EI
   breadcrumbs default `maxlen=200` (env override preserved,
   0 = unlimited).
7. **Bounded two-tier LLM call** (`partner/runtime.py`):
   `timeout_s=120.0` on the Muninn extraction call.

## Verification

- `tests/test_hang_fix.py`: clean-return restart + give-up budget;
  stuck-pump recovery (one chat wedged, others reply, replacement
  pump serves the wedged chat); pool-starvation rescue; bounded
  photo download against a stalling local server; tick-stall
  detection; gateway/incidents/EI bounds; adapter liveness.
- Soak: `scripts/soak_hang_fix.py` — real `PartnerRuntime` under
  synthetic traffic with an injected stuck turn; reports duration,
  replies delivered, watchdog firings, recovery. **Run 2026-12-13
  (this VM): 10 min, 120 ticks, 369 replies, 1 watchdog hit, 0
  stuck pumps at the end — PASS.** The wedged turn was released
  after 60 s and completed too.
- Boot check: `scripts/run_chat_bot.py` in isolated `NM_HOME`
  reaches "Devon: ready" — **NOT verified on this VM**: the boot
  stalls at "config loaded…" in `build_context` (slow provisioning),
  the pre-existing cold-boot hang on main that `feat/boot-hang`
  addresses on its own branch; `timeout 240`'s SIGTERM only sets
  the stop flag and does not interrupt `build_context`. The runtime
  start path itself is verified by the pump tests (real
  `PartnerRuntime.start()` → replies) and by the soak above.

## Known follow-up (not in this branch)

- **WhatsApp parked-bridge seam.** When the bridge parks its WA
  session (15 failed reconnects) it keeps the TCP socket open, so
  the Python adapter's reader stays alive and `run()` never cycles
  the connection — recovery depends on the bridge relaunching
  itself. Unlike the hangs above, this one is *visible*: the bridge
  notifies the owner when it parks. Fixing it means the adapter
  forcing a reconnect cycle on a long-dead WA session and the
  supervisor relaunching a parked bridge — bridge-lifecycle work,
  not a silent-hang fix, so it stays out of this branch.
