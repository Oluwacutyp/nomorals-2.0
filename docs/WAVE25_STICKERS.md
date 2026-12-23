# Wave 25 — Sticker Department Core

Builder A. Base `16384aa3`. New package `nomorals/stickers/` +
`tests/test_wave25_stickers.py` (23 tests, all passing, fake transport
only — no real traffic, no credentials). Registry/census/command-surface
wiring is the integrator's, deliberately untouched here.

## What it is

A standalone sticker department: save / list / delete / react, built
public-first multi-tenant. Collections belong to a principal — a user
(DM/business), a group (shared by its members), or a channel — derived
from the surface the command arrived on. Nothing assumes the system
owner is the only user; the owner is just one actor with a role flag.

| Module | Responsibility |
|---|---|
| `models.py` | Config, principals/actors/roles, errors, annotations |
| `media.py` | Dependency-free format + animated/Lottie metadata sniffing |
| `store.py` | Content-addressed blob store + sqlite metadata + audit |
| `identity.py` | JID/LID normalization, fromMe/surface resolution, target parsing |
| `payload.py` | Baileys-route association envelope builder |
| `transport.py` | Injected transport protocol (fake in tests) |
| `sequence.py` | Capped, exactly-once, resumable reaction sequences |
| `commands.py` | Command → declared-intent parsing + reply text |
| `service.py` | `StickerDepartment` facade tying it together |

## Storage

Under the NM_HOME-style `home` dir param (default `$NM_HOME` or
`~/.nomorals`):

```
<home>/stickers/blobs/<sha256[:2]>/<sha256>   raw bytes, stored once
<home>/stickers/stickers.db                    metadata only, no base64
<home>/stickers/sequences.db                   durable sequence ledger
```

- **Hash dedupe**: identical bytes from ten tenants = one blob, ten
  entries. Same bytes twice into one pack returns the existing entry
  with `deduped=True`. Deleting the last referencing entry removes
  the blob.
- **Named packs, tags, search**: `pack:animals`, `#cute`, substring
  search over name/pack/tags, animated filter, pack listing with
  item/byte counts.
- **Animated/Lottie metadata** sniffed from bytes: WebP `ANIM`/VP8X
  flag + dimensions, APNG `acTL` frame count, GIF frame count, Lottie
  JSON (`fr/ip/op` → frame rate, frames, duration, w/h), TGS
  (gzipped Lottie). Unknown bytes are stored as `unknown`, not rejected.
- **No silent eviction**: per-collection item/byte quotas and a
  per-blob cap raise `QuotaExceededError` with the numbers; nothing
  is deleted or partially saved to make room.
- **Channel annotation**: saves/reactions from a channel carry
  surface, channel JID/name and message id in the record, the payload
  and the audit log.
- **Authorization**: users own their collection; group/channel members
  may save/list/react, deletion needs the saver, an admin, or the
  owner. Violations raise `PermissionDeniedError`.

## Identity and targets

- JID normalization strips device suffixes (`123:4@…` → `123@…`), maps
  `c.us` → `s.whatsapp.net`, turns bare phone numbers (10–15 digits)
  into user JIDs, and refuses to guess shorter digit strings.
- `IdentityMap` learns LID↔PN pairs (including Baileys
  `remoteJidAlt`/`participantAlt`) and canonicalizes to the phone JID,
  so one human arriving via LID or PN lands in one collection.
- `resolve_sender` covers DM / group / channel / business (business =
  user JID + verified-business context; there is no business domain)
  and distrusts an inconsistent `fromMe` flag whose participant is
  someone else.
- `parse_target` accepts a quoted message-key dict (bare or
  `{"key": …}`), its JSON string, `<jid>#<msgId>`, a bare JID/phone,
  and WhatsApp channel URLs (`whatsapp.com/channel/<code>[/<msgId>]`).
  A channel invite code is **not** a newsletter JID: without an
  integrator-supplied code→JID mapping the target stays unresolved and
  reacting raises instead of guessing a destination.

