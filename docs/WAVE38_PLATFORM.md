# Wave 38 — Platform partials, further ten (last department-less)

Base `7356fa76` (wave 37). The last ten `partial` parity rows
whose evidence pointed at shared chat code now have a department
in `nomorals/platform_gaps/further_partial.py`, registered in
`transport_seams.GAP_WIRING` (86 → 96), constructed by
`build_gap_services` (`whatsapp_further`/`telegram_further`/
`discord_further`), parity evidence/probe re-judged
(`verify_evidence` clean). All ten stay `partial` (82 implemented
/ 87 partial unchanged), each with `why_partial` + `live_owed`,
tenant-sealed ledgers/learning, buttons as declared data, fake
transports only in tests. `wa.send_text` bridge translation now
carries `interactive`/`interactive_fallback_for`/`reminder_id`/
`ai_summary_of` through the real `send` verb.

## Rows

- **wa.list_messages** — native-law list validation (≤10 rows,
  24-char titles, unique ids; defects named), send with
  per-tenant ack learning: 3 consecutive unacked interactive
  sends flip that tenant to the numbered-text fallback, a real
  tap proves rendering and restores the form. Tenants never
  share counters.
- **wa.buttons** — quick-reply (≤3, 20-char titles) + CTA
  url/call/copy-code validation, same ack learning/fallback.
- **wa.reminders** — Devon reminder ledger labelled
  `native=False`: set/snooze/cancel/due, fire-once over the
  seam, tenant-sealed (another tenant's reminder is unknown).
- **wa.ai_summary_translate** — injected Devon summarizer/
  translator, labelled not Meta AI, protected tokens
  (mentions/URLs/commands) masked and restored, unbound
  refuses by name (never echoes source as summary/translation).
- **tg.voice_transcription** — Devon STT surface labelled vs
  Premium, language/confidence, Full text/Translate buttons,
  unbound refuses.
- **tg.profile** — bot profile read/write with Bot API limits
  enforced pre-send (64/512/120); userbot own-profile set
  named `userbot_route_unbound`, never faked through the bot.
- **tg.privacy** — read/write split named per category
  (10 categories, malformed rows dropped, absence `None`),
  bot can neither read nor write; writes refuse by name.
- **tg.giveaways** — native giveaway intake (ordinary messages
  never upgraded) + labelled Devon draw: tenant-sealed
  entrants, duplicate-safe entry, seeded reproducible winners,
  shortfall named, never phantom winners.
- **tg.collectible_usernames** — collectible parse + read-only
  tenant watchlist; bids refused at every level (owner guard →
  ceiling → `fragment_route_unbound`), `moved=0` always.
- **dc.markdown_spoiler_silent** — spoiler wrap + silent flag
  (4096) compose with markdown escaping (a member's `||`
  cannot break out), plain twin, formatting audit,
  `allowed_mentions` empty on send.

## Tests

`tests/test_wave38_platform.py` — 8 tests, fake transports only.
Adjacent wave-32/33/35/36/37 platform suites re-run; GAP_WIRING
pins updated 86 → 96.

## Owed (named, not claimed)

Live proof per row (see `FURTHER_FEATURES`): list/button
rendering + tap return per bridge/account, native remind probe,
inline summary/translate + transcript live, userbot profile/
privacy, native giveaway create/results, collectible valuation
live, spoiler/silent in a live guild (bot provisioning owed).
