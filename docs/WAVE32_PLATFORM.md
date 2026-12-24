# Wave 32 — Platform gaps remaining, next top rows (builder C)

Audit of the parity catalog (`nomorals/tech_radar/platform_parity.py`)
after wave 31: **181 features — implemented 72, partial 65, gap 32,
platform-limited 4, unverified 8** (WA gaps 8, TG 11, DC 13). This
wave wires the next top feasible gaps code-side over fake transports:
three new departments beside the wave-26 ones —
`nomorals/platform_gaps/{whatsapp,telegram,discord}_more.py` —
constructed by `build_gap_services()` as `whatsapp_more` /
`telegram_more` / `discord_more` over the transport-seams pool
(fake default, injected live legs). `GAP_WIRING` grows 24 → 45 rows.

**Honesty status:** code-side evidence only, nothing live-proofed,
so every lifted row lands on **`partial`**, never `implemented`.
Devon-side equivalents are labelled in the API itself
(`native_composer=False`, `native_subscription=False`,
`native_chat_lock=False`, `native_ai_editor=False`,
`native_program_enrolled=False`, `applied_by_devon=False`), and
money/asset/voice/purchase guards refuse by name instead of faking.

## Counts before / after (`verify_evidence` drift-free)

| | implemented | partial | gap | platform-limited | unverified |
|---|---:|---:|---:|---:|---:|
| Before (wave 31) | 72 | 65 | 32 | 4 | 8 |
| After (wave 32) | 72 | **86** | **11** | 4 | 8 |

21 gap → partial: WhatsApp 8 → 2, Telegram 11 → 4, Discord 13 → 5.
Remaining gaps (named, not claimed): `wa.passkeys`, `wa.avatar`,
`tg.live_stories`, `tg.direct_messages_channel`, `tg.passport`,
`tg.voice_chats`, `dc.voice_stage`, `dc.message_effects`,
`dc.quests_orbs`, `dc.family_center`, `dc.clyde_ai` — account-surface,
native-media-leg, or radar-watch rows with no honest code-side route
yet. Platform-limited (4) and unverified (8) unchanged.

## WhatsApp — `platform_gaps/whatsapp_more.py`

- **Status music/collage** (`wa.status_music_collage`): Devon-side
  compose plan — 9:16 canvas cell geometry (grid/strip/single, ≤9
  images), music clip window (≤60s status ceiling), ffmpeg argv
  (xstack + aac, never executed here) — then `wa.status_send` rides
  the bridges' real `status_send` verb (added to the wave-26 bridge
  validator; both bridges implement it).
- **Sticker/text annotations** (`wa.sticker_annotations`):
  `Annotation` (text/emoji/sticker, normalized position/scale/
  rotation/color) → drawtext/overlay render plan with escaping →
  `wa.send_media_annotated` → bridge `send_media`. Native annotation
  metadata stays unverified, labelled.
- **Channel monetization** (`wa.channel_monetization`): Devon-side
  paid-channel gating — tiers (integer minor units, floats refused),
  grant only against named external payment evidence (Devon never
  charges), renewal extends from expiry, entitlement/revoke/expiring.
- **Flows** (`wa.flows`): real Cloud API interactive-flow message
  shape (`flow_message_version: 3`, navigate/data_exchange), response
  parsing for both Cloud `nfm_reply` and bridge native-flow
  `paramsJson`. Bridge translation refuses the flow verb by name
  (Cloud-only surface) so the pool fails over to `wa-cloud`;
  `FormSession` is the labelled form-in-chat fallback (typed fields,
  choice/number validation, prompt rides `wa.send_text`).
- **Click-to-WhatsApp ads** (`wa.click_to_whatsapp_ads`): referral
  intake from the first message, first-touch attribution (later
  messages never rewrite it), funnel counts; `ctwa_clid` stored only
  as a SHA-256 fingerprint, never raw (snapshot included).
- **Chat lock** (`wa.chat_lock`): Devon-side PIN lock — PBKDF2 hash +
  salt, unlock TTL, hidden-until-unlocked visibility, 5-failure
  cooldown lockout. Never claimed as the native app lock.

## Telegram — `platform_gaps/telegram_more.py`

- **Paid reactions/media** (`tg.paid_reactions_stars`):
  `sendPaidMedia` (photo/video items, Stars 1–10000) behind an owner
  monetization policy gate that is **off by default**; paid-reaction
  intake ledger with per-message totals + top supporters.
- **Collectible gifts** (`tg.collectible_gifts`):
  `getAvailableGifts` + shape-tolerant collectible recognition
  (unique name/number/model/backdrop/symbol), `sendGift` only with
  explicit per-call `owner_approved=True`; upgrade/transfer refuses
  outright (owner-asset guard, no unverified verb claimed).
- **Games** (`tg.games`): `sendGame` (BotFather short-name validated,
  never invented), `setGameScore` (chat/message or inline, force
  semantics mirrored on the local board), `getGameHighScores`,
  leaderboard, game-callback parse.
