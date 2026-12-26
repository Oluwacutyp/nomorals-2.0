# Gallery delivery audit-watch delivery audit watch

Stacked successor on PR #221 (`d9a092a42d48bdf466b6f3bcae4939499d214780`,
itself stacked on PR #205). The canonical gallery chain
PR #162 -> PR #174 -> PR #179 exists separately and is untouched;
nothing is closed. This slice adds the audit-watch over the
gallery delivery audit: one delivery-audit poll compared against
caller-owned previous state, receipt-only, plus its verify.

## Actions

| Action | Kind | Sends / publishes |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch` | pure read | nothing |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` | pure read | nothing |

The current poll is either a delivery-audit receipt
(`gallery_delivery_audit_watch_delivery_audit_receipt`, format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit/1`)
that must recompute through the delivery-audit verify — re-auditing
when the delivery report, watch receipt and policy also ride
along — or a delivery report
(`gallery_delivery_audit_watch_delivery_report`) from which the
audit is derived on the spot. With neither, the watch is a named
rung-down receipt: no comparison is claimed, the previous
snapshot is carried, and deployed/published stay false. The watch
receipt format is
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`.

## Sealed thresholds

Thresholds are sealed into the receipt spec with a spec hash and
are strict, never clamped: a label of at most 80 chars with
secret/path-shaped labels refused un-echoed; finding severities a
duplicate-free subset of the audit severities gating
`new_finding`; ack-rate floor and drop each a finite number in
0..1 (booleans refused); dead-letter growth an integer in
1..100000. Out-of-vocabulary values refuse by name. A changed
spec versus the previous receipt is named via `spec_changed`
rather than silently re-baselining the comparison.

## Previous state, hash-verified strict

Previous state is caller-owned and hash-verified before any
comparison: either a previous watch receipt of this slice, whose
watch hash, deployed/published/delivery claims and snapshot
consistency must all recompute, or a delivery-audit receipt,
which must pass the delivery-audit verify. Tampered previous
state refuses by name and is never compared unverified. The
snapshot derived from an audit receipt binds the audit, report,
watch and chain-head hashes, clean flag, severity counts,
findings by code, outcome counts and totals, envelope and
receipt totals, partial flag, acked count and ack rate,
dead-letter count, and the fixture-as-live flag, with
`ack_is_not_fixed` true and deployed/published false; snapshot
validation re-derives severity counts from the closed finding
vocabulary, outcome totals, ack rate and the clean flag, so a
forged snapshot cannot smuggle a quieter history into the
comparison.

## Closed event vocabulary

| Event | Meaning |
|---|---|
| `baseline` | First comparable poll; the caller owns this receipt as previous state. |
| `no_change` | No gated change versus the previous snapshot; below-severity new findings are named in the event detail. |
| `new_finding` | A gated-severity finding code count grew versus previous. |
| `finding_resolved` | A finding code count fell versus previous. |
| `dead_letter_growth` | Dead-letter outcomes grew at or above the sealed growth threshold. |
| `ack_rate_drop` | Acked share of outcomes fell below the sealed floor or dropped by at least the sealed drop threshold. An ack is receipt evidence, never a fix. |
| `fixture_as_live` | The current audit carries fixture_as_live findings; alarms every poll and the watch is not valid. |
| `recovered` | Previous poll was rung-down and the current audit is clean with fixture-as-live cleared. |
| `rung_down` | No current audit supplied, the current audit does not recompute, or its snapshot is inconsistent; no comparison is claimed and the previous snapshot is carried. |

Events are derived deterministically from the sealed spec, the
previous snapshot and the current snapshot. Fixture-as-live
alarms on every poll it is present, including the baseline poll,
and makes the watch invalid: fixture is never live. Ack-rate
events treat an ack as receipt evidence only — ack is never a
fix, and a falling ack rate is named even when findings are
unchanged. Dead-letter growth compares outcome counts, not
claims. Below-severity new findings do not gate `new_finding`
but are named in the event detail and in `no_change`, so gating
never hides them. Recovery requires a clean current audit with
fixture-as-live cleared after a rung-down previous poll.

## Receipt and verify semantics

The watch receipt binds the sealed spec, previous hash and
snapshot, current (or carried) snapshot, rung-down state and
reason, spec-changed flag, events and event names, and the
honesty stamps: delivery `receipt_only_no_external_send`,
`ack_is_not_fixed` true, deployed false, published false,
publish status `not_published`. Its `watch_hash` is an unkeyed
sha256 over that core — consistency evidence, not authenticity,
deployment or publication; deployment still requires a host
receipt this organ cannot issue, so deployed/published are
always false on every output of this slice, including verify.
Verify recomputes the watch hash, re-seals the spec from its
fields and requires it to match, refuses forged deployed/
published/publish-status/delivery/ack claims, validates both
snapshots against the closed vocabulary, and re-derives the
events from spec + previous + current, requiring an exact match.
Secret- or path-shaped evidence in a receipt refuses without
echo.

## Plain words and endpoint parity

Plain words: "watch gallery delivery audit watch delivery audit"
resolves to the watch, and "verify watch gallery delivery audit
watch delivery audit" to verify. Neighbours keep their actions:
"watch gallery delivery audit" is still the earlier
delivery-audit watch, "audit gallery delivery audit watch
delivery" is still the delivery audit, and "deliver gallery
delivery audit watch" is still encode-only delivery. Plain
words never send, schedule or publish.

On the endpoint, the watch and verify are GET pure reads: a GET
watch without payload is the named rung-down receipt, and the
plain-word watch on GET is not a delivery attempt. Previous
state, the watch receipt, the audit receipt and the delivery
report are POST-only payloads and never ride a query string;
sealed threshold fields ride as typed endpoint parameters with
the same strict ranges. Delivery remains POST-only encode-only
on this surface (no sender injected), unchanged by this slice.

## Snapshot contract in detail

The snapshot is the only thing compared across polls, so its
shape is part of the contract and every field is re-derived on
validation rather than trusted:

| Field | Derivation |
|---|---|
| `audit_hash` | Hash of the current delivery-audit receipt core. |
| `report_hash` | Hash of the delivery report the audit recomputed. |
| `watch_hash` | Hash of the delivery-audit-watch receipt the delivery encoded. |
| `chain_head_hash` | Head of the hash-chained delivery receipt history. |
| `clean` | True exactly when the audit findings list is empty. |
| `severity_counts` | Re-derived from findings by code through the closed vocabulary. |
| `findings_by_code` | Count per finding code; codes outside the vocabulary invalidate the snapshot. |
| `outcome_counts` | Delivery outcome statuses, each inside the status vocabulary. |
| `outcomes_total` | Must equal the sum of outcome counts. |
| `envelopes_total` / `receipts_total` | Envelope and chain lengths from the audit. |
| `partial_delivery` | Partial is named in the snapshot, never rounded up. |
| `acked` / `ack_rate` | Acked outcomes and their share, rounded to six places, null with no outcomes. |
| `dead_letter` | Dead-letter outcome count driving the growth event. |
| `fixture_as_live` | True exactly when a fixture_as_live finding is present. |
| `ack_is_not_fixed` | Always true; an ack is receipt evidence, never a fix. |
| `deployed` / `published` | Always false; this organ cannot issue a host receipt. |

Because severity counts, totals, ack rate, clean and
fixture-as-live all recompute from findings-by-code and outcome
counts, a caller cannot carry a snapshot that understates
findings, inflates the ack rate, or hides dead letters: any such
edit fails snapshot validation, and a previous receipt carrying
it refuses before comparison. The same validation runs inside
verify on both the current and previous snapshots, so a receipt
minted elsewhere with inconsistent snapshots does not verify
here either.

## Threshold semantics in detail

| Threshold | Type | Default | Refusal |
|---|---|---|---|
| label | string, at most 80 chars | empty | secret/path-shaped labels refuse un-echoed |
| finding severities | duplicate-free subset of critical/high/medium/low | critical, high | duplicates or unknown severities refuse |
| ack-rate floor | finite number 0..1 | 0.0 | booleans, non-finite and out-of-range refuse, never clamped |
| ack-rate drop | finite number 0..1 | 0.25 | same strictness; a drop threshold of 0 disables drop comparison but not the floor |
| dead-letter growth | integer 1..100000 | 1 | booleans, strings, zero and over-cap refuse |

The sealed spec is hashed into the receipt and re-sealed from
its fields during verify; editing a threshold after the fact
breaks either the spec seal or the watch hash. When the spec
differs from the previous receipt's spec, `spec_changed` is set
on the new receipt so a threshold change is visible in the
history instead of silently changing what counts as a finding,
a drop, or growth between polls.

## Failure modes, named

Every failure mode is a named outcome, never a quiet success. A
current audit that does not recompute — tampered findings, a
forged deployed or published claim, a broken audit hash — makes
the poll rung-down with reason
`current_audit_hash_inconsistent`; a report from which no audit
can be derived is `current_audit_underivable`; an audit whose
snapshot fails validation is
`current_audit_snapshot_inconsistent`; and no current evidence
at all is `no_current_delivery_audit_supplied_post_only`, which
is also the GET pure-read answer. In each rung-down the previous
snapshot is carried unchanged, `comparison_claimed` is false,
and the next clean poll reports `recovered` rather than
pretending the gap never happened. Previous state that fails
hash verification, carries forged claims, or holds an
inconsistent snapshot refuses the whole watch call by name —
there is no path where unverified previous state is compared.
Inapplicable parameters refuse by name too: previous state and
thresholds apply only to the watch action, and the watch
receipt applies only to verify, so a misrouted payload is never
silently ignored on a neighbouring action.

## Tests and recount

Ten new tests cover: baseline/no-change/verify with previous as
watch receipt or audit receipt; report poll, rung-down and
recovered; new-finding and finding-resolved under sealed
severities; dead-letter growth and ack-rate drop/floor with
sealed thresholds staying quiet above the observed change;
fixture-as-live alarming every poll; previous hash-verified
strict with tampered watch/audit and tampered current rung-down;
sealed spec thresholds strict with secret label un-echoed;
verify refusing forged deployed/published/delivery/ack/spec/
event receipts; plain-word/describe/inapplicable parity; and
endpoint GET rung-down plus POST parity with previous/receipt
payloads POST-only. Recount is delta-derived (+10 tests, +1,264
counted Python lines, +939 in `nomorals/`), labelled
CI-unproven; exact-head measurement is dispatched and queued is
not green. No new tool; census 1188/83 unchanged. Owed: Striker
Breaker and Merlin seam clear on the exact head.
