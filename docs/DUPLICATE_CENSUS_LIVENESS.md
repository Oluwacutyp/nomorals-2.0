# Census C — Health / Liveness / Down-Detection for the Telegram Bots

Read-only census. Worktree `~/workspace/nomorals-2.0-duplicate-sends`,
branch `feat/duplicate-sends`, base `origin/main` (`f363a24`).
Scope: the two BotFather bots (`telegram-bot`, `telegram-personal`), the
Telethon userbot (`telegram`), `scripts/run_chat_bot.py`, the OSKernel, and
the partner runtime's arbitration layer. Verdicts are traced from call
paths, not from names.

Classification key: **works** (does what it claims on a traced path),
**partial** (real signal, but with a hole that matters for "really down"),
**dead-or-unwired** (exists but nothing calls it, or it cannot fire),
**genuinely absent** (no such mechanism).

---

## 1. BotFather-bot probes

### 1.1 `ChatAdapter.liveness()` — base probe — PARTIAL

`nomorals/social/chat/base.py:687` `liveness() -> tuple[bool, str]`

- Thread-alive + `_activity_ok()`; never raises (a failed probe is a
  failed check, not an exception).
- Base `_activity_ok()` (`base.py:705`) returns `(True, "adapter running")`
  — **no signal at all**. Any adapter that does not override it reports
  healthy whenever its thread is alive, including wedged.
- `health()` (`base.py:1213`) is the same thread-alive flag plus
  `restart_crashes`, `last_crash`, `gave_up`, and `stats`. It is a
  thread report, not a reachability report.

### 1.2 `TelegramBotAdapter` (gated + personal bots — one class, two configs) — PARTIAL

`nomorals/social/chat/telegram.py:6938`

| Piece | Location | What it does |
|---|---|---|
| `preflight()` | `telegram.py:7356` | One `getMe` at boot. Sets `_bot_id`, `_bot_username`, logs `connected as @…`. **Boot-only; never repeated.** |
| `run()` + single-consumer lock | `telegram.py:7363` | `SingleConsumerLock` on the lockfile (`data/telegram-bot.lock` / `data/telegram-personal.lock`, see `two_bots.py:72-84`); refuses to start if another consumer holds it, explicitly to avoid "a second poll loop would silently steal updates / hit 409 Conflict". **409 is prevented, not detected.** |
| Poll loop | `telegram.py:7425` `_run_locked` | `getUpdates` long-poll, `poll_timeout` default **30 s** (`telegram.py:6965`, constructor arg, no config knob). Success stamps `_last_poll_ok_at` (`telegram.py:7039`, `7489`). |
| Poll failure handling | `telegram.py:7464-7485` | Any `getUpdates` exception → log + back off exponentially 5 s → 300 s cap, reset on next success. **Retries forever; no failure counting, no give-up, no alert.** A revoked token, dead DNS, or a 409 from an outside process all look identical here and all loop forever. |
| Per-update isolation | `telegram.py:7490+` | One malformed update is logged and skipped; the loop survives. |
| `_api()` error handling | `telegram.py:7186-7214` | 429 → retry up to `_API_429_MAX_RETRIES = 2` (`telegram.py:7184`) honouring `retry_after` (capped 60 s + 1 s buffer). Every other error (400/403/409/401) → `ValidationError` immediately, no retry. **No 409-specific branch anywhere.** |
| `_activity_ok()` | `telegram.py:11194` | Stale when `age > max(3 × poll_timeout, 120 s)` — i.e. **≥ 120 s** with the default 30 s timeout (an empty long-poll batch still counts as success, so this fires only when no poll has completed for 2+ minutes). `None` (no poll yet) reports healthy. |
| `health()` | `telegram.py:11186` | Base dict + `bot_username` + `last_poll_ok_age_s`. |

What this probe actually checks: **"did a getUpdates call complete
successfully in the last ~2 minutes"**. It cannot distinguish "Bot API
unreachable" from "token revoked" from "another process stole the
updates (409)" — all three just stop successful polls. It also cannot
tell "bot is down" from "bot is slow/busy": a poll wedged in a socket
read past `poll_timeout + 10` (`telegram.py:7242`, the HTTP timeout)
still counts as not-completed, so a slow network and a dead bot read
the same. The one honest property: an empty poll counts as alive, so
quiet chats do not false-positive.

