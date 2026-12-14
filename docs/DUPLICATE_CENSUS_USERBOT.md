# Duplicate-send census — A: Telegram USERBOT side

Worktree: `~/workspace/nomorals-2.0-duplicate-sends`, branch `feat/duplicate-sends`,
base `origin/main` `f363a24`. Repo: `Oluwacutyp/nomorals-2.0`.
Read-only census; no code was edited. All verdicts are traced from call paths, not names.
Sibling censuses: `docs/DUPLICATE_CENSUS_BOTS.md` (BotFather-bot side),
`docs/DUPLICATE_CENSUS_LIVENESS.md`.

Short version: the userbot **can** send the same thing as the bots in the same
chat, and in one place it **does so by design** (the notifier fan-out). The
inbound arbitration between userbot and bots is real, large, and mostly
working — but it is layered on top of a fan-in where the same human message
arrives on two or three surfaces, and every layer has a documented degraded
mode in which the double returns. There is **no** "prefer one surface"
switch and no cross-surface send lock: arbitration is per-turn claims +
defer-and-observe, not a leader election.

---

## 1. The userbot adapter

### 1.1 Identity

- **Class:** `TelegramAdapter(ChatAdapter)` — `nomorals/social/chat/telegram.py:913`.
  Docstring: *"A Telethon userbot: full account control over MTProto."* `name = "telegram"`.
- **Transport:** a Telethon `TelegramClient` built from the owner's own
  `api_id` / `api_hash` / session file (`data/telegram.session` by default),
  `telegram.py:2122-2131` (`run()`), with an interactive first-login in
  `preflight()`, `telegram.py:2077-2115`.
- **Construction (live path):** `build_adapter(settings, "telegram", ...)` in
  `nomorals/social/chat/__init__.py:130-168` — `api_id`, `api_hash`,
  `session_path`, `chat_allow=chat.telegram_chats`, `media_dir`,
  `companion_bot_ids=_companion_ids` (see §3).
- **Startup:** every enabled adapter is started against the **same** handler,
  `runtime.on_message` — `scripts/run_chat_bot.py:401-410`
  (`_gw.start_one(_name, runtime.on_message)`) and
  `nomorals/social/chat/gateway.py:430-460` (`ChatGateway.start`). So one
  human message in a group where both the userbot and the gated bot are
  members is delivered to the brain **twice**, once per platform
  (`telegram` and `telegram-bot`), with different `ChatRef.key`s
  (`platform:chat_id`, `nomorals/social/chat/base.py:360-363`). Everything
  in §4 exists because of this fan-in.
- **Liveness:** `_activity_ok()` (`telegram.py:2317-2335`) only checks
  `client.is_connected()`; Telethon auto-reconnects, and the guarded runner
  restarts a dead adapter. No send-side rate limit lives in the adapter
  itself; the only send throttle is Telegram flood-wait handling
  (`flood_max_wait_s`, `telegram.py:253`, `telegram.py:947-949`).

### 1.2 How it receives inbound messages

`run()` (`telegram.py:2122-2315`) registers five Telethon handlers, all
funnelling into `_handle_inbound` (`telegram.py:2486-3165`) or straight to the
runtime handler:

| Telethon event | Registration | Destination |
|---|---|---|
| `events.NewMessage(incoming=True)` | `telegram.py:2169-2175` | `_handle_inbound(..., allow_check=True)` |
| `events.NewMessage(outgoing=True)` | `telegram.py:2178-2194` | self-chat → `_handle_inbound(..., allow_check=False)`; anything else → `_deliver_owner_echo` |
| `events.MessageEdited()` | `telegram.py:2198-2204` | `_handle_inbound` with `event._devon_edited = True` |
| `events.MessageDeleted()` | `telegram.py:2206-2246` | `handler(ChatMessage(... meta={"service": "delete", ...}))` — DM deletions go to the owner's DM antidelete cache; group deletions to the group sensors |
| `events.CallbackQuery()` | `telegram.py:2250-2258` | `_handle_callback_query` (`telegram.py:3167`) — button taps on the userbot's own messages become commands |
| `events.UserUpdate()` | `telegram.py:2261-2299` | identity-change feed (`meta={"service": "user_update", ...}`) — observes only, never replies |

`_handle_inbound` then: at-most-once dedupe → bot-post diversion (§1.3) →
entity resolution (event entities → input peers → `client.get_entity` →
synthesised minimal entity, `telegram.py:2585-2708`) → chat-allowlist gate
(`telegram.py:2732`) → media download gates → builds a `ChatMessage`
(`platform="telegram"`) and delivers it via `ChatAdapter._deliver`
(`nomorals/social/chat/base.py:784`) to the gateway, which hands it to the
runtime. **The adapter itself never decides whether to reply** — that
decision is the runtime's (`PartnerRuntime._process_inner`,
`nomorals/agents/partner/runtime.py:2240+`). The adapter only decides
whether a message is *deliverable at all*.

### 1.3 Every guard that stops the userbot replying

In order of evaluation inside `_handle_inbound` / the event loop:

**G1 — At-most-once inbound dedupe** (`telegram.py:2505-2523`).
Telethon can replay an update (channel difference on reconnect). The adapter
keeps the last ~5,000 `(chat_id, message_id)` pairs in `_seen_inbound`
(`telegram.py:1141-1156`) and drops replays before anything downstream sees
them. One deliberate bypass: an *edit* of a recognised bot's message bypasses
the dedupe so the pick-list answer (which arrives as an edit of the ack) can
be observed as a peer post (`telegram.py:2512-2529`).

