# Wave 35 — Platform partial → implemented, top 10 (builder C)

Base `de91f6c7` (wave 34). Audit of the 97 `partial` rows in the
parity catalog (`nomorals/tech_radar/platform_parity.py`): most are
partial for a reason code cannot remove — a labelled Devon
equivalent, recognition-only intake, guidance/attestation, or a
native leg that needs a media/gateway/account surface. This wave
promotes the **top 10 whose native leg is code-completable**, in one
new department, `nomorals/platform_gaps/top_partial.py`, constructed
by `build_gap_services()` as `whatsapp_top` / `telegram_top` /
`discord_top` over the transport-seams pool (fake default, injected
live legs). `GAP_WIRING` grows 56 → 66, the 10 new rows carrying
`status="implemented"`.

**Honest-cell rule (the audit criterion, now in `common.py`):** a
row is `implemented` only when the native feature is code-complete
on both legs that exist for it — send/act **and** receive/parse, or
the full lifecycle — in the platform's own wire shape, wired over
the pool, with malformed shapes refused before transport traffic.
That matches the catalog's standing definition (`implemented` =
"code path exists", grep/probe-verified); **live proof stays named
in every promoted row's remedy and `live_owed`**, exactly as for
the other implemented rows. Nothing here is live-proofed, and no
equivalent is relabelled native.

**Stayed partial on purpose (sample of the audit):**
`wa.chat_lock` / `wa.voice_speed` / `tg.ai_editor` (Devon
equivalents — native surface is viewer/composer UI),
`tg.fact_check` (recognition-only, apply refuses),
`wa.passkeys` / `dc.family_center` (guidance/attestation),
`tg.voice_chats` / `dc.voice_stage` (join/speak media leg owed),
`dc.message_effects` (native send shape unprobed),
`wa.channel_stats` (bridges expose follower count, not native
insights — exposing half is still partial),
`dc.stickers_emoji` / `dc.forward` / `dc.presence_status` /
`dc.history_search` (next in queue; user-route shapes unprobed).

## Counts before / after (`verify_evidence` drift-free, 181)

| | implemented | partial | gap | platform-limited | unverified |
|---|---:|---:|---:|---:|---:|
| Before (wave 33/34) | 72 | 97 | 0 | 4 | 8 |
| After (wave 35) | **82** | **87** | 0 | 4 | 8 |

WhatsApp 35→37 implemented, Telegram 31→35, Discord 6→10.
Promoted rows stop emitting radar signals (implemented rows never
do); the 87 remaining partials still emit.

## WhatsApp

- **Voice status** (`wa.status_voice`): explicit
  `send_voice_status` — the named entry the remedy asked for —
  over the bridges' real `status_send` verb with
  `media_kind="voice"`/`ptt`/`duration_s` now preserved through
  `wa_gap_bridge_cmd` (60s platform ceiling enforced, audience
  list), plus `parse_voice_status` recognition (status broadcast +
  ptt audio; plain audio status and chat voice notes return None,
  never upgraded).
- **Invite links** (`wa.invite_links`): full lifecycle —
  `fetch_invite_link` via bridge `group_info` (the fetch/create leg
  named missing; no link in reply is reported, never invented),
  `revoke_invite_link` (revoke + fresh link), `join_via_invite`
  with link/code normalization and bridge state passthrough
  (`joined`/`already_member`/`approval_pending` never relabelled).
  `wa.group_info` / `wa.group_revoke_invite` / `wa.group_join_link`
  bridge translations added; the three real admin verbs join
  `BRIDGE_VERBS`/`_VERB_REQUIRED` in `wave26_adapters.py`.

## Telegram

- **Dice** (`tg.dice`): `sendDice` for all six emoji with
  per-emoji value ranges (🎲🎯🎳 1–6, 🏀⚽ 1–5, 🎰 1–64);
  `parse_dice` read-back refuses impossible values (fairness
  proofs never record them); a response without a value is
  `value_proven=False`, not invented. Roll ledger in `snapshot()`.
- **Spoiler** (`tg.spoiler`): text spoiler entities with correct
  **UTF-16 offsets** (emoji before a span cannot shift it),
  `has_spoiler` media send (photo/video/animation) with caption
  spoiler entities, and intake span parsing (entities +
  `has_media_spoiler`).
