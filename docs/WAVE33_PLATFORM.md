# Wave 33 — Platform gaps: the last 11 rows (builder D)

Base `1ec9855d` (wave 32). The parity catalog
(`nomorals/tech_radar/platform_parity.py`) had **11 gap rows** left,
all account-surface, native-media-leg, or radar-watch features.
This wave gives each the honest code-side partial that actually
exists — recognition, a labelled Devon equivalent, guidance /
attestation, or a real REST/link shape — in one new department,
`nomorals/platform_gaps/remaining.py`, constructed by
`build_gap_services()` as `whatsapp_remaining` /
`telegram_remaining` / `discord_remaining` over the transport-seams
pool (fake default, injected live legs). `GAP_WIRING` grows 45 → 56
rows. **No row is faked native, and none is claimed
`implemented`.**

**Honesty status:** code-side evidence only, nothing live-proofed,
so every lifted row lands on **`partial`**. Devon equivalents are
labelled in the API itself (`native_passkey_enrolled=False`,
`verified=False`, `native_avatar=False`, `native_live_story=False`,
`native_voice_chat=False`, `native_message_effect=False`,
`native_clyde=False`, `shape_unverified=True` where the platform
shape is unprobed), and the native actions refuse by name:
passkey enrollment, Meta-avatar creation, native live-story start,
Passport decryption, voice join/speak, native effect send, quest
reward claims, teen-account access, sending as Clyde.

**Radar/proof owed, named:** `RADAR_WATCH` in `remaining.py` is
the machine-readable registry — per row, what the tech radar keeps
watching and what live proof is owed. Each catalog remedy repeats
it (`radar: …`), each `GAP_WIRING` row carries it as `live_owed`,
and partial rows keep emitting radar signals
(`signals_for_gaps` includes `partial`), so closing the gap column
does not silence the radar.

## Counts before / after (`verify_evidence` drift-free)

| | implemented | partial | gap | platform-limited | unverified |
|---|---:|---:|---:|---:|---:|
| Before (wave 32) | 72 | 86 | 11 | 4 | 8 |
| After (wave 33) | 72 | **97** | **0** | 4 | 8 |

All 11 gap → partial: WhatsApp 2, Telegram 4, Discord 5. Gap = 0
does **not** mean native-complete: 97 partial + 4 platform-limited
+ 8 unverified rows remain open, each with its remedy/proof owed.
Platform-limited (4) and unverified (8) unchanged.

## WhatsApp

- **Passkeys** (`wa.passkeys`): setup guidance (native-app steps,
  Devon cannot enroll) sent over the real bridge `send` verb, plus
  an owner-attested recovery-hygiene checklist (passkey created,
  recovery email, two-step PIN, linked devices reviewed, backup
  codes stored) with score/missing — status
  `attested_unverified`, never `verified`.
  `enroll_passkey` refuses. Radar: bridge/app-state exposure of
  passkey state. Proof owed: owner completes native setup on a
  real account; attestation compared against app state.
- **Avatar / AI characters** (`wa.avatar`): Devon persona cards
  (traits + per-emotion stickers) as the labelled equivalent;
  persona sticker send rides the bridges' real `send_media` verb
  (new `wa.send_media` bridge translation, `media_kind`
  preserved). Shape-tolerant recognition of
  `avatar_sticker`/`meta_ai`/`ai_hub` message shapes, labelled
  `shape_unverified`. `create_native_avatar` refuses. Radar:
  bridge exposure of avatar/Meta-AI surfaces. Proof owed: live
  intake shape + persona sticker bridge proof.

## Telegram

- **Live stories** (`tg.live_stories`): shape-tolerant live-story
  recognition (a plain story returns None — never upgraded) +
  sighting ledger; labelled Devon live-session announce/end over
  Bot API `sendMessage`. `start_native_live_story` refuses. Radar:
  MTProto live-story constructors / Bot API fields. Proof owed:
  MTProto start/view probe on a userbot account.
- **Direct-messages channel / monoforum**
  (`tg.direct_messages_channel`): monoforum chat recognition +
  triage queue (new → triaged → replied/closed, assignee, counts);
  reply rides Bot API `sendMessage` to the monoforum chat,
  labelled routing-unproven. Radar: monoforum constructors / Bot
  API fields. Proof owed: live intake + reply routing on a channel
  with direct messages enabled.
- **Passport** (`tg.passport`): owner-gated, **off by default**.
  Scope validation against the documented element types
  (duplicates/unknown refused, selfie/translation flags) +
  `tg://passport?…` authorization-link build (public key rides
  the link; only its fingerprint is recorded). `passport_data`
  intake keeps element types + a SHA-256 fingerprint of the
  encrypted credentials — the blob and any plaintext are never
  stored; intake while gated off refuses.
  `decrypt_passport_data` refuses: the decrypt leg (RSA private
  key under named custody + AES unwrap, no plaintext storage) is
  owed, not improvised. Radar: Passport scope/element changes.
  Proof owed: owner-gated end-to-end on a real bot + decrypt leg.
