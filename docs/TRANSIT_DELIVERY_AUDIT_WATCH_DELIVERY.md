# Transit delivery audit-watch delivery seam

`transit_reroute_watch_delivery_audit_watch_delivery` is the delivery
successor to the delivery audit watch
(`transit_reroute_watch_delivery_audit_watch`, PR #145). The audit watch
itself stays receipt-only: it compares one audit poll against
caller-owned previous audit state and issues a hash receipt, sending
nothing. This action is the seam that can carry those audit-watch events
to a person or a system — but only through a sender the caller injects,
only under strict boolean authorization, and with proof levels that are
never upgraded beyond what the injected sender itself reports.

Stack position: `route_place_chem` (PR #74) → transit/isochrone (#92) →
`anu/transit-alerts` (#106) → `anu/transit-reroute` (#113) →
`anu/transit-reroute-watch` (#121) → `anu/transit-watch-delivery`
(#129) → `anu/transit-watch-delivery-audit` (#142) →
`anu/transit-watch-delivery-audit-watch` (#145) → this seam. Census is
unchanged (no new tool, 1188); actions on the same organ go 29 → 30.
The graph outputs gain
`geo.transit_reroute_watch_delivery_audit_watch_delivery`. The action is
declared `NET_OUT` like the watch delivery seam, because a caller-injected
sender may leave the process — even though this organ contains no sender
of its own and the HTTP endpoint injects none.

## What it does, and what it never claims

Given a hash-verified audit-watch result (or its bare receipt), the seam:

1. verifies the audit-watch receipt hash exactly as the audit watch
   issues it — the canonical hash binds `spec`, `previous_hash`,
   `snapshot`, and `event_names` — and refuses a tampered or mismatched
   receipt named, encoding nothing from it;
2. checks that any supplied `events` match the hash-bound `event_names`
   in order (events outside the receipt are refused named), that event
   names come from the closed audit-watch vocabulary (`baseline`,
   `no_change`, `new_finding`, `finding_resolved`,
   `dead_letter_growth`, `ack_rate_drop`, `fixture_as_live`,
   `recovered`, `rung_down`), and that a non-rung-down snapshot is
   structurally consistent before any field of it is rendered;
3. renders the deliverable events per allowlisted channel
   (`telegram`, `whatsapp`, `http`, `file`) in plain words — a short
   human message for telegram/whatsapp, a JSON envelope for http, a
   headed text record for file — escaping caller-controlled text (spec
   label, finding codes, rung error) so it cannot forge lines or markup;
4. hands each envelope to a caller-injected sender callable, but only
   when `authorize` is the strict boolean `true`;
5. records per-channel ack/nack outcomes in hash-chained receipts the
   caller persists and passes back as `prior_delivery` for
   dedupe/cooldown and chain continuity.

It never claims: a built-in telegram/whatsapp/http/file sender
(`built_in_sender_named: false` on every result), an external send
(`external_send_claimed: false`), live delivery
(`live_delivery_claimed: false`), a scheduler
(`scheduler_claimed: false`), or persistence
(`persistence_claimed: false`). A fixture sender — any injected sender
whose `sender_kind` contains "fixture" — is labelled
(`fixture_sender_labelled_named: true`,
`fixture_never_live_named: true`) and its ack is never live delivery.
Likewise a `fixture_as_live` audit-watch event is delivered as the alarm
it is, named, and never treated as live delivery
(`fixture_as_live_named: true` on the result).

## Proof levels: encoded != handed_off != received != acked

Proof is ordered and claimed only from the injected sender's own answer:

- `encoded` — rendered and hashed locally; nothing handed anywhere.
  This is the proof level when `authorize` is false
  (`encoded_not_authorized_named`), when no sender is injected
  (`encoded_no_sender_injected_named`), and always at the HTTP endpoint,
  which injects no sender: endpoint proof is encode-only named
  (`encode_only_without_injected_sender_named: true`), and a GET is a
  pure read by construction.
- `handed_off` — the injected sender answered `accepted`/`handed_off`.
- `received` — the sender reports the far side received it.
- `acked` — the sender reports an acknowledgement (`ack`/`acked`/
  `acknowledged`). Even `acked` is the sender's report, not this organ
  observing the far side.

An invalid sender answer, or a sender exception, becomes a named nack
(`invalid_sender_response_named` / `sender_exception_named: <type>`),
never a silent success and never an upgraded proof level.

## Inputs

- `audit_watch_result` (required): a whole
  `transit_reroute_watch_delivery_audit_watch` result or its bare
  receipt, as a dict or JSON string (size-capped, refused not
  truncated). A bare receipt carries event names only; rendered lines
  say `detail absent named`. A verify-only receipt with no events has
  nothing to deliver and is refused named. A result whose `action` is
  some other action (watch, audit, delivery) is refused named — this
  seam delivers audit-watch events, not their inputs.
- `authorize` (default `false`): strict boolean only. `"true"`, `1`,
  `"yes"`, and `None` are refused named at the seam; the endpoint parses
  its query string into a real bool before calling, so a truthy accident
  can never become a send.
- `delivery_channels` (required): csv subset of the allowlist
  `telegram,whatsapp,http,file`, no repeats, no implicit channel,
  unknown channels refused named with the allowlist.
- `delivery_targets` (required): JSON object (or `channel=target` csv)
  mapping every requested channel to an explicit target; targets for
  unrequested channels and missing targets are refused named, never
  silently used or invented. Target shapes are validated per channel:
  telegram `@channel_name` or a numeric chat id (a bot token is a secret
  and is refused, never a target), whatsapp a 7..15 digit phone number,
  http an `https` URL with a host and no embedded credentials or
  secret-named query parameters (plain http refused named), file a
  relative path with no `..`, no leading `/` or `~`, and plain path
  characters (the injected sender owns where the root is; this organ
  writes nothing). Receipts and rows carry only a masked target plus its
  hash; the raw target goes only to the injected sender, inside the
  envelope.
- `quiet_events` / `deliver_events`: csv subsets of the audit-watch
  event vocabulary; unknown names refused named with the vocabulary.
  Suppressed events are receipted (`suppressed_event_names`,
  `suppression_receipted_named`). The shared default quiet set is
  `no_change`; because an audit-watch `baseline` is also not an alert,
  the default expands to `baseline,no_change`, named
  (`default_quiet_expanded_named: true`) — unless the caller explicitly
  selects `baseline` in `deliver_events`, which is an explicit override
  and delivers it. When nothing is deliverable the state is
  `suppressed_quiet_named` and the sender is untouched.
- `max_attempts` (1..5, default 3), `retry_base_s` (1..3600, default
  60), `delivery_attempt` (1..`max_attempts`): the bounded retry budget.
  An attempt beyond the budget is refused named; the budget is never
  silently extended. Caps refuse named, never clamp; booleans are not
  numbers.
- `delivery_cooldown_s` (0..86400, default 0): per-dedupe-key redelivery
  cooldown, below.
- `prior_delivery`: caller-owned dedupe/cooldown/chain state, below.
- `sender` / `clock` (organ parameters, not endpoint parameters): the
  injected sender callable and an optional injected clock returning
  epoch seconds. A failing or non-finite clock is refused named.

## Dedupe and cooldown via caller-owned `prior_delivery`

State is caller-owned exactly like watch and audit-watch state: the
organ stores nothing. The caller persists each result/receipt and passes
it back as `prior_delivery` (a prior audit-watch-delivery result, its
receipt, or a list of either, at most 20, dict or JSON string).

- Every prior receipt hash is verified (the hash binds
  `audit_watch_receipt_hash`, deliverable `event_names`,
  `channel_receipt_hashes`, `suppressed_event_names`, and `authorized`).
  A tampered prior is refused named rather than trusted for dedupe. A
  receipt from another seam — watch delivery, audit, audit watch — is
  refused named: it does not dedupe this seam.
- The dedupe key binds the audit-watch receipt hash, the deliverable
  event names, the channel, and the target hash. Only rows the sender
  seam accepted (`handed_off` or above) count as delivered: an
  encoded-only, suppressed, or nacked prior row must not suppress a
  real retry, and does not.
- With `delivery_cooldown_s` disabled (0, named
  `cooldown_disabled_named: true`), a dedupe key already handed off is
  `duplicate_suppressed_named` permanently.
- With a cooldown set, a repeat inside the window (measured from the
  prior receipt's `issued_at_epoch` against the injected clock or the
  `now` parameter) is `cooldown_suppressed_named`, carrying
  `retry_after_epoch`; a prior issued in the future is named
  (`prior_issued_in_future_named`) and still suppresses. After the
  window, redelivery is allowed and named
  (`redelivery_after_cooldown_named: true`) — the same audit-watch
  receipt may legitimately be re-announced once the cooldown lapses,
  and the receipt says that is what happened.
- The chain head (`previous_delivery_hash`) binds into every per-channel
  receipt hash and into the delivery receipt, so the caller-owned chain
  is tamper-evident end to end.

## Ack/nack receipts, retry, partial, dead-letter

Each channel row carries a `channel_receipt_hash` binding the chain
head, dedupe key, channel, target hash, payload hash, proof level,
status, and attempt. The delivery receipt
(`kind: transit_reroute_watch_delivery_audit_watch_delivery_receipt`)
binds the audit-watch receipt hash, deliverable and suppressed event
names, the channel receipt hashes, and authorization, and carries the
delivered dedupe keys, dead-letter channel names, delivery state,
cooldown, and `issued_at_epoch` outside the hash.

- A retryable nack inside the budget yields a bounded retry plan:
  exponential backoff from `retry_base_s`, capped at 86400s,
  `not_before_epoch` computed from the injected clock
  (`clock_source_named: injected_clock` or `now_parameter`). The plan is
  a plan only: no scheduler runs it, no sleep happens here; the caller
  re-invokes at or after `not_before_epoch` with the next
  `delivery_attempt` and this result as `prior_delivery`.
- A non-retryable nack (`non_retryable_nack_named`), a retryable nack
  with the budget exhausted (`retries_exhausted_named`), and an
  over-cap payload (`payload_too_large_named`, per-channel payload caps
  telegram/whatsapp 4096 chars, http/file 65536) are dead letters:
  `dead_letter_named: true` on the row with a named reason, listed in
  `dead_letter_channel_names`.
- Mixed outcomes are `partial_delivery_named` — some channels handed
  off, some not — never rounded up to delivered. All-dead is
  `dead_letter_named`; all-suppressed is
  `cooldown_suppressed_named` or `duplicate_suppressed_named`; a nack
  with a retry plan and nothing handed is `no_handoff_named`.

## Secret refusal, no echo

Secret-shaped input is refused by path before any encoding is handed
anywhere, and the refusal names the path, never the value: secret-named
fields (`token`, `api_key`, `authorization`, …) and secret-shaped values
(bearer tokens, `sk-…`, GitHub/AWS/Slack token shapes, private-key
headers, telegram bot-token shapes, credentialed URLs, secret-named
query parameters) in the audit-watch receipt, its events, or the targets
stop the call. The rendered payload is scanned again before handoff. A
secret-shaped sender error or provider id is replaced with
`redacted_secret_shaped_named`, and a secret-shaped `sender_kind` with
`injected_sender_redacted_named` — credentials belong to the injected
sender, never to the payload, the targets, the rendered text, or the
receipt. Hash fields are exempt from the scan: a sha256 digest is the
proof mechanism, not a credential.

## Plain words and endpoint parity

Plain words: "deliver audit watch alerts to telegram", "send delivery
audit watch updates via whatsapp", "deliver watch delivery audit watch
events on file" (params such as `audit_watch_result`,
`delivery_targets`, `authorize`, and `prior_delivery` travel alongside
`ask` as explicit parameters; plain words alone never authorize a send).

Endpoint parity on the existing route, no new route and census
unchanged:

```
GET|POST /v1/devon/route-place-chem?action=transit_reroute_watch_delivery_audit_watch_delivery&audit_watch_result=AUDIT_WATCH_JSON&authorize=true&delivery_channels=telegram&delivery_targets={"telegram":"@channel"}&quiet_events=baseline,no_change&max_attempts=3&retry_base_s=60&delivery_attempt=1&delivery_cooldown_s=3600&prior_delivery=PRIOR_JSON
```

The endpoint injects no sender, so endpoint proof is encode-only named
even with `authorize=true`, and GET is a pure read by construction: it
renders and hash-binds locally and opens no socket to any channel.
Catalog examples for both GET and POST carry the new action and its
parameters (`audit_watch_result`, `delivery_cooldown_s`).

## Recount (delta-derived, labelled)

Base PR #145 head `6be54a131bcd1ad5937730a4d3e3b93901fd6766` (verified
live before stacking): census 1188, actions 29, tests 70. This delta:
census unchanged 1188 (no new tool, no census file edit, no new route),
actions 29 → 30 on the same organ, tests 70 → 77. Files: organ,
tests (4 actions-count pins 29 → 30), endpoints, and this doc. The
recount is delta-derived from the verified base and is CI-unproven until
the exact-head measurement lands; it is never blindly re-recorded.

## Tests

Injected/fabricated hash-bound fixtures only, no network, no external
delivery claimed: encode-only + strict authorize + quiet/default-quiet
expansion; proof levels across all four channels with partial delivery,
bounded retry plan from an injected clock, dead-letter on
non-retryable/exhausted nack, fixture sender labelled never live;
dedupe/cooldown/redelivery/chain with tampered and foreign-seam prior
refusals; hash-verified input (bare receipt, tamper, event mismatch) and
cap/channel/target refusals; secret refusal with no echo and sender
error redaction; `fixture_as_live` event delivered named, never live;
plain-words/status/sources/docs/endpoint/graph/capability parity.