- **Mini Apps** (`tg.mini_apps`): `web_app` inline/reply buttons,
  `setChatMenuButton` web_app menu, `answerWebAppQuery`, and
  **exact initData validation** (`WebAppData` HMAC secret,
  sorted data-check-string, constant-time compare, auth_date
  freshness) — the hosted-page leg's server half; token is a key
  only, never stored. In-chat `/miniapp` stays the cross-platform
  equivalent.
- **Webhook** (`tg.webhook_polling`): the webhook leg beside
  polling — `setWebhook` (https, secret-token charset,
  allowed_updates whitelist, max_connections, drop-pending),
  `deleteWebhook`, `getWebhookInfo`, constant-time
  `X-Telegram-Bot-Api-Secret-Token` verification (no secret
  configured = refuse), and intake with update_id
  dedupe/drop-pending watermark (replays acknowledged-and-dropped,
  never reprocessed). Secret never recorded (transport redaction +
  snapshot carries only `webhook_secret_set`).

## Discord

- **Embeds** (`dc.embeds`): `Embed` builder enforcing the
  platform's own limits (title 256 / description 4096 / 25 fields /
  field 256+1024 / footer 2048 / author 256 / 6000 total / color
  range / https media), send over REST, `parse_embed` intake.
- **Polls** (`dc.polls`): create (question ≤300, 1–10 distinct
  answers ≤55, duration 1–768h, multiselect, layout 1), expire,
  per-answer voters (limit/after), and results parsing
  (answer_counts merged onto answers, finalized flag).
- **Threads** (`dc.threads`): create from message and standalone
  (public 11 / private 12 / announcement 10, auto-archive
  60/1440/4320/10080 enforced, private `invitable`), modify
  (archive/lock — lock implies archive — rename, slowmode),
  join/leave `@me`, active + archived listing, `parse_thread`
  (non-thread channels return None).
- **Voice messages** (`dc.voice_messages`): native send shape —
  `IS_VOICE_MESSAGE` flag 8192 + attachment with `duration_secs`
  and base64 amplitude waveform (bytes or base64 in, validated
  1–256 samples, audio extension gate); recognition keys on the
  flag, plain audio attachments never upgraded.

## Wiring

- `build_gap_services()` constructs the three `*_top` departments
  (partial-boot safe: absent platform → `None`, named in
  `missing_platforms`); `PROMOTED_FEATURES` in `top_partial.py` is
  the machine-readable registry (feature → live proof owed),
  mirrored in catalog remedies and `GAP_WIRING.live_owed`.
- Catalog: 10 rows partial → implemented, evidence repointed to
  `top_partial.py` symbols, probes repointed and green
  (`--verify-root .`: no drift across 181).
- Count/wiring assertions updated with history noted:
  `test_wave26_platform_gaps.py`, `test_wave32_platform.py`,
  `test_wave33_platform.py` (82/87, wiring 66),
  `test_wave27_transport.py` (wiring statuses partial+implemented,
  exactly 10 implemented).

## Tests

`tests/test_wave35_platform.py` — 13 tests, fake transports only:
voice-status send/recognition + ceiling + no-upgrade, invite
lifecycle + missing-link honesty, bridge translation + verb
validation, dice ranges/read-back/unproven labelling, spoiler
UTF-16 offsets + media + intake, Mini App buttons/menu/query +
initData exact/tampered/wrong-bot/stale, webhook secret
redaction/verify/intake dedupe/drop-pending, embed limits,
poll create/expire/voters/results, thread lifecycle, voice-message
waveform/flag/no-upgrade, catalog counts + promoted-row probes +
stayed-partial cells + radar-signal behaviour, gap services over
the fake pool. Adjacent wave-25 parity + wave-26 gaps + wave-27
transport + wave-28 transport-boot + wave-32/33 platform suites
re-run green (isolated venv; wave-28 needed Pillow installed
there — environment, not product).

## Owed (named, not claimed)

Live proof per promoted row (see `PROMOTED_FEATURES`): bridge
voice-status render + invite fetch/revoke/join on both WhatsApp
bridges; sendDice/spoiler rendering, Mini App round-trip from a
hosted Devon page, and webhook delivery against a hosted endpoint
on Telegram; embed/poll/thread/voice-message proof in a live
Discord guild on the bot route (bot-account provisioning still
owed). The 87 remaining partial rows keep their remedies and radar
signals; next code-completable candidates named in the audit
sample above.
