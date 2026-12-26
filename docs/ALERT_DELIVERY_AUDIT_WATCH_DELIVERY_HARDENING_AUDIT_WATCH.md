# Proof alert delivery audit watch delivery hardening audit watch

`verify_fabric` actions
`alert_delivery_audit_watch_delivery_hardening_audit_watch` and
`alert_delivery_audit_watch_delivery_hardening_audit_watch_verify`,
stacked on the hardening-audit slice (PR #196, itself stacked on
PR #182). This successor watches the hardening audit itself: one
hardening-audit poll is compared against a caller-owned previous
receipt, hash-verified strict, under sealed and hashed thresholds.
No new tool is registered, the census is unchanged (1188 tools, 83
needs-brain, 13 in the pinned classification the base packet
carried), and the watch sends nothing, appends nothing, schedules
nothing, persists nothing and mints no authority.

## Why this slice exists

The hardening audit answers "does this one watch-delivery report
honour cooldown, bounded retry, masked targets, proof ordering,
the fixture cap and ack-is-not-fixed?" A single clean audit is a
point sample. Operators need the trend: did a new critical finding
appear since the last poll, did findings resolve, did the finding
count grow past a sealed threshold, is fixture being counted as
live, is an ack being counted as fixed? That is exactly the
audit-watch shape the neighbouring chains already use, applied to
the hardening audit's own receipts. Distinct action names keep
this watch from colliding with the parallel delivery-audit watch
chain and with the audit-watch that watches the earlier delivery
audit: a caller can never confuse a watch over hardening-audit
receipts with a watch over unhardened delivery-audit receipts,
and the chains can merge in either order.

## Inputs: current poll and previous state

The current poll is supplied in one of two ways. The caller may
hand over a hardening-audit receipt
(`watch_delivery_hardening_audit_receipt`): it is recomputed with
the hardening-audit verify before it is compared, and when the
watch-delivery report rides along the audit is re-run and the
findings must match exactly. Or the caller may hand over the
watch-delivery report itself (`watch_delivery_report`, with the
optional audit-watch receipt and allowlist policy for envelope
re-derivation), and the watch derives the hardening audit from
it. A current audit that does not recompute, or whose snapshot
is internally inconsistent, is never compared: the poll is a
named `rung_down` event with `comparison_claimed` false. With no
current audit at all the poll is likewise `rung_down`, which is
what a bare GET returns — a pure read never invents evidence.

The previous state is caller-owned
(`previous_hardening_audit_watch`) and may be either a previous
hardening-audit-watch receipt or a previous hardening-audit
receipt. Both are hash-verified strict before comparison: the
watch receipt hash must recompute, forged delivery/ack/fixed
claims are refused, the bound snapshot must validate, and a
previous hardening-audit receipt must pass the hardening-audit
verify. Tampered previous state is refused by name, never
compared unverified and never silently treated as a baseline.
Secret- or path-shaped previous state is refused without echo.

## Sealed thresholds

Thresholds are sealed into the receipt spec and hashed
(`spec_hash`): a label of at most 80 characters (secret-shaped
labels refused, never echoed), the finding severities that gate
`new_finding` (a duplicate-free subset of critical/high/medium/
low, default critical and high), and `finding_growth`, the total
finding-count growth at or above which `finding_growth` fires
(an integer 1..100000, default 1). Every threshold is strict:
out-of-vocabulary values are refused by name, never clamped into
a quieter watch. When the previous watch receipt was sealed
under a different spec, the receipt names `spec_changed` rather
than pretending the thresholds were constant across the
comparison.

## Snapshot and closed events

The bound snapshot carries the audit receipt hash, the report
and watch receipt hashes, the chain head, the clean flag,
findings by code, severity counts re-derived from the closed
hardening-audit finding vocabulary, outcome counts and totals,
receipt totals, the partial-delivery flag, the sealed delivery
bounds, whether envelopes were re-derived, and the
fixture-as-live / ack-counted-as-fixed flags. Snapshot
validation re-derives severity counts from finding codes,
requires clean to agree with an empty finding set, requires
outcome totals to sum, and pins `ack_is_not_fixed` true with
`fixed_claimed` and `external_send_claimed` false. A snapshot
that fails validation is refused or rung-down, never compared.

Events are a closed vocabulary: `baseline`, `no_change`,
`new_finding`, `finding_resolved`, `finding_growth`,
`fixture_as_live`, `ack_counted_as_fixed`, `recovered` and
`rung_down`. The first comparable poll is `baseline`. A compared
poll with no gated change is `no_change`, and below-severity new
findings are named inside it rather than hidden. New gated
findings fire `new_finding` with was/now counts per code;
shrinking codes fire `finding_resolved`; total growth at or
above the sealed threshold fires `finding_growth`.
`fixture_as_live` and `ack_counted_as_fixed` alarm on every
poll they are present, including the baseline, because fixture
counted as live and ack counted as fixed are never acceptable
steady states. A clean poll after a rung-down previous poll
fires `recovered`. A poll that cannot be compared fires only
`rung_down` and carries the previous snapshot forward so the
next comparable poll still has a baseline.

## Honesty boundaries

Fixture is never live: a fixture-as-live finding in the audited
evidence alarms, marks the watch invalid, and is never rounded
up to a live claim. Ack is never fixed: an ack-counted-as-fixed
finding alarms every poll, the receipt pins `ack_is_not_fixed`
true and `fixed_claimed` false, and no event wording claims a
fix. Proof levels in the audited evidence stay distinct —
encoded is not handed_off is not received is not acked — and
the watch neither upgrades nor collapses them. The watch is
receipt-only: `delivery` is `receipt_only_no_external_send`,
external-send, scheduler and persistence claims are pinned
false, and the authority string reads `none: ...`. The receipt
hash is unkeyed sha256 consistency, not a signature and not
authenticity; it detects tampering against an anchored hash,
it does not prove who produced the receipt or that any sender
told the truth. A clean watch proves internal consistency of
caller-supplied hardening-audit evidence across two polls, and
nothing more.

## Verify re-derives

`alert_delivery_audit_watch_delivery_hardening_audit_watch_verify`
recomputes the watch receipt hash, re-seals the spec from its
fields and refuses a spec outside the threshold vocabulary,
refuses forged delivery/ack/fixed/external/scheduler/
persistence claims and any authority that does not read
`none: ...`, validates both bound snapshots, and re-derives the
event list from the sealed spec plus the previous and current
snapshots. An event list that does not re-derive — including a
rehashed forgery that swaps `baseline` for `no_change` — is
invalid. Verify is a pure read: it sends nothing and trusts
nothing it cannot recompute.

## Plain words and endpoint parity

Plain words "proof alert delivery hardening audit watch" name
the watch and "verify proof alert delivery hardening audit
watch" names its verify. The adjacent phrase "hardening audit
watch" is checked before the generic hardening-audit branch so
the longer phrase can never be truncated into an audit, and the
neighbouring phrases for hardening audit and watch-delivery
plan keep resolving exactly as before. Plain words never send,
never authorize and never inject a sender; a plain-word watch
with no supplied audit is a rung-down receipt.

On the endpoint both actions are GET pure reads: the current
and previous receipts ride JSON-encoded in the query under the
existing evidence cap, thresholds ride as typed fields, and
prior-delivery/now evidence remains POST-only (405 on GET),
exactly as on the hardening-audit surface. POST carries the
same fields in the body. There is no sender on the endpoint
surface and nothing to authorize: the watch is read-only on
every surface.

## Recount and census

Recount is delta-derived and CI-unproven: +10 tests, +953
counted Python lines (+647 in `nomorals/`), exact-head
measurement dispatched and queued is not green. Census
1188/83/13 unchanged, no new tool. Local tests: the new class
passes 10/10 in a stub-package harness; neighbouring hardening
and audit classes pass alongside it; the full file result is
reported honestly in the packet, including any pre-existing
stub-only errors shared with the base head. Owed: Striker
Breaker and Merlin seam clear on the exact head.

## Worked poll sequence

A typical caller loop polls the hardening audit on its own
cadence, stores each watch receipt, and hands the stored
receipt back as `previous_hardening_audit_watch` on the next
poll. The first poll returns `baseline` with the clean flag,
severity counts, outcome counts and partial-delivery flag
bound in the snapshot. A second identical poll returns
`no_change`. If the next delivery report is forged or degrades
— say a suppressed receipt loses its cooldown justification and
a fixture receipt starts claiming live — the hardening audit
gains high and critical findings, and the watch returns
`new_finding` with the per-code was/now rows,
`finding_growth` when the total crosses the sealed threshold,
and `fixture_as_live` on that poll and every later poll until
the evidence is clean again. When the underlying delivery is
repaired and the audit returns clean, the watch returns
`finding_resolved` for the shrinking codes; it never claims
the alert was fixed, because an ack, a resolution of audit
findings and a fix are three different claims and only the
first two are evidenced here. If a poll cannot be supplied —
the report is missing, the audit receipt was tampered with, the
snapshot is inconsistent — the watch returns `rung_down` and
carries the previous snapshot, so the loop degrades to a named
state instead of a silent gap, and the next clean poll is
`recovered` rather than a fresh baseline that would hide the
outage.

## Failure modes refused by name

Tampered previous watch receipt: refused, hash mismatch.
Previous receipt with a forged fixed/external-send claim:
refused. Previous hardening-audit receipt that does not
recompute: refused. Previous state in an unknown format:
refused. Secret-shaped label or previous state: refused
without echo. Duplicate or unknown severities: refused.
Finding growth of zero, a bool, a string or above the cap:
refused, never clamped. Current audit receipt that does not
recompute: rung-down, never compared. Current report that
cannot be audited: rung-down. Snapshot with severity counts
that do not re-derive from finding codes, a clean flag that
disagrees with the findings, outcome totals that do not sum,
or bounds outside the sealed shape: inconsistent, never
compared. Verify with a swapped event list, a resealed spec
outside the vocabulary, or a forged authority string: invalid.
Every refusal names the field or claim; no refusal echoes a
secret, a raw target or a filesystem path.

## Relationship to neighbouring slices

The audit-watch delivery hardening slice made delivery itself
honest; the hardening audit verified that honesty per report;
this watch trends the audit. It composes with, and does not
replace, the delivery audit-watch chain on the parallel branch:
that chain watches audits of the unhardened delivery shape,
this one watches audits of the hardened shape, and the
distinct formats mean a receipt from one can never be replayed
as previous state for the other. A future delivery slice can
notify on these watch events exactly as earlier watch events
are delivered, through an injected sender under strict
authorization; this slice deliberately stops at the receipt.
