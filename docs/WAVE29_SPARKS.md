# Wave 29 — Sparks waiting regression (live bug)

Reports: the same "Sparks waiting" card multiple times in one
minute across group + DM; a raw phone exposed in a quoted sparks
card; Devon replying "say that again? i spaced" / "brain's
buffering" to her own system notification; payload threads
deferred (immune sampler) under saturation; and the userbot
texting every member itself because members never started the
public bot. Waves 17/19 built the exactly-once ledger and the
privacy-shaped card — this wave found why the live path still
bypassed both. No phone number is recorded here.

## Root causes (simulated, then pinned in tests)

1. **No ledger resolved on the live path.** `_resolve_ledger`
   ended at `context.db`; a surface-only pass (or a process whose
   context carries no db) deduped on per-group-entry stamps
   alone. Bot + personal + userbot entries for one room each
   sent their own DM + summary: 3 surfaces × (2 DM + summary)
   = 9 sends in one minute (simulated pre-fix).
   Fix: resolution now falls through to
   `NM_NOTIFICATION_LEDGER_PATH`, then a ledger file beside the
   group store (`notification_ledger.db`), shared by every
   process reading that store. Deployments splitting surfaces
   across homes must point the env var at one shared file —
   that is the honest cross-home bound.
2. **No tick election.** Thread saturation (payload bound
   reached, immune sampler deferred) abandons a slow tick's
   worker and the retry fires while it still sends; both passes
   read empty stamps and fan out. Fix: a ledger lease mutex per
   group (`economy-tick:<scope>`), released at pass end, plus a
   900s claim lease so a queued bulk pass is never taken over
   as "dead" at 120s and delivered twice. DM work per pass is
   capped (`dm_max_per_pass`, default 30); the rest queues
   pending instead of occupying a payload thread.
3. **Economy sends carried no system marker.** The sender
   contract dropped `system_notification`, so the gateway
   outbound fingerprint guard never saw sparks cards. Fix:
   `_deliver` marks every card; the rhythm sender passes kwargs
   through; the gateway claims outbound fingerprints with a
   900s window for sparks/economy/mining and a canonical scope
   (WhatsApp phone JID ≡ bare digits).
