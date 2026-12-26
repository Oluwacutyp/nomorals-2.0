# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery

Successor slice stacked on PR #255 (gallery delivery audit-watch
delivery audit-watch delivery audit watch). This slice adds the
delivery seam over the PR #255 watch receipt, following the
established alternating audit / watch / delivery pattern in this
stack. It adds no new tool: both actions live on the existing
`world_render` tool, so the tool census is unchanged at 1188/83.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`
  (POST-only) — plan or attempt delivery of one hash-verified
  audit-watch delivery-audit-watch delivery-audit-watch watch
  receipt.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`
  (GET pure-read; also POST with payloads) — re-derive a delivery
  receipt from this slice, cross-binding the watch receipt when
  one rides along.

Plain words: "deliver gallery delivery audit watch delivery audit
watch delivery audit watch" names the deliver action (planned
only, no sender is injected by plain words); "verify gallery
delivery audit watch delivery audit watch delivery audit watch
delivery" names the verify action.

## Input: the watch receipt is hash-verified first

The caller supplies the PR #255 watch receipt as
`audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
(or the whole watch result wrapper). Before anything is trusted,
the receipt is re-derived through the PR #255 watch verify path:
hash, sealed thresholds, snapshot, closed events
(baseline / no_change / new_finding / finding_resolved /
dead_letter_growth / ack_rate_drop / fixture_as_live / recovered /
rung_down), primary-event precedence, severity, alert and
deployed/published/live flags are all recomputed.

A tampered or otherwise unverifiable watch receipt is
`rung_down` with reason `watch_receipt_unverifiable`, named in
the receipt proof together with the verify findings. The sender
is not called, no delivery is claimed, classification and dedupe
key are null, and the caller-owned prior delivery state is
carried forward (`carried_prior_delivery_hash`). A missing watch
receipt takes the same rung_down path; it is never treated as a
clean or empty watch.

## Sealed delivery spec and channel allowlist

`delivery_spec` is validated and sealed before use:

- `channel` / `targets[].channel` must be on the allowlist:
  `webhook`, `email`, `chat`, `log`, `pager`. Anything else
  refuses named.
- Targets are masked: the sealed spec and every receipt carry
  only `target_hash` (sha256 of the target ref). The raw
  `target_ref` rides solely in the envelope handed to the
  injected sender and is never echoed in receipts, proofs or
  refusals.
- `label` (<= 80 chars), `min_severity` (closed severity
  vocabulary), `max_attempts` (1..5, bounded retry, refused
  never clamped), `cooldown_seconds` (0..86400) and `fixture`
  (strict boolean) are sealed into `spec_hash`. A spec change
  against the prior delivery receipt is named via
  `spec_changed`, never silent.
- Unknown spec fields refuse named; nothing is silently ignored.

## Authorization and the injected sender

`delivery_authorize` must be a strict boolean; truthy values
refuse named, never coerced. With authorize not exactly `True`
the result is `planned` / `not_authorized`: planned is not
attempted is not acked, and the sender is not called.

Delivery is attempted only through a caller-injected sender
callable (`delivery_sender`, Python surface only). There is no
built-in send anywhere in this organ: the tool and endpoint
surfaces inject no sender, so an authorized call there is
`rung_down` / `no_sender_injected`, named, with prior state
carried — plan-only, never a send claim. No socket is opened,
no scheduler runs, and nothing is persisted server-side; the
caller owns the prior receipt and the clock (`delivery_now`,
non-negative integer epoch).

## Severity gate, dedupe and cooldown

The classification severity is re-derived from the watch events
(new_finding carries its gated finding severity). Below the
sealed `min_severity` gate the delivery is `suppressed` /
`below_min_severity` and the sender is not called.

Dedupe/cooldown is caller-owned: the prior delivery receipt
(`prior_delivery`) is itself hash-verified before it is trusted
(an unverified prior refuses named). When the prior dedupe key
— hash of watch hash plus sealed spec hash — matches and the
prior status was acked/partial/planned/attempted inside the
sealed cooldown window, the delivery is `suppressed` /
`dedupe_cooldown`, sender not called.

The standing `fixture_as_live` forged claim is exempt from
dedupe/cooldown suppression (`forged_dedupe_exempt` in the
receipt): it alarms every poll and is never deduped away.

## Attempts: hash-chained ack/nack/partial/dead-letter

Each target is attempted up to `max_attempts` times through the
injected sender. The envelope binds kind, channel, target ref,
label, fixture flag, watch hash, primary event, events,
severity, alert, fixture_as_live, verdict, dead-letter count,
ack rate, digest, attempt number and dedupe key, with
`deployed`/`published` false and `ack_is_not_fixed` true.

Sender replies map to a closed outcome vocabulary: `ack`/`acked`,
`partial`, `nack`/`nacked` (retryable only when explicitly
true), `fail`/`failed`; anything else, a non-dict reply or a
sender exception is a failed attempt, never rounded up. Retry
delays are the sealed plan the caller schedules between calls;
the organ does not sleep.

Every attempt row is hash-chained: `prev_attempt_hash` links to
the previous row (the chain roots in the dedupe key plus prior
delivery hash), and `attempt_hash` binds target index, channel,
sealed target hash, attempt number, outcome, retryable flag,
hashed ack ref and fixture flag. The receipt carries
`attempt_chain_hash` and per-target `target_statuses`. A target
whose bounded retries end in failure or nack is `dead_letter`,
named. Overall status algebra: all acked -> `acked`; any
acked/partial -> `partial`; all dead-letter -> `dead_letter`;
otherwise `failed`. A fixture sender ack is reason
`fixture_sender_ack_not_live`: fixture is never live.

## Receipt and verify

The delivery receipt kind is
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`,
hash-bound under
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash`
and returned under
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt`.
`deployed` and `published` are always false,
`publish_status` is always `not_published`, and `live` is
always false. Ack is the sender's claim only: ack != fixed,
and live delivery is not verified by this organ.