### 1.3 `getMe` as a health probe — GENUINELY ABSENT (as a probe)

`getMe` is called in exactly three live places, none of them periodic:

- `TelegramBotAdapter.preflight()` (`telegram.py:7357`) — boot only.
- `TelegramBotAdapter.admin_rights()` (`telegram.py:10105`) — lazy
  fallback when `_bot_id` is still `None`.
- `TelegramBotAdapter` community/admin helpers (`telegram.py:11030-11036`)
  via `_bot_self("getMe")` — on demand, for account facts.

There is **no scheduled `getMe`**, no `getMe` in any liveness path, and
no code that ever asks "does the Bot API still answer for this token"
outside a poll or an admin query. A token revoked mid-run is detected
only indirectly, as poll failures.

### 1.4 Guarded runner (crash / clean-return restart) — WORKS (with a give-up)

`nomorals/social/chat/base.py:607` `_run_guarded()`, constants at
`base.py:536-542`:

- `RESTART_INITIAL_DELAY_S = 5.0`, `RESTART_MAX_DELAY_S = 300.0`,
  `RESTART_MAX_CRASHES = 10`, `RESTART_RESET_AFTER_S = 60.0`.
- A `run()` that raises restarts with exponential backoff; a run that
  lived ≥ 60 s resets the crash counter.
- A `run()` that returns **cleanly without a stop** is treated as a
  crash ("connection lost, restarting") under the same budget
  (`base.py:640-660`) — this is the hang-fix behaviour for Telethon's
  `run_until_disconnected()` returning after a network drop.
- After 10 consecutive quick deaths/clean-returns the adapter sets
  `_gave_up = True`, stops itself, and logs loudly; it never restarts
  again until a manual start. `start()` (`base.py:578`) resets the
  counter on a manual (re)start.

This restarts a dead *thread*. It does not know *why* the thread died
and it does not probe anything external.

### 1.5 `run_chat_bot.py` supervision wiring — WORKS (as wiring)

`scripts/run_chat_bot.py`

- `_adapter_health()` (`run_chat_bot.py:331`): calls the adapter's
  `liveness()`; falls back to `health()["running"]` for adapters that
  predate `liveness()`; adapters with neither report `(True, "adapter
  has no health signal")` — a silent pass.
- `_scheduler_health()` (`run_chat_bot.py:315`): thread alive AND tick
  fresh (stale after `3 × tick_seconds`).
- `_db_health()` (`run_chat_bot.py:353`): real `SELECT 1`.
- `_attach_os_kernel()` (`run_chat_bot.py:361`): builds the ONE
  `OSKernel`, adopts the live scheduler (role `liveness`), every
  started gateway adapter (role `liveness`, `health_check =
  _adapter_health`, `on_start` = `gateway.start_one`,
  `on_stop` = `gateway.stop_one`), the LLM router (role `readiness`,
  `restartable=False`), and the DB (role `readiness`,
  `restartable=False`); unregisters the unadopted built-ins
  (`browser`, `model`, `bridge`, `queue`, `browser_service`) so a
  lookup raises instead of building a surprise service. Then
  `kernel.start()` + `kernel.supervise(heartbeat=runtime._tick_beacon)`.
  **If attach fails, the bot still runs unsupervised** — logged loudly,
  and the beacon's missing `"kernel"` section is the only trace.
- `_telegram_bot_start_message()` (`run_chat_bot.py:493`): at boot only,
  reports the *actual* preflight failure reason from
  `gateway.preflight_errors` instead of a generic "set the token".
  Boot-only; nothing re-checks later.
- The console dashboard snapshot (`_build_snapshot_provider`,
  `run_chat_bot.py:120-160`) shows per-adapter `running` /
  `received` / `sent` only — it never surfaces `liveness()` detail,
  `last_poll_ok_age_s`, or crash counts.

### 1.6 OSKernel supervisor + health monitor — WORKS (two-failure rule)

`nomorals/os/kernel.py`, `nomorals/os/health.py`