- **MTProto proxy** (`tg.mtproto_proxy`): `tg://proxy` /
  `https://t.me/proxy` build/parse round-trip, host/port/secret-shape
  validation, secret redacted to a fingerprint in every describe.
- **Affiliate** (`tg.affiliate`): the attribution ledger the catalog
  remedy demands before enabling — ref registration + deep link,
  first-touch referral, Stars revenue attribution with floored
  commission; native program enrollment labelled `False`.
- **Fact-check** (`tg.fact_check`): read-only label recognition +
  sighting ledger; `apply_fact_check` always refuses.
- **AI editor** (`tg.ai_editor`): Devon rewrite equivalent — style
  registry + `translate:<lang>`, mention/URL/placeholder preservation
  check; prompt-plan-only when no LLM is bound, labelled vs native.

## Discord — `platform_gaps/discord_more.py`

- **Super reactions** (`dc.super_reactions`): gateway burst-event
  recognition (normal reactions return None — never upgraded) +
  burst send (`type=1`, live shape proof owed).
- **Soundboard** (`dc.soundboard`): list/default/create over REST
  (create takes a media *reference*; the adapter materializes the
  base64 field); send refuses without an explicit voice-connected
  state — the voice gateway leg is owed, playback is never faked.
- **Activities** (`dc.activities`): embedded-activity launch via
  invite `target_type=2` + `target_application_id`.
- **Onboarding/welcome** (`dc.onboarding_welcome`):
  get/modify onboarding (prompts/options/role+channel ids, ≥7
  default-channel platform rule enforced) + welcome screen (≤5
  channels).
- **Discovery** (`dc.discovery`): discovery-metadata get/modify
  (≤10 keywords) + pure listing-health checklist.
- **Boosts/Nitro** (`dc.boosts_nitro`): `premium_tier` /
  `premium_subscription_count` read + perk capability table
  (emoji/sticker slots, audio bitrate, upload, animated icon/banner/
  vanity) for gating; Devon never grants boosts.
- **Avatar decorations** (`dc.avatar_deco_shop`): read-only
  decoration/collectibles recognition + CDN URL; purchase refuses
  (owner-surface only).
- **Clips/remix** (`dc.clips_remix`): clip attachment recognition +
  Devon clip-pipeline ffmpeg plan, labelled equivalent.

## Wiring

- `transport_seams.wa_gap_bridge_cmd`: `wa.status_send` →
  `status_send`, `wa.send_media_annotated` → `send_media`,
  `wa.flow_message.send` → `RouteUnsupported` on bridges (pool fails
  over to `wa-cloud`). Telegram verbs ride Bot API `api_call`;
  Discord verbs are REST-shaped over `rest_call` — both already pass
  through the injected legs, userbot still refuses Bot API verbs.
- `wave26_adapters.validate_bridge_cmd`: `status_send` added (real
  verb on both bridges; needs path or text).
- `build_gap_services()` also constructs the three `*_more`
  departments; `GAP_WIRING` names all 21 new rows with routes,
  methods, and live proof owed. Catalog remedies read "wave32 wired
  code-side via transport_seams pool (fake default, injected live
  legs, still partial); live-proof owed; …".
- `tests/test_wave26_platform_gaps.py` count assertion updated to the
  post-wave-32 catalog (86/11) with the wave-26 history noted.

## Tests

`tests/test_wave32_platform.py` — 30 tests, fake transports only:
collage geometry/music/send + validation, annotation plan/escaping,
channel gating lifecycle (evidence, renewal, expiry, revoke), Flow
cloud shape + both response parses + form fallback, CTWA first-touch
+ fingerprint, chat-lock TTL + lockout, paid-media owner gate +
reaction ledger, gift guard + recognition, games scores/board, proxy
round-trip + redaction, affiliate first-touch + floored commission,
fact-check read-only, AI-editor prompt/preservation, super-reaction
recognition/send, soundboard voice guard, activity invite,
onboarding/welcome rules, discovery health, boost gating,
decoration/clip recognition, bridge translation + flow refusal,
gap services over fake pool, flow failover bridge→cloud with
injected legs, catalog counts, upgraded-row probes, GAP_WIRING
coverage. Adjacent wave-25 parity + wave-26 gaps + wave-27 transport
suites re-run green; parity `--verify-root .` drift-free (181).

## Owed (named, not claimed)

Live proof per row; render-leg execution for collage/annotation/clip
plans; Cloud number provisioning for Flows/CTWA; owner monetization
enablement + BotFather game registration + HTML5 hosting; gift
upgrade/transfer MTProto probe; native affiliate enrollment probe;
Discord bot-account provisioning + voice gateway leg (soundboard
playback, `dc.voice_stage`); persistence leg for the new departments'
state (`snapshot()` provided); the 11 remaining gap rows above.
