# Wave 25 — WhatsApp Rich-Message Studio (`nomorals/richmsg/`)

Origin: Silent Tech screenshot of a `requestPaymentMessage` creative card
(R$99,999,999). Stephanie: can Devon do this — true creativity, beat it.
Answer: yes, as a *system*, not a one-off card — typed builders for the whole
rich-message surface, a generative creative engine, preview rendering,
confirmation + audit for commerce, and Telegram parity. Pure specs + fake
transport only: **no real traffic, credentials, or payments in this wave.**

## Provenance discipline (read first)
Every proto name / field / route-support claim below is **unverified**:
public reverse-engineering folklore (Baileys/whatsmeow type names as commonly
cited) plus the screenshot. Nothing was wire-verified against a live client
or official Meta docs here, and no field numbers are asserted. A route
adapter must re-verify each claim before encoding onto a real wire.
`amount1000` (milli-units) is likewise a claim; specs always also carry
exact integer `*_minor` units, which are the source of truth.

## Catalog audit (45 types)
Route columns are claimed support: claimed-supported / claimed-partial /
claimed-unsupported / unknown. Devon status: studio-builder (typed builder
here), studio-spec-only, planned, elsewhere-unverified (another department
claims it; not re-verified here), not-implemented.

| key | category | proto name (claim) | claimed fields (first 4) | Baileys | whatsmeow | Cloud API | Devon | builder |
|---|---|---|---|---|---|---|---|---|
| request_payment | commerce | `requestPaymentMessage` | currencyCodeIso4217, amount1000, requestFrom, noteMessage | claimed-supported | claimed-supported | claimed-unsupported | studio-builder | build_request_payment |
| send_payment | commerce | `sendPaymentMessage` | currencyCodeIso4217, amount1000, requestMessageKey, noteMessage | claimed-partial | claimed-partial | claimed-unsupported | studio-spec-only | — |
| decline_payment | commerce | `declinePaymentRequestMessage` | key | claimed-partial | claimed-partial | claimed-unsupported | planned | — |
| order | commerce | `orderMessage` | orderId, thumbnail, itemCount, status | claimed-supported | claimed-partial | claimed-partial | studio-builder | build_order |
| product | commerce | `productMessage` | product, businessOwnerJid | claimed-supported | claimed-partial | claimed-partial | studio-builder | build_product_card |
| catalog | commerce | `catalogMessage` | catalog | claimed-partial | unknown | claimed-partial | planned | — |
| invoice | commerce | `invoiceMessage` | note, attachmentMimetype, attachmentMediaKey | claimed-partial | unknown | claimed-unsupported | planned | — |
| interactive | interactive | `interactiveMessage` | header, body, footer, nativeFlowMessage | claimed-supported | claimed-supported | claimed-partial | studio-builder | build_interactive_buttons |
| buttons | interactive | `buttonsMessage` | contentText, footerText, buttons, headerType | claimed-partial | claimed-partial | claimed-partial | studio-builder | build_interactive_buttons |
| list | interactive | `listMessage` | title, description, buttonText, listType | claimed-partial | claimed-partial | claimed-partial | studio-builder | build_list_message |
| template | interactive | `templateMessage` | hydratedTemplate, hydratedFourRowTemplate | claimed-partial | claimed-partial | claimed-supported | studio-builder | build_template_message |
| buttons_response | interactive | `buttonsResponseMessage` | selectedButtonId, contextInfo | claimed-supported | claimed-supported | claimed-partial | planned | — |
| list_response | interactive | `listResponseMessage` | title, listType, singleSelectReply, contextInfo | claimed-supported | claimed-supported | claimed-partial | planned | — |
| interactive_response | interactive | `interactiveResponseMessage` | body, nativeFlowResponseMessage, contextInfo | claimed-supported | claimed-supported | claimed-partial | planned | — |
| location | place | `locationMessage` | degreesLatitude, degreesLongitude, name, address | claimed-supported | claimed-supported | claimed-supported | studio-builder | build_location |
| live_location | place | `liveLocationMessage` | degreesLatitude, degreesLongitude, accuracyInMeters, speedInMps | claimed-supported | claimed-supported | claimed-unsupported | studio-builder | build_live_location |
| contact | people | `contactMessage` | displayName, vcard | claimed-supported | claimed-supported | claimed-supported | studio-builder | build_contact |
| contacts_array | people | `contactsArrayMessage` | displayName, contacts, contextInfo | claimed-supported | claimed-supported | claimed-unsupported | planned | — |
| poll | social | `pollCreationMessage` | name, options, selectableOptionsCount, contextInfo | claimed-supported | claimed-supported | claimed-unsupported | studio-builder | build_poll |
| poll_update | social | `pollUpdateMessage` | pollCreationMessageKey, vote, senderTimestampMs | claimed-supported | claimed-supported | claimed-unsupported | planned | — |
| event | social | `eventMessage` | name, description, location, joinLink | claimed-partial | claimed-partial | claimed-unsupported | studio-builder | build_event |
| group_invite | social | `groupInviteMessage` | groupJid, inviteCode, inviteExpiration, groupName | claimed-supported | claimed-supported | claimed-unsupported | studio-spec-only | — |
| newsletter_invite | channel | `newsletterAdminInviteMessage` | newsletterJid, newsletterName | claimed-partial | unknown | claimed-unsupported | planned | — |
| image | media | `imageMessage` | url, mimetype, caption, fileSha256 | claimed-supported | claimed-supported | claimed-supported | elsewhere-unverified | — |
| video | media | `videoMessage` | url, mimetype, caption, seconds | claimed-supported | claimed-supported | claimed-supported | elsewhere-unverified | — |
| video_note | media | `ptvMessage` | url, mimetype, seconds, mediaKey | claimed-partial | claimed-partial | claimed-unsupported | planned | — |
| audio_voice | media | `audioMessage` | url, mimetype, seconds, ptt | claimed-supported | claimed-supported | claimed-supported | elsewhere-unverified | — |
| document | media | `documentMessage` | url, mimetype, title, fileName | claimed-supported | claimed-supported | claimed-supported | studio-builder | build_document |
| sticker | media | `stickerMessage` | url, mimetype, isAnimated, isAvatar | claimed-supported | claimed-supported | claimed-supported | elsewhere-unverified | — |
| album | media | `albumMessage` | expectedImageCount, expectedVideoCount, contextInfo | claimed-partial | claimed-partial | claimed-unsupported | planned | — |
| view_once | media | `viewOnceMessage` | message | claimed-supported | claimed-supported | claimed-unsupported | studio-spec-only | — |
| ephemeral | media | `ephemeralMessage` | message | claimed-supported | claimed-supported | claimed-unsupported | studio-spec-only | — |
| reaction | control | `reactionMessage` | key, text, senderTimestampMs | claimed-supported | claimed-supported | claimed-supported | elsewhere-unverified | — |
| edit | control | `protocolMessage: MESSAGE_EDIT` | key, editedMessage, timestampMs | claimed-supported | claimed-supported | claimed-unsupported | elsewhere-unverified | — |
| revoke | control | `protocolMessage: REVOKE` | key | claimed-supported | claimed-supported | claimed-unsupported | elsewhere-unverified | — |
| pin | control | `pinInChatMessage` | key, type, senderTimestampMs | claimed-partial | claimed-partial | claimed-unsupported | planned | — |
| keep | control | `keepInChatMessage` | key, keepType, timestampMs | claimed-partial | unknown | claimed-unsupported | planned | — |
| protocol | control | `protocolMessage` | type, key, ephemeralExpiration, historySyncNotification | claimed-supported | claimed-supported | claimed-unsupported | planned | — |
| device_sent | control | `deviceSentMessage` | destinationJid, message | claimed-supported | claimed-supported | claimed-unsupported | planned | — |
| bot_invoke | control | `botInvokeMessage` | message | unknown | unknown | claimed-unsupported | not-implemented | — |
| text | text | `conversation / extendedTextMessage` | text, matchedText, description, title | claimed-supported | claimed-supported | claimed-supported | elsewhere-unverified | — |
| newsletter_status | channel | `status / newsletter message variants` | text, backgroundArgb, font | claimed-partial | claimed-partial | claimed-unsupported | planned | — |
| scheduled_call | social | `scheduledCallCreationMessage` | scheduledTimestampMs, callType, title, description | unknown | unknown | claimed-unsupported | not-implemented | — |
| payment_invite | commerce | `paymentInviteMessage` | serviceType, expiryTimestamp | unknown | unknown | claimed-unsupported | not-implemented | — |
| rich_response_ai | interactive | `richResponseMessage` | messageType, submessages | unknown | unknown | claimed-unsupported | not-implemented | — |

