# Wave 25 — WhatsApp route capability layer (`wa_routes.py`)

Builder B. New module `nomorals/social/chat/wa_routes.py`, tests
`tests/test_wave25_wa_routes.py`. No existing file modified; no
counts/registry edits; no real traffic (fake transport only).

## Why

Devon is not bound to one WhatsApp connection route (wave 18):
Baileys (Node bridge), whatsmeow (Go bridge), the official Cloud
API, and the official client surface each have different powers.
`route_router.py` picks best routes for coarse capabilities
(text/buttons/edit); this module is the fine-grained WhatsApp
feature layer — above all the sticker-annotation verb
(sticker-as-reaction, `associationType` 11) and channel annotation,
which no coarse capability name could express honestly.

## Capability matrix

18 features × 4 routes = 72 cells. Each cell in code carries an
evidence note (mechanism-level prose: Baileys function, whatsmeow
proto/helper, Cloud message type, or adapter code in this repo —
never a guessed URL) and, unless `supported`, the feature's honest
fallback as remedy. `unverified` = protocol shape believed present,
no live proof in this repo; it is never promoted silently.

| Feature | Baileys | whatsmeow | Cloud API | Official app |
|---|---|---|---|---|
| `sticker_save_download` | supported | supported | partial | supported |
| `sticker_react` | partial | unverified | unsupported | unverified |
| `channel_annotate` | partial | partial | unsupported | partial |
| `reactions` | supported | supported | supported | supported |
| `edits` | supported | supported | unsupported | supported |
| `polls` | supported | supported | unsupported | supported |
| `view_once` | partial | partial | unsupported | supported |
| `lists_buttons` | partial | partial | supported | partial |
| `status` | supported | supported | unsupported | supported |
| `communities` | partial | partial | unsupported | supported |
| `business_catalog` | partial | unverified | partial | supported |
| `business_labels` | supported | partial | unsupported | supported |
| `broadcast` | partial | partial | unsupported | supported |
| `disappearing` | supported | supported | unsupported | supported |
| `pinned` | supported | partial | unsupported | supported |
| `starred` | partial | partial | unsupported | supported |
| `voice_speed` | unsupported | unsupported | unsupported | supported |
| `voice_transcription` | unsupported | unsupported | unsupported | partial |

Headline honesty calls:

- **Sticker react (associationType 11)**: Baileys has no high-level
  helper — the verb is raw proto (`associatedChildMessage` +
  `messageAssociation{associationType: 11, parentMessageKey}`) via
  `generateWAMessageFromContent` + `relayMessage`, so `partial`
  with live render proof owed. whatsmeow `unverified` (proto fields
  believed present, no helper/proof). Cloud emoji-only →
  `unsupported`. Official-app rollout is staged → `unverified`.
- **Channel annotate**: emoji form is real today
  (`newsletterReactMessage`, already wired as `channel_react` in
  `whatsapp.py`); sticker form rides the associationType-11 spec →
  `partial` on both bridges. Cloud has no channels at all.
- **Voice speed** is a client-side player control with no protocol
  field: `unsupported` on every programmable route; fallback is
  re-encode-and-resend. **Voice transcription** likewise has no
  bridge verb; Devon's own pipeline is the fallback.
- **Lists/buttons** invert the usual order: Cloud is the
  `supported` authoring route; personal-account bridges are
  `partial` (rendering restricted/flaky — bridges already render
  first-3 + text overflow).
- Cloud route mirrors `route_router`'s `wa-cloud` row:
  `available=False` (not provisioned), DM-only. Its `supported`
  cells (reactions, lists/buttons) become pickable only when a
  Cloud number is registered and availability flips.

## Picker + failover + dedupe

- `rank_routes(feature, chat_kind=, prefer=, health=,
  allow_unverified=False, include_official=False)` — order: support
  grade → owner preference → health → cost → latency. A supported
  route always outranks a partial one (preference chooses among
  equals, never downgrades the verb). The official client is a
  capability reference, excluded unless explicitly requested, so
  "the app can do it" never masquerades as "Devon can do it".
  Unverified cells are excluded unless `allow_unverified=True`.
