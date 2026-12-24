# Wave 36 — Platform partial, next 10 (builder B)

Base `734b7d26` (wave 35). The next ten `partial` rows after wave
35's top ten, wired code-side in one new department,
`nomorals/platform_gaps/next_partial.py`, over the shared
fake-able transport seam (`build_next_services()` accepts the
transport-seams pool duck-typed or a platform→transport mapping;
fake by default, partial-boot safe). **Honest partial:** unlike
wave 35, nothing here is promoted — every row still has a named
leg code alone cannot close, so all ten stay `partial` in the
catalog (82 implemented / 87 partial unchanged) and in
`NEXT_WIRING`, each with `why_partial` + `live_owed` in
`NEXT_FEATURES`. No equivalent is relabelled native, no count or
id is invented (absence stays `None`, unproven sends say so), and
no spend moves without an explicit `confirm_spend=True`.

Owned scope this wave: `platform_gaps` only. Registering these
rows in the pool's `GAP_WIRING` and adding bridge-verb translation
for the new `wa.*` verbs in `transport_seams` / `wave26_adapters`
is integrator work outside that scope, named under Owed.

## WhatsApp

- **Channel stats** (`wa.channel_stats`): `channel_stats` over
  `wa.channel_info` + `wa.channel_posts` — follower count and
  sampled post views/reactions exactly as the bridges return
  them; a post without views and a channel without a subscriber
  count stay `None`, never 0. The native-insights fields no
  bridge exposes (reach, impressions, demographics, follower
  growth, top posts by reach) are named in `insights_absent`
  with `native_insights=False` — that absence is why the row
  stays partial. A bridge without the verb returns its refusal,
  not a zero-filled page.
- **Block / report** (`wa.block_report`): block/unblock and
  report as separate named acts, per the catalog remedy.
  `block_contact` rides the bridges' real `blocklist` verb and
  reports `reported=False`; `report_contact` refuses without
  `confirm_report=True` (reporting sends recent messages to
  WhatsApp; it is not a block), never silently blocks
  (`also_block` is an explicit second call), validates the
  reason, and labels every result `shape_unverified=True` — the
  report-spam bridge shape is the unprobed partial leg.

## Telegram

- **Stars payments** (`tg.stars_payments`): the subscription leg
  beside one-off XTR invoices — `send_stars_subscription` /
  `create_stars_subscription_link` (`subscription_period`
  2592000, the only value Bot API accepts; exactly one price),
  `cancel_stars_subscription` (`editUserStarSubscription`),
  `refund_stars` (`refundStarPayment`, confirm-gated, ledgered),
  `star_transactions` (`getStarTransactions`, malformed rows
  dropped, never repaired).
- **Fiat payments** (`tg.payments_fiat`): `send_fiat_invoice`
  with ISO-4217 currency (XTR refused — that is the Stars path),
  shipping/flexible flags, ascending suggested tips; the
  provider token enters only as a `secret://` reference — a raw
  token is refused before traffic and never recorded.
  `answer_shipping_query` answers options or a named refusal,
  never an empty ok. `answer_pre_checkout` approves only a
  checkout matching an invoice this service issued (payload +
  currency + amount at least the invoice total, so tips/shipping
  may raise it); unknown/mismatched/underpaid checkouts are
  refused by name. `parse_successful_payment` is the receipt of
  record; a plain "paid!" message returns `None`.
- **Business connection** (`tg.business_connection`): intake
  (`note_business_connection`) + `getBusinessConnection` read
  into a rights-scoped record; `reply_as_business` sends with
  `business_connection_id` gated on the connection being enabled
  and carrying `can_reply` — unknown connection or missing right
  refuses before traffic, with no bot-voice fallback.
  `read_business_message` / `delete_business_messages` are gated
  on their own rights (`can_read_messages` /
  `can_delete_sent_messages`, 1–100 ids).
- **Premium gift** (`tg.premium_gift`):
  `giftPremiumSubscription` for 3/6/12 months behind the
  owner-spend guard — explicit `confirm_spend=True`, a
  `max_gift_stars` ceiling, and a ledger entry in `snapshot()`.
  The star price is the caller's stated `star_count`, never
  guessed from a table that may drift.

