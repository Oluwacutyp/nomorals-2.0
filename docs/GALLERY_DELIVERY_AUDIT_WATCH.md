# Gallery delivery audit watch

Successor slice stacked on the gallery delivery audit
(PR #179). Same `world_render` tool, no new tool, census
1188/83 unchanged.

The delivery audit (`gallery_audit_watch_delivery_audit`)
re-derives one caller-owned sequence of delivery receipts:
hash chains, expected envelopes, ack/nack/partial/dead-letter
completeness, dedupe/cooldown with forged claims exempt,
fixture-as-live and ack-as-fixed critical. This slice is the
watch over successive delivery audits: one audit poll compared
against caller-owned previous state, under sealed thresholds,
into a closed event vocabulary, with a hash-bound receipt the
verify action re-derives. It is the delivery-audit analogue of
`gallery_audit_watch` (publish audit) and of the verification
fabric's alert-delivery audit watch.

Receipt-only by construction. There is no scheduler, no
persistence, no sender, and no server state: the caller holds
the previous receipt and presents it on each poll. Watching a
delivery audit sends nothing, fixes nothing, deploys nothing,
and publishes nothing. `deployed` and `published` are always
`False`, `publish_status` is always `not_published`, and
`live` is always `False` on every result and receipt this
slice issues. An ack is acknowledgement, never a fix; a
fixture is never live; a fixture claimed live is its own
critical event, never a fact.

## Actions

Two new actions on the existing `world_render` tool:

- `gallery_audit_watch_delivery_audit_watch` — diff a current
  delivery audit against the caller's previous state.
- `gallery_audit_watch_delivery_audit_watch_verify` —
  re-derive an audit-watch receipt; when previous/current
  inputs ride along, re-run the whole watch and compare
  hashes.

### Current audit: two honest routes, never both

The current poll is supplied one of two ways:

1. `delivery_audit_receipt` — a
   `world-gallery-audit-watch-delivery-audit/1` receipt from
   `gallery_audit_watch_delivery_audit`. It is hash-verified
   (the delivery-audit verify re-derivation) before its
   snapshot is trusted.
2. `delivery_receipts` — a fresh caller-owned sequence of
   delivery receipts (at most 50), re-audited read-only by the
   delivery audit itself, with the optional `prior_delivery`
   anchor and `watch_receipt` cross-binding riding along
   exactly as they do for the audit action.

Supplying both routes refuses named — nothing is silently
ignored. Supplying `prior_delivery` or `watch_receipt`
alongside a ready-made audit receipt also refuses named,
because those inputs only apply to a fresh re-audit. An empty
fresh sequence is not a clean poll: the audit's own
`rung_down` verdict becomes a `rung_down` watch event (see
below).

### Previous state: hash-verified before it is trusted

`previous_delivery_audit_receipt` accepts either:

- a delivery-audit receipt
  (`world-gallery-audit-watch-delivery-audit/1`), whose
  snapshot becomes the baseline, or
- a previous audit-watch receipt
  (`world-gallery-audit-watch-delivery-audit-watch/1`),
  chaining: its carried snapshot becomes the baseline, its
  sealed spec hash is remembered so a threshold change is
  named, and its `rung_down` flag is remembered so recovery
  can be named.

Either form may ride bare, wrapped
(`delivery_audit_receipt` / `delivery_audit_watch_receipt`
keys), or as JSON text. The previous receipt is hash-verified
strict before any diff trusts it. A tampered previous receipt
refuses named — the watch never diffs against unverified
state and never quietly re-baselines. Re-audit or re-watch to
re-baseline; that decision belongs to the caller and is
visible in the receipt chain.

Omitting the previous receipt is the baseline poll: the
`baseline` event fires (plus `fixture_as_live` if the first
poll already carries that critical claim), and the caller
owns the returned receipt as previous state for the next
poll.

## Sealed thresholds

Thresholds are validated and sealed into a hashed spec on
every watch receipt. Changing a threshold after sealing
breaks the spec hash and verify names `spec_seal_mismatch`;
changing thresholds between polls is named `spec_changed` on
the next receipt, never silent.

| Parameter | Default | Rule |
|---|---|---|
| `delivery_audit_watch_label` | `""` | string, at most 80 chars; secret/path-shaped labels refuse with no echo |
| `delivery_audit_watch_ack_rate_floor` | `0.0` | number 0..1; `0` disables the floor trigger |
| `delivery_audit_watch_ack_rate_drop` | `0.2` | number 0..1 |
| `delivery_audit_watch_dead_letter_growth` | `1` | integer 1..50 |
| `delivery_audit_watch_finding_severities` | `critical,high` | duplicate-free subset of `critical,high,medium,low,info` (list or comma string) |

Booleans are not numbers: a boolean rate or growth refuses
named, never coerced. Out-of-range thresholds refuse named,
never clamped. The gated severities decide which new findings
raise the `new_finding` event; new findings below the gate
are still named (`below_severity` on the event, or
`below_severity_new` on a `no_change` poll), so gating quiets
the alarm without hiding the delta.

The sealed spec on the receipt is:

```json
{
  "label": "nightly",
  "ack_rate_floor": 0.0,
  "ack_rate_drop": 0.2,
  "dead_letter_growth": 1,
  "finding_severities": ["critical", "high"],
  "spec_hash": "<sha256 of the spec without spec_hash>"
}
```

## Snapshot

Each poll reduces the current audit receipt to a comparable
snapshot of counts and rates only — no caller free text, no
raw target refs, nothing to echo:

- `delivery_audit_hash`, `verdict`, `valid`
- `receipts_checked`, `attempts_checked`
- `status_counts` (delivery status vocabulary)
- `findings_by_code`, `severity_counts`, `findings_total`
  (closed delivery-audit finding vocabulary)
- `dead_letter_count`, `acked_count`
- `ack_rate`: acked over terminal attempted receipts
  (`acked`, `partial`, `dead_letter`, `failed`, `nacked`),
  rounded to 6 places. Planned, suppressed, and rung-down
  receipts neither inflate nor deflate the rate. An empty
  denominator is `null` — unknown, never 0 and never 1 — and
  an unknown rate cannot trigger `ack_rate_drop`; the
  `no_change` event names `ack_rate_unknown` when either
  side is unknown.
- `fixture_as_live`: whether the audit carries that critical
  finding.

Snapshot consistency is re-derived wherever a snapshot is
trusted (previous parsing, verify): finding codes must be in
the closed vocabulary, severity counts and verdict must
recompute from the codes, status counts must sum to
`receipts_checked`, dead-letter/acked counts and the ack
rate must re-derive from the status counts, and the fixture
flag must match the findings. An inconsistent snapshot is
refused or named, never diffed.

## Events

Closed vocabulary, fixed primary precedence (the first event
in precedence order is `primary_event`):

1. `fixture_as_live` (critical) — the current audit carries
   the fixture-as-live critical finding. Fires on baseline
   and diff polls alike; a standing claim alarms every poll.
2. `dead_letter_growth` (high) — dead-letter count grew by at
   least the sealed growth threshold. Carries `was`, `now`,
   `growth`, and the `threshold` that fired.
3. `new_finding` (highest gated severity) — a gated finding
   code's count rose versus the previous snapshot. Carries
   per-code `was`/`now` rows and any `below_severity` rows.
4. `ack_rate_drop` (medium) — the ack rate fell by at least
   the sealed drop threshold (`drop` trigger), or fell below
   a non-zero sealed floor (`floor` trigger), or both.
   Carries `was`, `now`, `triggers`, `floor`, and
   `drop_threshold`. The note on the event is part of the
   contract: ack is acknowledgement, never a fix.
5. `rung_down` (high) — the current audit is underivable or
   unverifiable: no current audit supplied, an empty fresh
   sequence, a wrong-kind receipt, or a hash-inconsistent
   audit receipt. Comparison is not claimed
   (`comparison_claimed: false`), the last comparable
   snapshot is carried forward on the receipt, and the poll
   is never clean and never valid. The `reason` names which
   rung failed: `no_current_audit_supplied`,
   `no_delivery_receipts_supplied`,
   `current_audit_kind_mismatch`,
   `current_audit_underivable`,
   `current_audit_hash_inconsistent`, or
   `current_audit_snapshot_inconsistent`.
6. `recovered` (low) — the current verdict is `clean` with
   no fixture claim after a previous poll that was rung-down
   or carried a `critical`/`failed`/`warnings` verdict.
   Recovery is named from evidence, not from an ack.
7. `finding_resolved` (low) — a finding code's count fell.
   Carries per-code `was`/`now` rows. Ack alone never
   resolves a finding; only a later audit with fewer
   findings does.
8. `baseline` (low) — first comparable poll; no previous
   snapshot to diff against.
9. `no_change` (info) — no gated change at or above the
   sealed thresholds. Below-threshold deltas and unknown ack
   rates are named on the event, so quiet never means
   unexamined.

Several events can co-occur (for example `dead_letter_growth`
with `ack_rate_drop`, or `finding_resolved` with
`recovered`); the list is always emitted in precedence order.
`alert` is true when any of `fixture_as_live`,
`dead_letter_growth`, `new_finding`, `ack_rate_drop`, or
`rung_down` fires. `severity` is the highest event severity.
`valid` mirrors the current audit's validity and is false on
every rung-down poll.

## Receipt

The watch receipt (`world-gallery-audit-watch-delivery-audit-watch/1`)
binds everything verify needs to re-derive the poll without
trusting the caller:

- the sealed `spec` and `spec_changed`
- `previous_hash`, `previous_spec_hash`,
  `previous_snapshot`, `previous_rung_down`
- the carried/current `snapshot`
- `current_delivery_audit_receipt` (embedded when the poll
  compared; `null` on rung-down, where embedding an
  unverifiable receipt would launder it)
- `rung_down` / `rung_reason`
- `events`, `event_names`, `primary_event`, `alert`,
  `severity`, `valid`
- an escaped `digest` (label escaped; counts and closed
  codes only)
- `live: false`, `deployed: false`, `published: false`,
  `publish_status: not_published`, and the proof sentence
- `delivery_audit_watch_hash`: sha256 over the canonical
  receipt core. It is an unkeyed hash — it proves internal
  consistency, never authenticity, authorship, or live
  delivery.

## Verify

`gallery_audit_watch_delivery_audit_watch_verify` re-derives
the receipt pure-read:

- receipt hash recomputation
  (`delivery_audit_watch_hash_mismatch`)
- spec re-sealing from the bound thresholds
  (`spec_seal_mismatch`)
- snapshot and previous-snapshot consistency against the
  closed vocabulary (`snapshot_inconsistent`,
  `previous_snapshot_inconsistent`)
- embedded current audit verification and snapshot equality
  (`current_audit_receipt_unverified`, `snapshot_mismatch`),
  or, on rung-down receipts, carried-snapshot equality with
  the previous snapshot and no embedded current receipt
  (`carried_snapshot_mismatch`, `rung_down_current_present`)
- the full event list recomputed from the bound snapshots
  and sealed spec (`events_mismatch`, `event_names_mismatch`,
  `primary_event_mismatch`, `alert_mismatch`,
  `severity_mismatch`)
- `spec_changed`, `valid`, and digest re-derivation
- forged claims named as findings: `live_claim_forged`,
  `deployed_claim_forged`, `published_claim_forged`,
  `publish_status_claim_forged`, `forged_authority_claim`
  (signed/authenticated/fixed-style claims), and
  `unknown_field_present` for fields outside the closed
  receipt shape

When previous/current inputs ride along (previous receipt
plus a current audit receipt or fresh delivery receipts, with
optional threshold overrides), verify re-runs the whole watch
and compares hashes (`rewatch_hash_mismatch`). Threshold
overrides without rerun inputs refuse named rather than
being silently ignored. A missing receipt is a named
`rung_down`, never valid.

Secret- or path-shaped input anywhere — previous, current,
fresh receipts, label, or the receipt under verify — refuses
before any finding can quote it back; the refusal names the
field path only, never the value.

## Plain words, endpoint, register

Plain words: "watch gallery delivery audit" and "watch
delivery audit receipts" name the watch; "verify watch
gallery delivery audit" names verify. Existing phrases keep
their actions: "audit gallery delivery receipts" is still the
delivery audit, "watch publish packet audit" is still the
publish-audit watch, and "deliver gallery audit watch" is
still delivery. Plain words name the action only; receipts
and thresholds ride POST.

Endpoint: `POST /v1/devon/world-render` carries the payloads
(`previous_delivery_audit_receipt`,
`delivery_audit_watch_receipt`, the five
`delivery_audit_watch_*` thresholds, plus the existing
delivery-audit inputs). `GET` watch/verify are pure-read and
return the named `rung_down` — no payload, threshold, or
label ever rides a query string; presenting one on GET
refuses POST-only. Boolean rates over POST refuse strict;
rates parse as numbers 0..1 in the kernel, never clamped at
the endpoint.

Register: both actions are `MEM_READ` on the existing
`world_render` tool, parameters documented, graph output
`render.gallery_audit_watch_delivery_audit_watch_receipt`,
describe caps list the event vocabulary and threshold caps,
and the tool function watches from JSON strings (rate
sentinel `-1` and growth sentinel `0` mean "not passed", so
sealed defaults apply). Inapplicable parameters on any other
action refuse named, never silently ignored.

## Honesty boundaries

- Watching is not delivering, fixing, deploying, or
  publishing. No sender is called; no socket is opened.
- Ack rate movement is delivery evidence, not remediation
  evidence. `finding_resolved` and `recovered` come only
  from later audits carrying fewer findings.
- A fixture sender's ack is fixture evidence forever; the
  moment an audit claims it live, `fixture_as_live` alarms
  at critical on every poll until the claim clears.
- `rung_down` is a first-class outcome with a receipt the
  caller can chain from, so an unverifiable poll neither
  poisons the baseline nor masquerades as `no_change`.
- The unkeyed receipt hash proves the comparison re-derives
  from its bound inputs. It does not prove who produced the
  inputs, that any delivery reached a live target, or that
  a host deployed or published anything — those claims still
  require receipts this organ cannot issue.

## Counts

No new tool: two actions on `world_render`, census 1188
tools / 83 needs-brain unchanged. Test and line counts are
recounted delta-derived in the packet and in
`docs/SUITE_RUNTIME.md` / `README.md`; exact-head measurement
is dispatched on the stacked head and remains the proof, not
this document.
