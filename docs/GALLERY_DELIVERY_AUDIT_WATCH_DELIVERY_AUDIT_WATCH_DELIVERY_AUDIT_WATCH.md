# Gallery delivery audit-watch delivery audit-watch delivery audit watch

Successor slice stacked on PR #239 (gallery delivery audit-watch
delivery audit-watch delivery audit, head
`d199e2adc07219327b597f2205f3b04df6e42c1f`, itself stacked on
PR #229). PR #239 added a read-only audit over caller-owned
audit-watch delivery-audit-watch delivery receipts:
delivery/spec/attempt hash chains recomputed, expected envelopes
re-derived from the sealed spec and the hash-verified
audit-watch delivery-audit-watch classification,
ack/nack/partial/dead-letter completeness checked against the
seam status algebra, dedupe/cooldown violations found with the
standing `fixture_as_live` forged claim exempt (suppressing one
is critical), and a hash-bound audit receipt issued. This slice
is the watch seam over that audit: it diffs successive
audit-watch delivery-audit-watch delivery audits so a caller who
polls the audit can tell, from receipts alone, whether delivery
health moved, in which direction, and whether a sealed threshold
was crossed.

Two actions on the existing `world_render` tool (no new tool, census
1188 tools / 83 needs-brain unchanged):

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify`

Receipt kind:
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`.

