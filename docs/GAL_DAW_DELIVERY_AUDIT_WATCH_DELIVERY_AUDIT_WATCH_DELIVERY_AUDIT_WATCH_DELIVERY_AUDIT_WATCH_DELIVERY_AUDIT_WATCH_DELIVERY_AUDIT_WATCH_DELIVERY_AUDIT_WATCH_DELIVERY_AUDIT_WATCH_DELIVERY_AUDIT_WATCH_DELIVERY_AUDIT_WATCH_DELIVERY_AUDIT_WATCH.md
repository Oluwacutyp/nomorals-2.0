# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit watch

Successor slice stacked on PR #637 (gallery delivery
audit-watch delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit). This slice adds the sealed-threshold watch
over the PR #637 read-only delivery audit, following the
established alternating audit / watch / delivery pattern in
this stack. It adds no new tool: both actions live on the
existing `world_render` tool, so the tool census is
unchanged at 1188/83. Doc counts in README.md and
docs/SUITE_RUNTIME.md are delta-derived from the PR #637
counts (+8 test functions, +1,399 non-blank non-comment
Python lines in `nomorals/`) and labelled CI-unproven until
exact-head measurement lands.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`
  (POST-only with payloads; GET pure-read with no payload is
  a named `rung_down`, never clean) — one watch poll over a
  current PR #637 delivery audit.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify`
  (GET pure-read; also POST with payloads) — re-derive a
  watch receipt from this slice, re-watching when the
  previous/current inputs ride along.

Plain words: "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit" names
the watch action; "verify watch gallery delivery audit
watch delivery audit watch delivery audit watch delivery
audit watch delivery audit watch delivery audit watch
delivery audit watch delivery audit watch delivery audit
watch delivery audit" names the verify action. Previous/current receipts and
thresholds ride POST-only; plain words never call a sender,
because watching never sends anything at all. The plain-word
phrase is matched before the shorter earlier watch phrases,
so it cannot be captured by a predecessor action, and the
earlier phrases still name their own actions exactly.

## Inputs

- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`
  — the current PR #637 audit receipt, optionally as a
  wrapper or JSON text. It is hash-verified through the
  PR #637 audit verify path before it is trusted: a
  kind-mismatched, underivable, hash-inconsistent or
  snapshot-inconsistent current audit is a named `rung_down`
  poll, never a clean comparison and never silently
  repaired.
- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts`
  — alternatively, fresh PR #637 delivery receipts to
  re-audit through the PR #637 audit, with the optional
  `prior_delivery` anchor and the optional
  `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
  PR #607 watch cross-binding. Supplying both a current
  audit receipt and fresh receipts refuses named, as does
  supplying the anchor/cross-binding beside a current audit
  receipt: inapplicable inputs are refused, never silently
  ignored. An empty fresh sequence re-audits to the PR #637
  `rung_down` verdict and the watch poll is `rung_down`
  with that reason named.
- `previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`
  — the caller's previous state: either a PR #637 audit
  receipt or a previous watch receipt from this slice
  (chaining; its carried snapshot is the baseline). The
  previous receipt is hash-verified before any diff. A
  tampered or unverifiable previous refuses named — the
  watch never diffs against an unverified receipt, because
  a forged baseline could manufacture a recovery or hide a
  new finding. No previous receipt means a `baseline` poll:
  the caller owns the issued watch receipt as the next
  previous state. There is no server state, no scheduler
  and no persistence in this organ.
- Sealed thresholds, all optional, all refused rather than
  clamped when out of contract:
  `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label`
  (string, at most 80 chars, secret/path-shaped labels
  refused with no echo),
  `..._ack_rate_floor` and `..._ack_rate_drop` (numbers
  0..1, booleans are not numbers; defaults 0.0 and 0.2),
  `..._dead_letter_growth` (integer 1..50, default 1), and
  `..._finding_severities` (duplicate-free subset of
  critical/high/medium/low/info, default critical,high).
  The thresholds are sealed into the receipt spec with a
  spec hash; changing a threshold after the fact breaks
  the seal, and a spec change against the previous watch
  receipt is named (`spec_changed`), never silent.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
  (verify only) — the watch receipt to re-derive,
  optionally as a wrapper carrying previous/current inputs
  for a full re-watch.

Inapplicable parameters refuse named on every other action;
the delivery parameters (`delivery_spec`,
`delivery_authorize`, `delivery_now`, `delivery_sender`)
refuse on the watch actions, because a watch is not a
delivery and must never be mistaken for one.

## Snapshot

Each comparable audit is reduced to a snapshot of counts
and rates only — no caller free text rides in it:

- the audit receipt hash, verdict and valid flag;
- receipts and attempts checked, and the delivery status
  counts (planned / suppressed / attempted / acked /
  nacked / partial / failed / dead_letter / rung_down);
- findings by code against the PR #637 closed finding
  vocabulary, severity counts and the findings total;
- dead-letter and acked counts;
- `ack_rate`: acked over terminal attempted receipts
  (acked, partial, dead_letter, failed, nacked).
  Planned, suppressed and rung_down receipts never inflate
  or deflate it, and an empty denominator is `None`
  (unknown), never 0 or 1 — an unknown ack rate is named
  in the `no_change` event rather than laundered into a
  number;
- `fixture_as_live`: whether the audit found a fixture
  delivery claiming to be live.

A snapshot is only trusted when it re-derives: severity
counts and verdict from the findings by code, receipts
checked from the status counts, dead-letter/acked counts
and the ack rate from the status algebra, the fixture flag
from the finding codes, and the audit hash shape. An
inconsistent snapshot is refused or rung down named, never
diffed.

## Events

The event vocabulary is closed, in fixed primary
precedence:

`fixture_as_live` (critical) > `dead_letter_growth`
(high) > `new_finding` (gated severity) > `ack_rate_drop`
(medium) > `rung_down` (high) > `recovered` (low) >
`finding_resolved` (low) > `baseline` (low) > `no_change`
(info).

- `baseline` — first comparable poll; the caller owns this
  receipt as previous state.
- `no_change` — no gated change at or above the sealed
  thresholds; below-severity new findings and an unknown
  ack rate are named in the event, not hidden.
- `new_finding` — a finding code count rose at a gated
  severity; below-severity rises ride along named.
- `finding_resolved` — a finding code count fell. Ack
  alone never resolves a finding: ack is acknowledgement,
  not a fix, and the event note says so.
- `dead_letter_growth` — the dead-letter count grew by at
  least the sealed threshold.
- `ack_rate_drop` — the ack rate fell by at least the
  sealed drop, or fell below the sealed floor; the
  triggers are named (`drop` / `floor`).
- `fixture_as_live` — the current audit found a fixture
  claiming live delivery. A fixture is never live, on a
  baseline poll and on every later poll alike; it is the
  primary event whenever it stands.
- `recovered` — the audit verdict is clean again and the
  fixture claim has cleared, after a previous
  critical/failed/warnings verdict or a rung-down poll.
- `rung_down` — the current audit is missing, kind-
  mismatched, underivable, hash-inconsistent or snapshot-
  inconsistent. Comparison is not claimed, the last
  comparable snapshot is carried in the receipt, and
  nothing is claimed clean. A later clean poll against a
  rung-down previous reports `recovered`.

`alert` is true exactly when fixture_as_live,
dead_letter_growth, new_finding, ack_rate_drop or
rung_down stands. `valid` is true exactly when the poll is
not rung down and the current audit itself is valid
(clean or warnings). A critical current audit therefore
watches as an alerting, invalid poll — the watch reports
the audit, it never launders it.

## Receipt and verify

The watch receipt kind is
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`.
It binds the sealed spec, the previous receipt hash and
spec hash, both snapshots, the embedded current audit
receipt, the rung-down state and reason, the full event
list with names and primary event, alert, severity,
valid, an escaped digest, and the standing false claims:
`live`, `deployed` and `published` are always false and
`publish_status` is always `not_published`, on the receipt
and on every result surface. The receipt hash
(`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash`)
recomputes from the receipt core.