**G2 — Bot self-reply loop guard** (`telegram.py:2531-2570`). The core guard.
A message whose sender is one of the companion bots — or whose DM chat id
*is* one of the companion bots — is diverted to `_deliver_peer_post`
(`telegram.py:2434-2485`) as an **observation, never a turn**
(`meta={"service": "peer_post", "observe_only": True, "peer_is_bot": True}`),
and `_handle_inbound` returns. Quoted from the code:

```python
# ── bot self-reply loop guard ──────────────────────────────────
# When the companion BotFather bot runs alongside this userbot, the
# bot's outgoing messages arrive here as incoming (different account).
# Processing them would make the bot reply to itself in a loop.
# A bot's post is delivered — as an OBSERVATION, never a turn
# (dupfix2): the runtime's peer-answer deferral resolves on it ...
# DMs AND groups alike (dupfix3): the old group drop swallowed the
# bot's answer, so a pending group deferral could never resolve by
# observation and the 8s side failed over into a second answer.
_is_bot_post = self._sender_is_bot(event, message) \
    or self._peer_is_bot_dm(chat_id)
if _is_bot_post:
    self._deliver_peer_post(event, message, handler)
    return
```

`_sender_is_bot` (`telegram.py:1186-1250`) is three-tiered, in order:
1. explicit companion-bot id match against `event.sender_id` /
   `message.sender_id` — "bulletproof even when Telethon hasn't resolved
   the sender entity";
2. Telethon's resolved `event.sender.bot` flag;
3. `message.from_id` numeric id (`user_id`/`channel_id`/`chat_id`) against
   the companion set — the `from_id.bot` read is noted as dead for bot
   senders (a bot's `from_id` is a `PeerUser` with no `.bot`).

`_peer_is_bot_dm` (`telegram.py:1057-1075`): the DM chat id itself is in the
companion set — needs no entity resolution and no `.bot` flag.
**Degradation (stated in the code itself):** if the companion set is empty,
tier 1 and 3 are dead and the guard rests on tier 2 (the `.bot` flag) alone —
"the live DM loop" shape (`__init__.py:140-150`,
`runtime.py:7558-7572`). An unresolved sender entity then means a bot's
post is processed as an ordinary turn.

**G3 — Self-chat / own-send loop guard.** `_sent_ids`
(`telegram.py:1112-1123`, capped at 2,000) records every message id this
adapter sent. `_outgoing_is_self_chat` (`telegram.py:1157-1170`) treats an
outgoing event as the owner texting Saved Messages only when the chat id is
the account's own id **and** the message id is not in `_sent_ids`. Own sends
are therefore never re-ingested as owner input. The same set lets
`_deliver_owner_echo` skip Devon's own sends (`telegram.py:2357-2363`).

**G4 — Owner-echo suppression feed.** Non-self-chat outgoing events go to
`_deliver_owner_echo` (`telegram.py:2337-2433`), which forwards the owner's
own sends to the runtime as `incoming=False, meta own_message` bookkeeping
for the owner-reply ledger — "the brain never treats it as a turn to
answer". The echo stamps `peer_is_bot` **tri-state** (`True` / `False` /
absent): `False` only when the peer entity positively carries `.bot is
False`; an unresolvable peer stamps nothing, so the runtime defers instead
of executing at once (`telegram.py:2386-2433`).

**G5 — Chat allowlist.** `chat_allow` (`NM_CHAT_TELEGRAM_CHATS`,
`telegram.py:2732-2741`): when non-empty and `allow_check` is on, messages
from chats outside the set are ignored with a log line. The self-chat path
passes `allow_check=False`, so Saved Messages is never allowlisted out.
Note: this is a *chat* allowlist, not an owner check — there is **no owner
check in the adapter at all**. Owner gating happens downstream, in the
gateway (`gateway.py:729-750`: `is_owner_chat` + sender-id test, stamped
onto `message.meta["is_owner"]`) and in the runtime.

**G6 — Empty-message drop.** A message with no text and no media (and no
view-once TTL in a DM) is dropped (`telegram.py:2955-2961`).

**G7 — Media gates.** Groups flood media, so by default media is only
downloaded in DMs and never above `media_max_mb`
(`telegram.py:276`, `media_download_allowed`, applied at `telegram.py:2907+`
and for replied-to media at `telegram.py:2930+`). A gated download is
stamped `media_unavailable` in meta rather than silently lost.

**G8 — Gateway rate limit (not in the adapter, but on its inbound path).**
`ChatGateway._on_inbound` (`gateway.py:797-826`): a per-chat-key
`_HourWindow` (`gateway.py:202-240`, default limit via `set_rate_limit`,
`gateway.py:481-495`) drops non-owner, non-service inbound above the
per-hour cap — and answers the sender once per hour per chat via
`_notify_rate_limited` (`gateway.py:688-713`). The owner is exempt
("Owner messages are NEVER rate-limited", `gateway.py:719-735`). This is
the `>60/hour` limiter from the live incident; a dropped flood message is
logged and notified, not silent.

