# Duplicate sends: bots vs userbot — fix design

Branch: `feat/duplicate-sends`, base `origin/main` `f363a24`.
The duplicate-path census behind this design is in git
history (compacted wave 62); the rule and inventory below
are the living contract.

## The rule (user, 2026-12-13)

Where the Telegram bots and the userbot both exist in a chat, **only the
Telegram bots reply**. The userbot is a fallback only: it replies **only
when the bots are REALLY down** — genuinely unavailable, not slow, not
busy, not one missed reply. It stands down again the moment they
recover. The rule is configurable (owner can flip it), with bot-only as
the default.

## Duplicate-path inventory (from the census)

| # | Path | Certainty | Fix |
|---|---|---|---|
| 1 | Notifier fan-out: bare owner id → bot + userbot (+Discord) in one publish | certain, by code | single-sender in `_deliver` |
| 2 | Notifier redelivery re-fans out | certain, same mechanism | same fix (redelivery reuses `_deliver`) |
| 3 | Bot answers Devon's own userbot reply in a group (Devon answering Devon) | traced, needs privacy-off | family-collapse the owner-reply ledger |
| 4 | Dead-but-member bot swallows group commands (verified-present stand-down, no failover) | traced | stand-down only when the bot is NOT proven down |
| 5 | Same room under two Telegram platform keys (rhythm/heartbeat/system sends, broadcast) | likely, conditional | family-collapsed room key on the outbound side; broadcast dedupe |
| 6 | Group command/text double in degraded arbitration (unproven presence, unkeyable, broken store) | documented remainders | down-detector feeds the same stand-down gates; fail-open preserved |
| 7 | DM loop when the companion set is empty | degraded mode | boot already warns loudly; detector adds a live signal (no new fix here) |

Inbound conversational replies are already protected by family-collapsed
command/reply claims and stay untouched except for the stand-down gates
in #4/#6.

## The down-detector (new: `nomorals/social/chat/bot_down.py`)

`BotDownDetector` — one sustained, multi-signal verdict per BotFather
bot (`telegram-bot`, `telegram-personal`).

- **Signals per probe round:** (A) the adapter's `liveness()` (poll
  staleness, ≥120 s), (B) a periodic `getMe` round-trip
  (`TelegramBotAdapter.probe_get_me()`, new; boot-only today).
  A round **fails only when BOTH signals fail** — a slow or busy bot
  (polls completing, claims arriving late) never counts as down.
  `getMe` classifies the failure: `token_invalid` (401),
  `conflict_409`, `unreachable` (network/timeout), other API errors.
- **Sustained verdict:** DOWN only after `NM_TELEGRAM_BOT_DOWN_PROBES`
  (default 2) consecutive failed rounds, spaced at least
  `NM_TELEGRAM_BOT_DOWN_PROBE_INTERVAL_S` (default 30 s) apart. One
  failed round is "suspect", never down. One successful round flips
  back to UP immediately — recovery is instant.
- **Boot-safe:** an adapter whose thread never started and never gave
  up yields "unknown" (not down) — the bot may just be starting.
  `_gave_up` (crash budget exhausted) counts as a failed signal.
- **Visibility:** every transition is logged loudly and recorded via
  `record_failure`; `status()` reports per-bot verdict, since, reason,
  probe counts; `gateway.status()` gains a `"_bot_down"` section.
- **Config:** `NM_TELEGRAM_BOT_FIRST` (default 1 — the user's rule),
  `NM_TELEGRAM_USERBOT_FALLBACK` (default 1 — userbot may cover when
  the bots are really down), plus the two probe knobs above. Mirrored
  in `ChatSettings` (`telegram_bot_first`,
  `telegram_userbot_fallback`, `telegram_bot_down_probes`,
  `telegram_bot_down_probe_interval_s`) and passed into the gateway
  at construction; env is the fallback when no settings are passed.

## What changes where

1. **`bot_down.py` (new)** — detector + `pick_telegram_targets()`
   (pure single-sender selection over resolved owner targets:
   preference `telegram-bot` → `telegram-personal` → `telegram`;
   the userbot is picked only when no bot target exists/running or
   the detector says the bots are down; explicit `platform:id`
   targets pass through untouched; non-Telegram families untouched).
2. **`telegram.py`** — `TelegramBotAdapter.probe_get_me()` (never
   raises; records `_last_getme_ok_at` / `_last_getme_error`).
3. **`gateway.py`** — gateway owns `self.bot_down` (built in
   `__init__`, reads live adapters); `status()` gains `"_bot_down"`;
   `send()` warns when the `platform` argument disagrees with
   `chat.platform` (the ignored-argument trap); constructor gains
   the four knob params.
4. **`notifier.py` `_deliver`** — after target resolution, collapse
   each bare-source Telegram-family group to one sender via
   `pick_telegram_targets()`; stood-down userbot targets are
   recorded as `skipped` attempts with the reason ("stood down —
   bot-first arbitration: <bot> owns this chat (bots_down=...)")
   and logged. Discord / other families send as before. Redelivery
   inherits the fix through `_deliver`.
5. **`runtime.py` `_command_arbitration`** — the three
   verified-present stand-downs (addressed-to-bot in group, game
   command, group rule 3) only stand down when the bot is **not**
   proven down (`_bot_proven_down()` helper, fail-open False when
   no detector exists). A proven-down bot falls through to
   defer/claim race, so the userbot can answer.
6. **`runtime_group.py` `_claim_system_send`** — the gapfix192
   instant stand-down gets the same `not _bot_proven_down()` guard.
7. **`owner_replies.py`** — ledger keys are family-collapsed for
   the Telegram family (`telegram-bot:-123` and `telegram:-123`
   are one room), so the userbot's own-echo suppresses a bot-side
   turn in the same group (closes path #3). Commands never consult
   the ledger, so command handling is unaffected.
8. **`group_broadcast.py` `obroadcast`** — same numeric room under
   two Telegram platform keys is sent once (bot platform wins);
   the dedupe lives in `broadcast_targets`, so the preview and the
   live run agree on the room list (the dropped key simply never
   appears as a target).
9. **`config.py`** — the four new `ChatSettings` fields + env map.

Deliberately NOT changed: `two_bots.py` (dead in production — any
fix wired only there changes nothing live); `gateway.send`'s
adapter lookup (still by `chat.platform` — the caller owns the
`ChatRef`); inbound claim machinery (already correct).

## Verification

`tests/test_duplicate_sends.py` — one test per path: notifier
bot-only send; notifier userbot fallback when bots proven down;
no userbot fan-out when a bot send fails; redelivery no fan-out;
detector single-failure ≠ down, sustained failures = down,
one success = up again, slow bot ≠ down, `getMe` 401 = down
(token_invalid); arbitration verified-present + bot down → userbot
handles; verified-present + bot up → stands down; ledger
family-collapse; broadcast single-send. Boot check: `Devon: ready`
in an isolated `NM_HOME`.
