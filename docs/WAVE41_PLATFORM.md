# Wave 41 — Platform: 19 partial rows to implemented

Base `e1bb75c0` (wave 40). Counts: **115 implemented /
62 partial** / 0 gap / 4 platform-limited / 0 unverified
(was 96/81; Discord 31/11, Telegram 47/22, WhatsApp 37/29).
`verify_evidence` clean. Promotion law unchanged: a row
promotes when code-complete over fake transports with
injected live legs; live proof stays owed and is named in
every promoted row's remedy. Nothing here has run live.
`GAP_WIRING` stays 104 entries; the 19 promoted rows now
carry `status="implemented"` there too, and the checklist
wiring method is corrected to the real Bot API name
`editMessageChecklist` (was `editChecklist`).

## Discord bot route (9 rows)

`nomorals/platform_gaps/discord_bot.py:DiscordBotRoute`:

- **dc.stickers_emoji** — emoji + sticker CRUD, 1–3 sticker
  send, custom-emoji markup/parse, sticker-message parse.
- **dc.onboarding_welcome** — get/modify onboarding (prompt/
  option caps, mode 0/1) + welcome screen (≤5 channels).
- **dc.discovery** — discovery metadata get/modify (keyword
  caps) + discovery health read.
- **dc.boosts_nitro** — boost state/perk gate from
  premium_tier; `grants_boosts=False` always — Devon reads
  perks, never grants boosts.
- **dc.history_search** — channel history (limit 1–100, one
  cursor), guild search (filters, limit/offset law),
  indexing-aware result parse.
- **dc.markdown_spoiler_silent** — markdown composer +
  formatted send with `SUPPRESS_NOTIFICATIONS` (1<<12),
  suppress-embeds, `allowed_mentions={"parse": []}` default.
- **dc.forward** — native forward via `message_reference`
  type 1 + forward-snapshot parse.
- **dc.presence_status** — gateway op-3 presence payload
  (status/activity validation) + presence-update parse.
- **dc.new_member_welcome** — member-join parse + welcome
  send, mentions restricted to the welcomed user.

## Telegram Bot API (10 rows)

`nomorals/social/chat/telegram.py:TelegramBotAdapter`,
fake `_api` in tests:

- **tg.checklists** — send/edit checklist, hard-gated on
  `business_connection_id` by name (Bot API checklists are a
  business-account surface; never faked as a text list).
- **tg.gifts** — available gifts, send gift hard-gated by
  `owner_approved=True` (spends Stars), received-gift parse.
- **tg.boosts** — `getUserChatBoosts` read + perk gate;
  giving named userbot-only.
- **tg.business_connection** — connection/rights read,
  rights-gated send-as-business, read/delete business
  messages.
- **tg.paid_reactions_stars** — paid media hard-gated by
  owner approval, paid-media/purchased/paid-reaction parses.
- **tg.games** — send game, set score, high scores,
  game-callback parse.
- **tg.message_effects** — send with a real effect id
  (required, never invented) + effect parse.
- **tg.protected_content** — protected send +
  `may_forward` honours `has_protected_content`.
- **tg.link_preview_control** — preview options with
  small/large conflict validation.
- **tg.deep_links** — build (bot username never guessed),
  parse, and route `/start` payloads.

## Tests

`tests/test_wave41_platform.py` — counts/promoted-row/
wiring law, full Discord lifecycles over FakeTransport
(incl. silent flags 4096, forward reference type 1, welcome
mention scope, validation refusals), Telegram lifecycles
over fake `_api` (incl. owner-approval, business-connection,
deep-link and conflict refusal gates). Count pins updated
across wave-26/32/33/35/36/37/38/39/40 platform suites
(115/62).

## Owed (named, not claimed)

Live guild/chat proof per leg — probe
`platform-implemented-2` (`docs/WAVE41_LIVE_PROOF.md`).
Bot provisioning, business-account connection, BotFather
game registration/hosting, and owner-approved Stars spends
are deployment/owner state, not code; until they ack live
these rows are code-complete claims.
