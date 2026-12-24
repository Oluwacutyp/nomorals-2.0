# Wave 44 — Platform: 12 partial rows to implemented

Base `1df486ef` (wave 43). Counts: **159 implemented /
18 partial** / 0 gap / 4 platform-limited / 0 unverified
(was 147/30; Discord 38/4, Telegram 63/6, WhatsApp 58/8).
`verify_evidence` clean. Promotion law unchanged: code-complete
over fake transports with injected live legs; live proof owed,
named in every promoted row's remedy. Nothing here has run live.

New department: `nomorals/platform_gaps/wave44_partial.py`,
composing the wave-32/37/38/39 services and supplying the leg
each row was missing. Unbound legs refuse by name; Devon
equivalents stay labelled (`native_*` False).

## WhatsApp (7 rows)

- **wa.status_music_collage** — plan → injected render leg →
  `status_send`; `parse_status_music` intake. Native music
  picker never claimed.
- **wa.sticker_maker** — render sources to 512×512 webp law →
  validate (defects named) → send pack; pack-message intake.
- **wa.view_once_receive** — intake parse (media never carried)
  into the open-once guard; tenant-sealed, hash-only audit.
- **wa.click_to_whatsapp_ads** — first-touch attribution +
  deduped conversion ledger + funnel report; organic
  conversions stay unattributed; ads side stays Meta.
- **wa.voice_transcription** — injected STT, deduped per
  message, Devon-labelled inline surface.
- **wa.reminders** — set/snooze/cancel/due + exactly-once fire
  with firing report, labelled non-native.
- **wa.ai_summary_translate** — chunked summary (combine
  partials) + translate-and-send over injected LLM legs,
  token-protected, labelled non-Meta-AI.

## Telegram (4 rows)

- **tg.privacy** — fetch all categories + set with
  verify-after-write re-read, over an injected userbot leg;
  bot-route blindness named when unbound.
- **tg.voice_chats** — join/mute-speak/leave lifecycle over an
  injected media leg; unbound refuses, no fake presence.
- **tg.live_streams** — start/stop over an injected MTProto/
  RTMP leg with announce; stream keys refused unread.
- **tg.collectible_usernames** — valuation history + threshold
  crossing alerts (once per crossing); bid only through the
  owner guard (confirm + ceiling) into a bound Fragment leg.

## Discord (1 row)

- **dc.clips_remix** — clip plan → injected render leg → send,
  remix effects/captions plan, native clip intake; labelled
  Devon pipeline, not native Clips.

## Still partial, by name (18)

Guidance / recognition / owner-client surfaces Devon cannot
express code-side, however complete the Devon side is:
`wa.sticker_annotations`, `wa.channel_stats`,
`wa.channel_monetization`, `wa.chat_lock`, `wa.usernames`,
`wa.passkeys`, `wa.avatar`, `wa.encrypted_backup`,
`tg.live_stories`, `tg.direct_messages_channel`, `tg.passport`,
`tg.two_step`, `tg.fact_check`, `tg.newer_platform_bets`,
`dc.message_effects`, `dc.quests_orbs`, `dc.family_center`,
`dc.clyde_ai`. Each keeps its named remedy/radar watch.

## Parked: Telegram Serverless (future route only)

Stephanie parked Telegram Serverless (2026-12-24). Recorded in
`nomorals/tech_radar/platform_parity.py:PARKED_ROUTES` as a
radar note only: **no build, no catalog row, no dependency.**
Devon's speed work proceeds on the Bot API / MTProto userbot
routes already running and must earn its speed without a
serverless route. Radar re-checks the surface; unparking is
Stephanie's explicit call.

## Tests

`tests/test_wave44_platform.py` — counts/promoted/still-partial
law, parked-route law, and every lifecycle above over fake
transports + fake injected legs, including unbound refusals,
dedupe, exactly-once firing, verify-after-write, and secret
refusal. (Run directly in this environment: no pytest
installed; all 6 test functions pass.)

## Owed (named, not claimed)

- Live proof per leg on real accounts/bridges/routes.
- Integrator: flip the 12 promoted rows in `GAP_WIRING`
  (`social/chat/transport_seams.py`, outside builder D scope)
  to `implemented`, and update count pins 147/30 → 159/18
  (Discord 38, Telegram 63, WhatsApp 58) in the wave-26/32/33/
  35/36/37/38/39/40/41/42/43 platform suites + census/README.
- Binding the injected legs (renderer, STT, LLM, userbot
  privacy, group-call media, RTMP, Fragment) is deployment
  state, not code.
