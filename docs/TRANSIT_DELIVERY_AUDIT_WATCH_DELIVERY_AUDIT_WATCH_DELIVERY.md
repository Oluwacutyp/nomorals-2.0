# Transit audit-watch delivery audit-watch delivery

Stacked on PR #172
(`anu/transit-audit-watch-delivery-audit-watch`), whose
`transit_reroute_watch_delivery_audit_watch_delivery_audit_watch`
action watches the audit-watch delivery audit and is
receipt-only. This successor is its delivery seam:
`transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery`
in `nomorals/tools/route_place_chem.py`, census unchanged
(no new tool; one new action on the existing organ).

## Injected sender only, endpoint encode-only

There is no built-in telegram/whatsapp/http/file sender in
this organ. The seam encodes a hash-verified PR #172 watch
receipt per allowlisted channel and, only under strict
boolean authorization (`authorize is True`; truthy strings
and `1` refuse named), hands the envelope to a
caller-injected sender. The HTTP endpoint
(`GET/POST /v1/devon/route-place-chem`) injects no sender, so
endpoint proof is encode-only named
(`encoded_no_sender_injected_named`,
`encode_only_without_injected_sender_named`) and a GET is a
pure read. Plain words reach the same action:
"deliver audit watch delivery audit watch alerts to
telegram" parses to this action with the channel bound —
plain-word/endpoint parity, with authorization, targets, and
the watch result still supplied explicitly, never invented
by the parser.

## Input: hash-verified strict

`audit_watch_result` must be the PR #172 action's result or
its bare receipt, dict or JSON string. The receipt hash is
verified exactly as that watch issues it (spec +
previous_hash + snapshot + event_names); a tampered receipt,
a receipt from an earlier seam (wrong action/kind), events
outside the hash-bound `event_names`, or an internally
inconsistent carried snapshot refuse named and nothing is
encoded from them. A bare receipt carries event names only,
detail absent named. Secret-shaped input (targets, payload,
rendered text) refuses by path, value never echoed —
credentials belong to the injected sender, never to the
payload or targets.

## Allowlist, masked targets

Channels are the closed allowlist `telegram`, `whatsapp`,
`http`, `file`; anything else refuses named. Targets are
per-channel, length-capped, secret-screened, and only ever
receipted masked (`target_masked`) plus hashed
(`target_hash`); the raw target appears only in the envelope
handed to the injected sender, on its side of the seam.
Quiet/deliver event selection uses the closed nine-event
vocabulary (baseline, no_change, new_finding,
finding_resolved, dead_letter_growth, ack_rate_drop,
fixture_as_live, recovered, rung_down); the default quiet set
expands to baseline+no_change, named, unless baseline is
explicitly selected. Suppressed events are receipted
(`suppressed_event_names`, `suppression_receipted_named`),
never silently dropped.

## Dedupe and cooldown

The dedupe key binds the watch receipt hash, deliverable
event names, channel, and target hash. Caller-owned
`prior_delivery` (this seam's results/receipts only, at most
20, each hash-verified; a receipt from another seam refuses)
carries dedupe/cooldown/chain state: a repeat inside
`delivery_cooldown_s` is `cooldown_suppressed_named` with
`retry_after_epoch`, a repeat with cooldown disabled is
`duplicate_suppressed_named`, and redelivery after cooldown
is named (`redelivery_after_cooldown_named`). Only rows the
sender seam accepted (handed_off or above) count as
delivered; encoded-only, suppressed, or nacked rows never
suppress a real retry.

## Bounded retry, injected clock, partial, dead-letter

Retry is bounded: `max_attempts` and `delivery_attempt` are
capped, attempt beyond budget refuses, and a retryable nack
records a retry plan (next attempt, exponential delay capped,
`not_before_epoch` from the injected clock — named
`injected_clock` vs `now_parameter`; no scheduler runs it
and no sleep happens here). Exhaustion and non-retryable
nacks are dead-letter named per channel
(`dead_letter_channel_names`); oversized payloads dead-letter
named rather than truncating. When some channels hand off
and others do not, the state is `partial_delivery_named` —
partial is a first-class named outcome, never rounded up to
delivered or down to failed.

## Proof levels, fixture, ack is not fixed

Proof levels are ordered and never upgraded:
`encoded != handed_off != received != acked`. A level is
claimed only from the injected sender's own answer, and even
`acked` is the sender's report, not this organ observing the
far side. `ack_means_fixed_named` is false in every result:
acking a fixture-as-live or dead-letter alert does not fix
the underlying audit-watch outcome. A fixture sender is
labelled (`fixture_sender_labelled_named`,
`fixture_never_live_named`) and its ack is never live
delivery; `fixture_as_live` events are named, never treated
as live. `external_send_claimed`, `live_delivery_claimed`,
`scheduler_claimed`, and `persistence_claimed` are false
throughout.

## Receipts

Each channel row carries a `channel_receipt_hash` binding
previous delivery hash, dedupe key, channel, target hash,
payload hash, proof level, status, and attempt; the delivery
receipt (`..._delivery_audit_watch_delivery_receipt`) binds
the watch receipt hash, deliverable/suppressed event names,
channel receipt hashes, and authorization under
`receipt_hash`, with delivered dedupe keys, dead-letter
channels, delivery state, cooldown, and issued-at epoch from
the injected clock. State is caller-owned: pass the result
back as `prior_delivery` for dedupe/cooldown/chain.

## Honesty bounds

Hashes are unkeyed sha256 — consistency, not authenticity.
The clock is injected/caller-supplied. Sender claims are
recorded as claims. Nothing is persisted, scheduled, or sent
by this organ; the census is unchanged and no ceiling moves.
Even an acked row proves only that the injected sender
reported ack — not far-side receipt, and never that the
underlying findings are fixed.

## Recount note

README/SUITE_RUNTIME recount numbers in this PR are
delta-derived from the changed files and are named
CI-unproven until exact-head measurement and CI complete.

## Appendix: channel row states

### `suppressed_quiet_named`

all events quiet/selected out; payload null, suppression receipted. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `cooldown_suppressed_named`

prior delivered key inside cooldown; retry_after_epoch named. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `duplicate_suppressed_named`

prior delivered key, cooldown disabled or unknown issue time. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `encoded_not_authorized_named`

authorize false; encoded only, sender never called. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `encoded_no_sender_injected_named`

endpoint shape; proof encoded, encode-only named. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `handed_to_sender_<proof>`

sender answered handed_off/received/acked; claim recorded as claim. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `sender_nack_named`

retry plan, exhaustion, or non-retryable dead-letter named per row. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

### `payload_too_large_named`

channel cap exceeded; dead-letter named, never truncated. The row binds channel, masked target, target hash, dedupe key, attempt, proof level and rank, sender status when present, retry plan or dead-letter naming, fixture labelling, provenance, and its channel receipt hash over previous delivery hash, dedupe key, channel, target hash, payload hash, proof, status, and attempt — so a later audit can recompute every binding from caller-owned receipts alone.

Endpoint parity note: the same action name, parameters (`audit_watch_result`, `authorize`, `delivery_channels`, `delivery_targets`, `quiet_events`, `deliver_events`, `max_attempts`, `retry_base_s`, `delivery_attempt`, `delivery_cooldown_s`, `prior_delivery`), and result shape serve the tool action, the plain-word ask, and the HTTP endpoint; only the injected sender differs, and the endpoint injects none.
