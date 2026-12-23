# Wave 26 — Bridge/transport adapters (stickers/themes/audiosticker/birthdays/richmsg)

Wave 25 built the departments behind injected transport protocols and
the honest WA route matrix (`wa_routes.py`), but nothing translated a
department intent/spec into a bridge envelope, and neither bridge had
a `sticker_react` / `chat_theme` / `richmsg` verb. This wave is that
adapter layer plus the missing verbs. Fake transport only in tests —
no real traffic, no credentials.

## Pieces

| Piece | Where |
|---|---|
| Adapter layer | `nomorals/social/chat/wave26_adapters.py` |
| Baileys verbs | `bridge/whatsapp-wave26.mjs` (wired in `whatsapp-bridge.mjs` dispatch) |
| whatsmeow verbs | `bridge/gobridge/wave26.go` (+ dispatch cases in `messages.go`, tests in `wave26_test.go`) |
| Tests | `tests/test_wave26_adapters.py` (50 tests) |

## Model

- **IntentSpec** — one department intent, tenant-scoped
  (`tenant_id` required; it is part of the dedupe key and the
  envelope, so tenants never suppress each other's sends),
  platform-agnostic, with the department's own spec dict as payload.
  Constructors per department: `sticker_reaction_intent`,
  `emoji_reaction_intent`, `channel_annotate_intent`,
  `chat_theme_intent`, `sound_sticker_intent`,
  `birthday_text_intent`, `birthday_cake_reaction_intent`,
  `birthday_cake_sticker_intent`, `richmsg_intent`.
- **Capability matrix** — every intent × route
  (`wa-baileys`/`wa-whatsmeow`/`wa-cloud`/`tg-bot`/`tg-userbot`/
  `discord-bot`) is `supported`/`partial`/`unsupported`/`unverified`
  with evidence + remedy. Where `wa_routes` owns the verdict
  (sticker_react, reactions, channel_annotate, polls, lists_buttons,
  view_once) the adapter **reads** it — one matrix, no second
  opinion. Richmsg catalog claims are unverified provenance, so a
  claimed-supported kind is at best `partial` (verb exists, live
  render proof owed); only kinds riding existing bridge verbs
  (poll/location/contact/document) and the official Cloud template
  shape read `supported` on WhatsApp. `unverified` routes are
  excluded unless the caller passes `allow_unverified=True`.
- **Envelope** — the route-shaped send: exact bridge command dict
  for WhatsApp, adapter-call dict (`{method, chat_id, args}`) for
  Telegram/Discord, plus support/evidence/fallback, dedupe key,
  deterministic client message id, degraded-from labelling, and
  ordered `steps` for multi-send degradations.
- **plan()/explain_plan()** — ranked envelopes + per-route rejection
  reasons. Capability grade beats preference; preference, health,
  cost, latency break ties (the wa_routes picker law).
  Cross-platform candidates only when the caller names the platforms
  — a WhatsApp group message never silently becomes a Telegram one.
- **AdapterExecutor** — exactly-once + failover over an injected
  `transport(envelope)`. Claims the dedupe key in the route_router
  ledger before the first attempt; done → stored result, uncertain →
  refuse, retryable failure → next route, definitive refusal and
  delivery-unknown → stop (delivery-unknown parks the key).
- **Department transport adapters** plug into the wave-25 protocols:
  `StickerTransportAdapter`, `ThemeTransportAdapter`,
  `AudioStickerTransportAdapter`, `BirthdayTransportAdapter`,
  `RichMsgTransportAdapter`. Production wiring passes a transport
  callable that hands `envelope.bridge_cmd` to the WhatsApp
  adapter's `_send_cmd` (or the TG/Discord method named in the
  envelope) and classifies the reply; `{"ok": false}` with no
  retryable flag is a definitive refusal, matching how the bridges
  refuse in words.

## Translation map (WhatsApp)

