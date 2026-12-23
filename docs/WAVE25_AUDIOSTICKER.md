# Wave 25 — WhatsApp Audio Stickers (Builder F)

New package `nomorals/audiosticker/` + `tests/test_wave25_audiosticker.py`.
Deliberately **not** `nomorals/stickers/audio.py` (that package is Builder
A's). Registry/command-surface/route wiring is the integrator's, untouched.
No commit/push from this builder; no real traffic, no credentials — fake
transport and fake/injectable ffmpeg runner in tests, plus one real-ffmpeg
test on tiny locally generated media (honest skip when ffmpeg or its
`libwebp_anim`/`libopus` encoders are absent).

## Provenance

The feature idea and headline protocol claims come from a **third-party
snippet (credit: Rabbit)**. It is not Stephanie's code; nothing was copied
from it — the implementation here is original. Commands: `audiosticker`,
alias `saudio`.

## Protocol claims: verified arithmetic, unverified semantics

| Claim | Arithmetic | Status |
|---|---|---|
| `Message.stickerMessage` = field 26 | tag `26<<3\|2 = 210` (`D2 01`) ✓ | `CLAIMED_UNVERIFIED` |
| `FutureProofMessage.audioStickerMessage` = field 134 | tag `134<<3\|2 = 1074` (`B2 08`) ✓ | `CLAIMED_UNVERIFIED` |
| Inner `AudioStickerMessage{sticker=1, audio=2}` | — | `ASSUMED_UNVERIFIED` (our structural guess) |
| Sticker/Audio sub-fields (url, sha256, seconds, ptt, waveform=19…) | — | `ASSUMED_UNVERIFIED` (conventional layout from memory) |
| EXIF pack JSON in TIFF tag `0x5741` ("WA") | — | de-facto sticker-tooling layout, live acceptance unproven |

Open question the snippet leaves ambiguous: is `audioStickerMessage` nested
in `FutureProofMessage`, placed directly on `Message`, or is the real shape
just `Message{stickerMessage=26, audioMessage=8}` rendered combined by
newer clients? All three encoders exist (`encode_future_proof`,
`encode_message_level`, `encode_sticker_plus_audio`) so verification is an
A/B, not a rewrite. The pure-Python wire codec round-trips unknown fields
byte-exactly, so a captured real stanza can be diffed field-by-field.

**Do not send real traffic on these constants yet.** Verification plan
(`protocol.ProtoExtensionPlan`, no monkeypatching ever):

1. Capture a real audio-sticker stanza from an official client on own
   account/devices; diff against `decode_fields()`; promote/demote each
   `FieldClaim`.
2. Add the verified message to the vendored `.proto` the WA route uses;
   regenerate bindings via normal codegen. Never patch generated modules
   at runtime.
3. Keep this codec as reference/fallback; add golden-bytes test from the
   capture.
4. Gate sending behind a route capability flag until it renders combined
   on Android + iOS + Web.

## Modules

| Module | Responsibility |
|---|---|
| `protocol.py` | Pure-Python proto wire encoder/decoder, named `FieldClaim` constants with provenance labels, typed sticker/audio messages, extension plan |
| `exif.py` | Pure-Python WebP RIFF chunk parse/build, VP8X synthesis + EXIF flag, canvas parse (VP8/VP8L/VP8X), pack-metadata (name/publisher/emojis) TIFF-JSON writer/reader, replace/strip |
| `media.py` | ffmpeg/ffprobe probe (honest typed failure when absent), injectable runner, budget ladder, argv builders, pure-Python waveform, constraint validation |
| `session.py` | Durable sqlite state machine + per-tenant pack config |
| `commands.py` | `audiosticker`/`saudio` → declared intents; Telegram parity plan |
| `service.py` | Orchestration with injected transport (fake in tests) |

## Media constraints & pipeline

- Sticker: **512×512** canvas (scale-to-fit + transparent pad), animated
  WebP (`libwebp_anim`) for video, **≤ 500 KB** via a budget ladder —
  quality 80→12, then fps 20→6, then duration 10s→3s. Canvas never
  shrinks; bytes come out of quality/fps/time. Ladder exhaustion is a
  typed `ConstraintError`, not a silently oversized sticker.
- Audio: **OGG/Opus, ptt (voice-note style), ≤ 25 s** (`-t 25`, 32k,
  16 kHz mono, `voip` application), `seconds` filled, **64-byte 0–100
  peak waveform** computed in pure Python from decoded s16le PCM.
- EXIF pack metadata is written after conversion and the final WebP is
  re-validated (size, canvas, animation) before anything is sent.

## Session state machine (durable, multi-tenant)

```
ARMED ──photo──▶ AWAITING_AUDIO ──audio (≤60s)──▶ READY ──build──▶ COMPLETED
  │                    │                              │
  ├──video─────────────┴──────────────▶ READY         └──error──▶ FAILED
  ├──cancel──▶ CANCELLED        deadline──▶ EXPIRED
```

- Photo flow: `audiosticker` → photo → audio within **60 s**.
- Video flow: `audiosticker` as a video caption (or video while armed)
  auto-builds: frames → sticker, its audio track → sound.
- Keyed per **(tenant, user, chat)** — group tenants and strangers never
  share a pending session; pack name/author are per-tenant config.
- **Exactly-once** completion: compare-and-swap state transition in one
  sqlite transaction; duplicate audio deliveries are rejected, not
  double-built. Sessions survive process restart (sqlite, not a dict).

## Telegram parity (honest degradation, declared)

TG has no combined sticker+audio message. Parity plan (`commands.parity_plan`):
animated sticker → **video sticker** (WEBM/VP9, 512px, ≤3s, ≤256KB) or
**custom emoji** set (100px) where the surface supports it; audio → paired
voice message reply-linked to the sticker; pack identity → sticker-set
title/name instead of EXIF. Degradations are listed in the plan object,
never silently dropped.

## Owed / not claimed

- Live-client verification of every protocol claim above (see plan).
- Real WA route transport adapter + media upload (url/mediaKey/directPath
  population) — integrator's, behind the injected `Transport` protocol.
- Registry/census/command-surface wiring — integrator's.