## What was built
- `catalog.py` — the audit above as data (`CATALOG`, `BY_KEY`, `catalog_summary()`).
- `core.py` — typed builders (pure dict proto-wire specs): requestPayment
  (minor units, currency, item count, expiry, note, background claim),
  order, product card, interactive buttons, list, template, location, live
  location, contact/vCard, poll, event, document, view-once/ephemeral
  wrappers. Floats rejected; ISO-4217 + exponent-aware formatting
  (JPY 0, KWD 3, default 2).
- `creative.py` — templates engine: 6 palettes, 4 typographies, 4 layouts,
  motifs, personalization (`{name}`), deterministic generative variants
  from a seed, animated-variant spec (keyframes/easing/loop + reduced-motion
  fallback), WCAG contrast computed and enforced (≥4.5).
- `preview.py` — text box + HTML preview, fully escaped, label banner +
  watermark rendered in-card.
- `ledger.py` — confirmation flow + sqlite audit ledger: draft → pending
  (confirm token, only hash stored, 10-min TTL) → confirmed (token consumed
  exactly once) → sent (idempotency key unique per tenant; replays return
  the original receipt, never resend). Hash-chained append-only audit.
- `parity.py` — Telegram mapping: payment/order/product → `sendInvoice`
  (label carried over), buttons/list → inline keyboard, poll/location/
  contact/document native, event/template gaps named explicitly.
- `studio.py` — multi-tenant facade + `FakeTransport`; tenant-isolated
  templates, drafts, ledger; commerce can never `send_direct`.

## Safety by design (task-mandated, enforced in code + tests)
- No deceptive fake payment amounts to strangers: creative cards above the
  test cap targeting strangers are refused outright, even labelled.
- Creative/test mode is labelled **in-card** (note prefix) + watermark;
  stripping the label is detected and refused at draft/send time.
- Test amounts capped at 100.00 major units.
- Owner creative mode: unlimited amount, always labelled — the
  R$99,999,999 card is owner play, never a stranger-facing fake request.
- Real mode: requires recipient consent context, refuses strangers, sanity
  cap with explicit owner override, and the confirmation-token flow.

## Beating the screenshot
`RichMessageStudio.creative_payment_card(...)` returns spec + text preview +
HTML preview + Telegram invoice parity in one bundle: generative themed
design (palette/typography/layout/motif from a seed), personalized headline,
animated variant spec, contrast proof — where the screenshot is one static
card. Same seed → same card, forever (deterministic).

## Owed / next
- Wire-verify proto claims per route (Baileys/whatsmeow/Cloud) before any
  real send; route adapters are sibling departments' surfaces.
- Render design specs to actual card images / animated media (media dept).
- Planned catalog types (16) as builders when routes prove support.
- Live proof with Stephanie on a real route — explicitly not done here.
