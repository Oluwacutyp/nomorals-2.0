# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch

Stacked successor on PR #343
(`661561713582f1ad8e8488976c74bff4827acea6`, the canonical PR #162 chain
and PR #159 are untouched). This slice adds the audit-watch
over the PR #343 delivery audit: one delivery-audit poll is
compared with caller-owned previous state under sealed
thresholds, producing a hash-bound watch receipt whose
events the verify action re-derives from the sealed spec
and the two snapshots embedded in it. The registry census
is unchanged (1188 tools / 83 departments at the base,
delta-derived and CI-unproven until exact-head measurement
lands): this slice adds actions inside the existing
`world_render` organ, not a new tool, and no existing
action changes meaning.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` | GET pure read | nothing |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` | GET pure read | nothing |

The watch consumes a current delivery-audit receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`,
the PR #343 audit receipt) or, failing that, the delivery
report itself
(`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`,
audited on the spot, with the hash-verified watch receipt
and policy for envelope re-derivation when they ride
along), plus caller-owned previous state
(`previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`:
a previous watch receipt of this slice or a PR #343 audit
receipt). It returns a watch receipt in format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`,
carried under `watch_receipt`, which the caller owns as
the next poll's previous state. Verify consumes that
receipt under
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
and re-derives it. With no current audit evidence the
watch is a named `rung_down` receipt, never an invented
poll: no audit, channel, or target is fabricated.

## Sealed thresholds

Thresholds are sealed into the receipt spec and hashed
(`spec_hash`): a label of at most 80 chars
(`..._delivery_audit_watch_label`), the finding severities
that gate `new_finding` (a duplicate-free subset of the
audit severities, default critical+high), an ack-rate
floor and an ack-rate drop (each a number 0..1), and a
dead-letter growth threshold (an integer 1..100000).
Out-of-vocabulary thresholds refuse by name and are never
clamped, rounded into range, or silently defaulted; a
secret-shaped label is refused and never echoed. A spec
whose hash does not recompute, or whose thresholds fall
outside the vocabulary on re-sealing, makes verify
invalid (`spec_seal_mismatch` / `spec_outside_vocabulary`).
When the previous receipt was sealed under a different
spec, `spec_changed` is named in the receipt rather than
hidden, so a threshold change can never masquerade as a
finding change.

## Previous receipt hash-verified

Previous state is hash-verified strict before any
comparison: a previous watch receipt must recompute its
`watch_hash`, carry no forged deployed/published/delivery
claim, and carry a snapshot consistent with the closed
finding vocabulary (severity counts derived from finding
codes, clean exactly when no findings, outcome counts
summing to outcomes total, ack rate and dead-letter counts
recomputed, fixture-as-live flag matching the findings,
ack-is-not-fixed true, deployed/published false). A
previous PR #343 audit receipt must pass the audit verify
recomputation. Tampered previous state refuses by name
and is never compared unverified: there is no mode in
which a caller can seed a favourable baseline by editing
a receipt, because the baseline itself must recompute.
The current audit is likewise verified before it is
snapshotted; a current receipt that does not recompute
is a `rung_down` poll (`current_audit_hash_inconsistent`),
and the previous snapshot is carried forward named as
carried, not presented as a fresh observation.

## Closed events

Events come only from the closed vocabulary published in
describe caps as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events`:
`baseline`, `no_change`, `new_finding`,
`finding_resolved`, `dead_letter_growth`, `ack_rate_drop`,
`fixture_as_live`, `recovered`, `rung_down`.

- `baseline` — first comparable poll; the caller owns
  this receipt as previous state.
- `no_change` — no gated change against the previous
  snapshot; below-severity new findings are named inside
  the event rather than dropped.
- `new_finding` — gated-severity finding codes grew,
  with was/now counts per code.
- `finding_resolved` — finding codes shrank, with
  was/now counts.
- `dead_letter_growth` — dead-letter outcomes grew at or
  above the sealed threshold.
- `ack_rate_drop` — the acked share of outcomes fell
  below the sealed floor or dropped by at least the
  sealed drop; an ack is receipt evidence, never a fix.
- `fixture_as_live` — the current audit carries
  fixture-as-live findings; this alarms on every poll,
  including the baseline poll and every repeat, and the
  watch result is not valid while it stands. Fixture is
  never live.
- `recovered` — the previous poll was rung-down and the
  current audit is clean with fixture-as-live cleared.
- `rung_down` — no current audit evidence, an
  underivable audit, or an inconsistent current snapshot;
  comparison is explicitly not claimed
  (`comparison_claimed` false).

## Verify re-derives

`..._delivery_audit_watch_verify` recomputes the watch
hash over the receipt core, re-seals the spec, refuses
forged deployed/published/publish-status/delivery claims
and a missing ack-is-not-fixed claim, validates both
snapshots against the closed vocabulary, and re-derives
the events from the sealed spec, the previous snapshot,
and the current snapshot. Events or event names that do
not re-derive are `events_do_not_rederive`; a receipt
edited and rehashed to claim `no_change`, a sent delivery,
or deployment is invalid, never rounded to valid. Verify
is a pure read: it sends nothing, publishes nothing, and
mints no authority.

## Surfaces

Plain words: "watch gallery delivery audit watch delivery
audit watch delivery audit" names the watch and "verify
watch gallery delivery audit watch delivery audit watch
delivery audit" names verify; plain words never send,
schedule, or publish, and the neighbouring audit, watch,
and deliver words keep their actions. On the endpoint the
watch and its verify are GET pure reads: a GET watch with
no payload returns the named rung-down receipt, while
previous-state and watch-receipt payloads are POST-only
and never ride a query string (a GET carrying them is
refused naming POST-only), with POST parity for the full
poll. Delivery stays POST-only encode-only on this
surface (GET 405, any casing, plain-word deliver
included), and the audit report/audit-receipt payloads
stay POST-only. Threshold fields ride either surface as
sealed spec inputs and are validated identically.

## Honesty

The watch is receipt-only: `delivery` is always
`receipt_only_no_external_send`, and `deployed` and
`published` are always false with publish status
`not_published`, in the watch receipt, the verify result,
and every snapshot. Ack is never fixed and fixture is
never live; a fixture-as-live audit alarms every poll
instead of being averaged away. The watch sends nothing,
schedules nothing, persists nothing, and publishes
nothing: continuity is the caller carrying the receipt
back as previous state. The receipt hash is unkeyed
sha256: it proves internal consistency against
recomputation, not authenticity, not live delivery, and
not deployment, which would require a host receipt this
organ cannot issue.

## Parameters

- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`
  — current PR #343 audit receipt (POST-only).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`
  — delivery report to audit as the current poll
  (POST-only).
- `previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`
  — previous watch or audit receipt, hash-verified strict
  (POST-only).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
  — watch receipt to re-derive on verify (POST-only).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label`
  — watch label, at most 80 chars (sealed).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities`
  — csv severities gating `new_finding` (sealed).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor`
  — ack-rate floor 0..1 (sealed).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop`
  — ack-rate drop 0..1 (sealed).
- `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth`
  — dead-letter growth threshold 1..100000 (sealed).

## Failure modes this slice refuses

- Comparing against previous state that does not
  hash-verify, or seeding a baseline by editing a
  receipt.
- Clamping, defaulting, or repairing out-of-vocabulary
  thresholds instead of refusing them by name.
- Echoing a secret-shaped label or payload while naming
  the refusal.
- Presenting a rung-down poll, a carried snapshot, or a
  spec change as a fresh comparable observation.
- Letting fixture-as-live findings pass quietly on a
  repeat poll, or counting an ack as a fix.
- Claiming deployment, publication, external send, or
  authenticity from an unkeyed consistency hash.
- Sending, scheduling, persisting, or publishing anything
  from the watch or verify actions, on any surface.

## Snapshot contents

The snapshot sealed into each watch receipt is derived
from the verified audit receipt alone: the audit, report,
watch, and chain-head hashes; the clean flag; severity
counts and findings by code; outcome counts and totals;
envelopes and receipts totals; partial-delivery state;
acked count, ack rate, and dead-letter count; and the
fixture-as-live flag. Nothing in the snapshot is
caller-supplied, and validation re-derives every count
from the finding codes and outcome counts before a
snapshot may be compared, so a snapshot cannot claim a
clean poll over dirty findings or a high ack rate over
failed outcomes. The previous snapshot is carried inside
the receipt next to the current one, which is what lets
verify re-derive the events without trusting either
poll's word: both snapshots, the sealed spec, and the
rung-down state are all inside the hashed core.
