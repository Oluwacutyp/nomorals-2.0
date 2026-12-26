# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch

Stacked successor on PR #494 (head `15e323319c596b92d808a579c23eb445b84b6aab`).
This slice is the audit-watch layer over the PR494 gallery
delivery audit, following the gallery pattern
delivery -> audit -> audit-watch -> delivery -> audit ->
audit-watch.  It extends the existing `world_render` tool;
there is no new tool and the registry census is unchanged
at 1188 tools / 83 declared, delta-derived and CI-unproven
until the exact-head measurement run completes.  Lint
ceilings are never raised and counts are never blindly
re-recorded.  The canonical PR162 chain and PR159 are
untouched; do not land both gallery chains.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` -- one delivery-audit poll compared against the
  caller-owned previous receipt.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` -- re-derive a watch receipt and refuse forgery.

The watch is receipt-only: it sends nothing, appends
nothing and publishes nothing, and deployed/published are
always False in every receipt it returns.  No sender is
called and no external send or publish is claimed.  Plain
words resolve to the watch action, or with an explicit
verify/recompute verb to the verify action, and never with
a deliver/send/notify verb; plain words never send,
schedule or publish.  On the endpoint surface the watch is
a GET pure-read rung-down without payload: the previous
receipt and watch-receipt evidence ride POST-only and are
refused on GET by name, while delivery stays POST-only.

## Input: the PR494 audit poll

One poll is one PR494 delivery audit: the audit receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`), the delivery report (`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`),
the PR461 audit-watch receipt that the audit re-derived
from, and the sealed delivery policy.  The audit is
recomputed, never trusted: the watch re-audits the report
and compares the recomputed verdict, findings and counts
against the audit receipt the caller presents, so a poll
cannot be fabricated by editing the receipt.  The previous
state is caller-owned, passed as `previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`: either a prior
watch receipt from this layer or a prior delivery-audit
receipt, hash-verified strict before any comparison.  A
previous receipt whose hash does not recompute, whose
format is not one of the closed receipt formats, or whose
sealed thresholds do not match the thresholds sealed into
this poll is refused by name; the watch never silently
rebases onto unverified state.

## Sealed thresholds

The comparison runs under sealed thresholds that are hashed
into the receipt: the watch label (`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label`,
bounded length), the gated finding severities
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities`, a closed subset of the
severity vocabulary), the ack-rate floor
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor`, 0..1), the ack-rate drop
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop`, 0..1) and the dead-letter growth
threshold (`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth`, bounded integer).
Thresholds are validated before use and refused by name
when out of range, of the wrong type, or outside the closed
vocabulary; they are never clamped into range.  Because the
thresholds are sealed into the receipt hash, a later poll
cannot quietly widen its own gates: changing a threshold
changes the sealed spec and the previous-receipt chain
check names the mismatch.

## Closed events

The comparison emits events from a closed vocabulary only:
`baseline` for the first poll with no previous receipt,
`no_change` when verdict, findings and counts are identical
to the previous poll, `new_finding` when a gated finding
appears that the previous poll did not have,
`finding_resolved` when a gated finding disappears,
`dead_letter_growth` when dead-letter count grows by at
least the sealed threshold, `ack_rate_drop` when the ack
rate falls below the sealed floor or drops by at least the
sealed drop, `fixture_as_live` when the audit reports
fixture evidence counted as live, `recovered` when a
previously dirty poll returns clean, and `rung_down` when
the poll itself could not be fully recomputed and the
watch names the rung it fell to instead of guessing.
Fixture-as-live alarms on every poll it is present, not
just the first, and ack is never fixed: an acked envelope
resolving a finding is reported as acked, never as fixed,
and a finding that disappears only because it was acked
still surfaces through the ack-rate and finding events
rather than being silently cleared.

