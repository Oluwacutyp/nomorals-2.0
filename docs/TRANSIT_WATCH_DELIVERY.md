# Transit watch delivery seam (`transit_reroute_watch_delivery`)

Stacked successor on PR #121 (`anu/transit-reroute-watch` @
`67d74ea35151a79f124c60523fb903c9ceef83e3`, verified live
before stacking; stack #74 → #92 → #106 → #113 → #121 →
this). Census unchanged: no new tool is registered (1188
tools, pinned in `tests/registry_census.py`), because the
delivery seam is a new action on the existing
`route_place_chem` organ. Actions on the organ go 26 → 27.
Graph outputs gain `geo.transit_reroute_watch_delivery`;
the action is declared `NET_OUT` conservatively, because a
caller-injected sender may perform network egress even
though this organ itself opens no socket for delivery.

## What this is, and what it is not

PR #121's `transit_reroute_watch` deliberately stops at a
hash receipt: `delivery=receipt_only_no_external_send`,
caller-owned watch state, no persistence, no notification.
This successor builds the seam that receipt was shaped for:
given a hash-verified watch result, encode its events for
an allowlisted channel and — only under strict boolean
authorization — hand the encoded envelope to a
caller-injected sender callable.

What is **not** claimed, anywhere in the result shape:

- **No built-in sender.** This organ contains no telegram,
  whatsapp, http, or file sender. Without an injected
  sender the proof level is `encoded` and the state is
  named `encoded_no_sender_injected_named`. The HTTP
  endpoint surface has no sender to inject, so endpoint
  delivery is encode-only by construction, and says so.
- **No external or live delivery.** `external_send_claimed`
  and `live_delivery_claimed` are `False` in every result.
  Even an `acked` row is the injected sender's report, not
  this organ observing the far side.
- **No scheduler.** A nack produces a bounded retry *plan*
  (next attempt, delay, `not_before_epoch` from the
  injected clock); nothing sleeps, nothing re-invokes, and
  `scheduler_claimed` is `False`. Whoever owns polling
  (itself a separate successor) owns re-invocation.
- **No persistence.** Dedupe keys and the receipt chain are
  caller-owned exactly like watch state: the caller stores
  the delivery result/receipt and passes it back as
  `prior_delivery`. `persistence_claimed` is `False`.

## Input: a hash-verified watch receipt

`watch_result` accepts a whole `transit_reroute_watch`
result, a `{receipt, events}` pair, or a bare watch
receipt, as a dict or a JSON string (≤200,000 chars,
refused named above that, never truncated). The receipt
hash is verified with the identical canonical-hash
construction the watch action uses (spec + previous_hash +
snapshot + event_names); a tampered or mismatched receipt
is refused named and nothing is encoded from it. If
`events` are present they must match the receipt's
`event_names` in order — event detail outside the
hash-bound receipt is refused, because delivery must bind
to what the receipt proves, not to unverified text riding
alongside it. A bare receipt delivers names only, each
rendered line carrying `detail absent named`. Receipt
`event_names` must be 1..8 names from the closed watch
vocabulary (`best_changed`, `arrival_slipped`,
`watched_cancelled`, `new_alert`, `recovered`, `no_change`,
`rung_down`, `baseline_established`).

## Strict authorization

`authorize` must be a strict boolean. Only `True`
authorizes a sender handoff; `False` encodes and receipts
without touching the sender
(`encoded_not_authorized_named`). `"true"`, `1`, `"yes"`,
and `None` are refused named at the seam — a truthy
accident must never become a send. The HTTP endpoint parses
its query/body text into a real bool (`true`/`false`) and
passes anything else through untouched so the organ refuses
it named; a JSON `true` in a POST body arrives as the
boolean it is. Plain words never authorize: "deliver watch
alerts to telegram" selects the action and channel, while
`watch_result`, `authorize`, targets, and the sender travel
alongside `ask` as explicit parameters.

## Channels and targets (allowlist, no guesses)