- `pick_route` / `explain_pick` — `NoRouteError` names every
  route's rejection reason plus the honest fallback (e.g.
  `voice_speed` → re-encode guidance, never a pretend send).
- `execute(feature, transport, payload, dedupe_key=, ledger=)` —
  route_router laws over the WA-ranked order: success final,
  definitive refusal final (key released), delivery-unknown parks
  the key uncertain and stops the chain, only retryable failure
  fails over. Exactly-once via the shared dedupe-ledger seam
  (`InMemoryDedupeLedger` default; durable ledger injectable).
- `make_dedupe_key(feature, chat_jid, client_id=|content=)` —
  deterministic; `@c.us`/`@s.whatsapp.net` forms of one chat key
  identically.
- `FakeTransport` — scripted outcomes per route, records calls;
  the test/dry-run seam. This module never sends real traffic.

## Baileys payload/envelope builders (pure dicts)

- `content_spec(kind, …)` — `generateWAMessageContent`-equivalent
  specs: text, sticker, reaction, sticker_reaction, poll, edit,
  pin, view_once, list, buttons, disappearing (with validation:
  poll 2–12 options, ≤3 reply buttons, sticker needs url/media_ref).
- `sticker_reaction_spec(parent_key=, …)` — the associationType-11
  associated-child spec.
- `channel_annotate_spec(channel_jid=, server_id=, emoji=|sticker…)`
  — emoji `newsletterReactMessage` form or sticker relay form;
  rejects non-newsletter JIDs.
- `relay_spec(jid, content, message_id=, …)` — `relayMessage`
  envelope naming both steps (`generateWAMessageFromContent` →
  `relayMessage`), key/contextInfo/options.
- `bridge_envelope(...)` — bridge command dict carrying the matrix
  verdict for the chosen route, so logs show why the route was
  allowed to attempt the verb.
- `normalize_jid` / `jid_kind` — phone/`@c.us` → canonical
  `@s.whatsapp.net`, device suffix stripped (opt-in keep), `@lid`
  preserved verbatim (a LID is a privacy identity, never rewritten
  to a phone JID), group/channel/status/broadcast kinds from the
  server suffix (protocol truth, cf. `whatsapp.py._kind_for_jid`).
- `channel_ref_from_url(url, resolver=)` — honest channel parsing:
  a `whatsapp.com/channel/<code>` link carries an invite code, not
  a JID. Without a bridge resolver callback the ref stays
  `needs_resolution=True` with no fabricated JID; with one
  (Baileys newsletterMetadata 'invite', cf.
  `whatsapp.py.channel_resolve_invite`) it returns the real
  `@newsletter` JID.

## Parity + router integration

- `parity_cells()` — dicts field-for-field in `parity.Cell` shape
  (command=feature, surface=route id); support maps
  supported→works, partial→degraded, unsupported→platform-limited,
  unverified→missing (proof owed, remedy named).
- `as_parity_cells()` / `parity_matrix()` — real
  `parity.Cell`/`ParityMatrix` objects (lazy import; this module
  stays light). `completeness_errors() == ()`; current counts:
  works 30, degraded 21, platform-limited 18, missing 3.
- `route_router_routes(cloud_provisioned=False)` — `route_router.
  Route` descriptors whose capabilities are exactly the
  supported-or-partial feature ids, so the coarse router can never
  pick a route for a verb this matrix says it cannot (or has not
  proven it can) do. Official client excluded.

## Proof

Isolated run (`env -i`, temp `NM_HOME`, sandbox venv python):

```
pytest tests/test_wave25_wa_routes.py -q   # 28 passed
pytest tests/test_wave22_parity.py -q      # 50 passed (neighbor)
```

## Still owed (never claim otherwise)

- Live proof of the associationType-11 sticker annotation rendering
  on Baileys (and any whatsmeow attempt) against a real account —
  until then those cells stay partial/unverified.
- Bridge wiring: no adapter/bridge code was changed in this wave;
  `execute` + builders are the seam a bridge command implements.
- Cloud API provisioning (number registration) before its
  supported cells are pickable.
