# Wave 40 — Platform: 14 partial rows to implemented

Base `b85541fc` (wave 39). Counts: **96 implemented /
81 partial** / 0 gap / 4 platform-limited / 0 unverified
(was 82/95). `verify_evidence` clean. Promotion law is the
wave-35 one: a row promotes when its department is
code-complete over the transport-seams pool (fake default,
injected live legs); live proof stays owed and is named in
every promoted row's remedy. Nothing here has run live.

## Discord bot route (12 rows)

`nomorals/platform_gaps/discord_bot.py` completed every
lifecycle that was create-only or read-only:

- **dc.slash_commands / dc.autocomplete_context_menu** —
  list/delete commands, interaction followup + edit-original,
  modal-submit (type 5) dispatch in `handle_interaction`.
- **dc.components** — entity select menus (user/role/
  mentionable/channel, types 5–8) beside string selects,
  component + modal intake parsers.
- **dc.pinned** — pin/unpin/list (already complete, judged).
- **dc.webhooks** — list (tokens stripped from records),
  modify, edit/delete webhook message beside create/send/
  delete.
- **dc.automod** — get/modify beside create/list/delete.
- **dc.audit_log** — paged fetch (before/after/user/action)
  with summary + next cursor beside fetch/summarize.
- **dc.roles_permissions** — list/modify/delete role,
  delete overwrite, member-roles read beside create/assign/
  remove/overwrite.
- **dc.events** — get/modify/delete, RSVP user list +
  intake parser beside create/list.
- **dc.forum_channels / dc.media_channels** — modify
  channel/tags, archived-post list, post archive/lock/tags,
  media post + modify beside create/post.
- **dc.invites_slowmode_admin** — get/list-channel invites,
  channel modify (name/topic/nsfw/slowmode) beside
  create/list/revoke/slowmode.

## Telegram payments (2 rows)

In the adapter (`nomorals/social/chat/telegram.py`), fake
`_api` in tests:

- **tg.stars_payments** — `subscription_period=2592000`
  (the only Bot API period; anything else refuses by name)
  on send/link invoices, `refund_star_payment`,
  `get_star_transactions`, `edit_user_star_subscription`.
- **tg.payments_fiat** — provider-token fiat invoices
  (send + link, need_* flags, is_flexible; token rides the
  API call only, never a verdict/log), `shipping_query` in
  allowed_updates + answer handler with configured options,
  pre-checkout already wired, `parse_successful_payment`
  receipt fields incl. recurring/subscription expiry.

## Tests

`tests/test_wave40_platform.py` — counts/promoted-row law,
full Discord lifecycle over FakeTransport, modal/component
intake, Telegram Stars/fiat over fake `_api` (provider
token absent from verdicts). Count pins updated across
wave-26/32/33/35/36/37/38/39 platform suites (96/81).

## Owed (named, not claimed)

Live guild proof per Discord leg and live Stars/fiat
invoice legs — probe `platform-implemented`
(`docs/WAVE40_LIVE_PROOF.md`). Bot-account provisioning is
deployment state, not code; until it acks live these rows
are code-complete claims, exactly as wave-35 threads were.
