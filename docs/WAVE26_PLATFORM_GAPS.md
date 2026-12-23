# Wave 26 — Platform gaps implemented code-side (builder D)

Top feasible gaps from `docs/WAVE25_PLATFORM_PARITY.md` across all
three platforms, implemented as a real department package —
`nomorals/platform_gaps/` — over one fake-able transport seam
(`common.py`: `GapTransport.request(method, payload)`, `FakeTransport`
with queued responses, failure arming, and secret-key redaction in
recorded calls). No platform SDK imports, no sockets, no credential
values (Discord bot token is a secret-store *reference*; webhook
tokens are redacted in call records; the Telegram bot token in
login-widget verification is used transiently, never stored).

**Honesty status:** this is code-side evidence only. Nothing is wired
into the live adapters (`whatsapp.py` / `telegram.py` / `discord.py`
untouched) and nothing is live-proofed, so every lifted catalog row
lands on **`partial`**, never `implemented`. Each row's remedy names
the remaining leg: wire into adapter + live proof (plus, for Discord,
provision a bot account).

## Counts before / after (181 features, `verify_evidence` drift-free)

| | implemented | partial | gap | platform-limited | unverified |
|---|---:|---:|---:|---:|---:|
| Before (wave 25) | 72 | 41 | 54 | 6 | 8 |
| After (wave 26) | 72 | **65** | **32** | **4** | 8 |

Per platform gaps: WhatsApp 14 → 8, Telegram 18 → 11, Discord
22 → 13 and Discord platform-limited 2 → 0 (the bot-account route
scaffold lifts slash commands + autocomplete/context-menu out of
platform-limited code-side). 25 rows updated: 22 gap → partial,
2 platform-limited → partial, 1 partial (dc.components) re-evidenced
from text-button fallback to native component builders. Every
updated row's probe regex matches its new probe file
(`nomorals/platform_gaps/{whatsapp,telegram,discord_bot}.py`);
`python -m nomorals.tech_radar.platform_parity --verify-root .`
reports no drift.

## WhatsApp — `platform_gaps/whatsapp.py` (`WhatsAppGapService`)

Bridge-shaped `wa.*` verbs a Baileys/whatsmeow leg would implement.

- **Business quick replies** (`wa.business_quick_replies`): saved-reply
  CRUD with `/shortcut` validation, `{variable}` rendering (missing
  variables refuse), keyword suggestion, send, and the app-state
  `quickReplies` sync payload shape.
- **Away/greeting automation** (`wa.business_away_greeting`):
  business-hours window (incl. overnight wrap, UTC offset), greeting
  for first contact inside hours, away outside hours, per-chat
  cooldown anti-loop; pure `decide_auto_reply` + `handle_inbound`.
- **Live location** (`wa.live_location`): start/update/stop sessions,
  coordinate + 8h-duration validation, expiry sweep with honest stop
  (expired sessions cannot be revived by an update).
- **Group events** (`wa.group_events`): create (event-message shape),
  RSVP going/maybe/declined with change-of-mind, roster, cancel,
  RSVP-closed-after-end.
- **Catalog cart/orders** (`wa.catalog_cart_orders`): cart with
  minor-unit totals, checkout → order-message, inbound order intake
  parsing, order status flow with no-backwards/final-state guards.
- **Voice-note speed** (`wa.voice_speed`): Devon-side equivalent —
  ffmpeg `atempo` re-encode plan for 1.5x/2x (native is viewer-side;
  labelled as such, argv returned, never executed here).

Still WA gaps: status music/collage, sticker annotations, channel
monetization, Flows, click-to-WhatsApp ads, chat lock, passkeys,
Meta avatar/AI hub. Platform-limited unchanged: status 2x, template
messages, calls.

## Telegram — `platform_gaps/telegram.py` (`TelegramGapService`)

Bot API-shaped verbs (`sendChecklist`, `sendMessage`, …).

- **Checklists** (`tg.checklists`): InputChecklist builder (task cap,
  others-can-add/mark-done), send, toggle with completed-by, progress.
- **Message effects** (`tg.message_effects`): named registry of real
  platform `message_effect_id`s — ids are never fabricated; sending an
  unregistered effect refuses.