Event semantics are deliberately conservative: a poll that
cannot recompute its audit emits rung_down and no other
event, so a broken poll can never masquerade as no_change
or recovered; baseline is emitted only when no previous
receipt is presented, never as a fallback for an
unverifiable one; and recovered requires the previous poll
to have been dirty and this poll to recompute clean, so two
consecutive clean polls are no_change, not repeated
recoveries.

## The watch receipt and verify

The watch returns a hash-bound receipt naming the sealed
thresholds, the previous receipt hash it chained from, the
closed events emitted, the recomputed audit verdict and
counts, and the honesty flags: ack is not fixed, fixture
is not live, deployed/published are always False, and no
authority is minted.  The receipt hash is unkeyed sha256:
internal consistency against an anchored copy, not
authenticity, and the receipt says so.  The verify action
(`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify`, receipt passed as `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`) re-derives the
receipt from its sealed contents and refuses forged
authority: a receipt claiming no_change over a poll whose
findings moved, claiming recovered while still dirty, or
claiming deployed/published true fails verification by
name even if its hash was recomputed.  Secret-shaped or
path-shaped evidence in any input is refused by code only
and never echoed into the receipt, an error or a log.

## Guards and inapplicable evidence

Evidence that does not apply to an action is refused by
name, never silently ignored.  The previous receipt, label,
severities and rate/growth thresholds apply only to the
watch action; the watch receipt applies only to verify;
the audit receipt applies to the PR494 audit verify and to
this watch; the delivery report and the PR461 watch
receipt apply to the audit, its verify and this watch; and
the sealed policy applies to delivery, audit and watch
actions only.  Each guard names the field, the actions it
applies to and the action actually requested.  On the
endpoint, unknown fields are refused, label/severities must
be strings, rates must be numbers in 0..1, and the growth
threshold must be an integer in range, each refused by
field name with the offending value class named.

## Endpoint and plain-word parity

Plain words, the tool action and the endpoint action are
the same read: `watch gallery delivery audit watch delivery
audit watch delivery audit watch delivery audit watch
delivery audit` resolves to the watch action and the
verify/recompute form to verify, while the PR494 audit,
PR480 delivery and PR461 watch plain words keep resolving
to themselves.  Ask forwarding carries the previous
receipt, watch receipt, label, severities and thresholds
into the dispatched action; authorize, sender and clock
never ride plain words.  The describe caps expose the
closed watch-events list and the maximum label length, the
contracts table names the watch action, the register
description and examples name it, the capability map marks
both actions read-only, the graph outputs name the watch
receipt, and the tool schema documents every new parameter
as POST-only where it carries evidence.

## Bounds, census and owed gates

No new tool is registered; the two actions live inside
`world_render` and the census is unchanged at 1188/83,
delta-derived and CI-unproven.  Recount is delta-derived:
+10 tests, +1,415 counted Python lines.  Owed
before any landing: the exact-head measurement result
(queued is not green), Striker Breaker and Merlin seam
review on the exact head, and rebase/recount as the stack
below lands.  No merge, delete, close or cancel is part of
this slice.  The canonical PR162 chain and PR159 are
untouched, and both gallery chains must not land.

## Test inventory

Ten new tests cover: a baseline poll and its verify;
no_change against a hash-verified previous receipt;
new_finding and finding_resolved transitions under sealed
severities; dead-letter growth and ack-rate floor/drop
events at their thresholds; fixture-as-live alarming every
poll and ack never counted as fixed; tampered previous
receipt and threshold-mismatch refusal; forged watch
receipt and forged deployed/published refusal on verify;
secret-shaped evidence refused without echo; plain-word,
describe-caps, ask-forwarding and endpoint GET rung-down
parity, including previous/watch-receipt payloads staying
POST-only; and neighbour distinctness for the PR494 audit,
PR480 delivery and PR461 watch actions.  Locally the new
class passes 10/10, new plus neighbouring audit/delivery/
watch classes pass 40/40, and the full file passes 326/326
in a partial tree (local version/registry stubs outside the
PR tree, named honestly), so zero failures are introduced.
