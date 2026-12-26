# Gallery delivery audit-watch delivery audit-watch delivery

Successor slice stacked on PR #222 (gallery delivery audit-watch
delivery audit watch, head `3ee48ad2e953a11fd63d6c3187c7b8f78e18b0bc`,
itself stacked on PR #207). PR #222 added the sealed-threshold watch
over audit-watch delivery-audit receipts: a current audit (hash-verified
receipt, or fresh audit-watch delivery receipts re-audited) diffed
against the caller's hash-verified previous audit/audit-watch receipt
into the closed events `baseline`, `no_change`, `new_finding`,
`finding_resolved`, `dead_letter_growth`, `ack_rate_drop`,
`fixture_as_live`, `recovered`, and `rung_down`, with a hash-bound watch
receipt that its verify action re-derives. This slice is the delivery
seam over that watch receipt: it turns one verified watch receipt into
a delivery plan, or — only through a sender the caller injects — a
delivery attempt, and issues a hash-chained delivery receipt that its
own verify action re-derives pure-read.

Two actions on the existing `world_render` tool (no new tool, census
1188 tools / 83 needs-brain unchanged):

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`

Receipt kind:
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`.
Envelope kind:
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-envelope/1`.

## What one delivery does

The caller supplies the PR #222 watch receipt as
`delivery_audit_watch_delivery_audit_watch_receipt` (bare, wrapped in
its own key, or as JSON text — all three ride the same seam) plus a
sealed delivery spec in `delivery_spec`. The watch receipt is
hash-verified before anything in it is trusted: the delivery action
runs the PR #222 verify over it first, and a tampered or otherwise
unverifiable watch receipt is never delivered. That case is
`rung_down` with reason `watch_receipt_unverifiable`, no classification
is claimed, the sender is not called, and the caller's prior delivery
state is carried forward in `carried_prior_delivery_hash` so the chain
survives the bad poll. A missing watch receipt is the same named
`rung_down`, never a clean or empty delivery.

From a verified watch receipt the seam re-derives a classification:
the closed event names in fixed precedence order, the primary event,
whether the watch alerts, the severity re-derived from the event
severities (a `new_finding` event carries its gated finding severity),
whether the standing `fixture_as_live` forged claim is present, whether
the watch itself is `rung_down`, and the snapshot summary (verdict,
findings total, dead-letter count, ack rate) plus the watch digest.
The classification is bound into the delivery receipt, and verify
re-derives it from the watch receipt when one rides along, so a
classification edited after the fact fails cross-binding by name.

## Sealed spec, allowlisted channels, masked targets

The delivery spec is validated and sealed: its `spec_hash` binds every
value, so changing the spec after the fact breaks the seal and verify
names `spec_seal_mismatch`. The spec carries:

- `targets` (or the single-target shorthand `channel` + `target_ref`)
  — at most the bounded target count; each channel must be on the
  allowlist `webhook`, `email`, `chat`, `log`, `pager`. A channel
  outside the allowlist refuses named; there is no generic or
  caller-defined channel.
- `label` — bounded string naming the delivery.
- `min_severity` — the sealed severity gate. A watch classification
  below the gate is `suppressed` with reason `below_min_severity` and
  the sender is not called; suppression is a named receipt, not a
  silent drop.
- `max_attempts` — bounded retry per target; out-of-range or boolean
  values refuse named, never clamp.
- `cooldown_seconds` — bounded caller-owned cooldown window.
- `fixture` — strict boolean. A fixture delivery is never live, and a
  fixture sender's ack is reported with reason
  `fixture_sender_ack_not_live`, never rounded up to a live delivery.

Raw target references never ride a receipt. The sealed spec stores
each target as a channel plus a `target_hash`; the raw `target_ref`
appears only inside the envelope handed to the injected sender, and
the sender's `ack_ref` is likewise stored only as `ack_ref_hash`.
Tests assert the raw target and ack reference do not appear anywhere
in the returned payload.

## Authorize, sender, and the plan-only surface

`delivery_authorize` must be a strict boolean. Truthy values such as
`"yes"`, `1`, or a list refuse named and are never coerced; the
endpoint enforces the same strictness before the kernel is reached.
With authorize not exactly `True`, the seam plans only: status
`planned`, reason `not_authorized`, no attempts, sender not called.
Planned is not attempted is not acked, and the receipt says so.

There is no built-in send. Delivery is attempted only through a
callable sender injected by the caller in-process
(`delivery_sender`); a non-callable sender refuses named. The tool
surface and the HTTP endpoint inject no sender, so on those surfaces
an authorized delivery is `rung_down` with reason
`no_sender_injected` and prior state carried — a named plan-only
outcome, never a send claim. Plain words behave the same way:
"deliver gallery delivery audit watch delivery audit watch" names the
action, payloads ride POST-only, and with no sender injected the
result plans only and publishes nothing.

## Dedupe, cooldown, and the forged-claim exemption

Dedupe and cooldown are caller-owned. The caller passes its previous
delivery receipt of this slice as `prior_delivery`; it is
hash-verified before it is trusted, and a tampered prior refuses named
rather than deduping against an unverified receipt. The dedupe key
binds the watch hash and the spec hash. When the prior delivery has
the same dedupe key, a terminal-or-planned status, and the caller's
clock (`delivery_now`, a non-negative integer epoch the caller owns)
is inside the sealed cooldown, the new delivery is `suppressed` with
reason `dedupe_cooldown` and the sender is not called. After the
cooldown expires the same watch delivers again, and a spec change
against the prior is named via `spec_changed` and the bound prior
delivery hash.

One claim is exempt from suppression: the standing `fixture_as_live`
forged claim. When the watch classification carries it,
`forged_dedupe_exempt` is true and the delivery alarms on every poll,
even inside the cooldown window, because a forged live claim must
never be deduped away into silence. Verify re-derives the exemption
from the classification and names a mismatch.

## Attempts, ack/nack, partial, dead-letter

When authorized with an injected sender, each target is attempted up
to the sealed `max_attempts`. The envelope handed to the sender binds
the channel, the raw target reference (sender-only), the label, the
fixture flag, the watch hash, the primary event and event list, the
severity, the alert and `fixture_as_live` flags, the snapshot verdict,
dead-letter count and ack rate, the digest, the attempt number, and
the dedupe key, and it carries `deployed: false`, `published: false`,
and `ack_is_not_fixed: true` so no downstream reader can mistake an
ack for a fix or a deployment.

Sender replies are read strictly: `ack`/`acked` is acked, `partial`
is partial, `nack`/`nacked` is nacked with retry only when the reply
says `retryable` is exactly true, `fail`/`failed` retries unless
`retryable` is exactly false, and anything else — including a sender
exception — is a failed attempt. Every attempt row is hash-chained:
each row binds its target index, channel, target hash, attempt
number, outcome, retryable flag, ack-reference hash, fixture flag, and
the previous attempt hash, and the receipt binds the final
`attempt_chain_hash`. A target whose bounded retry is exhausted, or
which is permanently nacked, is `dead_letter` — named, never rounded
up. The overall status is `acked` only when every target acked,
`partial` when some target acked or partially delivered and another
did not, `dead_letter` when every target dead-lettered, and `failed`
otherwise, with per-target `target_statuses` recorded. Retry delays
are the sealed plan the caller schedules between calls; the organ
never sleeps, opens a socket, or sends anything itself.

## Verify re-derives, pure-read

`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`
re-derives a delivery receipt of this slice without calling any
sender: the receipt hash, the spec seal, the channel allowlist and
target-hash shape, the severity gate, the status/reason algebra, the
classification vocabulary, precedence, severity, alert and
forged-claim flags, the dedupe key, the attempt hash chain and
per-target attempt sequences, the derived target statuses and overall
status, and the honesty flags. Forged claims — `deployed`, `published`,
`live`, a non-`not_published` publish status, or authority claims such
as `signed`, `authenticated`, `fixed`, or `external_send_claimed` —
are named findings, and unknown fields are named rather than ignored.
Rehashing a forged receipt does not save it: re-derivation disagrees
with the forgery and verify names where. When the watch receipt rides
along it is hash-verified and cross-bound (watch hash plus
classification re-derived); cross-binding a different watch receipt
fails as `watch_hash_mismatch`. A missing delivery receipt is a named
`rung_down` with `valid: false`, never a clean verify.

Unkeyed sha256 hashes prove consistency, never authenticity: a
rehashed forgery is caught only where re-derivation disagrees, and no
hash in this slice is a signature. Receipt-only means exactly that —
no scheduler, no persistence, no publish, and no external-send claim
is made by the organ itself.

## Honesty rules, held everywhere

- Fixture is never live; a fixture ack is named not-live.
- Ack is not fixed; the envelope and every proof string say so.
- `deployed` and `published` are always false, `publish_status` is
  always `not_published`, and `live` is always false.
- Secret- or path-shaped input — in the spec, the watch receipt, the
  prior delivery, or the delivery receipt under verify — refuses with
  no echo of the offending value.
- Inapplicable parameters refuse named on every other action, never
  silently ignored: the new delivery-receipt parameter applies only to
  the verify action, the watch-receipt parameter gained exactly the
  deliver and verify actions of this slice, and the shared delivery
  spec/authorize/now/sender parameters gained exactly the deliver
  action.
- Delivery is POST-only; verify is GET pure-read. On GET, the deliver
  action and every payload parameter refuse as POST-only and never
  ride a query string; a bare GET verify returns the pure-read
  `rung_down` rung.

## Surfaces

Plain words: "deliver gallery delivery audit watch delivery audit
watch" plans the delivery; "verify gallery delivery audit watch
delivery audit watch delivery" names the verify. Earlier phrases keep
their actions: "deliver gallery delivery audit watch" still delivers
the delivery-audit-watch receipt, and "watch gallery delivery audit
watch delivery audit" still watches. Describe lists both actions, the
contract, and the channel/status caps. Register parity: both actions
are `MEM_READ`, the new parameter and graph output are declared, and
the tool function plans from JSON strings with no sender injected, so
an authorized tool call is the named `no_sender_injected` rung.

## Tests and counts

Seven tests cover planned/acked/verify cross-binding (including
wrapped and JSON-text watch receipts), tampered-watch `rung_down` with
prior carried, strict authorize/spec/secret refusal, the severity
gate plus dedupe/cooldown with the forged-claim exemption, retry /
partial / dead-letter / fixture / no-sender outcomes, verify forgery
re-derivation, and plain-words/describe/register/endpoint parity
(POST plan-only, POST verify, GET pure-read verify, GET deliver and
payload refusal, strict authorize over HTTP). Counts are delta-derived
and CI-unproven until exact-head measurement: 61,289 test functions
(+7 over PR #222's 61,282), census unchanged at 1188 tools / 83
needs-brain, no new tool. Owed gates on the exact head: registry
measurement, Striker Breaker, and Merlin seam. No merge, delete,
close, or cancel is performed by this slice; PR #159 and PR #162 are
untouched.
