# Wave 45 — Platform: 10 of the last 18 partial rows to implemented

Base `07b10bf8` (wave 44). Counts: **169 implemented /
8 partial** / 0 gap / 4 platform-limited / 0 unverified
(was 159/18; Discord 40/2, Telegram 66/3, WhatsApp 63/3).
`verify_evidence` clean, `GAP_WIRING` agrees with the catalog
(zero drift). Promotion law unchanged: code-complete over fake
transports with injected live legs; live proof owed, named in
every promoted row's remedy. Nothing here has run live.

Wave 44 called all 18 remaining partials guidance / recognition
/ owner-client surfaces. Re-reading each remedy, ten were
missing a code leg Devon can supply honestly. New department:
`nomorals/platform_gaps/wave45_partial.py`, composing the
wave-32/33/36/39 services and supplying the leg each row was
missing. Unbound legs refuse by name; Devon equivalents stay
labelled (`native_*` False); shape-unverified intakes stay
labelled `shape_unverified`.

## WhatsApp (5 rows)

- **wa.sticker_annotations** — annotation plan → injected render
  leg → annotated send; unbound renderer refuses, never sends an
  unrendered path. Burned-in Devon annotations, native metadata
  never claimed.
- **wa.channel_stats** — bridge counts + per-tenant snapshot
  history with measured trend deltas + injected native-insights
  leg (`parse_channel_insights`: only fields actually present,
  absent fields named, nothing estimated).
- **wa.channel_monetization** — verified payment-evidence intake
  (injected verifier must confirm amount/currency/member against
  the tier) → grant/entitlement/revoke; each evidence ref grants
  exactly once, replays refused; secrets refused unread; Devon
  gating labelled, native subscription never claimed.
- **wa.usernames** — handle law + injected availability leg
  (unknown stays `None`), owner-confirmed claim with
  verify-after-claim re-read, username→LID mapping only; a phone
  number is never stored or reverse-mapped. Unbound keeps the
  wave-39 refusal.
- **wa.avatar** — persona sticker render leg → persona card →
  send, native avatar/Meta-AI intake deduped; Devon persona
  labelled, Meta avatar never claimed.

## Telegram (3 rows)

- **tg.live_stories** — start/stop over an injected MTProto
  live-story leg with announce; intake deduped with viewer
  updates folded in; unbound refuses, Devon live session stays
  the labelled fallback.
- **tg.direct_messages_channel** — monoforum update intake
  (`parse_monoforum_update`, non-monoforum never upgraded) with
  exactly-once queueing → triage → reply routed to the monoforum
  chat threaded to the originating message → counts/unanswered
  report.
- **tg.fact_check** — native label intake plus an owner-reviewed
  Devon label lifecycle: propose (sourced) → second-reviewer
  approval (self-approval refused) → Devon-labelled reply, or
  reject. Native apply still refuses; never auto-applied.

## Discord (2 rows)

- **dc.message_effects** — injected native-effect leg with echo
  verification (a leg that does not echo the effect is a
  failure); unbound, the labelled reaction equivalent runs and
  says so, or refuses by name. Intake deduped.
- **dc.clyde_ai** — Clyde intake recognition + mention →
  injected LLM → Devon-labelled reply, deduped per message;
  unbound LLM refuses; never sent as Clyde, no impersonation.

## Still partial, by name (8)

Owner-client / account surfaces with no honest code leg yet —
promoting these would mean faking enrollment, a native lock, a
backup state, identity-document decryption, an account password
set, unbuilt platform bets, reward claims, or teen-account
access: `wa.chat_lock`, `wa.passkeys`, `wa.encrypted_backup`,
`tg.passport`, `tg.two_step`, `tg.newer_platform_bets`,
`dc.quests_orbs`, `dc.family_center`. Each keeps its named
remedy/radar watch; Devon guidance/attestation/recognition for
them already exists and stays labelled unverified.

## Tests

`tests/test_wave45_platform.py` — counts/promoted/still-partial
law, wiring agreement, and every lifecycle above over fake
transports + fake injected legs, including unbound refusals,
evidence replay, verify-after-claim, intake dedupe,
self-approval refusal, and effect-echo failure. 8/8 pass
(`/tmp/venv44/bin/pytest`; system python has no pytest).

## Owed (named, not claimed)

- Live proof per leg on real accounts/bridges/routes (each
  promoted row's remedy names its proof).
- Integrator: flip count pins 159/18 → 169/8 (Discord 40,
  Telegram 66, WhatsApp 63) in the wave-40/41/42/43/44 platform
  suites + census/README. `GAP_WIRING` already follows via
  `_W45_IMPLEMENTED` in `social/chat/transport_seams.py`.
- Binding the injected legs (renderer, payment verifier,
  insights, username route, MTProto live-story, native effect,
  LLM) is deployment state, not code.
