# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch

Stacked successor on PR #305
(`7d7d8a153334f9d2781c92cb23c1f6995384b1b1`). This slice adds
the audit-watch over the gallery delivery audit-watch
delivery audit-watch delivery audit-watch delivery audit
receipts PR #305 produces: one delivery-audit poll is
compared with caller-owned previous state under sealed
thresholds, and the comparison itself is a hash-bound,
re-derivable receipt. Action names are distinct from every
earlier gallery audit-watch: nothing here reuses those
actions, formats, or parameter names, and no existing action
changes meaning. The canonical PR162 -> PR174 -> PR179 chain
and PR159 are untouched. The registry census is unchanged
(1188 tools / 83 departments at the base, delta-derived and
CI-unproven until exact-head measurement lands): this slice
adds actions inside the existing `world_render` organ, not a
new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` | GET pure read, rung-down without payload | nothing |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` | GET pure read | nothing |

The watch consumes the PR #305 audit receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`)
or, when no audit receipt rides along, derives the audit
itself from the delivery report
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`)
plus the hash-verified watch receipt and sealed policy when
they ride along. Previous state rides in
`previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`,
and the watch receipt it returns rides back in
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
for verify. With no current audit supplied the watch is a
named rung-down receipt, never an invented clean poll:
plain-word and endpoint GET surfaces therefore answer
honestly without payload, while previous and watch-receipt
payloads are POST-only and never ride a query string.

## Sealed thresholds

Thresholds are sealed into the receipt spec and hashed: an
optional label (bounded, secret-shaped labels refused without
echo), the finding severities that count as new or resolved
(a duplicate-free subset of the closed severity vocabulary,
defaulting to critical and high), an ack-rate floor, an
ack-rate drop bound, and a dead-letter growth bound. Every
threshold is strict: booleans are not numbers, strings are
not integers, out-of-range values refuse named, and nothing
is clamped into a wider watch than the caller sealed. Verify
re-seals the spec from the receipt and requires an exact
match, so a receipt whose thresholds were edited after the
fact fails by name (`spec_seal_mismatch` or
`spec_outside_vocabulary`) instead of quietly re-deriving
under new rules. A spec change between polls is recorded on
the receipt (`spec_changed`) rather than hidden, so a
reviewer can see when the comparison rules themselves moved.

## Previous state, hash-verified strict

Previous state is caller-owned and hash-verified strict: a
previous watch receipt must recompute its watch hash and
carry a consistent snapshot, and a previous audit receipt
must verify as a PR #305 audit receipt, before either is
compared. Tampered previous state is refused whole, never
compared unverified, and a forged deployed claim in previous
state is refused rather than carried forward. The current
poll is held to the same standard: an audit receipt whose
hash does not recompute, or whose snapshot is inconsistent
with its findings, produces a named rung-down
(`current_audit_hash_inconsistent` or
`current_audit_snapshot_inconsistent`) instead of a baseline,
and a report that cannot be audited is
`current_audit_underivable`. A rung-down poll still returns
a receipt, carries the previous snapshot forward when one
exists, and can recover on the next honest poll, which is
named as a `recovered` event rather than silently resuming.

## Closed events

The event vocabulary is closed: `baseline` for the first
honest poll, `no_change` when the snapshot is unchanged,
`new_finding` and `finding_resolved` for severity-filtered
finding-code movement, `dead_letter_growth` when dead-letter
outcomes grow beyond the sealed bound, `ack_rate_drop` when
the ack rate falls below the sealed floor or drops by more
than the sealed bound, `fixture_as_live` whenever the
current audit carries that critical finding, `recovered`
when a rung-down previous poll is followed by an honest one,
and `rung_down` when no honest current audit can be derived.
Fixture-as-live alarms on every poll it is present, not only
on the poll where it first appears, because a fixture
claiming live delivery does not become acceptable by
persisting. Events are re-derived from the sealed spec, the
previous snapshot, and the current snapshot by verify; an
event list that does not recompute fails by name
(`events_do_not_rederive`), and event names outside the
closed vocabulary cannot be minted by editing a receipt.

## Snapshot

The snapshot is derived from the audit receipt alone: audit,
report, watch, and chain-head hashes, clean flag, severity
counts, findings by code, outcome counts, outcome, envelope,
and receipt totals, partial-delivery flag, acked count and
ack rate, dead-letter count, and the fixture-as-live flag.
Snapshot validation recomputes the internal arithmetic:
findings-by-code must agree with severity counts and the
clean flag, ack rate must agree with acked over outcomes,
and totals must be non-negative integers inside their caps.
A snapshot that does not validate is never compared; the
poll rung-downs or verify names it inconsistent. The
snapshot carries hashes and counts only: no raw targets, no
secret-shaped values, and no filesystem paths ride into the
watch receipt, and secret or path evidence in a watch
receipt makes verify refuse without echo.

## Verify

Verify recomputes the watch hash over the receipt core,
re-seals the spec, validates both snapshots, re-derives the
events from spec plus snapshots plus rung-down reason, and
checks every honesty flag: deployed and published exactly
false, publish status not_published, delivery exactly
receipt-only-no-external-send, and ack-is-not-fixed exactly
true. A forged deployed, published, delivery, or
ack-as-fixed claim is a named finding, and rehashing a forged
receipt does not help, because the flags and events are
re-derived rather than trusted. Verify is a pure read: it
sends nothing, appends nothing, schedules nothing, and
publishes nothing, and its receipt states the boundary in
plain words: ack is not a fix, fixture is not live, and
deployment requires a host receipt this organ cannot issue.

## Surfaces

Plain words name the watch: "watch gallery delivery audit
watch delivery audit watch delivery audit watch delivery
audit" resolves to the watch action and the verify-prefixed
form to watch verify; the neighbouring audit, delivery, and
earlier watch phrases keep resolving to their own actions,
and plain words never send, schedule, or publish. Endpoint
GET is a pure read: the watch action itself rides GET and
answers rung-down without payload, while previous,
watch-receipt, and audit-receipt payloads are POST-only and
never ride a query string. Delivery stays POST-only (GET 405
any casing, plain-word deliver included), preserved exactly
as PR #305 left it, and inapplicable threshold or previous
parameters on other actions refuse named instead of being
silently ignored.

## Honesty boundaries

- Deployed and published are always false; watching audit
  receipts deploys and publishes nothing, and no host
  deployment is certified by a clean watch.
- Fixture is never live and ack is never fixed, in the
  audit, the watch, and the verify receipt alike;
  fixture-as-live alarms every poll.
- The watch is receipt-only: it sends nothing, appends
  nothing, holds no server-side state, and has no
  scheduler; the caller owns previous state and decides
  when to poll.
- Unkeyed sha256 receipts are consistency, not
  authenticity, and not a host deployment receipt.
- Counts in README and SUITE_RUNTIME are delta-derived
  (+10 tests, +1,290 Python lines) and CI-unproven until
  the exact-head measurement result lands; queued is not
  green. Striker Breaker and Merlin seam review on the
  exact head are owed before any merge decision.
- No merge, delete, close, or CI cancel is part of this
  slice, and the canonical PR162 -> PR174 -> PR179 chain
  and PR159 remain untouched.

## Tests

Ten new tests cover baseline, no-change, and verify;
report-derived polls and rung-down recovery; new-finding
and finding-resolved movement under severity filtering;
dead-letter growth and ack-rate drop against sealed bounds
(including bounds that suppress the events); fixture-as-live
alarming every poll; previous state hash-verified strict
(tampered watch, forged deployed claim, and inconsistent
current audit); sealed-spec thresholds refusing strict with
secret labels never echoed; verify refusing forged deployed,
published, delivery, ack-as-fixed, spec, and event claims
even when rehashed; plain-word, describe, ask, and
inapplicable-parameter parity; and endpoint GET rung-down
with POST parity and payloads POST-only. Neighbouring audit,
delivery, and audit-watch classes pass alongside the new
class, and the full world-render test file passes locally.

## What a quiet watch does not prove

A `no_change` watch proves the audit snapshot did not move
under the sealed thresholds; it does not prove the delivery
was received by a human, that any finding is fixed, that
fixture evidence became live, or that anything was deployed
or published. A baseline proves only that this is the first
honest poll the caller presented. Operators who need
stronger proof anchor the watch hash externally and treat
the unkeyed hash as tamper-evidence against that anchor,
which is the strongest claim this organ makes anywhere. The
next slice in this chain delivers these watch events through
the injected-sender seam; this watch is the receipt it will
encode, which is why events, spec, and snapshots are all
re-derived here rather than trusted.
