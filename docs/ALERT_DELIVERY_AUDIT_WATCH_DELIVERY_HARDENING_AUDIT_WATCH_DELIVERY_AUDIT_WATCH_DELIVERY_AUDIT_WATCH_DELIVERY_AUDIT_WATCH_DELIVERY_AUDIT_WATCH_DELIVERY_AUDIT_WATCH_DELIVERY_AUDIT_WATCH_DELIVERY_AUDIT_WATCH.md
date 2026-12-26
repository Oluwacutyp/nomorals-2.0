# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch

Stacked successor on PR #501 (head `892da8874afd2a8c046f8752c442c2d5874a5305`).
This slice is the audit-watch layer over the PR501 hardening
delivery audit, following the hardening pattern
delivery -> audit -> audit-watch -> delivery -> audit ->
audit-watch.  It extends the existing `verify_fabric` tool;
there is no new tool and the registry census is unchanged at
1188 tools / 83 declared / 13 declared-False, delta-derived
and CI-unproven until the exact-head measurement run
completes.  Lint ceilings are never raised and counts are
never blindly re-recorded.  The parallel proof chain is
untouched and no existing action changes meaning.

## Actions

- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` -- one PR501 delivery-audit poll compared against
  the caller-owned previous receipt.
- `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` -- re-derive a watch receipt and refuse forgery.

Both actions are pure reads and receipt-only: the watch
sends nothing, appends nothing and schedules nothing, and
no external send is claimed anywhere in this slice.  On the
endpoint surface they are GET pure reads when their evidence
rides as JSON in the query, and POST reads with the evidence
in the body.  The plan/deliver actions stay POST-only, and
the prior/now evidence stays POST-only, never query.  Plain
words resolve to the watch action, or with an explicit
verify/recompute verb to the verify action; plain words
never send, never authorize and never inject a sender.

## Input: the PR501 audit poll

One poll is one PR501 delivery audit: the audit receipt
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`), the delivery report (`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`), the
PR479 audit-watch receipt that the audit re-derived from,
and the sealed delivery policy.  The audit is recomputed,
never trusted: the watch re-verifies the audit receipt
against the report and compares the recomputed verdict,
findings and counts against the receipt the caller
presents, so a poll cannot be fabricated by editing the
receipt.  When only the report rides along, the audit is
re-run from it.  When neither rides along, or the audit
cannot be recomputed, the watch emits `rung_down` naming
the reason instead of guessing.  The previous state is
caller-owned, passed as `previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`: either a prior watch
receipt from this layer or a prior delivery-audit receipt,
hash-verified strict before any comparison.  A previous
receipt whose hash does not recompute, whose format is not
one of the closed receipt formats, or whose snapshot is
inconsistent is refused by name; the watch never silently
rebases onto unverified state.

## Sealed thresholds

The comparison runs under sealed thresholds that are hashed
into the receipt: the watch label (`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label`, bounded
length), the gated finding severities
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities`, a closed subset of the
severity vocabulary) and the finding-growth threshold
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth`, bounded integer).  Thresholds are
validated before use and refused by name when out of range,
of the wrong type, or outside the closed vocabulary; they
are never clamped into range.  Because the thresholds are
sealed into the receipt hash, a later poll cannot quietly
widen its own gates: changing a threshold changes the
sealed spec, and the receipt names the spec change instead
of silently comparing across different gates.

## Closed events

The comparison emits events from a closed vocabulary only:
`baseline` for the first poll with no previous receipt,
`no_change` when verdict, findings and counts are identical
to the previous poll, `new_finding` when a gated finding
appears that the previous poll did not have,
`finding_resolved` when a gated finding disappears,
`finding_growth` when the gated finding count grows by at
least the sealed threshold, `fixture_as_live` when the
audit reports fixture evidence counted as live,
`ack_counted_as_fixed` when an ack was counted as a fix,
`recovered` when a previously dirty poll returns clean, and
`rung_down` when the poll itself could not be fully
recomputed and the watch names the rung it fell to instead
of guessing.  Fixture-as-live and ack-counted-as-fixed alarm
on every poll they are present, not just the first, and ack
is never fixed: an acked envelope resolving a finding is
reported as acked, never as fixed, and watch/cleared is
never fixed either.  Fixture is never live.