`delivery_channels` is required — there is no implicit
channel — and must be drawn from the closed allowlist
`telegram`, `whatsapp`, `http`, `file`. Unknown or
repeated channels are refused named with the allowlist,
never mapped to a guess. `delivery_targets` maps each
requested channel to an explicit target (dict, JSON string,
or `channel=target` csv; JSON preferred because an http
target may contain `=` or `,`). A missing target is
refused (no default target is invented); a target for an
unrequested channel is refused named rather than silently
used. Per-channel target shapes:

- `telegram`: `@channel_name` (5..64 word chars) or a
  numeric chat id. A bot token is a secret, not a target,
  and fails this shape.
- `whatsapp`: a phone number of 7..15 digits, optional
  leading `+`.
- `http`: an `https` URL with a host. Plain http is
  refused named; embedded userinfo credentials and
  secret-named query parameters (`token`, `api_key`, …)
  are refused named — credentials belong to the injected
  sender, never to the target.
- `file`: a relative path with plain path characters, no
  `..`, no leading `/` or `~`. The injected sender owns
  where the root is; this organ writes nothing.

Targets are capped at 500 chars. Result rows carry a
masked target (`@tr***`, `+49***67`, `https://host/***`)
plus `target_hash`; the raw target goes only into the
envelope handed to the injected sender.

## Plain-word renderers

Each channel renders the deliverable events as plain words
from the event detail (best label/arrival, slip seconds
and triggers, cancelled-hit labels, alert headers capped
at three, rung-down error truncated with
"comparison not claimed"), headed by the spec's
origin → destination and footed with the short watch
receipt hash and dedupe key:

- `telegram`: a short `*Transit watch: …*` message.
- `whatsapp`: the same content without telegram markup.
- `http`: a JSON envelope (`kind`, origin, destination,
  `depart_at`, `event_names`, rendered event lines,
  `watch_receipt_hash`, `dedupe_key`), keys sorted.
- `file`: a headed text record (`# Transit watch: …`,
  `depart_at:`, full `watch_receipt_hash:` and
  `dedupe_key:`, then the event lines).

Payload caps refuse named per channel
(`payload_too_large_named`, proof stays `encoded`):
telegram/whatsapp 4,096 chars, http/file 65,536 chars.
Rendering is encoding only; a rendered payload is proof
level `encoded` and nothing more.

## Quiet suppression, receipted

`quiet_events` (default `no_change`) names watch events
that must not be delivered; `deliver_events` optionally
narrows delivery to a named subset. Both are closed
vocabulary, refused named outside it. Suppressed event
names are carried in the result and in the delivery
receipt (`suppressed_event_names`,
`suppression_receipted_named`), so a quiet poll is
auditable rather than silently dropped. If every event is
quiet, each channel row is `suppressed_quiet_named`, the
sender is never called, and the delivery state is
`suppressed_quiet_named`. Clearing `quiet_events=""`
makes `no_change` deliverable explicitly.

## Dedupe by event + receipt hash

Each channel row's `dedupe_key` is the canonical hash of
{watch receipt hash, deliverable event names, channel,
target hash}: the same events from the same watch receipt
to the same target always produce the same key, and any
change to events, receipt, channel, or target produces a
different one. The caller passes prior delivery
result(s)/receipt(s) as `prior_delivery` (one, or a list
of ≤20, dict or JSON string). Each prior receipt hash is
verified before it is trusted for dedupe; a tampered prior
is refused named. Only rows the sender seam accepted
(`handed_off` or above) count as delivered: a duplicate
row is `duplicate_suppressed_named` and the sender is not
called again, while an encoded-only or nacked prior never
suppresses a real retry.

## Sender seam, ack/nack, proof levels