- **Voice chats** (`tg.voice_chats`): Bot API video-chat service
  message recognition (scheduled/started/ended/participants
  invited) + per-chat session ledger (`devon_joined=False`);
  MTProto group-call constructor plan (`phone.createGroupCall` /
  `joinGroupCall` / `leaveGroupCall` / `discardGroupCall`,
  plan-only); Devon audio-room binding as the labelled interim
  equivalent. `join_voice_chat` refuses. Radar: MTProto group-call
  layer / native WebRTC options. Proof owed: join/speak/listen via
  a real WebRTC leg.

## Discord

- **Voice & stage** (`dc.voice_stage`): voice (type 2) / stage
  (type 13) channel recognition; **real REST shapes** — stage
  instance create/get/modify/delete (`/stage-instances`,
  privacy_level 1/2 validated), request-to-speak/withdraw and
  moderator suppress via voice-state PATCH; gateway voice-join
  (op 4) payload plan, plan-only. `join_voice_channel` refuses
  (voice gateway + media leg owed; nothing is sent). Radar: voice
  gateway / stage API changes. Proof owed: bot-account stage +
  request-to-speak in a live guild, then the voice leg.
- **Message effects** (`dc.message_effects`): shape-tolerant
  effect recognition + sighting ledger (plain messages return
  None); normal-reaction equivalent, labelled
  `native_message_effect=False`. `send_native_message_effect`
  refuses — the native send shape is unprobed. Radar: effect send
  shape (experiment surfaces). Proof owed: live intake shape +
  native send probe on a bot account.
- **Quests / Orbs** (`dc.quests_orbs`): owner-reported quest
  sightings + Orbs balance ledger (integer-only, delta tracking,
  `moved_by_devon=False`). `claim_quest_reward` refuses — claims
  are owner-surface only, never automated. Radar: Quests/Orbs
  surfaces / any official API. Proof owed: owner-reported intake
  shape proof.
- **Family Center** (`dc.family_center`): guardian guidance +
  owner-attested checklist (guardian linked, activity summary,
  privacy/DM-safety settings, report/block known) with
  score/missing; no teen content stored. `read_teen_account`
  refuses outright. Radar: Family Center surfaces / official API.
  Proof owed: owner guidance walk on a real guardian account.
- **Clyde / native AI** (`dc.clyde_ai`): Clyde-authored message
  recognition (name/flag-based; no Clyde user id invented) +
  sighting ledger; AI mentions route to Devon, labelled
  (`surface="devon"`, `impersonation=False`); Devon reply send
  over REST. `send_as_clyde` refuses. Radar: Clyde/native-AI
  availability + mention routing. Proof owed: live Clyde intake
  recognition.

## Wiring

- `transport_seams.wa_gap_bridge_cmd`: `wa.send_media` → bridge
  `send_media` (chat/path/caption/`media_kind`); unknown native
  verbs (e.g. `wa.passkey_enroll`) still refuse
  `RouteUnsupported`. Telegram verbs ride Bot API `api_call`;
  Discord verbs are REST-shaped over `rest_call`.
- `build_gap_services()` also constructs the three `*_remaining`
  departments (Passport stays owner-gated off in the wired
  department); `GAP_WIRING` names all 11 rows with routes, methods,
  and live proof owed.
- Catalog remedies read "wave33 wired code-side via
  transport_seams pool (fake default, injected live legs, still
  partial); live-proof owed; radar: …".
- Count assertions updated with history noted:
  `tests/test_wave26_platform_gaps.py` and
  `tests/test_wave32_platform.py` (97/0, wiring 56);
  `tests/test_wave25_platform_parity.py` gap-existence assertions
  updated for gap = 0 (open partial rows + radar signals asserted
  instead — the catalog is not a victory lap).

## Tests

`tests/test_wave33_platform.py` — 23 tests, fake transports only:
passkey guidance/send/attestation scoring + enroll refusal,
persona sticker send + avatar recognition, live-story recognition
(no plain-story upgrade) + Devon session lifecycle, monoforum
recognition + triage/reply/counts, Passport gate/scope/link/
fingerprint intake (no encrypted blob in snapshot) + decrypt
refusal, voice-chat events/plan/audio-room + join refusal, voice/
stage channel recognition, stage-instance + voice-state REST
shapes, op-4 plan + join refusal (nothing sent), effect
recognition/equivalent + native-send refusal, quests/orbs ledger
+ claim refusal, Family Center guidance/attestation + teen-access
refusal, Clyde recognition/routing + impersonation refusal,
`RADAR_WATCH` completeness, bridge translation, gap services over
fake pool + injected bridge, catalog counts, upgraded-row probes,
radar signals for partial rows, `GAP_WIRING` coverage. Adjacent
wave-25 parity + wave-26 gaps + wave-27/28 transport + wave-32
platform suites re-run green; parity `--verify-root .` drift-free
(181).

## Owed (named, not claimed)

Live proof per row (see `RADAR_WATCH`); MTProto live-story and
monoforum constructor probes; Passport decrypt leg + key custody;
Telegram group-call and Discord voice gateway/media legs (join/
speak/listen — plans and REST shapes only today); native Discord
message-effect send shape; bot-account provisioning for Discord
REST proof; persistence leg for the new departments' state
(`snapshot()` provided); the 4 platform-limited + 8 unverified
catalog rows, unchanged.
