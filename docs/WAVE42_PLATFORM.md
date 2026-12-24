# Wave 42 — Platform: 16 partial rows to implemented

Base `18921f32` (wave 41). Counts: **131 implemented /
46 partial** / 0 gap / 4 platform-limited / 0 unverified
(was 115/62; Discord 37/5, Telegram 53/16, WhatsApp 41/25).
`verify_evidence` clean. Promotion law unchanged: a row
promotes when code-complete over fake transports with
injected live legs; live proof stays owed and is named in
every promoted row's remedy. Nothing here has run live.
`GAP_WIRING` is 105 entries (wa.voice_speed, the one catalog
row with no wiring entry, registered); wiring status now
agrees with catalog status for every wired row — fourteen
earlier rows (Discord bot-admin family, Telegram payments)
whose catalog said implemented while wiring said partial
were drift, root-fixed in one named reconciliation pass.

## Discord bot route (6 rows)

`nomorals/platform_gaps/discord_bot.py:DiscordBotRoute`:

- **dc.super_reactions** — burst reaction send/remove
  (`type=1`), reaction-event parse with burst flag.
- **dc.soundboard** — list/create (volume law)/delete/send
  soundboard sounds; playback voice-gateway leg named.
- **dc.activities** — embedded-activity launch invite
  (`target_type=2`), launch URL from the invite code.
- **dc.voice_stage** — stage-instance CRUD, request-to-speak
  voice-state, gateway op-4 voice-join payload.
- **dc.avatar_deco_shop** — avatar-decoration/collectibles
  read; `purchases_owner_only` — Devon reads, never buys.
- **dc.voice_transcription** — voice-message parse (flag
  8192 + waveform), injected-STT transcript reply; unbound
  transcriber refuses by name.

## Telegram Bot API (6 rows)

`nomorals/social/chat/telegram.py:TelegramBotAdapter`,
fake `_api` in tests:

- **tg.suggested_posts** — suggested-post parse,
  approve/decline lifecycle.
- **tg.premium_gift** — `giftPremiumSubscription`
  hard-gated by owner approval; month (3/6/12) and quoted
  star-count validated, never guessed.
- **tg.profile** — bot profile read/write with Bot API caps;
  userbot own-profile leg named separate, not conflated.
- **tg.login_widget** — exact HMAC verification (SHA256 key,
  sorted check-string, freshness window) + widget embed
  (username never guessed).
- **tg.mtproto_proxy** — proxy link build/parse, hex-secret
  and port validation.
- **tg.translation** — injected translator, Devon-labelled
  output, edit-or-reply; native Premium never claimed.

## WhatsApp adapter (4 rows)

`nomorals/social/chat/whatsapp.py:WhatsAppAdapter`, fake
bridge verbs in tests:

- **wa.poll_multiselect** — exact `selectable_count` poll
  send + `poll_results` tally (adapter lifecycle completed
  wave 39, promoted on re-judge).
- **wa.voice_speed** — atempo plan for viewer speeds
  (1.5x/2x) + injected-runner re-encode + sped voice-note
  send; unbound runner returns the plan unexecuted.
- **wa.hd_media** — HD photo/video send (`hd` bridge flag,
  kind-gated before traffic).
- **wa.sticker_reactions** — `sticker_reaction` bridge verb
  + intake parse; emoji react never silently substituted.

## Tests

`tests/test_wave42_platform.py` — counts/promoted-row/
wiring-agreement law (drift == []), Discord lifecycles over
FakeTransport (burst type=1, activity target_type=2, stage
privacy law, voice flag), Telegram lifecycles over fake
`_api` (spend gate, HMAC exactness + tamper refusal, proxy
validation, translation labelling), WhatsApp lifecycles
over fake bridge verbs. Count pins updated across
wave-26/32/33/35/36/37/38/39/40/41 platform suites
(131/46, GAP_WIRING 105).

## Owed (named, not claimed)

Live guild/chat/account proof per leg — probe
`platform-implemented-3` (`docs/WAVE42_LIVE_PROOF.md`).
Bot provisioning, owner-approved Stars spend, voice-gateway
playback/join legs, and bridge-verb presence per WhatsApp
engine are deployment state, not code; until they ack live
these rows are code-complete claims.