The sender is a caller-injected callable receiving one
envelope per channel: `{channel, target, payload,
dedupe_key, watch_receipt_hash, event_names, attempt,
max_attempts}`. Its answer is a dict with a `status`:
`accepted`/`handed_off`, `received`,
`ack`/`acked`/`acknowledged`, or
`nack`/`rejected`/`failed` (with `error` and a strict
boolean `retryable`). A sender exception becomes a named
nack (`sender_exception_named: <type>`, retryable); a
malformed answer becomes `invalid_sender_response_named`
(non-retryable). `provider_id`, when the sender reports
one, is carried truncated as `provider_id_named`. The
sender may label itself via a `sender_kind` attribute
(the test fixture does: `fixture_sender_labelled`);
unlabelled senders are named
`injected_sender_unlabelled`. A fixture sender is labelled
as a fixture wherever it appears and is never presented as
live delivery.

Proof levels are ordered and never upgraded:

1. `encoded` — rendered and hash-bound here; nothing left
   this organ.
2. `handed_off` — the injected sender accepted the
   envelope.
3. `received` — the sender reports the far side received
   it.
4. `acked` — the sender reports an acknowledgement.

`encoded != handed_off != received != acked`, and the
result carries that note verbatim. A nack leaves the row
at `encoded` with `sender_nack_named`. When some channels
hand off and others nack, suppress, duplicate, or refuse,
the state is `partial_delivery_named` with
`partial_delivery_named: true` — partial success is named,
never rounded up to delivered. Full handoff is
`handed_to_sender_seam_named`, deliberately not
"delivered": the seam is as far as this organ can see.

## Bounded retry plan via injected clock

`max_attempts` (1..5, default 3), `retry_base_s`
(1..3600, default 60), and `delivery_attempt` (1..5, and
never above `max_attempts` — the budget is not silently
extended) bound the plan. A retryable nack below the cap
carries `retry_plan`: `next_attempt`, exponential
`delay_s = retry_base_s * 2^(attempt-1)` capped at
86,400s, and `not_before_epoch` computed from the injected
`clock` callable (or the `now` parameter, named as
`clock_source_named`). At the cap the row is
`retries_exhausted_named`; a non-retryable nack is
`retryable_named: false`. No sleep happens here and no
scheduler is claimed: the caller re-invokes with
`delivery_attempt` incremented at or after
`not_before_epoch`, passing the prior result for dedupe
and chaining.

## Hash-chained ack/nack receipts

Every channel row carries `channel_receipt_hash`, the
canonical hash of {previous delivery hash, dedupe key,
channel, target hash, payload hash, proof level, status,
attempt} — ack and nack rows alike, so a failure is as
auditable as a success. The delivery receipt binds
{watch receipt hash, deliverable event names, channel
receipt hashes, suppressed event names, authorized} into
`receipt_hash`, and carries `previous_delivery_hash` (the
chain head from `prior_delivery`, or `null` at genesis),
`delivered_dedupe_keys`, `delivery_state`,
`issued_at_epoch` from the injected clock (outside the
hash, so identical deliveries chain identically), and the
honesty flags (`persistence_claimed`, `scheduler_claimed`,
`external_delivery_claimed` all `False`,
`delivery_state_owner: caller`). Passing the result back
as `prior_delivery` extends the chain and arms dedupe in
one move.

## Secret-shaped payload refusal

Before anything is encoded for handoff, the watch receipt,
events, and targets are scanned for secret-shaped values,
and each rendered payload is scanned again. Refusal is
named with the path (`watch_events[0].note`), never the
value, and nothing is sent. The scan refuses secret-named
fields (`token`, `secret`, `password`, `api_key`,
`authorization`, `cookie`, `bot_token`, …) carrying values,
and secret-shaped strings: bearer tokens, `sk-…` keys,
GitHub tokens, AWS access key ids, Slack tokens, private
key blocks, telegram bot tokens, `token=…`-style
assignments, credential-bearing URLs, and secret query
parameters. Hash fields (`*_hash`, `alert_key`,
`dedupe_key`, `identity_hash`) are exempt: a sha256 digest
is the proof mechanism, not a credential. Credentials
belong to the injected sender's own configuration, which
this organ never sees.