- **Link-preview control** (`tg.link_preview_control`):
  `LinkPreviewOptions` (disable / prefer-small / prefer-large /
  show-above-text / url) with mutual-exclusion validation, wired into
  `send_text`; legacy `disable_web_page_preview` maps onto it.
- **Deep links** (`tg.deep_links`): build `?start=` / `?startgroup=` /
  `?startapp=` links with Bot API param validation (1–64,
  `[A-Za-z0-9_-]`), parse t.me links + `/start` payloads, attribution
  (`ref_<who>__src_<where>`), longest-prefix start-handler routing.
- **Protected content** (`tg.protected_content`): `protect_content`
  send + `may_forward` inbound guard (protect/no-forward semantics).
- **Login widget** (`tg.login_widget`): exact platform verification —
  SHA256(bot_token) secret, HMAC-SHA256 data-check-string,
  `auth_date` freshness window. Pure logic, no transport.
- **Suggested posts** (`tg.suggested_posts`): approve (optional
  send_date) / decline (optional comment).

Still TG gaps: live stories, direct-messages channel, paid
reactions/media, collectible gifts, Passport, games, MTProto proxy,
voice chats, affiliate, fact-check, AI editor. Platform-limited
unchanged: secret chats.

## Discord — `platform_gaps/discord_bot.py` (`DiscordBotRoute`)

The bot-account route beside the user client (best-route: bot-only
features here, user route keeps the rest). REST-shaped paths.

- **Slash commands** (`dc.slash_commands`, was platform-limited):
  `SlashCommand`/`CommandOption` validation (name charset, 25-option
  cap, required-before-optional, autocomplete-vs-choices), bulk sync
  global/guild, interaction dispatch (unknown → ephemeral reply,
  ping → pong).
- **Autocomplete & context menu** (`dc.autocomplete_context_menu`,
  was platform-limited): autocomplete handler + focused-option
  choices (25 cap), user/message command types.
- **Components** (`dc.components`, re-evidenced): button / select-menu
  / modal builders with platform caps (custom_id ≤ 100, 5 rows × 5),
  send-with-components. User-route text buttons stay the labelled
  fallback.
- **AutoMod** (`dc.automod`): keyword-trigger rules, block/alert/
  timeout actions (alert requires channel), exempt roles, list/delete.
- **Audit log** (`dc.audit_log`): fetch with action-type filter +
  limit validation, summarize by action/user for the moderation
  ledger.
- **Roles & overwrites** (`dc.roles_permissions`): permission-bit
  table, create/assign/remove role, `permission_overwrite` set, and
  `compute_permissions` resolution (administrator bypass).
- **Pinned** (`dc.pinned`): pin/unpin/list.
- **Webhooks** (`dc.webhooks`): create (token presence only, never
  surfaced), send with username/embeds (10 cap), delete; token
  redacted in transport records.
- **Invites / slowmode** (`dc.invites_slowmode_admin`): invite
  create/list/revoke with `discord.gg` URL, slowmode 0–21600s.
- **Scheduled events** (`dc.events`): external event create
  (location + end required) / list.
- **Forum & media channels** (`dc.forum_channels`,
  `dc.media_channels`): channel types 15/16, forum tags (20 cap),
  forum posts with applied tags (5 cap).

Still Discord gaps: super reactions, voice/stage, soundboard,
activities, onboarding, discovery, boosts/Nitro, message effects,
avatar-deco shop, quests/Orbs, Family Center, clips/remix, Clyde.

## Tests

`tests/test_wave26_platform_gaps.py` — 20 isolated tests, fake
transport only (WA lifecycle/automation windows/live-location expiry/
RSVP/cart totals/atempo plan; TG checklist/effects/link-preview/
deep-link routing/login-widget HMAC vs tamper+staleness/suggested
posts; Discord slash+autocomplete dispatch/components/automod+audit+
roles/pinned+webhook-redaction+invites+slowmode/events+forum+media;
transport failure+redaction; parity counts before/after; every
upgraded row partial with probe matching its probe file; whole
catalog drift-free). Run with wave-25 parity tests: **30 passed**.

## Owed (named, not claimed)

Adapter wiring (`whatsapp.py` bridge verbs, `telegram.py` bot send
path + `/start` intake, Discord gateway leg + bot-account
provisioning), live proof per feature, persistence leg for WA
saved replies/automation/rosters/carts (`snapshot()` provided),
real Telegram effect-id registration from platform/owner config.