- `OSKernel.start()` (`kernel.py:123-168`): wires each service's check
  into the monitor — **liveness checks every 15 s with
  `failure_threshold=2`**, readiness every 30 s with threshold 1
  ("two consecutive failures to declare down, so one slow tick never
  triggers a restart"). `health.start_background()` then sweeps
  continuously; `health.check_all()` runs once at start.
- `HealthMonitor` (`health.py:197-246, 271-376`): a check is only *down*
  after `failure_threshold` consecutive failures; `success_threshold`
  consecutive successes clear it (flap guard); failure hooks fire on
  the transition.
- `OSKernel.supervise()` (`kernel.py:296-326`): supervisor thread, sweep
  every **10 s** (default `interval_s`), calls the heartbeat
  (`runtime._tick_beacon`, so the status beacon goes live on the
  supervisor's cadence), and restarts any newly-down liveness service
  via `services.restart()` (the service's own stop/start path).
  Restart budget: delays `(5, 15, 45, 120, 300)` s,
  `DEFAULT_MAX_RESTARTS = 5` per episode (`kernel.py:293-294`); after
  that the service **stays down, loudly journaled, until a manual
  start**. `restartable=False` services and operator-stopped services
  are watched and journaled but never restarted
  (`kernel.py:382-421`). Deaths and give-ups go to the durable failure
  ledger (`record_failure`, `_journal_death` / `_journal_gave_up`).

Net effect for a bot adapter: thread dead or poll stale > 120 s →
two failed 15 s checks (~30 s) → supervisor restart within ~10 s →
up to 5 restarts with backoff → then dead until manual intervention.
This is the **only** multi-failure ("sustained") down verdict in the
system, and its only signal is the adapter's own `liveness()`.

### 1.7 Other chat adapters — PARTIAL (thread-alive only)

`_activity_ok()` is overridden **only** in `telegram.py` (userbot at
`:2317`, bot at `:11194`). WhatsApp (`chat/whatsapp.py:6144`),
Discord (`chat/discord.py:1173`), web (`chat/web.py:280`), SMS
(`chat/sms.py:518`), local (`chat/local.py:137`) all define `health()
-> dict` but no activity signal, so their `liveness()` is exactly
`health()["running"]` — a live thread that stopped talking still
reports healthy. (The non-chat social adapters in
`nomorals/social/adapters/*.py` each define `health(account) -> bool`,
but those are posting adapters, not Telegram bots; out of scope.)

---

## 2. Userbot probes (Telethon)

### 2.1 `TelegramAdapter` (userbot) — PARTIAL

`nomorals/social/chat/telegram.py:913`

| Piece | Location | What it does |
|---|---|---|
| `preflight()` | `telegram.py:2077` | Separate probe client: `connect()` + `is_user_authorized()`; if unauthorised, interactive first-run login (phone → code → 2FA) on the main thread. A network hiccup here only warns and lets `run()` retry. |
| `run()` | `telegram.py:2122` | `client.start()`, dialog pre-fetch (200 dialogs, populates the entity cache), explicit `get_me()` (`telegram.py:2152-2154`) to learn `_me_id` (the self-chat gate depends on it), event handlers, then `await client.run_until_disconnected()` (`telegram.py:2303`), `disconnect()` in `finally`. |
| Clean-return restart | via `base.py:640` | `run_until_disconnected()` returning = connection lost → the guarded runner backoff-restarts under the same 10-crash budget. This is the hang-fix for "userbot went silently dead after a network drop". |
| `_activity_ok()` | `telegram.py:2317` | `client.is_connected()` — **a cheap synchronous check on the local client object**. `client is None` (still connecting) reports healthy. A failed probe call reports down. |

`is_connected()` is local socket state, not a Telegram round-trip:
Telethon auto-reconnects internally, and the window this catches is a
live thread whose client silently dropped *and* whose
`run_until_disconnected()` has not yet returned. There is no periodic
`get_me()` / ping / `is_user_authorized()` re-check on the userbot
while it runs. A session that is authorised-but-flood-limited, or a
client that is "connected" but receiving nothing, reads healthy.

### 2.2 `BotTokenSession` — WORKS (narrow, secondary)

`nomorals/social/chat/bot_session.py:108`

- A Telethon client logged in **as a bot** (bot token, own event loop
  + thread), used by group code (`runtime_group.py:5239-5259`) for
  bot-token operations the Bot API surface cannot do.
- `healthy()` (`bot_session.py:148`): `_ready and client is not None
  and client.is_connected()` — same local-socket signal as the userbot.
- `_ensure()` (`bot_session.py:153`): starts once; a failed start sets
  `_next_retry_at = now + _START_COOLDOWN_S` (**60 s**,
  `bot_session.py:44`) so a sick session is not retried on every
  lookup; per-minute call cap 30, call timeout 30 s.
- This is a probe for a *helper* session, not for either main sender.

---

## 3. "Bot is down" detection — the arbitration layer

This is where the system actually decides, per chat, whether the bot
can be relied on. None of it is a network probe; all of it is
*observation of the bot's behaviour in the room* plus *membership
facts*. Each entry: what it checks, how often, what it does on
failure, and whether it can tell "down" from "slow/busy/one missed
reply".

### 3.1 Bot-membership probe (`_probe_bot_claim`) — PARTIAL

`nomorals/agents/partner/runtime_group.py:738+` (`_probe_bot_claim`),
TTL `600 s` (`_BOT_CLAIM_TTL_S`, `runtime_group.py:737`)

- **What:** the bot's own member status in the room, via the adapter's
  `admin_member` (Bot API `getChatMember`) or `admin_member_mtproto`
  (userbot). Bot id from the adapter's `_bot_id`, or from the shared
  bot registry (`_bot_account_ids()`, `runtime.py:7421`, which merges
  attached adapters' ids, the companion-bot registry, the shared
  registry runtimes write at startup, and settings tokens).
- **How often:** at most once per room per **600 s**; runs on every
  surface that sees the room (bot and userbot alike).
- **On failure:** an adapter that cannot answer leaves the stamp alone
  (no verdict); a status of `left`/`kicked` stamps `bot_present =
  False` (`note_bot_presence`, `group_surface.py:1195`); `member` /
  `restricted` / admin stamps `True`.
- **Down vs slow:** **cannot distinguish at all** — this is a
  *membership* fact, not a *liveness* fact. A bot that is a member of
  the room but whose process is dead, whose token is revoked, or whose
  poll loop is wedged is stamped *present*. It answers "is the bot in
  the room", never "is the bot alive".

### 3.2 Room claim state (`claim_state`) — WORKS (as a record)

`nomorals/social/chat/group_surface.py:1041` `claim_state()`,
`_claim_facts()` at `:976`

- Tri-state `(designated, bot_admin, bot_present)` per room, merged
  across the Telegram family keys (`telegram`, `telegram-bot`,
  `telegram-personal`): True if any record verifies it, False if any
  record verifies the negative, else None. `bot_present` is the
  membership fact; `bot_admin` only the admin half. A member-but-not-
  admin bot is present and answers commands, so arbitration reads
  presence first.
- Stored in the group store's `system_claim` record (durable when a
  home store is wired; `durable_claims` is read as one more record).
  This is the closest thing to a durable per-room bot-standing record —
  but it records **standing, not liveness**, and it is only refreshed
  by the 600 s probe (§3.1) or by observation.

### 3.3 Bot-first system-send gate — PARTIAL (the only timed "down" verdict)

`nomorals/agents/partner/runtime_group.py:540`
`_system_send_prefers_bot()`, `:585` `_claim_system_send()`; constants
`_BOT_CLAIM_WAIT_S = 5.0`, `_BOT_ABSENT_COOLDOWN_S = 120.0`
(`runtime_group.py:535-538`)

- **What:** when the *owner's* surface is about to emit a system send
  (notice, ask answer, close, feed) for a group, it defers to the bot:
  only a **verified absence** (`bot_present is False`) means "the bot
  is not the sender — no yield". Any unproven standing yields.
- **How it decides, in order:** (1) verified-present + this surface
  provably does not operate the bot → stand down at once, no wait
  (gapfix192); (2) otherwise poll the shared conversational ledger for
  the bot's claim for up to **5 s**; (3) before polling, check the
  **rhythm tick marker** — `system:rhythm-tick:<key>:<bucket>` for the
  current and previous 5-minute bucket (`TICK_BUCKET_S`, from
  `group_rhythm`): a live marker held by any surface but this runtime
  means the bot's rhythm tick ran, so the bot is alive — HOLD even
  with no claim yet. Only when the marker is absent (or held by this
  runtime, whose own tick only claims it after proving the bot down)
  for both buckets may the owner claim and send.
- **On "failure" (no bot claim in 5 s):** the owner claims and sends,
  and the room is cooled down for **120 s** (`_bot_absent_until`,
  in-memory per runtime instance) so one turn pays the wait once.
- **Down vs slow:** **partial, and this is the one place the code
  explicitly worries about it.** The docstring says a 5 s wait used to
  misread "bot slow" as "bot absent" (bot processing latency can
  exceed 5 s), which is why the tick-marker check was added. The
  marker is a genuine second signal (a heartbeat-ish proof the bot's
  tick ran in the last ~10 min), but it is coarse (5-minute buckets),
  it is about the *rhythm tick*, not the *poll loop*, and a bot that
  is alive-but-not-ticking (or ticking on a different surface's key)
  still reads absent after 5 s. One missed reply does not flip it —
  the claim poll is per-send, not per-miss — but a single slow turn
  can still cost the owner surface a duplicate-free send (it sends
  itself) and a 120 s cooldown during which the bot is treated as
  absent.

### 3.4 Command arbitration (defer / stand-down / sweep failover) — PARTIAL

`nomorals/agents/partner/runtime.py:8496` (group-command gate),
`:7920` `_group_bot_verified_present()`, `:8716` `_answer_proof()`,
`:9435` `_sweep_peer_deferrals()`; `nomorals/agents/partner/peer_deferral.py`

- **Verified present → stand down, no failover.** When
  `bot_present is True` (or `bot_admin is True`), a non-bot surface
  returns `"down"` (skip silently): no deferral is armed, **no
  failover exists**. The bot owns the command. This is correct only
  while §3.1's membership stamp is fresh and the bot is actually
  alive — a dead-but-member bot makes the command vanish with no
  failover and no log of a miss.
- **Unproven → defer.** Otherwise the surface defers
  (`PeerAnswerDeferral`, `peer_deferral.py:82`, default window
  `DEFAULT_PEER_ANSWER_WINDOW_S = 20.0` s, `:64`) and watches for
  the primary's answer.
- **Sweep failover** (`_sweep_peer_deferrals`, `runtime.py:9435`,
  "failover clock (dupfix6)"): a deferred command fails over **only
  on positive evidence the primary is absent, never merely on
  unprovable absence**. A proven answer (a fresh answer claim on any
  candidate key, `_answer_proof`) stands the failover down for good;
  a live claim by another surface **re-arms to the claim's expiry**
  (the primary may still be working — the ~601 s claim-expiry re-arm
  is named in the docstring); with the shared store open and a
  reliable key, no live claim and no answer at the short window means
  the primary never claimed → fail over; with the store down, or an
  unreliable key, a blind echo deferral waits to the claim window's
  bound and then ends in an **honest failure naming the store, never
  in a second answer**.
- **Down vs slow:** the strongest discrimination in the codebase —
  it explicitly refuses to fail over on mere silence and re-arms on a
  live claim — but it is discrimination *about claims*, not about the
  bot. A bot that claimed and then died mid-turn re-arms the failover
  until the claim expires; a bot that never claims because it is dead
  fails over only after the 20 s window (group) / DM window, and only
  if the store is open and the key is reliable.

### 3.5 Pump watchdog (brain, not bot) — WORKS (for its own scope)

`nomorals/agents/partner/runtime.py:475-481, 1256, 1340-1449`

- `PUMP_STALL_S = 600.0` (env `NM_PUMP_STALL_S`; 0 disables),
  `PUMP_WATCHDOG_INTERVAL_S = 10.0` (env
  `NM_PUMP_WATCHDOG_INTERVAL_S`). One pump per chat drains that
  chat's queue; the watchdog sweeps every 10 s and, when a pump is
  stuck on one message (or queued behind a starved pool) for > 600 s,
  stack-dumps it, records the failure, bumps the generation, and
  spawns a replacement pump on a dedicated daemon thread
  (`_rescue_pump`). The old thread cannot be killed, so it is
  abandoned and exits on its next loop iteration via the generation
  check.
- `pump_liveness()` (`runtime.py:1449`) is a snapshot for status/beacon
  surfaces: `last_inbound_at`, `last_processed_at`, `stall_s`,
  `watchdog_running`, per-pump `gen` / `via` / `stuck` / `msg_age_s` /
  `queued_age_s`. It is wired into the beacon (`runtime.py:7027`).
- This proves the **brain's per-chat queue** is making progress. It
  says nothing about whether any Telegram adapter can send or receive.
  A bot whose poll loop is dead but whose pumps are idle reads
  perfectly healthy here.

### 3.6 Brain liveness — WORKS (narrow)

`nomorals/agents/partner/brain_dispatch.py:431`
`probe_brain_liveness()`, `:486` `brain_available(probe=True)`

- Reads provider health attributes (`healthy`, `available`, `is_live`,
  `up`) or methods (`is_available`, `is_healthy`, `ping`) and the
  router's cooling state. Makes **no model call**. Returns
  True / False / None (unknown — caller falls back to the name check).
  This is the LLM router's liveness, not any chat surface's.

### 3.7 Send retry — WORKS (same-sender only, no failover)

`nomorals/social/chat/send_retry.py:160` `send_with_retry()`

- Classifies a send error (terminal / transient / unknown) and retries
  the **same** `send_fn` with backoff (base 0.5 s, ×2, cap 30 s) under
  a per-platform retry budget. Terminal errors cost exactly 1 attempt.
  Never raises. **No cross-adapter failover**: a send that fails on
  the bot is retried on the bot, then reported failed — it never
  re-routes to the userbot.

### 3.8 Not down-detection (checked and excluded)

- `nomorals/social/presence_watch.py` — watches for *contacts*
  coming online/offline (presence alerts), not for Devon's own bots.
- `nomorals/social/status_radar.py` — briefs on *other people's*
  posting patterns, not bot health.
- `nomorals/social/chat/confirm_live.py` — countdown/confirmation
  prompt text helpers, not a liveness check.
- `nomorals/social/chat/design.py:755` `liveness_mark()` — a glyph
  for rendering a running/not-running surface, not a probe.
- Gateway inbound rate limiting (`chat/gateway.py`, `_HourWindow`,
  `max_per_hour = 60`) — drops inbound floods per chat; adjacent to
  the known "Devon goes silent" symptom (rate-limit drops were
  invisible until the hang-fix work), but it is a limiter, not a
  down-detector.
- `nomorals/social/chat/single_consumer.py` — the lockfile that
  *prevents* a second poll loop; it detects a competing consumer at
  **startup** and refuses, but nothing polls the lock or the offset
  file afterwards.
- `nomorals/social/chat/bot_session.py` — see §2.2.

---

## 4. Fallback / arbitration state: is there a durable "which sender is active" record?

**No. There is no durable record of which sender is currently active
per chat — no file, no table, no lock, no in-memory flag that means
"bot X is down, userbot is the active sender for chat Y".**

What exists instead, and what each one actually is:

| Record | Where | Durable? | What it means |
|---|---|---|---|
| `_bot_absent_until[chat_key]` | `runtime_group.py:665-675` (in-memory dict on the runtime) | No — process memory, 120 s | "This runtime waited 5 s for the bot's claim and saw none, so it may send itself for the next 120 s." Per-runtime, per-room, expires on its own. Not shared with the bot's runtime. |
| Conversational claim ledger rows (`system:<chat>:<what>:<sha1>`, command claims) | shared ledger via `_shared_conversation_claims()` / `_command_claims()` | Yes, while rows live | "Surface S claimed this exact send/command." TTL ~30 s (system sends) / ~600 s (command claims). A claim is a *send* lock, not a sender election. |
| `system_claim` (`bot_present` / `bot_admin`) | `group_surface.py:976-1060`, group store (+ `durable_claims` when wired) | Yes, when a home store is wired | "The bot was verified a member/admin of this room at probe time." Membership, refreshed at most every 600 s. |
| Peer deferrals | `peer_deferral.py:82`, in-memory `PeerAnswerDeferral` | No | "This surface deferred this command and is watching for the primary's answer for 20 s." |
| Bot registry (`_bot_account_ids`) | `runtime.py:7421`, shared registry runtimes write at startup | Yes (ids only) | "These numeric ids are Devon's own bots." Identity, not liveness. |
| `SingleConsumerLock` lockfiles + `.offset.json` | `data/telegram-bot.lock`, `data/telegram-personal.lock` (+ offsets) | Yes (files) | "One poll loop owns this token right now" + "updates through N were seen." Ownership, not health. |
| `two_bots.route()` / `gate_message()` | `two_bots.py:232`, `:262` | n/a (pure functions) | Static routing by platform name or bot id, and static per-bot gating (owner / restricted). **Neither takes any health input.** A dead bot is still routed to. |

Consequence: every arbitration decision is re-derived from scratch on
each message (probe stamp + claim poll + tick marker + deferral
window). Nothing remembers "the bot was down at 14:02 and the userbot
took over", so nothing can notice "the bot came back" either, and
nothing can tell the owner which sender is currently authoritative for
a room.

---

## 5. Settings / env knobs an arbitration rule would plug into

`nomorals/core/config.py` `ChatSettings` (`:931`), env map at `:2280-2292`:

| Knob | Env | Default | Notes |
|---|---|---|---|
| `chat.telegram_enabled` / `telegram_api_id` / `telegram_api_hash` / `telegram_session` / `telegram_chats` | `NM_CHAT_TELEGRAM_ENABLED`, `NM_CHAT_TELEGRAM_API_ID`, `NM_CHAT_TELEGRAM_API_HASH`, `NM_CHAT_TELEGRAM_SESSION`, `NM_CHAT_TELEGRAM_CHATS` | enabled `True` | Userbot enablement + credentials. |
| `chat.telegram_bot_enabled` / `telegram_bot_token` / `telegram_bot_chats` / `telegram_bot_partner_context` | `NM_CHAT_TELEGRAM_BOT_ENABLED`, `NM_CHAT_TELEGRAM_BOT_TOKEN`, `NM_CHAT_TELEGRAM_BOT_CHATS`, `NM_CHAT_TELEGRAM_BOT_PARTNER_CONTEXT` | enabled `True`, partner context `False` | Gated bot. |
| `chat.telegram_personal_bot_enabled` / `telegram_personal_bot_token` / `telegram_personal_bot_chats` / `telegram_personal_bot_partner_context` | `NM_CHAT_TELEGRAM_PERSONAL_BOT_ENABLED`, `NM_CHAT_TELEGRAM_PERSONAL_BOT_TOKEN`, `NM_CHAT_TELEGRAM_PERSONAL_BOT_CHATS`, `NM_CHAT_TELEGRAM_PERSONAL_BOT_PARTNER_CONTEXT` | enabled `True`, partner context `True` | Personal bot. |
| `chat.max_per_hour` | (gateway arg; `NM_CHAT_MAX_PER_HOUR` — verify in `run_chat_bot.py` wiring) | 60 | Per-chat inbound rate limit. |
| `chat.platforms` | `NM_PARTNER_PLATFORMS` | `local,telegram,telegram-bot,telegram-personal,discord,whatsapp,webhook,sms,web` | Which adapters boot at all. |

Hardcoded, **no knob** (an arbitration rule would need to add these or
read them from code constants):

- `TelegramBotAdapter.poll_timeout` — 30 s default, constructor arg
  only (`telegram.py:6965`); the liveness stale threshold derives from
  it (`max(3 × poll_timeout, 120 s)`).
- `_BOT_CLAIM_WAIT_S = 5.0`, `_BOT_ABSENT_COOLDOWN_S = 120.0`
  (`runtime_group.py:535-538`); `DEFAULT_PEER_ANSWER_WINDOW_S = 20.0`
  (`peer_deferral.py:64`); `_BOT_CLAIM_TTL_S = 600`
  (`runtime_group.py:737`).
- OSKernel supervise interval (10 s), restart delays
  `(5, 15, 45, 120, 300)`, max 5 restarts/episode
  (`kernel.py:293-298`); health-monitor liveness interval 15 s /
  threshold 2 (`kernel.py:154-155`); adapter crash budget
  10 / 60 s reset (`base.py:536-542`).
- Env-only (not in `config.py`): `NM_PUMP_STALL_S` (600),
  `NM_PUMP_WATCHDOG_INTERVAL_S` (10) (`runtime.py:479-481`).

---

## 6. Verdict: what down-detection exists today, and what is missing

### What exists today

1. **Thread + poll-activity liveness, supervised.** The Bot API bots
   report "a `getUpdates` completed in the last ~2 min"; the userbot
   reports "Telethon says connected". The OSKernel re-checks every
   15 s, needs 2 consecutive failures to call a service down, and
   restarts it (up to 5 times, then gives up loudly). The guarded
   runner independently restarts crashed or clean-returned adapters
   (up to 10 quick deaths, then gives up). This catches a dead
   *process/thread* reliably.
2. **Membership standing, probed every 10 min per room.** The runtime
   can say "the bot is (not) a member of this room" and arbitrates
   commands and system sends on that fact.
3. **Claim-observation failover.** The userbot defers to the bot, watches
   for its claim/answer for 5 s (system sends) or 20 s (commands),
   re-arms on a live claim, and fails over only on positive evidence
   of absence — never on mere silence. A rhythm tick marker (5-min
   buckets) is a second, coarse "bot was alive recently" signal for
   system sends.
4. **Brain-pump liveness.** The per-chat queue watchdog rescues stuck
   pumps after 600 s and reports pump state on the beacon.

### What is missing for an honest "really down" verdict

1. **No external reachability probe for either bot.** No periodic
   `getMe` (bot) and no periodic `get_me()` / ping (userbot). The only
   Bot API signal is "polls are completing", which conflates token
   revoked, network dead, and 409-stolen-updates into one silent
   backoff loop. A bot whose token was revoked at 14:00 looks exactly
   like a bot whose network is slow until the kernel restarts it —
   and the restart fails the same way, 5 times, then gives up.
2. **No 409 detection or recovery.** The lockfile prevents *this
   process* from double-polling, but a 409 caused by any other
   process/host is just a poll error: exponential backoff to 300 s,
   retried forever by the adapter, declared down only via the 120 s
   poll-staleness rule, and restarted into the same 409 by the kernel.
   Nothing names the cause.
3. **No multi-signal verdict.** The one place with two signals (claim
   poll + tick marker, §3.3) covers only system sends from the owner
   surface, uses 5-minute buckets, and its "down" conclusion lasts
   120 s in one process's memory. There is no verdict that combines
   poll staleness + `getMe` failure + no claim + no tick + no answer
   over a sustained window, and no verdict that distinguishes
   "slow/busy" (polls completing, claims arriving late, tick fresh)
   from "down" (polls stale, `getMe` failing, no claim, no tick).
4. **No durable sender-election state.** Nothing records which sender
   is active per chat, when it took over, or why — so failover is
   re-decided per message, a dead-but-member bot can silently swallow
   group commands with no failover (§3.4, verified-present stand-down),
   and recovery ("bot is back, userbot stands down") is unobservable.
5. **No alerting path.** A down adapter is a log line, a failure-ledger
   row, and a missing `"kernel"`/beacon section. Nothing notifies the
   owner, and the console dashboard does not even surface `liveness()`
   detail — only running/received/sent.
6. **Coverage holes in the probe itself.** Only the two Telegram
   adapters override `_activity_ok()`; every other chat adapter's
   liveness is thread-alive only. The userbot's `is_connected()` is
   local socket state, and a "connecting, no client yet" userbot
   reports healthy. `preflight()` failures are recorded only at boot
   (`gateway.preflight_errors`); a token that dies mid-run has no
   equivalent record.