**G9 — Runtime-side guards the adapter feeds (not adapter code, but they
are what actually stop a reply):** the peer-answer deferral + command
arbitration (§4), the conversational claim (§4), the owner-reply ledger
(`nomorals/agents/partner/owner_replies.py:41`, consulted in
`nomorals/agents/partner/brain.py:1431-1447,1482`), and the bot-turn law
(`runtime.py:2349-2367` — a `peer_post`/`observe_only` message is never a
turn).

**What does NOT exist as a guard:** no per-surface "stand down if the bot
is also in this chat" check in the adapter; no "only reply if the bot is
absent" check; no cross-surface send lock. The adapter cannot know whether
a bot will answer — it only knows whether a message *came from* a bot.

---

## 2. Every place the userbot SENDS

All outbound traffic funnels through `ChatGateway.send`
(`gateway.py:1563-1709`), which routes by `chat.platform` to exactly one
adapter (`self._adapter_for(chat.platform)`). A reply to a userbot inbound
(`platform="telegram"`) goes out **only** on the userbot; a reply to a bot
inbound goes out **only** on that bot. There is no fan-out at send time —
the fan-out is at *intake* (§1.1), and the notifier (§2.5) is the exception.
The adapter's own verbs:

### 2.1 `send` — text replies (the main reply path)

`TelegramAdapter.send`, `telegram.py:3305-3383` → `_send_async`
(`telegram.py:3538+`) → `client.send_message` on the Telethon loop
(`_run_on_loop`, `telegram.py:1092-1104`). Notes:

- Inline keyboards are **bot-only**: Telethon 1.46 accepts markup from a
  user account and official clients silently show nothing, so authored /
  derived buttons ride the body as tappable `label — /command` action lines
  (`telegram.py:3321-3347`).
- `_remember_sent` records the sent id for the G3 loop guard.
- Failure returns `SendResult(ok=False)`, never raises; flood waits are
  honoured up to `flood_max_wait_s` (300 s) then fail fast.