Verify re-derives the receipt pure-read: receipt hash, spec
seal, channel allowlist and target-hash shape, severity/
attempts/cooldown bounds, strict-bool authorized, status/reason
consistency against the closed reason vocabulary, classification
event vocabulary, precedence order, primary event, alert and
forged-exemption flags, severity consistency, dedupe key,
attempt hash chain, attempt sequence and terminal-outcome
rules, per-target statuses and overall status algebra, and
forged deployed/published/live/fixed/authority claims. When
the watch receipt rides along it is hash-verified and
cross-bound: watch hash must match and the classification must
re-derive identically. A missing receipt is a named rung_down,
never a silent pass.

Unkeyed sha256 hashes prove consistency, never authenticity: a
rehashed forgery is caught only where re-derivation disagrees,
and no hash here is a signature.

## Refusals

Secret or filesystem-path input anywhere in the watch receipt,
prior delivery, delivery spec or verify inputs refuses named
with no echo of the value. Inapplicable parameters refuse named
on every surface (tool, plain words, endpoint) instead of being
silently ignored. Delivery payloads are POST-only and never
ride a query string; verify is GET pure-read. The endpoint
plans only: it injects no sender.

## Counts

No new tool; census unchanged at 1188/83. Test and line counts
in README.md and docs/SUITE_RUNTIME.md are delta-derived from
this slice (+7 world-render tests) and CI-unproven until the
exact-head measurement run completes green; a queued run is not
a green run. Owed gates at packet time: exact-head measurement
green, Striker Breaker review, Merlin seam review.

## Closed status and reason vocabulary

Statuses: `planned`, `suppressed`, `attempted`, `acked`,
`nacked`, `partial`, `failed`, `dead_letter`, `rung_down`
(the shared gallery watch delivery status vocabulary; this
seam emits planned/suppressed/acked/partial/failed/
dead_letter/rung_down).

Reasons and the only statuses each may pair with:

- `watch_receipt_unverifiable` -> `rung_down`
- `below_min_severity` -> `suppressed`
- `dedupe_cooldown` -> `suppressed`
- `not_authorized` -> `planned`
- `no_sender_injected` -> `rung_down`
- `fixture_sender_ack_not_live` -> `acked`, `partial`
- `attempted_via_injected_sender` -> `acked`, `partial`,
  `dead_letter`, `failed`

Verify refuses any other pairing as
`reason_status_inconsistent`, and additionally checks that
`not_authorized` receipts were not authorized, that attempted
or no-sender receipts were authorized, and that the fixture
reason only rides fixture receipts.

## Classification carried in the receipt

For a verified watch receipt the delivery receipt classification
binds: the closed event names in precedence order, the primary
event, the alert flag (fixture_as_live, dead_letter_growth,
new_finding, ack_rate_drop or rung_down present), the
re-derived severity, the fixture_as_live / forged_claim flags,
the rung_down flag, and the watch snapshot summary (verdict,
findings total, dead-letter count, ack rate) plus the watch
digest. Verify recomputes every one of these from the event
vocabulary and, when the watch receipt rides along, from the
watch receipt itself; a classification that disagrees is a
finding, never silently corrected.

## What this slice deliberately does not do

- It does not send anything itself. No built-in sender, no
  socket, no webhook client, no mail transport.
- It does not schedule, poll, persist or remember. The caller
  owns prior state, cooldown clock and retry scheduling.
- It does not fix, remediate or close findings. Ack is not
  fixed; a dead letter is named, not repaired.
- It does not deploy or publish. `deployed`/`published` are
  always false and `publish_status` is always
  `not_published`; deployment requires a host receipt this
  organ cannot issue.
- It does not authenticate receipts. Unkeyed sha256 is
  consistency, not authenticity, and no field here is a
  signature or an authority grant; forged signed/authenticated/
  fixed/live-delivery claims are verify findings.
- It does not touch PR #159 or PR #162 (the canonical gallery
  watch and its duplicate); this stack continues from PR #255
  only.