Verify re-derives, pure-read: the receipt hash, the spec
seal, both snapshot consistencies, the embedded current
audit through the PR #637 audit verify (and that its
snapshot matches), the rung-down carrying rules, the
spec-changed flag, the entire event list recomputed from
the bound snapshots and sealed thresholds, alert,
severity, valid, the digest, and the false claims.
Unknown fields and forged authority claims (`signed`,
`authenticated`, `fixed`, `ack_fixed`, `remediated`,
`live_delivery_proven`, and kin) are findings even when
the receipt is rehashed: rehashing a forgery makes the
hash consistent, never true. When previous/current inputs
ride along, verify re-runs the whole watch and compares
hashes (`rewatch_hash`); thresholds supplied without
rerun inputs refuse named. A missing receipt is a named
`rung_down`, never valid.

Unkeyed sha256 is consistency, not authenticity, here as
everywhere in this stack: the hashes prove a receipt is
the one its fields describe, not who issued it.

## Surfaces

- Tool: the existing `world_render` tool gains the two
  actions and seven parameters; both actions are
  `MEM_READ`, the graph outputs gain the watch receipt,
  and the register description, parameter list and plain
  examples name them. No new tool; census 1188/83
  unchanged.
- Endpoint: `GET /v1/devon/world-render` with either
  action and no payload is pure-read and returns the named
  `rung_down`; every receipt/threshold payload is
  POST-only and refuses on a query string with the
  POST-only message naming the pure-read actions.
  `POST /v1/devon/world-render` carries the payloads;
  unknown fields, float/bool integers and inapplicable
  parameters refuse named 400. The GET/POST route
  descriptions name both actions and every new field.
- `describe` lists both actions, the watch contract, and
  the closed event vocabulary / label cap / dead-letter
  growth cap in caps.
- Plain words (`action=ask`) name the watch and verify
  actions, with receipts/thresholds riding as parameters,
  exactly as the direct actions take them.

## Honesty rules

- Receipt-only: no scheduler, persistence, sender,
  publish or external-send claim is made by this organ.
- The previous receipt is hash-verified before diffing;
  the current audit is hash-verified or re-audited from
  fresh delivery receipts. Neither is trusted on its own
  say-so.
- Ack is not fixed. A falling ack rate and a resolved
  finding are different events, and neither is claimed
  from the other.
- Fixture is not live. A fixture-as-live finding alarms
  on every poll it stands, at critical severity, and is
  never deduped or gated away by the sealed severities.
- Deployed/published are always false; deployment
  requires a host receipt this organ cannot issue.
- Secret or filesystem-path input — in receipts, the
  label, or any threshold surface — refuses named and is
  never echoed back.
- Thresholds refuse out of contract, never clamp; a spec
  change is named in the receipt.
- Counts in README.md and docs/SUITE_RUNTIME.md are
  delta-derived from PR #637 (+8 tests, +1,399 `nomorals/`
  lines) and labelled CI-unproven; lint ceilings are
  never raised by this slice.

## Tests

Eight new tests in `tests/test_world_render.py`
(249 -> 257 in that file, local): baseline / no-change /
verify / chaining / spec-change / fresh re-audit;
new-finding / resolved / recovered / severity gating;
dead-letter growth and ack-rate drop/floor under sealed
thresholds plus threshold refusals; fixture-as-live,
rung-down carrying, recovery, and tampered
previous/current handling; secret/path refusal with no
echo and inapplicable-parameter refusals; verify
re-derivation against rehashed forgeries; wrapper/JSON
forms and unknown ack rate; and plain words / describe /
register / endpoint POST-only + GET pure-read parity.