- **Trigger:** any runtime/gateway send whose `ChatRef.platform` is
  `"telegram"` — overwhelmingly replies to inbound turns (commands,
  conversational replies, game moves, control replies), via
  `runtime.py`'s many `self.gateway.send(message.chat.platform,
  message.chat, ...)` call sites (e.g. `runtime.py:2030, 2055, 2208,
  2221, 2676, 2758, 2810, 2998, 3228, 3289, 3308, 3328, 3440, 3474`).
- **Could a bot send the same thing in the same chat?** Yes — whenever the
  same inbound turn was also delivered to a bot surface (group member, or
  the owner's command echoed from a bot DM). Whether it *does* is decided
  by the §4 arbitration, not by this method. This is the primary duplicate
  surface.

### 2.2 `send_media` — audio / image / file replies

`telegram.py:3678-3821`. **Triggers:** (a) command/media replies routed
through the runtime on the inbound platform — live-radio audio samples
(`runtime.py:10347-10372`, `_send_audio_media`), price-history chart PNGs
(`runtime.py:12079-12104`, `_send_chart_media`), media-bearing command
answers (`runtime.py:12060-12104`); (b) TTS/voice-note delivery via
`voice_transport.py:142-162` (`_invoke_send_media` → `adapter.send_media`);
(c) chatops media replies (`runtime_chatops.py:1843`). **Bot overlap:** yes,
same rule as §2.1 — the bot adapter has its own `send_media`
(`telegram.py:9784`), and a media answer to a turn both surfaces saw can
be produced twice unless arbitration stands one down. The media answer
carries `reply_to` quoting the command (helpdup proof) so a sibling can
observe it — but only if the sibling recognises the sender, which needs
the §1.3/G2 guard to hold.

### 2.3 `send_scheduled` / `send_scheduled_media` — `/sendlater`

`telegram.py:3384-3434` and `3822+`. MTProto native scheduled send:
Telethon's `schedule` date rides every chunk; Telegram itself holds and
delivers it. Past instants and empty text refuse before any traffic.
**Trigger:** the `/sendlater` chatops command only
(`runtime_chatops.py:4760-4810`). The command is explicitly refused on any
platform other than `telegram` / `telegram-personal`
(`runtime_chatops.py:4763-4770`: *"Scheduled sends live on your personal
Telegram"*), and the adapter falls back from the named platform to the
userbot (`runtime_chatops.py:4795-4801`). **Bot overlap:** no — the gated
bot cannot schedule; the personal bot can (it has the same verb), but a
`/sendlater` typed in the personal bot's DM schedules from the personal
bot, not the userbot. One command, one schedule, one account. No duplicate
traced. (A user deliberately running `/sendlater` twice, once per surface,
is two commands, not a duplicate.)

### 2.4 `send_story` / `send_channel_story` — stories

`telegram.py:1972-2026` and `2027-2076`. **Trigger:** `/poststatus` and
`/chanstory` chatops (`runtime_chatops.py:1592`, `2007`). Media-only posts
as the owner's account (user story) or into an administered channel.
**Bot overlap:** no — the BotFather bots have no story verb on this
surface; a bot cannot post a user story, and a channel story is bound to
the account that admins the channel. No duplicate traced.

### 2.5 Notifier pushes — alerts, digests, scheduled-job outcomes

`nomorals/agents/notifier.py`, `_deliver` (`notifier.py:1295-1650`) and
`_deliver_doc_send` (`notifier.py:1675-1810`). **Trigger:** any proactive
publish — error dumps, job/schedule outcomes, motivation and pulse pushes,
digests. Sends go through `gateway.send(target.platform, ...)` **per
resolved target**, and the target list comes from `resolve_owner_targets`
(`gateway.py:2107-2235`). **This is the one place that fans out by
design — see ranked item #1 in §6.** A push with a `doc` goes through
`_deliver_doc_send` (same fan-out, plus an overflow document via
`gateway.send_file`).

### 2.6 `send_tagged` — tagged / mention replies

`telegram.py:4909-4934`. **Trigger:** the `/tag`-family chatops call
(`runtime_chatops.py:4949`, `adapter.send_tagged, chat, tail, chunk`).
Single adapter chosen from the chat's platform. **Bot overlap:** only if
the same tag command were issued on both surfaces — two commands, not a
duplicate.

### 2.7 `send_ephemeral` — ephemeral (asker-only) answers

`telegram.py:5349-5364` (userbot) and `telegram.py:10460` (bot adapter).
**Trigger:** §16 ephemeral answers in groups that opted in
(`runtime.py:11800-11840`): the ladder is ephemeral send → same text by DM
→ a bare pointer in the group, each step only on failure of the previous
one. **Bot overlap:** no — the ladder is sequential fallback, not fan-out,
and the content is never posted publicly as a fallback.

### 2.8 `admin_dm_applicant` — DM to a join applicant

`telegram.py:5309-5316`. **Trigger:** group join-request flow
(`runtime_group.py:15262`, `getattr(adapter, "admin_dm_applicant", None)`).
Single adapter for the chat's platform. **Bot overlap:** not traced to a
shared trigger — the join-request event arrives on the surface the
applicant contacted; no second surface re-fires the same applicant DM in
the traced path.

### 2.9 Owner-only honest-failure lines (Saved Messages / bot DM)

`runtime.py:9085-9130`, `_send_owner_only_line`: "Saved Messages on the
record's platform first, else the bot DM via the owner registry, else
nothing". Used by the dupfix6 honest-failure path (`_honest_failover_failure`,
`runtime.py:9132+`) so a blind deferral ends in one line to the owner
naming the reason, never a second answer. Sequential fallback, not fan-out.
`saved_messages_ref()` is the adapter's own id as a `ChatRef`
(`telegram.py:1172-1184`); voice transport defaults generated artifacts
there (`voice_transport.py:191-198, 258`).

### 2.10 Other proactive senders (all single-surface by construction)

Every other producer sends through `gateway.send(chat.platform, chat, ...)`
with the platform riding a stored/inbound `ChatRef`, so each lands on one
adapter only: autonomy queue (`autonomy.py:692, 762`), channel heartbeat
(`channel_heartbeat.py:191-195`), group rhythm (`group_rhythm.py:436`),
motivation (`motivation.py:696`), approvals (`approvals.py:28`), coremind
(`coremind.py:3155`), `devon.py:2405`, `runtime.say` (`runtime.py:7081`).
For these, a bot could send the *same* content only if the same chat were
registered under two platforms — that double-registration was **not**
verified; the channel-heartbeat target list is the one place to check next.
The gateway's `_notify_rate_limited` (`gateway.py:688-713`) sends once per
hour per chat key on the inbound platform only — not a duplicate.

### 2.11 What the userbot does NOT send

- No greeting on join, no welcome DM, no periodic heartbeat of its own —
  those are runtime producers (§2.10) and they ride stored chats.
- No proactive message is ever sent by the adapter spontaneously; every
  userbot send is a runtime/gateway call. The adapter has no timer, no
  scheduler thread, no polling loop of its own beyond Telethon's update
  stream.
- The durable outbox (`gateway._send_durable`, `gateway.py:1432-1510`) is
  **off by default** (`durable_outbox` flag, `gateway.py:1620-1630`); when
  on, rows are per-chunk with a shared `group_id` and receipts via
  `receipts()` — no retry-double was traced in this census, and none is
  claimed.

---

## 3. How the userbot knows the two bots exist

There are **two** wirings. One is live; one is dead code. They must not be
confused.

### 3.1 The live wiring (settings tokens → adapter → runtime registry)

1. **Build time** — `__init__.py:130-150`: the two BotFather tokens are
   split on `":"` and the numeric heads become the companion set passed to
   the userbot constructor:
   ```python
   _bot_tokens = [chat.telegram_bot_token,
                  getattr(chat, "telegram_personal_bot_token", "")]
   _companion_ids = {
       _t.split(":")[0] for _t in _bot_tokens
       if _t and ":" in str(_t)
   }
   ```
   If the set is empty it logs a loud warning ("the peer-bot guard degrades
   to the .bot flag until the shared bot registry sync fills it in") and
   proceeds — the guard is degraded, not fatal.
2. **Adapter time** — `TelegramAdapter.__init__`
   (`telegram.py:930-970`): `companion_bot_ids` (plural, both ids) is folded
   into `self._companion_bot_ids: frozenset[int]`; the singular
   `companion_bot_id` is kept for back-compat. The property
   (`telegram.py:1024-1026`) exposes the set; `note_companion_bot_ids`
   (`telegram.py:1028-1055`) merges ids learned later and returns whether
   the set changed — "the runtime pushes ids it learned from the shared
   bot registry, so the guard holds even when this adapter was built
   without the bot tokens".
3. **Runtime sync at boot** — `PartnerRuntime._sync_bot_registry`
   (`runtime.py:7460-7576`), called from `PartnerRuntime.start`
   (`runtime.py:4308-4314`, right after `gateway.start`, "before any inbound
   arrives"). It merges **four** independent sources: each attached
   adapter's `_bot_id`; each adapter's `companion_bot_ids`; the shared
   claims-store bot registry (`register_bot_id` / `load_bot_ids` from
   `.command_claims`); and the settings tokens re-derived directly
   ("the independent fourth source that keeps peer recognition true even
   when the adapters never learned their ids and the shared registry is
   empty"). The merged set is pushed into every attached userbot adapter
   via `note_companion_bot_ids` (`runtime.py:7549-7555`). If the userbot is
   attached and **no** id is known from any source, it logs an error once
   per runtime life and records a failure ("the peer-bot guard degrades to
   the .bot flag alone and the DM can loop", `runtime.py:7558-7572`).
4. **Use** — the set is read by `_sender_is_bot` (tiers 1 and 3) and
   `_peer_is_bot_dm` (§1.3/G2), and by the runtime's `_peer_bot_dm`
   (`runtime.py:8001-8060`) via `_bot_account_ids()` /
   `_sibling_bot_owns` (a bot adapter attached to *this* gateway owns the
   peer id even when seeding missed).

### 3.2 The dead wiring — `two_bots.py`

`nomorals/social/chat/two_bots.py` defines `TwoBotConfig.from_settings`,
`companion_bot_ids(config)`, `build_both`, `route`, and `gate_message`,
with the docstring claim that `companion_bot_ids` "feeds the userbot's
`companion_bot_ids` set so it never replies to either bot's messages".
**No production caller exists.** A repo-wide search finds `build_both`,
`TwoBotConfig`, `two_bots.route`, and `gate_message` referenced only in
`two_bots.py` itself and in tests (`tests/test_two_bots.py`,
`tests/test_schedincident_fixes.py`, `tests/test_output_style_adaptive.py`).
The live code builds the two bot adapters in `build_adapter`
(`__init__.py:175-260`, `telegram-bot` and `telegram-personal` branches)
and the userbot's companion set from raw tokens (§3.1 step 1) — it never
goes through `TwoBotConfig`. So the module the task names as the wiring is
**unwired in production**; the wiring that actually runs is the
token-prefix derivation plus the runtime registry sync. Any fix that
touches only `two_bots.py` will not change live behaviour.

---

## 4. Arbitration / fallback logic between userbot and bots

**Yes — extensive arbitration exists, all of it in the runtime, none of it
in the adapter, and none of it is a "prefer surface X" rule.** It is three
mechanisms plus a set of fail-safes. There is no leader election, no
stand-down signal sent between surfaces, and no cross-surface send lock;
coordination happens through (a) a shared claim ledger in the home store /
shared claims file, and (b) observation of the room over MTProto.

### 4.1 Command arbitration — `_command_arbitration` (`runtime.py:8331-8614`)

Returns `"handle"` | `"down"` | `"defer"` for a command on this surface.
Quoted rules, in order:

1. **Addressed commands** belong to the addressed account's surface
   (`/cmd@Nomorals_bot` is the bot's, on the userbot's copy too). In a DM,
   an addressed command is handled by the surface in front of the owner
   (the addressed bot can never see a DM it is not part of); in a group it
   defers — or stands down outright when the bot is verified present.
2. **Group game commands** belong to the runtime that owns the live room
   (it answers at once; a runtime with no live room defers, or stands down
   when the bot is verified present).
3. **Bot's DM:** a non-bot surface never handles a command in a DM whose
   peer is one of Devon's bots at once. Verdict is `"down"` only on a
   **proven answer** (the answer claim); a claim alone never stands a
   surface down ("a bot that claimed then died or hung would silence the
   command for the claim's whole window"). Otherwise `"defer"`.
4. **Group, bot verified present:** a non-bot surface stands down silently
   — no deferral armed, no failover. ("The public bot owns group commands
   in a room it is verified in.")
5. **Group, bot verified absent:** the claim race decides.
6. **Group, presence unproven:** **defer** — "Never race it for the claim."
   (The old fall-through to the race is what let the MTProto copy, which
   routinely arrives before the bot's Bot API poll, claim first and answer
   group commands while the bot was in the room.)
7. **Claim (rule 4):** one handling per canonical key
   (`command_claim_key`, `command_claims.py:344-374` — `family:chat_id:message_id`,
   and for DMs the sorted participant pair `telegram:dm:<lo>:<hi>:<message_id>`
   so both sides of a DM name the same claim). A live foreign claim under
   **any** key shape defers first (dupfix6 mode 4); a failed claim defers;
   a won claim handles. Unkeyable (no message id) → `"handle"` (fail open).

### 4.2 Peer-answer deferral — the failover clock

- Registry: `PeerAnswerDeferral` (`nomorals/agents/partner/peer_deferral.py:82+`).
  Windows: DM default `DEFAULT_PEER_ANSWER_WINDOW_S = 20.0`
  (`peer_deferral.py:64`); groups `GROUP_PEER_ANSWER_WINDOW_S = 8.0` (owner
  side waits) and `GROUP_PEER_ANSWER_WINDOW_FAST_S = 3.0` (bot side answers
  first) (`peer_deferral.py:71,79`). Role is decided from the runtime's own
  account and the command's sender (`_is_owner_surface`,
  `runtime.py:7635-7790`) — "on any doubt the side waits slow" — after the
  groupdup2 incident in which both sides took 8 s and both sweepers
  answered together.
- Registration: `_defer_peer_command` (`runtime.py:9279-9390`) for commands
  (incl. own-echo slash commands, `runtime.py:2282-2347`), `_defer_peer_text`
  (`runtime.py:9201-9277`) for plain group text — but the text path only
  fires when the shared claims store is **down**
  (`runtime.py:2601-2607`: `not self._claims_are_shared()`).
- Observation: a peer post resolves the deferral
  (`_peer_post_observed`, `runtime.py:9407+`; `_note_peer_answer_observed`,
  `runtime.py:8808+`). The runtime also journals every incoming DM post
  (`_journal_room_post`, `runtime.py:2373-2376`) as a second proof channel,
  and recognises a pending deferral itself as proof of a bot DM (dupfix4,
  `runtime.py:2382-2401`).
- Sweep: `_sweep_peer_deferrals` (`runtime.py:9435-9750`, driven on every
  inbound message at `runtime.py:2555-2565` plus a background sweeper).
  Dupfix6 law: fail over **only on positive evidence the primary is
  absent** — a proven answer stands the failover down for good; a live
  claim re-arms to the claim's expiry; with the store down or the key
  unreliable, an **echo** deferral ends in an honest failure naming the
  store (a blind echo failover "is the double the owner screenshotted"),
  while an **incoming** deferral still fails over on the stagger. A
  plain-text failover re-queues through `on_message` with the bypass flag
  (`dupfix4_text_failover`) so it never re-defers.

### 4.3 Conversational exactly-once — `_conversation_already_claimed`

`runtime.py:7371-7392`: a plain-text turn is claimed in the shared store
under `reply_content_key` (`reply_claims.py:94-120` —
`family:chat_id:sender:alt:sha1(words)`, family-collapsed across the three
Telegram platforms, so the same words from the same sender in the same chat
stand down on the second surface). Runs before every turn consumer
(`runtime.py:2614-2645`); slash commands are exempt (they keep the §4.1
arbitration). A ledger fault lets the turn proceed (fail open).

### 4.4 The bot-turn law + owner-reply ledger

- **Bot-turn law** (`runtime.py:2349-2367`): any message arriving with
  `meta service == "peer_post"` or `observe_only` is an observation, never
  a turn — "a bot's output can never feed the game, coremind or
  conversational engines on a second surface (the shape that produced the
  duplicate status blocks and leaderboards)".
- **Owner-reply ledger** (`owner_replies.py:41-120`, `WINDOW_S = 120`):
  fed by the adapter's own-echo seam (`runtime.py:2240-2252`), consulted by
  the brain in `reply_plan` and `deliver_reply`
  (`brain.py:1431-1447, 1482`), plus the persistence-based
  `_already_addressed` (`brain.py:1052-1070`). **Limitation found while
  tracing:** the ledger is keyed by `ChatRef.key` = `platform:chat_id`
  (`base.py:360-363`), and it is in-memory per runtime instance. An
  own-echo recorded under `telegram:-123` therefore does **not** suppress a
  bot-side turn for the same group under `telegram-bot:-123`, and in
  split hosting the bot runtime never sees the record at all. The
  brain-side comment claims suppression works "on ANY surface"
  (`brain.py:1423-1428`); the keying contradicts that for the cross-surface
  case. This is the hole behind ranked item #2.

### 4.5 What "fallback" / "defer" / "stand down" / "prefer" searches actually found

- `"fallback"`: the userbot's `send` has no fallback surface; the only
  fallbacks are *within* a surface (adapter fallback `telegram` →
  `telegram-personal` for `/sendlater`; ephemeral ladder ephemeral → DM →
  pointer; `_send_owner_only_line` Saved Messages → bot DM → nothing).
  `gateway.send` has a degraded path (durable requested but no outbox →
  direct, `gateway.py:1641-1650`) — not a cross-surface fallback.
- `"defer"` / `"stand down"`: the §4.1–4.2 machinery above. "Stand down"
  is always *silent* and *local* — a surface decides for itself; nothing
  tells the other surface.
- `"prefer"`: no code prefers one Telegram surface over another for
  replies. The closest thing is `resolve_owner_targets`' same-family alias
  ("prefer a RUNNING platform", `gateway.py:2159-2169`) — which picks a
  *substitute* platform for a push when the named one isn't known, and the
  `_send_owner_only_line` order (Saved Messages first, then bot DM).
- `"only"`: `owner_only=True` on the personal bot (`two_bots.py:196`,
  `__init__.py:224-225`) is a *gating* flag (non-owner → one honest denial,
  `DENY_NOT_OWNER`), not a send preference.
- `"duplicate"`: the word appears in code almost exclusively as
  `dupfixN` / `double-send` / `groupdup2` / `helpdup` comments and in the
  test names (`tests/test_double_send_apps.py`,
  `tests/test_dupfix2_peer_answer.py`, `tests/test_dupfix4_group.py`,
  `tests/test_dupfix5_route1.py`, `tests/test_telegram_dm_loop.py`,
  `tests/test_gapfix_helpdup2.py`, `tests/test_gapfix_helpdouble_repair.py`)
  — i.e. as archaeology of fixed doubles, plus the known-remainder notes
  quoted in §4.2/§6.

---

## 5. Send-path classification

| # | Send path | Trigger | Bot could also send it? | Verdict |
|---|---|---|---|---|
| 1 | `TelegramAdapter.send` (text replies) — `telegram.py:3305` | Any runtime reply on `platform="telegram"` | Yes, when the same turn reached a bot surface | **works** (single-surface send; duplicates are an intake/arbitration matter, §6) |
| 2 | `send_media` — `telegram.py:3678` | Radio samples, chart PNGs, media command answers, TTS voice notes | Yes, same rule as #1 | **works** |
| 3 | `send_scheduled` / `send_scheduled_media` — `telegram.py:3384, 3822` | `/sendlater` only; gated bot refused | Personal bot can schedule its own, but never the same command | **works** (no duplicate) |
| 4 | `send_story` / `send_channel_story` — `telegram.py:1972, 2027` | `/poststatus`, `/chanstory` | No (no bot story verb) | **works** (no duplicate) |
| 5 | Notifier `_deliver` / `_deliver_doc_send` — `notifier.py:1295-1810` | Alerts, digests, job outcomes | **Yes, by design** — fan-out to every running platform for a bare owner id | **works as coded, duplicates in practice** (§6 #1) |
| 6 | `send_tagged` — `telegram.py:4909` | `/tag` chatops | Only if the same command is issued twice | **works** (no duplicate) |
| 7 | `send_ephemeral` — `telegram.py:5349` | §16 ephemeral answers, opted-in groups | No — sequential ladder, never public fallback | **works** (no duplicate) |
| 8 | `admin_dm_applicant` — `telegram.py:5309` | Join-request flow | Not traced to a shared trigger | **works** (no duplicate traced) |
| 9 | `_send_owner_only_line` (Saved Messages → bot DM) — `runtime.py:9085` | Honest-failure lines, owner-only lines | No — sequential fallback | **works** (no duplicate) |
| 10 | Proactive producers (autonomy, heartbeat, rhythm, motivation, approvals, coremind) | Stored/inbound `ChatRef` | Only if a chat is registered under two platforms (not verified) | **works** (single-surface; double-registration unchecked) |
| 11 | `two_bots.build_both` / `gate_message` / `route` — `two_bots.py` | — (no production caller) | — | **dead-or-unwired** (§3.2) |
| 12 | Cross-surface "prefer the bot / prefer the userbot" switch | — | — | **genuinely absent** (§4.5) |
| 13 | Userbot answering a companion bot's post as a turn | Blocked by G2 (§1.3) when the guard holds | — | **works when the companion set is populated; degraded to the `.bot` flag when empty** (§6 #4) |

---

## 6. Ranked duplicate-send paths, userbot side (most certain first)

### #1 — Notifier fan-out: one push, two–three deliveries — CERTAIN, by code

**Mechanism.** `resolve_owner_targets` (`gateway.py:2198-2203`): for a bare
numeric owner id (the documented form of `NM_PARTNER_OWNER_CHATS`) it
appends a target for **every** running platform in
`("telegram-bot", "telegram", "discord")`. `Notifier._deliver`
(`notifier.py:~1500-1650`) then loops over **all** targets and sends to
each — there is no stop-on-first-success, despite the resolver's docstring
calling the list "the attempt order — the fallback chain"
(`gateway.py:2138`). So with the userbot, the gated bot, and Discord all
running, one alert is sent three times: by the userbot to the owner's own
id (which lands in Saved Messages), by the gated bot into its DM with the
owner, and by Discord. Same human, same words, three places. The doc route
(`_deliver_doc_send`) fans out identically.

**Why it is #1:** no race, no degraded mode, no condition beyond the
documented config shape — it happens on every push. Mitigations that exist
do not stop it: the destination validation (`notifier.py:1478-1520`) only
refuses *third-person* ids, and the per-chat proactive toggle only skips
chats that opted out. An explicit `platform:id` entry in `owner_chats`
produces a single target and does not fan out — so the duplicate is
config-shape-dependent, but the bare-id shape is the documented one.

### #2 — The gated bot answers the userbot's own group reply (Devon answering Devon) — TRACED, conditional on bot privacy mode

**Mechanism.** The userbot replies in a group **as the owner**. The gated
bot's `TelegramBotAdapter._convert` (`telegram.py:7782-8110`) has **no**
bot-sender drop on the main message path — the only `is_bot` drops are in
the callback-query (`telegram.py:8204`) and inline-query
(`telegram.py:8448`) handlers. The userbot's reply is from a *user*
account, so even a bot-sender filter would not catch it. It therefore
arrives at the runtime as a fresh incoming message from the owner, and
every guard that could stop the bot answering it misses on a technicality:

- the conversational claim (`reply_content_key`) keys on the message's
  *words* — the reply's words are new, so no collision;
- the owner-reply ledger is keyed by platform-scoped `ChatRef.key`
  (`telegram:-123` vs `telegram-bot:-123`) and is in-memory per runtime, so
  the userbot's own-echo record does not suppress the bot-side turn (§4.4);
- `_already_addressed` checks the conversation log under the same
  platform-scoped key;
- the brain's attention gate *favours* owner messages
  (`brain.py:2061-2066`: "a message from the owner always earns
  attention").

The loop terminates after exactly one extra message, because the bot's
reply arrives at the userbot as a peer post (G2 observation, never a turn).
So the shape is: userbot answers → bot answers Devon's answer → stop.

**Condition.** The bot only sees the userbot's reply if its Bot API
privacy mode is off (or the reply mentions the bot, is a command, or
replies to the bot's own message). Privacy mode was **not** verified in
this census — it is a BotFather setting, not code. If privacy is on
(default), the bot never sees the reply and this path is closed; if it is
off (common for group bots that need full context), the path is open and
nothing in code stops it. This is the same shape the runtime comment at
`runtime.py:2356-2360` describes as having "produced the duplicate status
blocks and leaderboards" — the bot-turn law fixed the *bot's output being
ingested as a turn by the userbot*, but the reverse direction
(userbot's output ingested as a turn by the bot) has no equivalent law,
because the bot adapter cannot tell a user-account message from the owner
apart from the owner's own typing.

### #3 — Group command / group text double when arbitration degrades — DOCUMENTED REMAINDERS

The healthy-path arbitration (§4.1–4.3) is real, but the code documents its
own failure modes, each of which returns the double:

- **Unproven bot presence.** If the group bot-presence probe has not
  stamped the room, rule (3) defers instead of standing down, and the
  stagger is 3 s (bot) vs 8 s (userbot). Any observation miss in that
  window — e.g. the bot's answer arriving as an *edit* the userbot's
  dedupe swallows (mitigated for recognised bots at `telegram.py:2512`,
  not for unrecognised ones), or the shared store being down so the answer
  claim is invisible — lets the userbot's sweeper fail over into a second
  answer. The plain-text failover's blind case is explicitly recorded as a
  known remainder: "its blind case is recorded in the survey as the known
  remainder, not silently kept" (`runtime.py:9494-9500`).
- **Unkeyable commands.** No platform message id → `_defer_peer_command`
  returns `False` → the caller handles at once (`runtime.py:2333-2340`,
  `2604-2607`). Fail-open by design; if the bot also handles, that is a
  double by construction.
- **Broken shared store.** With the store down, incoming deferrals still
  fail over on the stagger (fast bot first), but echo deferrals go to
  honest failure instead of answering — the double is traded for a
  possible silence, deliberately (dupfix6, `runtime.py:9435-9478`).
- **Groupdup2 shape.** Both sides taking the 8 s window when the probe is
  silent and the owner registry unseeded — fixed by role-based windows
  (`_is_owner_surface`), but the fix rests on `_bot_id` vs `_me_id` on the
  *receiving* adapter; a mis-built adapter (bot adapter without `_bot_id`
  yet) fails slow and can re-open it.

### #4 — DM loop when the companion set is empty — DEGRADED MODE, guarded at boot

If the userbot starts with no bot ids from any source (no tokens in
settings, no shared registry, no adapter `_bot_id`), G2 degrades to the
Telethon `.bot` flag alone. An unresolved sender entity then means the
companion bot's answer in the owner's DM with the bot is processed as an
ordinary turn from a stranger (`user_<botid>`), the userbot replies in the
bot's DM, the bot sees an owner message and replies, and the loop runs.
This is the exact "live DM loop" the code comments name
(`__init__.py:140-150`, `runtime.py:7558-7572`, `telegram.py:946-949`).
Mitigations are all present and live: token derivation at build,
`_sync_bot_registry` at boot (four sources), and the loud error log when
the set is empty. The residual risk is a deployment where the bot tokens
are genuinely absent from settings *and* the shared registry is empty —
i.e. the guard's correctness depends on configuration completeness, and
nothing fails the boot when it is incomplete.

### #5 — Durable-outbox / gateway-retry double — NOT ESTABLISHED

Looked for, not found. The durable outbox is off by default; the gateway
retry layer re-enters without `fresh` so a retry cannot masquerade as a
fresh ask (`gateway.py:1610-1618`); `_send_durable` rows are per-chunk with
a shared `group_id`. No traced path re-sends an already-delivered chunk.
Not ranked as a live path.

---

## 7. Open questions / follow-ups for the parent

1. **Bot privacy mode** decides ranked item #2. It is a BotFather setting,
   not in the repo — needs a live check (or the parent's knowledge) whether
   the gated bot runs with privacy mode off in the groups it shares with
   the userbot.
2. **`owner_chats` shape on the live box** decides how often #1 fires:
   bare numeric id (fans out) vs explicit `platform:id` entries (single
   target). Worth confirming against the live settings, not the template.
3. **Channel-heartbeat double-registration** (§2.10): whether any channel
   is registered under two Telegram platforms was not verified — a quick
   check of the heartbeat target store would close it.
4. **`two_bots.py` is dead code in production** (§3.2). If the intended
   design is for it to own the wiring, that is a (separate) wiring task,
   not a duplicate fix — flagging so the parent does not assign fixes
   against it expecting live effect.
5. The **owner-reply ledger's platform-scoped key** (§4.4) is the most
   fixable structural hole behind #2: keying it (and `_already_addressed`)
   by family-collapsed chat id, the way `reply_content_key` already does,
   would let the userbot's own-echo suppress the bot-side turn in the same
   group. That is a design suggestion, not something this census changed.
