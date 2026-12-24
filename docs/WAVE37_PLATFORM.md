# Wave 37 — Platform partials, deeper ten + wave-36 registration

Base `703f4f92` (wave 36). Two moves:

1. **Integrator debt paid**: wave-36's ten `next_partial` rows are
   now registered in `transport_seams.GAP_WIRING` (66 → 86 with
   wave 37), constructed by `build_gap_services`
   (`whatsapp_next`/`telegram_next`/`discord_next`), and the new
   `wa.*` verbs translate to real bridge verbs:
   `wa.channel_info` → `channel_info`, `wa.channel_posts` →
   `channel_fetch` (whatsapp.py `fetch_channel_posts`),
   `wa.blocklist` → `blocklist` (jid+action, the real shape),
   `wa.report_contact` → `report_contact` labelled
   `shape_unverified` on the cmd. `wave26_adapters.BRIDGE_VERBS`
   + required-field gates mirror the new verbs, so validation
   passes before a bridge ever sees them.
2. **Deeper ten**: the next ten department-less `partial` rows in
   `nomorals/platform_gaps/deeper_partial.py`, same honest-partial
   law — all ten stay `partial` in the catalog (82 implemented /
   87 partial unchanged), each with `why_partial` + `live_owed`,
   parity evidence/probe re-judged to point at the department
   (`verify_evidence` clean), tenant-sealed ledgers/guards/caches,
   buttons as declared data, no spend without
   `confirm_spend=True` + a stated ceiling.

## Rows

- **wa.sticker_maker** — pack manifest parity-checked against
  native law (3–30 stickers, 512×512 webp, tray, publisher, emoji
  tags; defects named, not exceptions), send via `wa.send_media`
  with pack metadata riding the bridge cmd;
  `native_metadata=False`.
- **wa.view_once_receive** — open-once guard: hash-only records,
  first open wins, second open / save / forward / download
  refused by name, expiry, tenant-sealed, `media_persisted=0`
  audit. Shared with tg TTL.
- **wa.broadcast_lists** — labelled fan-out equivalent
  (`native_broadcast=False`): refuses without
  `confirm_fanout=True`, per-tenant opt-outs skipped, pacing
  declared, per-recipient receipts, mid-fan-out failure stops
  and names who already got it.
- **wa.voice_transcription** — Devon STT surfaced inline,
  labelled (`native_transcription=False`), language/confidence,
  Full text / Translate / Summarise buttons.
- **tg.gifts** — `getAvailableGifts` parse (malformed rows
  dropped, never repaired), `sendGift` behind confirm + ceiling
  + tenant spend ledger, received-gift intake (ordinary messages
  never upgraded).
- **tg.boosts** — `getUserChatBoosts` + boost-update parse,
  perk gate math; giving a boost named userbot-only
  (`can_give_boost=False`).
- **tg.view_once_ttl** — TTL media send shape (bot labelled
  non-native, userbot native), receive guard never persists
  past the timer.
- **tg.translation** — one-tap translate button affordance;
  translation via injected translator with protected tokens
  (mentions/URLs/commands/hashtags/$tickers) masked and
  restored, per-tenant cache, refuses by name without a
  translator (never echoes source as translation).
- **dc.voice_transcription** — voice-message intake (flag 8192 /
  waveform; plain attachments never upgraded), transcript
  surface with component buttons.
- **dc.new_member_welcome** — generated welcome copy (seeded
  tenant+member+day, plain twin), Rules/Intro/Game buttons,
  raid-burst throttle that holds (never drops) welcomes past
  the burst limit, per tenant.

## Tests

`tests/test_wave37_platform.py` — 13 tests, fake transports only.
Adjacent wave-32/33/35/36 platform suites re-run; GAP_WIRING
count pins updated 66 → 86 in those files.

## Owed (named, not claimed)

Live proof per row (see `DEEPER_FEATURES`): native pack metadata
+ bridge send, view-once receive on both bridges, native
broadcast-list probe, inline transcript live, owner-approved
gift, boost intake + userbot give, TTL per route, translate
affordance live, Discord transcript + join-triggered welcome in
a live guild (bot provisioning still owed). Remaining partial
rows keep remedies + radar signals.
