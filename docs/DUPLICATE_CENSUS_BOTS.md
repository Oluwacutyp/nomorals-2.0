# Duplicate-send census — B: Telegram BOT side + outbound routing

Worktree: `~/workspace/nomorals-2.0-duplicate-sends`, branch `feat/duplicate-sends`,
base `origin/main` `f363a24`. Repo: `Oluwacutyp/nomorals-2.0`. Read-only census; no code edited.
Verdicts are from traced call paths, not from names or docstrings. All `file:line`
references are to this worktree at `f363a24`.

Scope note: "the two BotFather bots" are the gated bot (`telegram-bot`) and the
personal bot (`telegram-personal`); the third Telegram surface is the Telethon
userbot (`telegram`, the owner's own account). A "duplicate" here means the same
content reaching the same Telegram room twice under two different sender
identities (bot vs userbot-as-owner), or the same owner DM twice (bot DM +
userbot DM to the same person). The two bots can never duplicate *each other*
in one room in the normal shape — they are different bot accounts with
different chat keys — but either bot can duplicate the userbot, and the
notifier can send the same push through both bots *and* the userbot.

## 0. Headline findings

1. **There is no single outbound sender arbitrator.** `ChatGateway.send()`
   (`nomorals/social/chat/gateway.py:1563`) is the single *funnel* every
   gateway-routed send passes through, but it does not choose a sender: it
   looks up the adapter named by `chat.platform`
   (`gateway.py:421-425` `_adapter_for`, used at `gateway.py:1648` in
   `send()`), i.e. the caller already decided the platform when it built the
   `ChatRef`. Each caller picks its own adapter/platform.
2. **`two_bots.build_both()` / `two_bots.route()` / `two_bots.gate_message()`
   are dead in production.** They exist only in
   `nomorals/social/chat/two_bots.py` and `tests/test_two_bots.py` /
   `tests/test_schedincident_fixes.py`. No production caller imports them.
   Production builds the two bots individually in
   `nomorals/social/chat/__init__.py:177-231` (`build_adapter`, called by
   `build_adapters`, called by `PartnerRuntime` at
   `nomorals/agents/partner/runtime.py:758-761`), and gates inline in the
   adapter / runtime. Any fix that wires arbitration into `two_bots.py`
   alone will change nothing live.
3. **The most certain duplicate path is the Notifier fan-out
   (`nomorals/agents/notifier.py:1286` `_deliver`).** For a bare numeric
   `owner_chats` entry (the documented form — see `docs/TERMUX_ENV_TEMPLATE.txt`,
   quoted in `gateway.py:2107-2160`), `resolve_owner_targets()` returns
   *every* running Telegram-family platform — `telegram-bot`, `telegram`
   (userbot), `discord` — and `_deliver` sends the same push to **all** of
   them, with no stop-after-first-success. `DeliveryOutcome.delivered`
   (`notifier.py:200-203`) counts successes; `publish()` treats ≥1 as
   delivered. This is duplicate-by-design, not a race.
4. **Inbound replies are the best-protected path** (cross-surface command /
   reply claims with family-collapsed keys, durable shared ledger), but the
   protection is keyed on *inbound message identity*, so it does not cover
   unsolicited / scheduled / system sends at all.
5. **Group system sends have bot-first arbitration, but it is keyed on the
   platform-prefixed chat key** (`telegram:-100…` vs `telegram-bot:-100…`
   are different keys, different claim keys, different rhythm-tick markers).
   It arbitrates between two *runtimes* (owner copy vs bot copy) for one
   platform key; it does not arbitrate between the userbot and the bot
   *adapters inside one runtime* for the same numeric room, except for the
   gapfix192 verified-present stand-down (see §5).
6. **`output_router.py` is not a sender arbitrator.** It only decides the
   *shape* of a long output (chunks / reader / document) for one already-chosen
   platform; it never picks an adapter and never dedupes across adapters.

---

## 1. The two BotFather bot adapters

### 1.1 One class, two configs

`TelegramBotAdapter` — `nomorals/social/chat/telegram.py:6938`, subclass of
`ChatAdapter` (`nomorals/social/chat/base.py:784`ff). Both bots are instances
of this one class; the split is per-adapter *data*:

| | gated (`telegram-bot`) | personal (`telegram-personal`) |
|---|---|---|
| Built at | `nomorals/social/chat/__init__.py:177-200` | `nomorals/social/chat/__init__.py:202-231` |
| `adapter_name` / `self.name` | `"telegram-bot"` | `"telegram-personal"` |
| `owner_only` | `False` | `True` |
| `partner_context` | `chat.telegram_bot_partner_context` (default `False`) | `chat.telegram_personal_bot_partner_context` (default `True`) |
| Allowlist | `chat.telegram_bot_chats` | `chat.telegram_personal_bot_chats` |
| Owner recognition | — | `partner.owner_sender_ids`, `partner.owner_chats` |
| Lock / offset | `data/telegram-bot.lock` / `.offset.json` | `data/telegram-personal.lock` / `.offset.json` |
| Media dir | `data/media/telegram-bot` | `data/media/telegram-personal` |

`__init__` is `telegram.py:6957-7125`. It derives `self._bot_id` from the token
(`"<bot_id>:<secret>"`, `telegram.py:7040-7047`; overwritten by `getMe` in
`preflight()`, `telegram.py:7356-7361`), keeps a per-instance
`_seen_inbound: set[(chat_id, message_id)]` (`telegram.py:7117-7121`), a
`_last_command` / `_last_inbound_was_command` map for origin-derived buttons,
and a `_nav_edit` map for hub-screen navigation edits.

`two_bots.build_both()` (`nomorals/social/chat/two_bots.py:168-230`) would
build the same two instances from a `TwoBotConfig`
(`two_bots.py:100-166`, `from_settings` at `:119-145`) — **but it has no
production caller** (verified by repo-wide search: only `tests/test_two_bots.py:194-245`
and `tests/test_schedincident_fixes.py:592` call it). Production uses
`build_adapter()` per name instead. `TwoBotConfig.bot_ids()` /
`companion_bot_ids()` (`two_bots.py:158-166`) are likewise test-only; the live
userbot companion-id set is built inline in `__init__.py:129-153`.

### 1.2 Inbound: polling, conversion, gating

- `run(handler)` — `telegram.py:7363-7376`: takes a `SingleConsumerLock` on
  its per-bot lock path; a second poller on the same token raises
  `ConsumerAlreadyRunning` instead of double-polling. This prevents *one
  bot* answering twice; it does nothing about the userbot also seeing the
  message.
- `_run_locked()` — `telegram.py:7425-7502`: `preflight()`, durable offset
  load (`_load_offset` `:7378`, `_persist_offset` `:7397`), a startup
  stale-skip (`getUpdates offset=-1`), then a `getUpdates` long-poll loop
  (`timeout=30`) over `message, edited_message, channel_post,
  callback_query, inline_query, message_reaction, chat_join_request,
  chat_member, my_chat_member, chat_boost, business_connection,
  removed_chat_boost, pre_checkout_query`.
- `_dispatch_update()` — `telegram.py:7504-7650`: per-update isolation
  (one malformed update never kills the loop). Callback queries,
  pre-checkout, join requests, member/boost/reaction events get their own
  paths; ordinary messages go through `_convert()` and then
  `_deliver(handler, message)` (`base.py:784-792`, which just counts and
  calls the gateway handler, isolating handler errors).
- `_convert()` — `telegram.py:7782-8305`: the gating point.
  - `sender.is_bot` → dropped (`:7790-7791`, loop guard: never answer
    other bots or our echoes).
  - **Personal bot first, before the allowlist** (`:7800-7810`):
    `owner_only and not _is_owner_sender(sender_id, chat_id)` → log,
    `_deny_non_owner(chat_id)` for fresh `message` updates only, return
    `None` (never reaches the brain). `_is_owner_sender`
    (`:7651-7664`) matches `owner_sender_ids` or a
    `"<adapter>:<chat_id>"` entry in `owner_chat_keys`.
    `_deny_non_owner` (`:7666-7676`) sends `deny_text`
    (`"This is a private bot — only the owner can chat here."`) directly
    via `self._api("sendMessage", …)` — a direct adapter send, bypassing
    the gateway/outbox.
  - `chat_allow` filter (`:7811-7813`): non-allowlisted chats silently
    ignored (gated bot).
  - Group mention detection (`:7838-7870`): in non-DMs the bot only
    matters when `@<bot_username>` is mentioned — but note this only sets
    a `mentioned` flag; whether the runtime answers unmentioned group
    traffic is decided downstream, not here.
  - Origin tracking (`:7826-7833`): `_last_inbound_was_command[chat_id]`
    and `_last_command[chat_id]` — origin-derived (Retry) buttons only
    attach when the last inbound message *was* that command, so a
    scheduled push never inherits stale buttons.
  - `meta` stamped (`:7896-7900`): `partner_context`,
    `bot_role: "personal" | "gated"`, plus service markers
    (`successful_payment`, location, `reply_to_sender`,
    `reply_to_sender_chat`, joins/leaves, forum topics).
  - At-most-once: `_dispatch_update` (`:7636-7645`) skips replays via
    `_note_inbound_seen(chat_id, message_id)` (`:7126-7142`) — but this
    set is **per-adapter-instance, in-memory**; the userbot has its own
    separate set (`telegram.py:1012-1015` area, `TelegramAdapter`), so it
    cannot dedupe across surfaces. Cross-surface inbound dedup lives in
    the runtime claims (§1.4), not here.
- `send()` — `telegram.py:8957-9322`: Bot API `sendMessage` via
  `self._api(...)` (`:7186-7215`, keep-alive POST at `:7253+`). Long
  output → one `.txt` document via `LongOutput().route(text)`
  (`:8975-8985`); nav-edit consumption (hub button tap → edit tapped
  message instead of a new send, single-use, 5-min expiry); buttons →
  real inline keyboards (`_inline_markup` `:9328`); parse-mode HTML.
  `send_media` `:9784`, `send_poll` `:10547`, `send_location` `:10619`,
  `forward_post`/`copy_message` `:10712-10734`, admin verbs
  (`admin_ban` `:10134`, etc.), `post_story` `:9679` (via recorded
  business connections). **No send in this adapter checks whether the
  userbot (or the other bot) already sent the same text** — `fresh`
  (`:8961`) is accepted and ignored for dedup purposes (only WhatsApp's
  send-once guard keys on it, per `base.py:831+` docstring).
- `gate_message()` — `two_bots.py:262-286`: pure function
  (personal: non-owner → deny; gated: non-owner + restricted command →
  deny with `"that one's just for the owner."`). **No production caller**
  (only `tests/test_two_bots.py:258-274`). The live equivalents are the
  inline `_convert()` owner gate above and the runtime's restricted-command
  gate (`nomorals/agents/partner/runtime.py:3130-3145`, gated bot +
  command → restricted handling).
- `route()` — `two_bots.py:232-260`: by `bot_id` → adapter whose
  `_bot_id` matches; else by `chat.platform` (`"telegram-bot"` /
  `"telegram-personal"`); anything else (userbot `"telegram"`, unknown)
  → `None`. **No production caller** (only tests). Nothing in the live
  path routes an outbound send "by bot id".

### 1.3 How inbound reaches an adapter (gateway / hub)

- Adapters are built by `build_adapters(settings)` →
  `ChatGateway(adapters, db=…, owner_chats=…, owner_sender_ids=…,
  adapter_builder=…, session_bridge=…, durable_outbox=True)` —
  `runtime.py:758-797`. `context.extras["gateway"] = self.gateway`
  (`runtime.py:812-813`).
- `ChatGateway.start(handler)` — `gateway.py:430-458`: `preflight()` each
  adapter (failures recorded in `preflight_errors`, adapter dropped, rest
  keep running), then `adapter.start(self._on_inbound)` for each. So each
  of the three Telegram surfaces polls independently and funnels into the
  **one** `_on_inbound` (`gateway.py:715-859`).
- `gateway._on_inbound` (`gateway.py:715`): bumps stats, `register_chat`
  (upserts `chats` row keyed by `platform:chat_id`), computes `is_owner`
  (chat-key test + sender-id test + `self_chat`/`owner_command` stamps),
  total-recall ingest, identity-store registration, per-chat hourly
  rate-limit window (owner exempt; service messages exempt; others dropped
  with a once-per-hour "I'm at my message limit" notice via
  `_notify_rate_limited`, `gateway.py:688-713` — which itself sends via
  `self.send(message.chat.platform, …)`, i.e. back on the same adapter),
  OS-session attach, inbound-file artifact registration, then
  `handler(message)` = `PartnerRuntime.on_message`
  (`runtime.py:1150`), with per-chat pump queues keyed by
  `message.chat.key` (platform-prefixed, so `telegram:123` and
  `telegram-bot:123` are **different queues**).
- `hub.py` (`nomorals/social/chat/hub.py`) is **not** a routing hub — it is
  the Devon Hub tool card (proxy/BIN screens, `hub_text`,
  `hub_keyboard`, `CooldownStore`, `lookup_bin`). It has no adapter,
  gateway, or send logic; it only renders text/keyboards the adapter
  sends. Do not confuse it with `ChatGateway`.
- The runtime decides to reply in `_process_inner` and sends via
  `_send_reply` (`runtime.py:4047-…`): brain-gate / deliberation /
  scaffold guards, voice paths, typing simulation, then
  `self.gateway.send(message.chat.platform, message.chat, send_text,
  reply_to=<trigger message id>, fresh=True)` (`runtime.py:4181`) — i.e. **the reply always
  goes back on the adapter the inbound arrived on**. There is no
  re-routing to a "preferred" bot for replies. Control replies go the
  same way via `_send_control_reply` (`runtime.py:11458`).

### 1.4 What stops the userbot answering the same inbound message

This is the one place real cross-surface arbitration exists — and it is
about *inbound identity*, in the runtime, not in the adapters:

- **Command claims** — `nomorals/agents/partner/command_claims.py:1-60`
  (docstring is the incident record: one `/play` minted two jobs, one
  per surface). Key is family-collapsed
  (`telegram`/`telegram-bot`/`telegram-personal` → one family) and, for
  DMs, canonicalised on the sorted pair of both participant ids (the
  2026-11-11 fix for the bot-DM vs userbot-echo key mismatch). Ledger is
  the durable shared `claims.db`
  (`DurableCommandClaimLedger`, `open_shared_claims_db`), so it binds
  across runtime instances; consulted at `runtime.py:8598`, `:9809-9814`,
  `:11348`, `:15658`. Window 600 s (see `reply_claims.py:52-60`).
- **Reply (conversational) claims** — `nomorals/agents/partner/reply_claims.py:60-140`:
  `reply_claim_key` = `family:chat_id:message_id`, `reply_content_key` =
  `family:chat_id:sender:alt:sha1(words)` (30 s window, catches
  fresh-id redeliveries). Checked at `runtime.py:3463`, `:3766` via
  `_reply_already_claimed` (`runtime.py:7315-7345`); a second delivery is
  observed/persisted but generates no second reply. In-memory
  `ReplyClaimLedger` per runtime (docstring: "one runtime, one
  conversation pipeline"), plus `_conversation_already_claimed`
  (`runtime.py:7371`, `:2626`) on the shared ledger.
- **Userbot-side guards** (`TelegramAdapter`, `telegram.py:913`):
  `companion_bot_ids` (both bot ids, built in `__init__.py:129-153`,
  mergeable later via `note_companion_bot_ids` `:1028-1058`) feed
  `_sender_is_bot`-style checks and `_peer_is_bot_dm` (`:1060-1085`):
  a DM whose peer is one of Devon's own bots is "the primary's room —
  observe only, never generate a turn". `_peer_bot_dm` on the runtime
  (`runtime.py:8014+`) is the same rule from the other side. The bot
  adapter's own `sender.is_bot` drop (`telegram.py:7790`) is the mirror.
- **Caveats (fail-open by design):** unkeyable messages (no platform
  message id) run unclaimed (`reply_claims.py:38-45`); any ledger fault
  lets the turn proceed (`runtime.py:7336-7345`); the reply-claim window
  is 600 s / content window 30 s, so a slow redelivery past the window
  is treated as new. These are *inbound* protections only — they say
  nothing about unsolicited sends (§2–§5).

---

## 2. The outbound send path — there is no single sender decision

### 2.1 The funnel: `ChatGateway.send()` / `send_file()` / `broadcast()`

`ChatGateway.send(platform, chat, text, …)` — `gateway.py:1563-1708`:

1. `chat = ChatRef.parse(chat)` if a string; `ChatRef.key` is
   `"platform:chat_id"` (`base.py:326-369`).
2. Secret-scrub, empty-text short-circuit, dry-run short-circuit.
3. **Adapter lookup is `self._adapter_for(chat.platform)`**
   (`gateway.py:421-425`) — the `platform` *argument* is used only in
   `SendResult`/error strings and in the durable-outbox row's platform
   field. If a caller passes `platform="telegram-bot"` but a
   `ChatRef(platform="telegram")`, the **userbot sends**. (Same in
   `_send_direct` `:1365+`, `_send_durable` `:1432+`, `send_file`
   `:1709+`, `typing` `:1956+`.) No caller was found exploiting this,
   but the funnel does not enforce agreement between the two.
4. `_present_outbound` formatting (Bot-API HTML for the Telegram family),
   button normalisation, then either the durable path
   (`_send_durable`, rows first in `Outbox`, then
   `_collect_durable` drains `deliver_chat`) or the direct path
   (`_send_direct`, chunk via `_chunked`, `_send_one_chunk` with
   classified retry/backoff). Ordered per chat via `_lock_for(chat)`
   — the lock key is the platform-prefixed chat key, so ordering is
   per-(platform, chat), not per-room.
5. `send_file(platform, chat, path, …)` — `gateway.py:1709-1903`:
   same `_adapter_for(chat.platform)` lookup; media over the inline cap
   goes as a document; caption-first chunking; durable variant exists.
6. `broadcast(platform, chats, text, …)` — `gateway.py:1904-1955`:
   loops chats, `self.send(platform, chat, …)` each, paces
   (`pace_seconds`, default 1.0), aborts after `stop_on` (default 3)
   consecutive failures. No cross-platform dedup: if `chats` contains
   both `telegram:-100X` and `telegram-bot:-100X`, the same room gets
   the message twice, once per identity.

`output_router.py` (`nomorals/social/chat/output_router.py`, class
`OutputRouter:191`, `plan():~420`) is **not** part of sender selection:
it decides only the *shape* of one long output for an already-chosen
platform — `chunks` / `reader` / `reader+edition` / `document` — plus a
content-addressed store and a `routes.jsonl` journal. It is consumed via
`LiveReader` (`nomorals/social/chat/live_reader.py:53,160-175`) by
`PartnerRuntime._send_long_checked` (`runtime.py:17202-17300`) /
`_send_long_routed`, which then execute the plan through
`gateway.send` / `gateway.send_file` **on the same platform passed in**.
No `OutputRouter` code names an adapter, prefers a bot, or dedupes
across adapters. (Its only "dedup" is content-addressed storage:
identical text = same document id, `output_router.py:230-240`.)

### 2.2 Who picks the adapter? Every caller, independently

There is no `prefer_bot` / sender-policy object anywhere on the outbound
path (see §4). The platform is decided at each call site, almost always
by re-using `message.chat.platform` (inbound echo) or by a stored
platform-prefixed key, or by `resolve_owner_targets()` (notifier). The
inventory below is grouped by producer; every entry names the adapter
selection rule and the duplicate exposure. "Userbot could also send"
means: the same numeric Telegram room is reachable on `telegram` as well
as on `telegram-bot`/`telegram-personal`, and nothing in that path
prevents a second send through the other identity.

| # | Producer / call site | Adapter selection | Userbot could also send? | Status |
|---|---|---|---|---|
| 1 | **Inbound conversational reply** — `_send_reply`, `runtime.py:4047` → `gateway.send(message.chat.platform, message.chat, …, fresh=True)` | Inbound adapter (echo) | Only via a *second inbound copy* of the same message on the userbot — blocked by command/reply claims (§1.4) within window | **works** (within claim windows; fail-open past them) |
| 2 | **Control / command replies** — `_send_control_reply`, `runtime.py:11458`; `_send_long_checked`, `runtime.py:17202` → `gateway.send/send_file(platform, chat)` | Caller-supplied platform, normally the inbound chat's | Same as #1 for the turn itself; long-output reader/document routes ride the same platform | **works** |
| 3 | **Notifier pushes (all alerts/digests/job reports)** — `Notifier.publish` (`notifier.py:546`) → `_deliver` (`:1286`) → `gateway.send(target.platform, ChatRef(target.platform, target.chat_id))` per resolved target | `resolve_owner_targets(owner_chats, status, registry_lookup=platforms_for_chat_id)` — see §3 | **Yes — by design, in the same publish** (see §3) | **works** (delivers) **but duplicates** for bare IDs |
| 4 | **Scheduled messages** — `Scheduler._run_message`, `nomorals/agents/scheduler.py:5639` → `notifier.publish("message", text, force=True)` | Via #3 | Yes, same as #3; `force=True` also bypasses notifier dedupe | **works, duplicates via #3** |
| 5 | **Scheduled job success/failure reports** — `Scheduler._execute_notify`, `scheduler.py:5202, 5549-5582` → `notifier.publish("schedule", "✅/❌ scheduled: <job>", …, output_kind="scheduled")`; tick-failure alert `:1735`; blocked-dependency alert `:3150` | Via #3 | Yes, same as #3 | **works, duplicates via #3** |
| 6 | **Watchers / alerts** — `nomorals/agents/watchers.py:1324-1522` (`WatcherNotifier.publish(kind="watcher", …)`), `nomorals/agents/watcher.py:379` (redeliver on tick), price/research/mission/breach/av-sweep/captcha/legal/learn/review publishers (dozens of `Notifier.publish` call sites, e.g. `nomorals/tools/autonomy.py`, `nomorals/security/breach.py:410`, `nomorals/missions/progress.py:1055-1167`) | Via #3 (all funnel through `Notifier.publish` → `_deliver`) | Yes, same as #3 | **works, duplicates via #3** |
| 7 | **Group/channel digests** — `run_group_digest_tick_once`, `nomorals/social/chat/whatsapp_digest.py:304-386` (every 6h, `DIGEST_SPEC`, WhatsApp groups only: `platform != "whatsapp"` skipped at `:367-370`) → `notifier.publish("digest", …)` | Generation is WhatsApp-only; *delivery* is via #3 to the owner's DMs | The digest *content* is generated once per group (watermark `_digest_watermark`, `:257-271`); the *delivery* duplicates via #3 | **partial** (generation deduped, delivery not) |
| 8 | **Channel heartbeat** — `run_channel_heartbeat_once`, `nomorals/agents/channel_heartbeat.py:260-400`, job `__channel_heartbeat_tick__` every 1m (`HEARTBEAT_SPEC`) registered at `runtime.py:5885-5899` → `channel_transport(gateway, adapter, key, …)` (`:120-260`) → `gateway.send/send_file` or adapter `send_poll` / `channel_send` | Adapter = `adapters_by_platform[platform from channel key]`; per-key, single adapter | Only if the same channel is claimed under two platform keys (`telegram:…` and `telegram-bot:…`) — then two independent cycles run (see §5) | **partial** (arbitration is per-key, between runtimes) |
| 9 | **Group rhythm tick** — `run_group_rhythm_tick_once`, `nomorals/agents/group_rhythm.py:240-360`, job `__group_rhythm_tick__` every 5m (`RHYTHM_SPEC`) → `_default_sender(context)` → `gateway.send(platform, chat, …)` per group key | Adapter for the group key's platform; group evaluated only if that adapter exists | Same as #8: a room claimed under both `telegram:` and `telegram-bot:` keys gets two cycles; within one key, bot-first tick-marker arbitration applies (§5) | **partial** |
| 10 | **Group system sends (turn path)** — welcomes/goodbyes/notices via `runtime_group._send` (`nomorals/agents/partner/runtime_group.py:446-517`) → `gateway.send(chat.platform, chat, …)`; notices gated by `_claim_system_send` (`:568-…`, §5) | The inbound message's platform, or the stored group key's platform | A notice is single-per-call, but if *both* surfaces process the same event (join, etc.), each calls `_send` on its own platform — `_claim_system_send` is the only guard, and it is keyed on the platform-prefixed chat key | **partial** (guarded only where callers use `_claim_system_send`) |
| 11 | **Broadcasts** — `obroadcast`, `nomorals/social/chat/group_broadcast.py:165` → `gateway.broadcast(platform, chats, …)` grouped by platform (`:150-175`) | Per-platform group; chat keys from the surface/registry target list | **Yes**: if the target list contains the same numeric room under two Telegram platforms, `broadcast` sends twice with no cross-platform check | **partial** (depends on target list containing both keys) |
| 12 | **Direct adapter verbs (bypass gateway)** — `_group_adapter(platform)` (`runtime_group.py:1613-1617`, bare `adapters.get(platform)`) → `adapter.send_poll / send_media / admin_* / channel_send / post_story`, e.g. `runtime_group.py:5602, 21619` (`"telegram-bot"`), `:4516, 4986, 5213, 5271` (`"telegram"`), `:11782, 12040` (map `telegram-bot → telegram` for bridging), `runtime_expression.py:279-1710` (many `_group_adapter(platform)` calls), `channel_heartbeat.channel_transport` polls | Caller hard-codes or forwards a platform string | **Yes, and invisible to the gateway**: these sends skip `gateway.send`, the durable outbox, receipts, and all claims. Two call sites picking different adapters for the same room double-send with no shared record | **partial** (works per call; no cross-adapter coordination) |
| 13 | **Notifier redelivery** — `Notifier.redeliver` (`notifier.py:2715-2812`), `_due_redeliveries` (`:2318+`) → `_deliver(…)` again with stored `channels` | Same as #3, re-resolved | Yes — re-fans out to every target again; `_is_duplicate` is *not* consulted on the redelivery path | **works, re-duplicates** |
| 14 | **Rate-limit notice** — `gateway._notify_rate_limited` (`gateway.py:688-713`) → `self.send(message.chat.platform, …)` | Inbound adapter | No: it answers on the surface that was limited; a flood on the bot does not produce a userbot copy | **works** |
| 15 | **Personal-bot denial** — `_deny_non_owner` (`telegram.py:7666-7676`) → direct `self._api("sendMessage")` | Personal adapter only | No: the userbot never sees a DM *to the bot* as a message to answer (guarded by `_peer_is_bot_dm`, §1.4); the denial is one adapter, one send | **works** |
| 16 | **Outbound media / files / voice in replies** — `gateway.send_file` call sites across `runtime_media.py`, `runtime_voice.py:123-528`, `runtime_system.py:775, 2020`, `runtime_search.py`, `runtime_memory.py:338`, `runtime_expression.py:2980-3041` | Caller-supplied platform, normally inbound chat's | Same exposure as #1/#2: a file reply is single-platform per call; duplication needs a second turn/copy | **works** (same basis as #1) |

Notes on entries the task asked for explicitly:

- **Scheduled jobs**: all go through the Notifier (#4, #5) except the
  rhythm/heartbeat/digest *tick jobs* (#7–#9), which send group/channel
  content directly. There is no separate "scheduled DM" sender.
- **Alerts**: all `Notifier.publish` call sites (#6); no alert bypasses
  the Notifier except the Termux fallback (`notifier.py:1874-1906`,
  Android system notification when no chat channel is live — not a chat
  duplicate risk).
- **Digests**: WhatsApp group digest (#7) and the Notifier's own
  digest-tier holding (`notifier.py:1956-2007` `digest_pending` /
  `digest_unfolded` — a *read* surface for held alerts, not a send;
  no sender involved).
- **Channel heartbeat**: #8 above.

### 2.3 The `platform` argument vs `chat.platform` trap

`gateway.send(platform, chat, …)` looks up the adapter by
`chat.platform`, not by `platform` (`gateway.py:1650`). The same is
true of `send_file`, `broadcast` (per chat), and `typing`. A caller
that "selects telegram-bot" by passing the platform argument while
holding a `telegram:` `ChatRef` silently sends via the userbot. No
live caller was found doing this, but the funnel never validates the
pair — a future "prefer bot" fix that only changes the `platform`
argument at a call site would not change the sender.

---

## 3. The Notifier fan-out — the certain duplicate path

`Notifier.publish` (`notifier.py:546-963`) → `_deliver`
(`notifier.py:1286-1680`):

1. Target resolution — `resolve_owner_targets(raw_owner_chats, status,
   registry_lookup=gateway.platforms_for_chat_id)` (`gateway.py:2107-2226`):
   - `platform:id` entries are kept as-is (single target), *unless* the
     named platform is unknown to the gateway, in which case a
     same-family alias is chosen — `sorted(known)` family match, which
     prefers `"telegram"` (userbot) over `"telegram-bot"` over
     `"telegram-personal"` alphabetically.
   - **Bare numeric ids** (the documented owner-chats form) resolve
     *first* against the chat registry
     (`platforms_for_chat_id`, `gateway.py:638-658`: `SELECT platform …
     FROM chats WHERE chat_id = ? GROUP BY platform ORDER BY own DESC,
     la DESC` — the same numeric id is registered under *both*
     `telegram` and `telegram-bot` once both adapters have seen it, so
     the registry returns both), and *otherwise* by id shape against
     *running* platforms: `for plat in ("telegram-bot", "telegram",
     "discord")` (`gateway.py:2190-2198`) — **all three, when running**.
   - Result: one bare owner id → up to three `OwnerTarget`s
     (`telegram-bot:123`, `telegram:123`, `discord:123`), deduped only
     on exact `(platform, chat_id)` pairs (`gateway.py:2209-2218`).
2. `_deliver` loops over **all** targets (`notifier.py:1560+`) and
   `gateway.send`s to each. There is **no stop-after-first-success**,
   no "first success wins", no cross-target dedup. `DeliveryOutcome`
   (`notifier.py:185-213`) records one attempt per target;
   `delivered` counts successes; `publish()` stores `delivered=1`
   when `reached ≥ 1` (`notifier.py:919-931`). A push that lands on
   the bot *and* as the owner (userbot) *and* on Discord is recorded
   as one delivered notification.
3. `channels=[…]` filtering (`notifier.py:1540-1558`, `_wanted`) matches
   by *family* (`"telegram"` matches the `telegram`/`telegram-bot`
   family, per the `_deliver` docstring at `:1303-1308`) — so even a
   caller that passes `channels=["telegram"]` intending "the bot" gets
   both Telegram surfaces.
4. What does **not** prevent it:
   - `_is_duplicate(kind, title)` (`notifier.py:1110-1131`, window
     `DEDUPE_WINDOW_SECONDS = 600.0`, `:543`) and the Doc-15 semantic
     dedupe / alert-policy decision (`publish`, `:650-760`) dedupe
     *repeat publishes of the same alert* — they never fire inside a
     single publish, which is where the fan-out happens. `force=True`
     (scheduled messages, `scheduler.py:5639`) bypasses the legacy
     dedupe entirely; critical/recurrence pages bypass parts of it by
     design.
   - Destination validation (`notifier.py:1480-1530`,
     `is_owner_destination`) refuses *third-person* DM ids; the owner's
     own id on two platforms passes on both.
   - `proactive_allowed(chat_key)` (`notifier.py:1532-1538`) is keyed
     by platform-prefixed chat key, so `telegram:123` and
     `telegram-bot:123` are *independent* toggles — one can be off
     while the other still fires.
   - The durable outbox (`gateway._send_durable`) is per-(platform,
     chat); its idempotency is on `idempotency_key`
     (`nomorals/social/chat/outbox.py:194-263`), which
     `gateway._send_durable` never passes — so no cross-target dedup
     there either. (Within one call, `_collect_durable`
     `gateway.py:1509-1546` does return a stored verdict for an
     already-done single job instead of re-sending — that guards
     *retries of the same job*, not fan-out.)

Consequence: with the default documented config (bare owner id, both
Telegram surfaces running), **every** Notifier push — scheduled message,
job report, watcher alert, digest delivery, heartbeat dead-letter
surface (`channel_heartbeat.py:301`, `Notifier(context).publish`),
breach/av-sweep/captcha/legal/learn/review alerts — is delivered at
least twice on Telegram (once as the bot, once as the owner), plus
Discord when running. The two copies are in *different* chats from
Telegram's point of view (bot DM vs userbot DM with the same person),
so the user sees the same text twice in two conversations; in a group
context the same applies if an owner-chat id ever names a group.

---

## 4. Existing "prefer bot" / arbitration / dedup logic — search results

Searched for `duplicate|dedup|already sent|prefer|fallback|defer` across
`nomorals/social/chat/`, `nomorals/social/chat/gateway.py`,
`nomorals/social/chat/output_router.py`, `nomorals/agents/notifier.py`,
`nomorals/agents/channel_heartbeat.py`, `nomorals/agents/group_rhythm.py`.

### 4.1 What exists — and its exact scope

| Mechanism | Location | Scope (what it actually arbitrates) | Does it choose the outbound sender? |
|---|---|---|---|
| Command claims (durable, shared `claims.db`, family-collapsed keys) | `command_claims.py`; consulted `runtime.py:8598, 9809, 11348, 15658` | One *inbound command* handled by one surface | No — inbound only |
| Reply claims (in-memory + shared conversation claims, family-collapsed id + content keys) | `reply_claims.py:60-140`; `runtime.py:7315-7345, 3463, 3766, 2626` | One *inbound message* gets one conversational turn | No — inbound only |
| `_claim_system_send` / `_system_send_prefers_bot` — bot-first, 5 s defer-and-observe, gapfix192 verified-present instant stand-down | `runtime_group.py:568-…` (claim key `system:<chat.key>:<what>:sha1(text)[:16]`, 30 s window); `_BOT_CLAIM_WAIT_S = 5.0`, `_BOT_ABSENT_COOLDOWN_S = 120.0` | Group *system* sends, per platform-prefixed chat key, between two runtimes | **Yes, but only for group system sends that go through it, and only when the room's bot standing is known** (see §5) |
| Group-rhythm tick marker (bot-first) | `group_rhythm.py:60-70, 342-360` (`system:rhythm-tick:<group>:<bucket>`, `TICK_BUCKET_S = 300`, `BOT_WAIT_S = 5.0`, `BOT_ABSENT_COOLDOWN_S = 120.0`) | One rhythm tick per group key per 5-min bucket, between runtimes | Per-key only (§5) |
| Channel-heartbeat tick marker (bot-first) | `channel_heartbeat.py:1-20, 340-400` (`system:channel-heartbeat:<key>:<bucket>`, `TICK_BUCKET_S = 60`) | One heartbeat tick per channel key per 1-min bucket, between runtimes | Per-key only (§5) |
| Notifier legacy dedupe `(kind, title)` 600 s + Doc-15 semantic dedupe / alert-policy tiers (PAGE/DIGEST/LOG) | `notifier.py:543, 650-760, 792-800, 1110-1131`; `nomorals/agents/alert_policy.py` | *Repeat publishes* of the same alert | No — never fires within one publish's fan-out |
| Adapter inbound at-most-once (`_seen_inbound`, durable getUpdates offset, `SingleConsumerLock`) | `telegram.py:7126-7142, 7378-7417, 7363-7376`; userbot equivalent `telegram.py:1012-1015` | Replays of one update *to one adapter* | No — per-adapter, in-memory |
| Durable outbox idempotency (`idempotency_key`) + `_collect_durable` stored-verdict replay | `outbox.py:25-26, 194-263`; `gateway.py:1509-1546` | Re-submission of the *same outbox job* | No — gateway never passes an `idempotency_key`, and keys are per-(platform, chat) |
| Inbound-file artifact dedup (identical bytes → one row) | `gateway.py:291-292, 914-922` | Inbound *files* | No — inbound only |
| `fresh=True` (send-once guard release) | `base.py:831+` docstring; `gateway.py:1005+` (`_send_one_chunk`); `_send_reply` `runtime.py:4047+` | WhatsApp send-once guard only; Telegram adapters ignore it for dedup | No |
| `two_bots.route()` / `gate_message()` | `two_bots.py:232-286` | Nothing live (no production callers) | No (dead) |

### 4.2 What does NOT exist

- No "prefer bot" sender policy, no per-room sender election, no
  "send on exactly one Telegram surface" rule anywhere on the outbound
  path. `grep` for `prefer` in the searched files returns only
  `prefer_bot`-unrelated hits (button/keyboard fallbacks, e.g.
  `gateway.py:104` parse fallback, `adaptive_buttons.py:878`
  content-pattern fallback, `output_router` transport fallbacks).
- No cross-platform dedup key: every claim/marker/window that *does*
  exist keys on either the platform-prefixed chat key
  (`telegram:-100…` ≠ `telegram-bot:-100…`) or — for inbound claims
  only — on the family-collapsed message identity. There is no
  outbound equivalent of the family-collapsed key.
- No "already sent this text in this room" check before any
  `gateway.send` / adapter `send` / `_deny_non_owner` / direct adapter
  verb.
- `output_router.py` contains no `duplicate`/`dedup`/`prefer` logic at
  all (its only dedup-adjacent behaviour is content-addressed storage
  of routed documents).

---

## 5. The bot-first arbitration that does exist — and its hole

`_claim_system_send` (`runtime_group.py:568-…`) is the real thing, for
one class of sends:

- Claim key `system:<chat.key>:<what>:sha1(text)[:16]`, 30 s window, on
  the shared conversational ledger (`_shared_conversation_claims`,
  `runtime.py:7348+`); fails open (`True`) with no ledger or on fault.
- Bot-first: `_system_send_prefers_bot` (`runtime_group.py:~540-568`)
  — an owner surface defers up to 5 s observing the ledger for the
  bot's claim, and stands down the moment one appears; a full wait with
  no claim cools the room for 120 s. Gapfix192: when the surface's
  `claim_state(group_key)` verifies the bot present/admin
  (`bot_present is True` or `bot_admin is True`) **and**
  `_operates_public_bot(platform) is False` (i.e. this copy provably
  runs the userbot, not the bot — `runtime.py:7945-8030`: `_bot_id`
  proves the bot, `_me_id` without `_bot_id` proves the userbot), the
  owner surface stands down *at once*, no claim, no wait.
- The rhythm tick (`group_rhythm.py:342-360`) and channel heartbeat
  (`channel_heartbeat.py:340-400`) apply the same defer-and-observe
  shape to tick markers (`system:rhythm-tick:<group>:<bucket>`,
  `system:channel-heartbeat:<key>:<bucket>`), with the tick-marker
  liveness check (a live marker in the current/previous bucket means
  the bot is alive even if no claim has landed yet).

The hole, traced, not assumed:

1. **Keys carry the platform.** `chat.key` is `platform:chat_id`
   (`base.py:360-361`). A group the bot serves as `telegram-bot:-100X`
   and the userbot serves as `telegram:-100X` produces *different*
   claim keys, *different* tick markers, and *different* pump queues.
   The arbitration only collides when both runtimes use the *same*
   platform-prefixed key for the room — i.e. the two-*runtime*
   deployment the code was written for (an owner copy and a bot copy
   each holding the same platform adapters), not the single-runtime
   deployment where one `PartnerRuntime` holds all three Telegram
   adapters in one gateway (`runtime.py:758-797`).
2. **In a single runtime, `_run_identity` short-circuits to
   bot-side.** `group_rhythm._run_identity`
   (`group_rhythm.py:74-120`): it returns `(own_surface, False)` the
   moment *any* adapter carries a `_bot_id` — which the gateway's
   `telegram-bot` adapter always does. So the combined runtime never
   takes the owner-side deferral path in the tick; each platform key's
   tick simply runs once. That is fine for one key, and no protection
   at all across keys.
3. **Verified-present stand-down needs verified standing.**
   Gapfix192 fires only when `claim_state(group_key)` has stamped
   `bot_present`/`bot_admin`; unproven standing falls through to the
   5 s wait, and a missing ledger fails open to sending. Whether a
   given room has verified standing depends on the claim probe having
   run for that exact group key — not verified here (probe call sites
   were out of this census's traced set).
4. **Only callers that use `_claim_system_send` are covered.**
   `runtime_group._send` itself (`:446-517`) has no claim; the claim
   is applied by its callers for system sends. Direct adapter verbs
   (§2.2 #12) never touch it.

Net: bot-first arbitration is **real and working for its designed
shape** (two runtimes, one platform key, system sends / ticks), and
**genuinely absent for the cross-platform same-room shape**
(userbot key vs bot key for one numeric Telegram room) in a single
runtime.

---

## 6. Per-path classification

| Path | Verdict | Basis |
|---|---|---|
| Inbound conversational reply (`_send_reply`) | **works** | Single adapter by inbound echo; cross-surface inbound deduped by family-collapsed command/reply claims (600 s / 30 s content window) + companion-bot guards |
| Control / long replies (`_send_control_reply`, `_send_long_checked`, incl. `OutputRouter` reader/document routes) | **works** | Same platform echo; router only changes shape, never sender |
| Notifier push delivery (`_deliver`) — bare owner id | **works, duplicates by design** | Fan-out to every running Telegram-family platform per publish, no stop-after-first-success; dedupe only covers repeat publishes |
| Notifier push delivery — explicit `platform:id` owner id | **works** | Single target; no fan-out (unless the alias path fires for an unknown platform) |
| Scheduled message (`_run_message`, `force=True`) | **works, duplicates via Notifier** | Same as Notifier bare-id path, plus dedupe bypass |
| Scheduled job reports / tick-failure / watchdog alerts | **works, duplicates via Notifier** | Same as Notifier bare-id path |
| Watcher / misc alerts (all `Notifier.publish` sites) | **works, duplicates via Notifier** | Same as Notifier bare-id path |
| Notifier redelivery (`redeliver`, `_due_redeliveries`) | **works, re-duplicates** | Re-runs `_deliver` fan-out; no dedupe check on this path |
| WhatsApp group digest generation | **works** | Once per group per window (watermark); WhatsApp-only |
| Digest *delivery* | **works, duplicates via Notifier** | Delivery is a Notifier push to owner DMs |
| Channel heartbeat tick | **partial** | Bot-first marker arbitration per channel key between runtimes; no arbitration across `telegram:` vs `telegram-bot:` keys for the same channel; dead letters surfaced via Notifier (duplicating path) |
| Group rhythm tick | **partial** | Same as heartbeat, per group key; `_run_identity` short-circuits to bot-side in a combined runtime |
| Group system sends (turn path, `_claim_system_send` callers) | **partial** | Bot-first claim works per platform key + verified-present stand-down; unproven standing → wait/fail-open; non-claim callers unguarded |
| Group `_send` / welcomes / notices (bare) | **partial** | Single send per call; duplication needs a second surface processing the same event, with no guard in `_send` itself |
| Broadcast (`obroadcast` → `gateway.broadcast`) | **partial** | Per-platform grouping; same numeric room under two platform keys sends twice, no cross-platform check |
| Direct adapter verbs (`_group_adapter`, `channel_transport` polls, admin verbs, `post_story`) | **partial** | Each call works; bypasses gateway, outbox, receipts, and claims entirely; two call sites on different adapters double-send invisibly |
| Rate-limit notice | **works** | Answers on the limited surface only |
| Personal-bot denial | **works** | Single adapter, direct send; userbot DM-with-bot guard prevents a second answer |
| `two_bots.build_both` / `route` / `gate_message` | **dead-or-unwired** | No production callers; only tests. Live behaviour is inline in `build_adapter` / `_convert` / runtime gates |
| `output_router.py` as sender arbitration | **genuinely absent** | It is a long-output shape router only; no adapter selection, no cross-adapter dedup |
| Cross-platform "already sent in this room" check on any outbound path | **genuinely absent** | No such check exists in gateway, adapters, runtime send helpers, or Notifier |

---

## 7. Ranked duplicate-send paths (bot/outbound side), most certain first

1. **Notifier fan-out on bare owner ids — CERTAIN, by construction.**
   `notifier.py:1286` `_deliver` + `gateway.py:2107-2226`
   `resolve_owner_targets` (bare id → `telegram-bot` + `telegram` +
   `discord` when running). Every push — scheduled messages
   (`scheduler.py:5639`, `force=True`), job reports (`scheduler.py:5202+`),
   watcher alerts, digests, heartbeat dead-letters — lands once per
   running Telegram surface. No stop-after-first-success, no
   within-publish dedup. This is the only path where duplication needs
   no race, no second runtime, and no misconfiguration: the documented
   config triggers it.
2. **Notifier redelivery re-fan-out — CERTAIN, same mechanism.**
   `notifier.py:2715-2812` `redeliver` re-runs `_deliver`; a push that
   failed on one target and succeeded on another is re-sent to *all*
   targets, so a redelivered alert can duplicate on the surfaces that
   already got it. (Whether the row is marked delivered depends on
   `delivery_state` transitions in `_due_redeliveries`; the send itself
   is unconditional per target.)
3. **Same room claimed under two Telegram platform keys (rhythm /
   heartbeat / system sends) — LIKELY, conditional on dual claiming.**
   `group_rhythm.py`, `channel_heartbeat.py`,
   `runtime_group.py:568` claim/marker keys embed the platform-prefixed
   key, so `telegram:-100X` and `telegram-bot:-100X` are independent
   rooms to the arbitration. If the surface claims the room under both
   keys (both adapters are members), the tick and the turn path each
   post once per key. Needs the dual-claim precondition verified
   against live surface state — not proven from code alone.
4. **Broadcast to a room listed under two platform keys — LIKELY,
   conditional on target list.** `group_broadcast.py:150-175` groups by
   platform and `gateway.py:1904` `broadcast` never cross-checks
   numeric ids. Same precondition as #3, but the target list is
   operator-built per broadcast, so it depends on the caller.
5. **Direct adapter verbs on different adapters for the same room —
   POSSIBLE, unquantified.** `_group_adapter(platform)` call sites
   (`runtime_group.py:4516, 5602, 21619`, `runtime_expression.py`
   passim) bypass the gateway entirely; nothing records or compares
   these sends. Whether any two live call sites actually target the
   same room on different adapters was not traced to a concrete pair
   in this census — each site looked single-purpose — so this ranks
   below the structural paths above.
6. **Inbound reply double-send past claim windows / on ledger failure
   — POSSIBLE, bounded.** Reply claims 600 s / content 30 s,
   `runtime.py:7315-7345` fail-open on ledger fault, unkeyable messages
   unclaimed (`reply_claims.py:38-45`). A redelivery outside the
   window, or during a claims-db outage, produces a second reply.
   Bounded by the windows and by the per-adapter `_seen_inbound`
   sets for same-adapter replays.
7. **Group system send when bot standing is unproven — POSSIBLE,
   bounded.** `_claim_system_send` falls through to a 5 s wait and
   then sends when the bot is slow/unproven, and fails open with no
   ledger (`runtime_group.py:568+`). The wait + tick-marker liveness
   check narrow this, but a bot whose claim lands after 5 s (slow
   processing) still yields a userbot copy.

## 8. What a fix would have to touch (read-only note, no code changed)

- The fan-out (#1, #2) is a *policy* decision in
  `resolve_owner_targets` / `_deliver`: bare ids currently mean
  "every running surface". Any "one Telegram surface" rule belongs
  there (e.g. prefer `telegram-bot` when running, userbot as
  fallback) — not in `two_bots.py`, which is unwired, and not in
  `gateway.send`, which correctly refuses to second-guess the
  caller's `ChatRef`.
- Cross-platform room identity (#3, #4) needs a family-collapsed
  room key on the *outbound* side — the inbound side already has
  one (`reply_claim_key` / `command_claim_key`, family-collapsed).
  The system-send claim, tick markers, and broadcast target lists
  all key on the platform-prefixed key today.
- `gateway.send`'s `platform` argument being ignored in favour of
  `chat.platform` (§2.3) should be reconciled before any fix relies
  on passing a platform to the gateway.

## 9. Files consulted (primary)

- `nomorals/social/chat/telegram.py:913` (`TelegramAdapter`),
  `:6938` (`TelegramBotAdapter`), `:7363-7650` (poll/dispatch),
  `:7782-8305` (`_convert`), `:8957-9322` (`send`), `:7666-7676` (denial)
- `nomorals/social/chat/two_bots.py` (whole file — `build_both`,
  `route`, `gate_message`, `TwoBotConfig`)
- `nomorals/social/chat/__init__.py:129-231` (`build_adapter`),
  `:320+` (`build_adapters`)
- `nomorals/social/chat/gateway.py:241-430` (`ChatGateway.__init__`,
  `_adapter_for`), `:430-458` (`start`), `:638-713`
  (`platforms_for_chat_id`, rate-limit notice), `:715-859`
  (`_on_inbound`), `:1005-1563` (`_send_one_chunk`, `_send_direct`,
  `_send_durable`, `_collect_durable`), `:1563-1955` (`send`,
  `send_file`, `broadcast`), `:2045-2226` (`parse_chat_keys`,
  `resolve_owner_targets`)
- `nomorals/social/chat/output_router.py` (whole file),
  `nomorals/social/chat/live_reader.py:53,160-175`,
  `nomorals/social/chat/hub.py` (tool card, not a router),
  `nomorals/social/chat/base.py:326-369, 784-831`,
  `nomorals/social/chat/outbox.py:194-263`
- `nomorals/social/chat/group_broadcast.py:150-175`,
  `nomorals/social/chat/whatsapp_digest.py:257-400`
- `nomorals/agents/notifier.py:39-60` (`resolve_gateway`), `:185-213`
  (`DeliveryOutcome`), `:543` (dedupe window), `:546-963` (`publish`),
  `:1110-1131` (`_is_duplicate`), `:1286-1810` (`_deliver`,
  `_deliver_doc_send`), `:2715-2812` (`redeliver`)
- `nomorals/agents/partner/runtime.py:758-813` (gateway build),
  `:1150` (`on_message`), `:3130-3145` (gated-bot gate),
  `:4047` (`_send_reply`), `:7315-7391` (reply/conversation claims),
  `:7945-8030` (`_operates_public_bot`), `:11458`
  (`_send_control_reply`), `:17202` (`_send_long_checked`)
- `nomorals/agents/partner/runtime_group.py:446-517` (`_send`),
  `:568+` (`_claim_system_send`), `:1613-1617` (`_group_adapter`)
- `nomorals/agents/partner/command_claims.py:1-60`,
  `nomorals/agents/partner/reply_claims.py:1-140`
- `nomorals/agents/group_rhythm.py:1-70, 240-360`,
  `nomorals/agents/channel_heartbeat.py:1-60, 120-260, 260-400`
- `nomorals/agents/scheduler.py:1735, 3150, 5202, 5549-5650`
  (tick/blocked/job-report/message publishes)
- `tests/test_two_bots.py`, `tests/test_schedincident_fixes.py:592`
  (only callers of `build_both` / `gate_message`)