## Payload

Sticker-as-reaction emits the Baileys-route envelope dict:
`associationType=11` (sticker reaction) with `parentMessageKey`
(remoteJid/fromMe/id[/participant]), a `stickerMessage` block
(mimetype, length, sha256, animated, dimensions) and channel
annotation when applicable. Emoji reactions emit the classic
`reactionMessage` shape. The integrator's route maps dict → wire
proto and resolves blob bytes from the CAS via `_blobSha256`.

## Sequence engine

- **Caps on both paths**: `StickerConfig.max_sequence` (default 30,
  owner-configurable) is enforced by the engine for direct API calls
  and pre-checked by the command parser with the same config.
  Default `on_cap_exceed="reject"` raises `CapExceededError`;
  `"clamp"` runs at the cap with `capped=True` in the result and a
  `sequence_capped` audit entry — never silent either way.
- **Exactly-once, resumable**: plan + steps are committed to the
  sqlite ledger before any send. Sent steps are never resent after a
  restart; `pending_sequences()` lists what a restart should resume.
  Re-submitting with the same caller `idempotency_key` returns/resumes
  the same sequence instead of duplicating it. The single ambiguous
  step (crash between send and ledger commit) is resent under the
  **same per-step idempotency key**, so a transport that dedupes on
  that key (the protocol contract in `transport.py`) makes the effect
  exactly-once; a non-deduping route gets at-least-once on that one
  step — documented, not hidden.
- **Cancel** between steps and during rate-limit/backoff sleeps.
- **Per-target lock**: one running sequence per target message
  (`TargetBusyError` otherwise); different targets run in parallel.
- **Rate-limit + backoff**: minimum send interval, exponential backoff
  with jitter, per-step attempt cap, retryable-vs-fatal
  `TransportError` classification — all on an injectable clock
  (`ManualClock` in tests, no real sleeping).
- **Cycling selection**: round-robin over the pack/selection, or
  seeded shuffle-bags.
- **Audit log**: append-only sqlite table shared by store and engine
  (save/delete/react, sequence created/capped/started/step/retry/
  failed/cancelled/completed).

## Commands

Declared actions only (`DECLARED_ACTIONS`); unknown commands produce
no intent. Optional `.`/`/`/`!` prefix; PT aliases reply in PT.

| Command | Intent |
|---|---|
| `setsticker [name] [#tag…] [pack:<pack>]` / `salvarfig` | save quoted sticker |
| `liststickers [pack:<pack>\|query]` / `listarfig` | list/search |
| `delsticker <id\|name>` | delete |
| `stickreact [count] [pack:<pack>\|name]` | sticker-react sequence to quoted message |
| `reactmsg [count] <emoji…>` | emoji-react sequence to quoted message |

## Design decisions

- Sqlite + CAS files over a JSON/base64 DB: dedupe, quotas and the
  ledger need transactions and byte honesty.
- Reject-over-cap by default; clamp is opt-in and always flagged.
- Unresolved channel codes and inconsistent `fromMe` flags fail
  explicitly rather than being guessed around.
- Transport is a protocol seam; the department itself never does
  network I/O, so tests are fully isolated
  (`env -i HOME=… NM_HOME=… pytest tests/test_wave25_stickers.py`).

## Gaps / integrator owed

- Registry/census/command-surface wiring (integrator, per wave split).
- A real Baileys route implementing `StickerTransport` with
  idempotency-key dedupe, and dict→proto mapping for the envelope;
  live proof against WhatsApp (DM, group, channel post) still owed.
- Channel invite-code → newsletter JID resolution source (route must
  supply `channel_codes`).
- Sticker creation/conversion (image→512×512 WebP, EXIF pack metadata)
  is out of scope here; bytes are stored as saved.
- Telegram sticker-set interop not included; the store is
  surface-agnostic but no Telegram transport/payload exists yet.
