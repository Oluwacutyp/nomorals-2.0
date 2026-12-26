# Gallery audit watch delivery audit watch

`world_render` actions
`gallery_audit_watch_delivery_audit_watch` and
`gallery_audit_watch_delivery_audit_watch_verify`, stacked
on the gallery delivery-audit slice (PR #183, itself stacked
on PR #171). This successor watches the delivery audit the
way PR #162's watch watches the publish audit and the
parallel proof chain watches its delivery audit: one
delivery-audit poll compared against caller-owned previous
state, hash-verified strict, under sealed thresholds,
receipt-only. No new tool is registered and the census is
unchanged (1188 tools, 83 needs-brain). Deployed and
published are always false from this organ; the watch sends
nothing, schedules nothing, persists nothing and publishes
nothing. The canonical gallery chain PR #162 -> #174 -> #179
exists separately and is untouched by this slice; nothing
is closed, merged or renamed here.

## What a poll is

A poll is one delivery-audit receipt in the
`world-gallery-audit-watch-delivery-audit/1` format, supplied
as `gallery_watch_delivery_audit_receipt`, or a delivery
report supplied as `gallery_watch_delivery_report` (with the
watch receipt and policy for re-audit), which the watch
audits itself through the existing read-only delivery audit.
A supplied audit receipt is verified before it is compared:
its hash, closed finding vocabulary, severities, counts and
claim fields must recompute, and when the report rides along
the re-audit must match. A current audit that does not
recompute is never compared — the poll is a `rung_down`
receipt naming `current_audit_hash_inconsistent`. A report
the audit refuses is `current_audit_underivable`, a snapshot
that fails strict validation is
`current_audit_snapshot_inconsistent`, and no current audit
at all is `no_current_delivery_audit_supplied_post_only`.
Every rung-down is a receipt, not an exception and not a
silent pass: comparison is explicitly not claimed, and the
previous snapshot is carried forward so the next comparable
poll still has a baseline to diff against.

The snapshot bound into the watch receipt is derived from
the audit receipt, never caller-asserted: audit/report/
watch/chain hashes, clean flag, severity counts, findings
by code, outcome counts and totals, envelope and receipt
totals, partial flag, acked count, ack rate (acked share of
outcomes, rounded to six places, null when there are no
outcomes), dead-letter count, a fixture-as-live flag derived
from the findings, `ack_is_not_fixed: true`, and
deployed/published false. Snapshot validation is strict:
finding codes must be in the closed delivery-audit
vocabulary with severities that re-derive the severity
counts, the clean flag must match the findings, outcome
statuses must be in the delivery status vocabulary and sum
to the outcomes total, acked/dead-letter/ack-rate/
fixture-as-live must re-derive from the counts, and the
audit hash must be a sha256 hex digest. An inconsistent
snapshot is refused or rung down by name, never repaired
into a comparable poll.

## Previous state, hash-verified strict

Previous state is caller-owned and rides as
`previous_gallery_delivery_audit_watch`: either a previous
delivery-audit-watch receipt in the
`world-gallery-audit-watch-delivery-audit-watch/1` format or
a delivery-audit receipt to baseline from. A previous watch
receipt must recompute its `watch_hash`, carry no forged
deployed/published/delivery claim, and carry a snapshot that
passes the same strict validation (unless it was itself a
rung-down, in which case its carried snapshot, if any, is
the comparison state and recovery can be recognised). A
previous audit receipt must pass the delivery-audit verify.
Tampered, secret-shaped or unrecognised previous state is
refused by name and never echoed, and never compared
unverified — a watch that diffs against unverified state
would manufacture both false alarms and false calm. The
previous hash and snapshot are bound into the new receipt,
and a sealed-spec change against the previous receipt is
named `spec_changed` rather than silently rebaselining the
thresholds.

## Sealed thresholds

Thresholds are sealed into a hashed spec, strict and never
clamped: `gallery_delivery_audit_watch_label` (at most 80
chars, secret/path-shaped labels refused without echo),
`gallery_delivery_audit_watch_finding_severities` (a
duplicate-free subset of critical/high/medium/low/info,
default critical+high, gating which new findings alarm),
`gallery_delivery_audit_watch_ack_rate_floor` and
`gallery_delivery_audit_watch_ack_rate_drop` (numbers in
0..1, bools refused, defaults 0.0 and 0.25), and
`gallery_delivery_audit_watch_dead_letter_growth` (an
integer 1..100000, default 1). The spec hash binds label,
severities and thresholds together, so a receipt cannot be
re-read under quieter thresholds than the ones that produced
it, and verify re-seals the spec and refuses one outside the
vocabulary. Out-of-range thresholds refuse named; nothing is
clamped into a threshold the caller did not choose.

## Events

The event vocabulary is closed:
`baseline`, `no_change`, `new_finding`,
`finding_resolved`, `dead_letter_growth`, `ack_rate_drop`,
`fixture_as_live`, `recovered`, `rung_down`.

- `baseline` — the first comparable poll, or a poll whose
  previous state carried no snapshot. The receipt is the
  caller's to own as previous state for the next poll.
  Baseline names the clean flag, outcome counts, ack rate
  and dead-letter count it starts from.
- `no_change` — a comparable poll with no gated change.
  Below-severity new findings are named in the event rather
  than hidden, and deployed/published stay false.
- `new_finding` — a finding code whose count grew at a
  severity the sealed spec gates on, with was/now counts per
  code and the below-severity growth named alongside.
- `finding_resolved` — a finding code whose count fell,
  with was/now counts. Resolved means the audit evidence
  changed; it never means a human fixed anything, and an
  ack is never the resolution.
- `dead_letter_growth` — dead-letter outcomes grew by at
  least the sealed growth threshold against the previous
  snapshot, with was/now/growth/threshold bound in the
  event. Dead letters are exhausted deliveries that were
  not acked; the event alarms on the growth, it does not
  retry, resend or clear anything.
- `ack_rate_drop` — the acked share of outcomes fell below
  the sealed floor, or dropped by at least the sealed drop
  threshold against the previous snapshot. An ack is receipt
  evidence at the top of the proof ladder
  (encoded != handed_off != received != acked); a falling
  ack rate is a delivery-health signal, and ack itself is
  never counted as a fix in either direction.
- `fixture_as_live` — the current audit carries a
  fixture-as-live finding. It alarms on every poll it is
  present, including baseline, and the watch result is not
  valid while it stands: fixture evidence counted as live
  is the one claim this chain never rounds up.
- `recovered` — the previous poll was rung down and the
  current audit is clean with fixture-as-live cleared. No
  baseline is invented for the rung-down gap; recovery names
  that the audit is comparable and clean again.
- `rung_down` — no comparable current audit, with the named
  reason, `comparison_claimed: false`, and whether a
  previous snapshot was carried. A rung-down watch receipt
  is still hash-bound and still carries
  deployed/published false.

Events compose: a poll can carry fixture_as_live together
with new_finding, dead_letter_growth and ack_rate_drop, and
the receipt binds the full ordered event list. The digest
names the events and repeats receipt-only,
deployed=false, published=false, ack is not a fix.

## Receipt and verify

The watch receipt binds the sealed spec, previous hash and
snapshot, previous rung-down flag, current (or carried)
snapshot, rung-down state and reason, spec-changed flag,
events and event names, `delivery:
receipt_only_no_external_send`, `ack_is_not_fixed: true`,
deployed/published false, publish status not_published,
and a proof string stating the comparison is over
caller-supplied delivery-audit evidence with unkeyed hash
consistency — not authenticity, deployment or publication.
The `watch_hash` is an unkeyed sha256 over that core.

`gallery_audit_watch_delivery_audit_watch_verify`
re-derives the receipt: hash recomputation, spec seal and
vocabulary, forged deployed/published/publish-status/
delivery/ack-as-fixed claims refused by name, snapshot and
previous-snapshot strict validation, and the events
recomputed from the bound snapshots, spec and rung-down
state must match the recorded events exactly
(`events_do_not_rederive` otherwise). Verify returns
deployed/published false whatever the receipt claimed.

## Surfaces

- Tool: `world_render` actions
  `gallery_audit_watch_delivery_audit_watch` /
  `gallery_audit_watch_delivery_audit_watch_verify`;
  describe names the event vocabulary and label cap, and
  the contract text states the sealed thresholds, events,
  receipt-only delivery and always-false
  deployed/published. Current audit receipt or report,
  previous receipt and watch receipt are POST-only payloads;
  inapplicable parameters are refused named, never silently
  ignored. The registered tool wrapper exposes the new
  fields as JSON/CSV/number strings like its neighbours.
- Endpoint `/v1/devon/world-render`: the watch is a pure
  read. GET without a payload returns the named rung-down
  receipt (200), so a health poll can distinguish "no audit
  supplied" from a transport failure; previous, watch-receipt
  and audit-receipt payloads are POST-only and never ride a
  query string (GET 400 naming POST-only), thresholds ride
  as validated numbers, and delivery itself stays POST-only
  encode-only (GET 405 in any casing). Plain-word watch on
  GET is a read, not a delivery attempt, and is not caught
  by the delivery 405 gate.
- Plain words: "watch gallery delivery audit" and "verify
  watch gallery delivery audit" (also "gallery delivery
  audit watch"). The watch-first phrasing is deliberate:
  "audit gallery audit watch delivery" still names the
  delivery audit and "verify gallery audit watch delivery
  audit" still names its verify, so neighbouring phrases
  keep their actions and no plain-word sentence can be
  truncated into a delivery attempt. Payloads ride POST;
  plain words send, schedule and publish nothing.

## Counts

Recount delta-derived (+10 tests, +1,246 counted Python
lines, +903 in `nomorals/`), exact-head measurement owed,
CI-unproven at packet time. No new tool, census 1188/83
unchanged. No live delivery, deployment or publication is
claimed by this slice; ack is never fixed, fixture is never
live, and deployed/published are always false.