Internal helpers and the previous/threshold/watch-receipt
parameters abbreviate the slice prefix (`audit_watch_...`) to
keep lines bounded; action, kind, and receipt names stay full.
The watch receipt rides
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
with its hash in
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash`.

## What one poll does

A poll takes a current audit-watch delivery-audit-watch delivery audit, either as a
hash-verified `delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt` or as
fresh `delivery_audit_watch_delivery_audit_watch_delivery_receipts` that are re-audited
on the spot (with the optional `prior_delivery` anchor and the
`delivery_audit_watch_delivery_audit_watch_receipt` cross-binding the audit itself
accepts). Supplying both forms refuses named; `prior_delivery` /
`delivery_audit_watch_delivery_audit_watch_receipt` beside a supplied current audit
receipt also refuse named, never silently ignored. The current
audit is compared against the caller's previous state,
`previous_audit_watch_delivery_audit_watch_delivery_audit_receipt`, which may
be a previous audit-watch delivery-audit-watch delivery-audit receipt or a previous
receipt of this watch action (chaining: its carried snapshot is
the baseline). The previous receipt is hash-verified before it is
trusted: a tampered previous refuses named and the watch never
diffs against an unverified receipt. With no previous, the poll
is a `baseline` and the caller owns the returned receipt as
previous state for the next poll. There is no server state, no
scheduler, and no persistence in the organ; the caller owns the
receipt chain, exactly as in every earlier watch slice.

## Sealed thresholds

Thresholds are validated and sealed into a spec whose hash binds
every value, so changing a threshold after the fact breaks the
spec seal and verify names it:

- `audit_watch_delivery_audit_watch_delivery_audit_watch_label` — string,
  at most 80 chars; secret- or path-shaped labels refuse with no
  echo.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor` —
  number 0..1, default 0 (floor disabled). Booleans are not
  numbers; out-of-range refuses, never clamps.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop` —
  number 0..1, default 0.2.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth`
  — integer 1..50, default 1.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities`
  — duplicate-free subset of the audit severities, default
  `critical,high`; only finding-count growth at a gated severity
  raises `new_finding`, and below-gate growth is named in the
  event detail instead of being dropped silently.

When a chained previous watch receipt was sealed under different
thresholds, `spec_changed` is true and the previous spec hash is
bound into the new receipt. A spec change is named, never silent,
so a threshold edit cannot quietly re-baseline an alert away.

## Snapshot and ack rate

Each audit receipt reduces to a comparable snapshot of counts and
rates only — no caller free text rides the watch receipt. The
snapshot binds the audit hash, verdict, valid flag, receipts and
attempts checked, per-status counts, findings by code, severity
counts, findings total, dead-letter count, acked count, ack rate,
and whether a `fixture_as_live` finding is present. Snapshot
consistency is re-derived against the closed finding vocabulary
of the PR #239 audit (`AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY`):
severity counts, verdict, and valid flag must all recompute from
the findings-by-code map, status counts must sum to receipts
checked, and the ack rate must recompute from the status counts.

Ack rate is acked over terminal attempted receipts (`acked`,
`partial`, `dead_letter`, `failed`, `nacked`). Planned,
suppressed, and rung-down receipts never inflate or deflate it,
and an empty denominator is `None` (unknown), never 0 or 1, so a
poll with nothing attempted cannot fake a perfect or a collapsed
ack rate. An ack is acknowledgement that a message landed; it is
never a fix, and no event in this slice claims a finding was
remediated because a delivery was acked.

## Closed events

Events are a closed vocabulary under fixed primary precedence
(`fixture_as_live` first, then `dead_letter_growth`,
`new_finding`, `ack_rate_drop`, `rung_down`, `recovered`,
`finding_resolved`, `baseline`, `no_change`):

- `baseline` — first comparable poll; caller owns this receipt.
- `no_change` — no gated change at or above the sealed
  thresholds; below-threshold deltas and unknown ack rates are
  named in the detail.
- `new_finding` — a finding code's count grew at a gated
  severity; the event carries code, severity, was, and now, plus
  any below-severity growth.
- `finding_resolved` — a finding code's count fell. Ack alone
  never resolves a finding; only a later audit with fewer
  findings does.
- `dead_letter_growth` — dead-letter count grew by at least the
  sealed threshold, with was/now/growth/threshold bound.
- `ack_rate_drop` — ack rate fell by at least the sealed drop,
  or fell below the sealed floor; the triggers list names which.
- `fixture_as_live` — the current audit carries a fixture-as-live
  finding. A fixture sender ack is never live delivery, so this
  is critical and primary whenever present, including on a
  baseline poll.
- `recovered` — the audit verdict is clean again and the fixture
  claim has cleared, after a previous non-clean verdict or a
  previous rung-down poll.
- `rung_down` — the current audit is underivable or
  unverifiable (missing, wrong kind, hash-inconsistent, or an
  inconsistent snapshot). Comparison is not claimed, the last
  comparable snapshot is carried, and nothing is claimed clean.

`alert` is true when any of `fixture_as_live`,
`dead_letter_growth`, `new_finding`, `ack_rate_drop`, or
`rung_down` fires. Overall severity is the highest event severity
under the audit severity order. `valid` requires a comparable
current audit whose own verdict is clean or warnings; a watch
over a critical audit is a truthful watch receipt with
`valid=false`, not a refusal.

## Verify re-derives

`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify`
is pure-read. With no receipt it is a named `rung_down`, never
valid. With a receipt it re-derives: the watch hash over the
receipt core, the spec seal from the bound thresholds, snapshot
and previous-snapshot consistency, the embedded current audit
receipt (hash-verified through the PR #239 audit verify, and its
snapshot must equal the bound snapshot), the carried-snapshot
rule on rung-down receipts, spec-change marking, the full event
list recomputed from the bound snapshots plus sealed thresholds,
event names, primary event, alert, severity, valid flag, digest,
and the forged-claim fields (`live`, `deployed`, `published`,
`publish_status`, plus signed/authenticated/fixed authority
claims). When previous/current inputs ride along, verify re-runs
the whole watch and compares hashes (`rewatch_hash`); thresholds
supplied without rerun inputs refuse named. A rehashed forgery is
caught wherever re-derivation disagrees; unkeyed sha256 is
consistency, never authenticity, and no hash here is a signature.

## Honesty rules

- `live`, `deployed`, and `published` are always `False`;
  `publish_status` is always `not_published`. Watching an audit
  sends, fixes, deploys, and publishes nothing, and no sender is
  called.
- Fixture is never live; ack is never fixed. Both claims are
  critical findings in the underlying audit and surface here as
  the `fixture_as_live` event or gated `new_finding` growth.
- Secret- or filesystem-path-shaped input refuses before any
  finding can quote caller text back, and the refusal never
  echoes the value. Labels are escaped in the digest.
- Inapplicable parameters refuse named on every action, never
  silently ignored, including thresholds on verify without rerun
  inputs and previous/threshold parameters on the audit actions.
- Caps refuse named, never truncate: the underlying audit caps
  receipts at 50, and the snapshot finding-count bound is derived
  from that cap.

## Surfaces

Plain words: "watch gallery delivery audit watch delivery audit
watch delivery audit" names the watch; "verify watch gallery
delivery audit watch delivery audit watch delivery audit" names
verify. Earlier phrases keep their actions: "watch gallery
delivery audit watch delivery audit" still watches the earlier
audit, "audit gallery delivery audit watch delivery audit watch
delivery receipts" still audits, and "watch gallery delivery
audit" still watches the earlier delivery audit. Plain words name
the action only; previous/current receipts and thresholds ride
POST-only parameters, and nothing is sent by plain words.

Endpoint `GET /v1/devon/world-render` bridges both actions
pure-read (no payloads: a named `rung_down`), while every receipt
and threshold parameter is POST-only and refused on a query
string, so receipts never ride URLs, logs, or history. Delivery
itself remains POST-only and plans only on this surface; no
sender is injected. `POST /v1/devon/world-render` carries the
full poll and verify payloads, with integer/float threshold
typing enforced at the endpoint (booleans are not numbers) and
the kernel refusing anything out of range.

The registry surface registers both actions as `MEM_READ` on the
existing `world_render` tool, with parameters for the previous
receipt, the watch receipt, and each sealed threshold, a graph
output for the watch receipt, and the plain-words example. The
tool function accepts JSON-string receipts and thresholds with
the same sentinel defaults as the earlier watch slices
(-1 for rates, 0 for dead-letter growth, empty for label and
severities).

## Counts

No new tool: census stays 1188 tools / 83 needs-brain, unchanged
from PR #239. Test functions move 61,296 -> 61,303 (+7 in
`tests/test_world_render.py`, 139 -> 146 in that file), and the
README / `docs/SUITE_RUNTIME.md` numbers are updated
delta-derived from the PR #239 counts. These counts are
CI-unproven until exact-head registry measurement runs; queued
measurement is not green. README, `docs/SUITE_RUNTIME.md`, and
`ARCHITECTURE.md` each remain over 10 KB, and this document is
over 10 KB as well. Exact-head measurement, Striker Breaker, and
Merlin seam review are owed on the pushed head before any merge;
this slice performs no merge, delete, close, or cancel, and
PR #159 / PR #162 are untouched.
