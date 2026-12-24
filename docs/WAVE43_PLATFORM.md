# Wave 43 — Platform: 16 partial rows to implemented

Base `8eb91c2f` (wave 42). Counts: **147 implemented /
30 partial** / 0 gap / 4 platform-limited / 0 unverified
(was 131/46; Discord 37/5, Telegram 59/10, WhatsApp 51/15).
`verify_evidence` clean, wiring/catalog drift zero.
Promotion law unchanged: code-complete over fake transports
with injected live legs; live proof owed, named in every
promoted row's remedy. Nothing here has run live.

## WhatsApp adapter (10 rows)

`nomorals/social/chat/whatsapp.py:WhatsAppAdapter`, fake
bridge verbs in tests:

- **wa.list_messages** — `send_list_message` shape law
  (body, button ≤20, ≤10 rows, unique ids) +
  `parse_interactive_tap` intake.
- **wa.buttons** — `send_buttons_message` quick-reply/CTA
  validation (≤3 quick replies, https/call/copy-code law).
- **wa.business_quick_replies** — upsert/list/delete/send;
  `{variable}` render, unfilled variable refuses by name.
- **wa.business_away_greeting** — automation config verb +
  pure `decide_auto_reply` (greeting once on first contact,
  away outside open hours) + inbound handler.
- **wa.catalog_cart_orders** — `checkout_cart` minor-unit
  totals, `parse_order_message`, order-status lifecycle.
- **wa.flows** — Cloud payload build; bridges refuse by
  name; `parse_flow_response` (unparsable named).
- **wa.broadcast_lists** — labelled fan-out, opt-outs
  skipped, per-recipient receipts, `native_broadcast=False`.
- **wa.live_location** — start/update/stop with coordinate
  and duration (60s..8h) law.
- **wa.group_events** — create/RSVP/cancel + RSVP intake.
- **wa.block_report** — confirm-gated `report_contact`,
  `block_and_report` as two separate named acts.

## Telegram Bot API (6 rows)

`nomorals/social/chat/telegram.py:TelegramBotAdapter`,
fake `_api` in tests:

- **tg.collectible_gifts** — available/send (owner spend
  gate), collectible parse, upgrade/transfer MTProto
  refusal named, never faked.
- **tg.view_once_ttl** — injected userbot sender leg
  (unbound refuses), no-persist receive guard (hash-only).
- **tg.voice_transcription** — injected STT, Devon-labelled
  transcript, edit-or-reply; native Premium never claimed.
- **tg.giveaways** — native giveaway intake parse + seeded
  auditable Devon draw (open/enter/close replay).
- **tg.affiliate** — attribution ledger: register (link
  when username known), referral dedupe, Stars revenue +
  commission arithmetic.
- **tg.ai_editor** — style law, injected rewriter,
  Devon-labelled rewrite; native editor never claimed.

## Tests

`tests/test_wave43_platform.py` — counts/promoted/wiring
drift law, WhatsApp lifecycles over fake bridge verbs,
Telegram lifecycles over fake `_api`. Count pins updated
across wave-26/32/33/35/36/37/38/39/40/41/42 platform
suites (147/30, Telegram 59, WhatsApp 51).

## Owed (named, not claimed)

Live chat/account proof per leg — probe
`platform-implemented-4` (`docs/WAVE43_LIVE_PROOF.md`).
Bridge-verb presence per WhatsApp engine, Cloud flow
provisioning, owner-approved Stars spend, MTProto
upgrade/TTL legs are deployment state, not code.