| Intent | Verb | Notes |
|---|---|---|
| stickers.sticker_reaction | `sticker_react` (new) | associationType 11, parent key, sticker path/ref upload |
| stickers.emoji_reaction / birthdays.cake_reaction | `react` | existing verb, full key when supplied |
| stickers.channel_annotate | `channel_react` / `sticker_react` | emoji vs sticker form by payload |
| themes.chat_theme | `chat_theme` (new) | spec + hand-encoded `wire_hex`; receipt is sent-unverified |
| audiosticker.sound_sticker | `send_media` | existing field-26 sound path (`media_kind=sticker` + `audio_path`); department proto bytes ride as provenance hash only — the bridge rebuilds from two uploads |
| birthdays.wish_text | `send` | |
| birthdays.cake_sticker | `send_media` | needs a rendered asset (named seam otherwise) |
| richmsg.poll/location/contact | `send_poll`/`send_location`/`send_contact` | existing verbs; contact phone read from the vCard `waid` |
| richmsg.interactive/list | `send` + buttons | bridges' NativeFlow/ListMessage paging machinery |
| richmsg.document/view_once | `send_media` | needs media path (named seam) |
| richmsg.ephemeral | `chat_disappear` | chat timer truth, warned on the envelope |
| richmsg.request_payment/order/product/template/live_location/event | `richmsg` (new) | proto-gated; labels/provenance carried untouched |

Telegram equivalents ride `richmsg.parity.to_telegram` plus the
adapter's react/send_media verbs; Discord degrades rich forms to
labelled text cards / numbered options (no embed/components/poll
adapter verb yet — named in the matrix evidence, not hidden).
Audiosticker on TG/Discord is a labelled two-step
(sticker/media, then voice/audio). Themes on Discord and the TG bot
are honestly unsupported; TG userbot wallpaper is `unverified`
(named MTProto seam, no adapter verb yet).

## Bridge verbs (new)

Both rungs implement `sticker_react`, `chat_theme`, `richmsg` with
the same contract:

- **Proto gates, never silent drops.** Baileys: the verb checks the
  pinned proto actually carries `associatedChildMessage` /
  `chatThemeSetting` / the rich field before constructing anything
  (upstream Baileys lacks chatThemeSetting — that is why forks
  exist; the remedy is the vendored/pinned fork from
  `themes/routes.py`, never runtime `node_modules` patching).
  whatsmeow: reflection over the pinned proto; `chat_theme`
  additionally relays the department's hand-encoded wire bytes
  byte-faithfully (unknown fields survive unmarshal/marshal) and
  reports `proto_carried` as evidence.
- **Bridge-side dedupe** on `dedupe_key` (bounded cache of completed
  replies) + `client_message_id` honored as the stanza id — a
  retried envelope collapses onto the first send in-process and
  onto one wire id across restarts where WhatsApp honors caller ids.
- **Refusals in words**, verbatim to the Python side; a refusal is
  definitive (no failover) unless the transport classifier says
  retryable.

## Honesty / seams (named, not faked)

- `channel_resolution` — invite code ≠ newsletter JID.
- `sticker_asset` — cake-sticker hook names a pack/style, not a
  rendered asset; degraded fallback text only on caller opt-in,
  labelled `degraded_from`.
- `media_materializer` — bytes don't ride JSON; audiosticker/
  document/view-once media materialize to paths first
  (`DictMaterializer` for tests/dry-runs, content-addressed per
  tenant).
- `target_message` — a cake reaction with nothing to react to.
- `send_payment` is refused outright (spec-only by department law);
  creative/test labels are re-verified at intent construction
  (`assert_label_intact`) and carried through every translation,
  including Discord text cards and TG invoices.
- Live proof still owed before any `partial`/`unverified` cell can
  read `supported`: sticker-reaction render (both rungs), theme
  apply on a test group (fork proto + stanza attributes), richmsg
  proto fields/rendering, sound-sticker render. The matrix says so
  cell by cell.

## Verification

`tests/test_wave26_adapters.py` — 50 tests, isolated venv
(`~/workspace/nomorals-sandbox/venv`, `-o addopts=`): matrix
completeness/honesty, wa_routes verdict sharing, per-department
envelope shapes, proto-gate/degraded/seam refusals, exactly-once +
tenant isolation, failover classification, department protocol
adapters, JS module behaviour via node (validation, dedupe,
proto-absent refusal), JS/Go verb wiring. Go tests live in
`bridge/gobridge/wave26_test.go` (no Go toolchain in this
environment — they run where the bridge builds).