## Discord

- **Stickers & emoji** (`dc.stickers_emoji`): guild emoji and
  sticker inventory (`GET /guilds/{id}/emojis|stickers`, format
  names, availability, send markup per emoji), native sticker
  send (1–3 distinct `sticker_ids`), custom-emoji markup
  build/parse (`<:name:id>` / `<a:name:id>`, name validated),
  and `sticker_items` intake — a plain attachment is never
  upgraded to a sticker. Bot route only; user-route send is the
  unprobed leg.
- **Forward** (`dc.forward`): native forward send via
  `message_reference` type 1 (source message/channel, optional
  guild) and `message_snapshots` intake
  (`parse_forward_snapshot`); ordinary messages and copy-forwards
  return `None`, never upgraded. A live-route refusal surfaces
  with the fallback named; `copy_forward_plan` is the labelled
  equivalent (`native_forward=False` by construction). The
  native shape is unprobed on the bot route — the partial leg.
- **Presence / status** (`dc.presence_status`): exact gateway
  op-3 payload (`presence_payload`: status enum, custom status
  as activity type 4, streaming-requires-https-url, afk/since),
  `parse_presence_update` intake, and `set_presence` gated on
  `owner_controlled=True` — Devon never changes the account's
  visible status on its own. The result names
  `gateway_leg_bound` honestly: the REST seam does not bind the
  gateway, and that binding is the partial leg.
- **History & search** (`dc.history_search`): guild message
  search (`GET /guilds/{id}/messages/search`) with validated
  filters (content/author/channel/`has`/pinned/before/after,
  sort, limit 1–25, offset ≤9975; unfiltered search refuses —
  that is history paging), indexing-aware parsing
  (`doing_deep_historical_index` surfaces as `complete=False`,
  so an indexing answer never reads as "no results"), and
  channel history paging beside it (limit 1–100,
  before/after/around mutually exclusive).

## Wiring

- `build_next_services(pool | transports=…, partial=…)` in
  `next_partial.py`; `NextServices.describe()` mirrors the
  `GAP_WIRING` shape with `status="partial"`, `why_partial`, and
  `live_owed` per row. Verified over the real fake-default
  transport-seams pool (Stars invoice + sticker send proven on
  fake routes) as well as bare `FakeTransport`s.
- Catalog untouched by design: counts stay 82 implemented / 87
  partial / 0 gap / 4 platform-limited / 8 unverified, and the
  ten rows keep emitting radar signals.

## Tests

`tests/test_wave36_platform.py` — 12 tests, fake transports only:
channel-stats honest counts/absent insights/refusal, block vs
report separation + confirm gate, Stars subscription lifecycle +
refund guard + transaction parse, fiat reference-only token +
shipping/pre-checkout verdicts + receipt parse, business rights
gating, Premium-gift spend guard/ceiling/ledger, sticker/emoji
inventory/send/markup/no-upgrade, native forward + snapshot +
labelled copy, presence payload/owner gate/intake, search
indexing + history cursors, honest-partial registry vs catalog,
and `build_next_services` fake/partial/pool construction.
Adjacent wave-35 + wave-33 + wave-32 + wave-26 gaps + wave-27
transport suites re-run green alongside (isolated venv with
pytest + Pillow).

## Owed (named, not claimed)

Integrator wiring outside `platform_gaps`: `GAP_WIRING`
registration for the ten rows, `wa.channel_info` /
`wa.channel_posts` / `wa.blocklist` / `wa.report_contact`
bridge-verb translation + bridge verbs, and the Discord gateway
presence binding. Live proof per row (see `NEXT_FEATURES`):
channel counts and report shape on both WhatsApp bridges; a real
Stars subscription/cancel/refund, a provider-token fiat checkout,
a connected business account's `can_reply` send, and an
owner-approved Premium gift on Telegram; sticker send, native
forward, gateway presence, and guild search in a live Discord
guild (bot-account provisioning still owed). The remaining 77
partial rows keep their remedies and radar signals.