Event semantics are deliberately conservative: a poll that
cannot recompute its audit emits rung_down and no other
event, so a broken poll can never masquerade as no_change
or recovered; baseline is emitted only when no previous
receipt is presented, never as a fallback for an
unverifiable one; and recovered requires the previous poll
to have been dirty and this poll to recompute clean, so two
consecutive clean polls are no_change, not repeated
recoveries.  A rung-down poll carries the previous snapshot
forward so the next poll still compares against the last
verified state rather than against nothing.

## The watch receipt and verify

The watch returns a hash-bound receipt naming the sealed
thresholds, the previous receipt hash it chained from, the
closed events emitted, the recomputed audit snapshot and
the honesty flags: ack is not fixed, fixture is not live,
watch/cleared is not fixed, and no authority is minted.
The receipt hash is unkeyed sha256: internal consistency
against an anchored copy, not authenticity, and the receipt
says so in plain words.  The verify action (`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify`, receipt
passed as `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`) re-derives the receipt from its
sealed contents -- spec, snapshots and events -- and
refuses forged authority: a receipt claiming no_change over
a poll whose findings moved, claiming recovered while still
dirty, hiding a fixture-as-live or ack-counted-as-fixed
alarm, or claiming a fix fails verification by name even if
its hash was recomputed.  Secret-shaped or path-shaped
evidence in any input is refused by code only and never
echoed into the receipt, an error or a log.

## Endpoint and plain-word parity

Plain words, the tool action and the endpoint action are
the same read: `watch proof alert delivery hardening audit
watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
audit watch delivery audit watch delivery audit` resolves to
the watch action, and the verify/recompute form to the
verify action, while the PR501 audit, PR493 delivery and
PR479 watch plain words keep resolving to themselves.  On
GET, the previous receipt, watch receipt, audit receipt and
report evidence ride as JSON-encoded query fields under the
same evidence cap as the neighbouring reads; oversized
evidence is refused by name with a POST-the-body
instruction, never truncated.  Prior/now evidence remains
POST-only and is refused on GET by name.  Unknown fields are
refused, never silently ignored, evidence of the wrong type
is refused by field name, and the label/severities must be
strings while the growth threshold must be an integer.
Route descriptions name both new actions as pure reads and
restate that plan/deliver stay POST-only.

## Bounds, census and owed gates

No new tool is registered; the two actions live inside
`verify_fabric` and the census is unchanged at 1188/83/13,
delta-derived and CI-unproven.  The status bounds expose
the closed watch-events list and the maximum label length
under their own keys so the vocabulary is discoverable.
The register description, the plain-word examples and the
graph outputs all name the new actions and the watch-receipt
output.  Recount is delta-derived: +10 tests,
+1,224 counted Python lines.  Owed before any
landing: the exact-head measurement result (queued is not
green), Striker Breaker and Merlin seam review on the exact
head, and rebase/recount as the stack below lands.  No
merge, delete, close or cancel is part of this slice, and
PR159/PR162 are untouched.

## Test inventory

Ten new tests cover: a baseline poll and its verify;
no_change against a hash-verified previous receipt;
new_finding, finding_resolved and finding_growth transitions
under sealed severities and growth threshold; a report-only
poll and rung_down/recovered semantics; fixture-as-live and
ack-counted-as-fixed alarming every poll; previous receipt
hash-verified strict, including tampered and forged
previous state refused; sealed spec thresholds strict,
including out-of-vocabulary severities and out-of-range
growth refused by name; verify refusing forgery, including
rehashed receipts that hide alarms; plain-word, status-bounds
and endpoint GET parity, including plan/deliver and prior/now
staying POST-only on GET; spec-changed naming and rung-down
snapshot carry; endpoint POST secret-label refusal without
echo and tamper handling; and neighbour distinctness, so the
PR501 audit, PR493 delivery and PR479 watch actions keep
resolving to themselves.  Locally the new class passes 10/10
and new plus neighbouring audit/delivery/watch classes pass
40/40; the full file is 388/393 in a partial tree with the
same 1 failure and 4 errors as the base partial tree
378/383 (stub-registry shape and missing `nomorals.core`,
CI-only, named honestly), so zero new failures are
introduced.