## Surfaces

- **Library/tool**: `transit_reroute_watch_delivery`
  action on `route_place_chem`, with `sender`/`clock`
  injection seams on the library function. The registered
  tool wrapper exposes every data parameter (the sender
  seam itself is host composition, not a tool argument).
- **Plain words**: "deliver watch alerts to telegram",
  "send transit watch update via whatsapp" (channel from
  the closed allowlist); watch result, authorization,
  targets, quiet/deliver filters, retry budget, prior
  delivery, sender, and clock travel alongside `ask`.
- **Endpoint**: `GET|POST /v1/devon/route-place-chem?
  action=transit_reroute_watch_delivery&watch_result=…&
  authorize=true&delivery_channels=telegram&
  delivery_targets={…}&quiet_events=no_change&
  max_attempts=3&retry_base_s=60&delivery_attempt=1&
  prior_delivery=…` with a catalog example. POSTed objects
  (watch result, targets, prior delivery, and the watch
  action's `previous`) serialise as JSON text, never Python
  repr. The endpoint injects no sender, so its proof is
  `encoded` and named as such — endpoint parity is parity
  of encoding, authorization, dedupe, and receipts, not a
  pretend send.
- **Status/sources**: `status` publishes the action, the
  channel allowlist, proof levels, the seam description,
  and the delivery caps; `sources` publishes the delivery
  source line.

## Tests

Injected fixtures only; no test touches the network or any
real channel. The sender fixture is labelled
(`fixture_sender_labelled`) and records envelopes. Nine
new tests cover: encode-only defaults and strict-boolean
authorization refusal (`"true"`/`1`/`"yes"`/`None`),
proof-level mapping across all four channels with partial
delivery named, retry-plan arithmetic against an injected
clock plus exhaustion and sender-exception/garbage-answer
nacks, dedupe suppression with hash-chain carry and
tampered-prior refusal (and a nacked prior not suppressing
a retry), quiet `no_change` suppression receipted and
explicitly cleared, secret-shaped payload and
credential-target refusal without echoing the secret,
channel/target/cap/vocabulary refusals, per-channel
renderers with masked targets, tampered watch receipt and
event/receipt mismatch refusal plus bare-receipt
detail-absent delivery, and plain-words/status/sources/
docs/endpoint/graph parity including ask composition with
the fixture sender. The prior suite (45 tests through
PR #121) runs alongside with only the action-count
assertion moving 26 → 27. The measurement workflow already
gate-wires `tests/test_route_place_chem.py` and
`nomorals/**/*.py` in both `measurement.yml` paths and the
shared measurement job, so no workflow edit is needed; the
exact-head measurement dispatch is the proof, not this
paragraph.

## Recount (delta-derived, CI-unproven until measurement)

- Tools: 1188 -> 1188 (no new tool; census unchanged).
- Actions on `route_place_chem`: 26 -> 27.
- Graph outputs: +1 (`geo.transit_reroute_watch_delivery`).
- New caps: watch payload 200,000 chars, events 8,
  attempts 1..5, retry base 1..3600s (delay capped
  86,400s), target 500 chars, payload telegram/whatsapp
  4,096 / http/file 65,536 chars, prior receipts 20;
  inherited caps unchanged.
- Files: `nomorals/tools/route_place_chem.py`,
  `nomorals/api/devon_endpoints.py`,
  `tests/test_route_place_chem.py`, and this document.

## Owed

Exact-head registry measurement on this successor's head;
Striker Breaker and Merlin seam review on the exact head;
rebase and recount if PR #121 or anything below it in the
stack (#74 -> #92 -> #106 -> #113 -> #121) moves. A real
channel sender (telegram/whatsapp/http/file transport with
its own credential handling), a scheduler that polls and
retries, and persistence for watch/delivery state are
separate successor decisions and are not claimed here.
No merge — stacked successor only.