4. **Own-notification recognition missed the real card.** The
   stamp regex anchored at end-of-text, but rendered cards close
   the styled stamp with markup (`_𝗣𝗼𝘄…_`, `<i>𝗣𝗼𝘄…</i>`),
   and the economy template matched none of the card's actual
   lines ("sparks ready to claim", "daily unclaimed", "mining
   ready (+50)"). Simulated: `is_own_system_notification` was
   False for the exact card on WhatsApp and Telegram — that is
   why Devon answered it. Fix: stamp regex tolerates trailing
   markup; template covers the card; an own/bot-account message
   quoting our system card is suppressed, while a human quoting
   it with a question stays conversation.
5. **Phone in quotes.** Label safety missed paren/dot formats
   (`+234 (802) …`, `0802.222…`) and quoted text entered brain
   context unredacted. Fix: `redact_phones` at label, card
   render, WhatsApp/Telegram quote-stamp, group-context prompt,
   pending-queue storage, and the gateway system-send boundary;
   fingerprint normalization redacts too, so a quoted copy
   carrying the number is the same event as the original.
6. **Userbot bulk DM was the design.** Audience `dm+summary`
   DM'd every claimant on the group's own platform; on
   WhatsApp/userbot groups that is the owner's account texting
   every member — triggered precisely by members who never
   started the public bot (bot DM impossible, so the fanout
   "fell back" to the own account). Fix below.

## Fanout policy (per-person exactly once, aggregate group)

- **Own-account surfaces (WhatsApp, Telegram userbot) never
  bulk-DM by default.** Personal cards queue in the shared
  ledger's pending table; the group gets the ONE aggregate
  summary with a **Start bot** deep-link button
  (`https://t.me/<bot>?start=sparks`, username from group
  config `public_bot_username` > `NM_PUBLIC_BOT_USERNAME` /
  `NM_TG_BOT_USERNAME` > live bot adapter). Explicit per-group
  opt-in (`economy_claims.allow_userbot_dm: true`) re-enables
  userbot DMs under the cap, opt-out list, and audit.
- **Bot surfaces:** ephemeral in-group delivery first (below),
  then DM; a "can't initiate / chat not found / blocked"
  refusal queues pending and is **not** marked failed — a
  failover mark is exactly how the userbot surface got copies.
  Real failures keep the one-failover semantics.
- **Pending delivery on bot start:** the gateway intercepts a
  bot-DM `/start` (payload `sparks` or a `sparks_<token>`),
  delivers queued cards matched by sender dm_id/token —
  claiming each event in the ledger first — then dispatches
  the menu turn as usual. Cross-platform identity bound: a
  WhatsApp-queued card delivers when the same dm_id starts the
  bot or via its token; an unlinked Telegram identity cannot
  be proven to be the WhatsApp member, so the card stays
  queued (claimable in-group) rather than leaking personal
  details to a stranger.
- **Guardrails:** `dm_max_per_pass` cap (overflow queues
  pending), `dm_opt_out_ids` + member `dm_opt_out` (absolute:
  no card, no queue), and an `economy_dm_fanout` audit row per
  pass naming trigger, surface, basis
  (`bot-or-pending` / `userbot-opt-in`), counts and cap, plus
  per-person `economy_dm_pending` rows with the reason.

## MTProto bot-DM initiation: evidence, honestly

Question: can a bot-token MTProto session DM group members who
never started the bot, using the access hash from
`channels.getParticipants`?

- Telegram's developer introduction is flat: "Bots can't start
  conversations with users. A user must either add them to a
  group or send them a message first."
- A bot-token MTProto session is real and useful (this repo's
  `bot_session.py`): `channels.getParticipants`,
  `contacts.resolveUsername`, `users.getFullUser` are
  bot-callable and yield session-scoped access hashes. But the
  hash is addressing proof, not initiation permission:
  `messages.sendMessage` to a user who never started the bot is
  rejected server-side (Bot API surface: 403 "bot can't
  initiate conversation with a user" / `PEER_ID_INVALID` for
  ids the bot never received). User-only methods answer
  `BOT_METHOD_INVALID`. Flood limits and spam reports apply on
  top; a bypass that worked would be circumvention of the
  platform's anti-spam rule, not a legit route, and would risk
  the bot account.
- What Stephanie saw is consistent with legitimate routes that
  look like initiation: **ephemeral messages** (Bot API 10.2+:
  an admin bot may send a message visible only to one member
  inside the group, any time; non-admin within 15s of an
  eligible action; delivery best-effort, especially offline),
  write-access grants (attachment menu / Web App), the newer
  owner bot-invite flow, or a userbot account. Of these,
  ephemeral is implementable today and is wired in: on a bot
  surface with `send_ephemeral` and `ephemeral_dm` not off, the
  personal card goes ephemeral-first, falling through to DM /
  pending on refusal. It is capped and opt-out-able like every
  personal route, and never bulk-spam: one card per person per
  event, claimed exactly once.

Sources: Telegram Bots introduction + Bot API reference
(core.telegram.org); Telethon entities/peers docs
(docs.telethon.dev); bot-token MTProto method matrix
(okhlopkov.com); ephemeral-message guides summarizing Bot API
10.2–10.5 (omni.z-api.io, unifyport.ai). No live MTProto probe
was run against a real member — sending an unsolicited DM to
test a bypass is the thing being refused; the server-side
rejection is documented platform behavior.

## Config (`economy_claims` per group)

| key | default | meaning |
|---|---|---|
| `allow_userbot_dm` | `false` | explicit opt-in for own-account bulk DM |
| `ephemeral_dm` | `true` | ephemeral in-group rung on bot surfaces |
| `dm_max_per_pass` | `30` | personal cards per pass; overflow queues |
| `dm_opt_out_ids` | `[]` | never personal-card these ids |
| `public_bot_username` | `""` | Start deep-link target |

Env: `NM_NOTIFICATION_LEDGER_PATH` (shared ledger file across
homes), `NM_PUBLIC_BOT_USERNAME` / `NM_TG_BOT_USERNAME`.

## Tests

`tests/test_wave29_sparks_regression.py` (13 tests): three
surfaces one copy, cross-process ledger file, concurrent tick
election, WhatsApp no-bulk-DM + aggregate + deep link + audit,
opt-in + cap, bot-not-started pending → start delivers once,
ephemeral route, opt-out, real-card own-notification, quoted
echo vs human quote, phone redaction/fingerprint, phone-shaped
labels, gateway `/start` end-to-end. Wave-17 privacy fixture
now opts in explicitly to keep pinning its shape; the default
is pinned here. Isolated runs only; no push.
