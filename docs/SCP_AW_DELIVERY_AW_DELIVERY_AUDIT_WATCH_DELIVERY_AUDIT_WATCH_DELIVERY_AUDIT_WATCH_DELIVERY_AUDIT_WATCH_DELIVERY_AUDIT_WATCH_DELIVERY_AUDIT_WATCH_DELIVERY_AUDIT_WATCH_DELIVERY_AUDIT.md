# Schema ceiling-pin delivery audit + audit-watch + verify over PR #728 receipts

Stacked on PR #728 (head `0a64dfe2d0b7a34b8d183eb36fae5e211a06a894`), the
injected-sender delivery seam over PR #709 audit-watch receipts. PR #728
deliberately deferred audit; this successor is that audit, plus the
audit-watch observation layer over the audit receipts it mints, plus exact
verify for both. One read-only organ in
`nomorals/tools/scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit.py` (filename abbreviates `ceiling_pin_` to `scp_`
and two `audit_watch` segments to `aw`; the unabbreviated chain name
exceeds the 255-byte filename limit once the test-file prefix is added).
No tool is registered by this module. Census **1187** unchanged, delegated
ceiling **None** (never blind-pinned), baseline **16/171** unchanged,
ceilings never raised, census never written by the organ.

Honesty first: PR #728's +26 tests were not run locally by its author and
were CI-unproven when this successor was stacked. Run locally here in a
partial tree fetched at the exact PR #728 head, they pass 24/26; the two
failures are named, not hidden: `test_verify_rehashed_forgery_refuses`
reseals a payload whose outcome was already `ok`, so the forgery is a
no-op verify correctly accepts, and `test_cli_plan_verify_only_no_send`
expects a `sender_not_injected_named=true` line the CLI's JSON mode does
not print. This successor does not fix PR #728 in place (stacked,
single-commit, no merge/delete/close); its audit re-derives the delivery
chain independently, so a resealed payload contradicting its own counts,
deltas, breach flag or disposition causes is named even when every hash
recomputes. Fixture is never live and ack/watch/audit is never fixed.

## Audit: what is re-derived, never trusted

`audit_delivery_chain(spec, receipts, watch_receipt=None, now=None)` is a
pure read over a caller-owned sealed delivery spec plus caller-owned
hash-chained PR #728 delivery receipts, with an optional hash-verified
PR #709 watch receipt for payload cross-binding. Every seal is recomputed:
spec hash and closed shape, payload hash, dedupe key (payload, channel,
recipient hash, mode), recipient mask, receipt hash, chain linkage and
sequence, monotonic caller-supplied clock. Ack/nack/partial/retry/
dead-letter completeness is re-derived per delivery: a planned delivery
with no attempt, an attempted delivery with no outcome, a failed delivery
with retry pending or overdue, a partial ack (its own non-terminal state,
never rounded up to acked) with retry pending/overdue, and a dead letter
are each named. Suppression dispositions must show their cause: a
duplicate-acked suppression requires an earlier acked receipt for the same
dedupe key, a cooldown suppression requires an earlier receipt inside the
spec cooldown. Proof ordering `encoded < handed_off < received < acked`
is four distinct claims, never conflated; received and acked proof each
require a live mode and a hashed ack ref, and acked proof only ever sits
on an acked receipt. Findings come from a closed vocabulary with
critical/major/info severities; fixture-as-live and ack-as-fixed are
critical, because a fixture is never live and an ack never means the
underlying watch outcome is fixed. The audit calls no sender, opens no
socket, stores nothing and sends nothing: receipt-only, caller keeps the
chain and the audit receipt. A clean audit proves only that the receipts
are internally consistent, not that any far side received anything.
Unkeyed sha256 is consistency, not authenticity.

## Payload counts and int-or-null deltas, audited not carried

The PR #728 payload is audited, not merely carried. The recipient-breach
flag must re-derive from the recipient finding codes, the breach count and
the recipient-breach count total together: a breach named in the codes,
counted in the closed PR #685 payload counts or totalled there but dropped
from the flag, or a flag raised with none, is a finding, and a named breach
itself is counted and flagged major -- acking its delivery never clears
it. The breach count and its finding code must agree exactly. Payload
counts present plus unknown must not exceed the receipts tallied, and
unknown above zero exactly when its info code is named. Count totals
re-derive: a positive breach-count total requires the breach count and its
code, a positive present/unknown total requires the corresponding count,
and every count-total naming level -- `count_delta_named`,
`count_total_delta_named`, `count_total_delta_delta_named`,
`count_total_delta_delta_delta_named` and the newest
`count_total_delta_delta_delta_delta_named` -- stays bounded by the
receipts tallied, so a resealed payload inflating any level flags
`count_totals_inconsistent` even when every hash recomputes. The closed
PR #685 payload count set must be present-or-null-unknown and internally
consistent: dead letters and the ack rate recompute from the counts
(fixture receipts make the rate unknown, never manufactured), acked never
exceeds deliveries and partial-retry-pending never exceeds partial. Counts
null on a rung-down payload is named unknown (info), never zero-filled
into a manufactured clean poll; partial counts ride as counts and are
never rounded to acked. Every below-threshold delta PR #728 delivered --
verdict transition, chain-head change, receipt-count, recipient-breach,
partial-retry-pending, payload-counts present/unknown, count-total and
every count-delta / count-total-delta naming delta including
`count_total_delta_delta_delta_delta_named_delta_named` -- rides
int-or-null, present-or-null-unknown: an int when a comparable previous
snapshot exists, null named unknown on a baseline or rung-down poll, never
zero-filled. A non-integer, bool, or delta-beside-null-counts forgery at
the newest level flags
`count_total_delta_delta_delta_delta_delta_inconsistent` and tallies as
`count_total_delta_delta_delta_delta_delta_named`, itself bounded by the
receipts tallied. Secret-shaped input anywhere in the spec, chain, watch
receipt or supplied audit receipt refuses named and is never echoed into a
finding, digest or receipt. Caps refuse named, never clamp or truncate:
a chain over the audit receipt cap refuses whole.

## Audit-watch: observation over audit receipts

`make_audit_watch_spec` seals a watch id, an optional ack-rate floor and
a dead-letter threshold under `spec_sha256`; hand edits refuse by name and
caps refuse named, never clamp. `observe_delivery_audit(spec, audit,
previous_receipt=None, observed_at=...)` hash-verifies the audit receipt
(closed shape, honesty, seal, closed count set, every naming level bounded
by receipts tallied -- a resealed audit inflating
`count_total_delta_delta_delta_delta_delta_named` rung-downs the watch,
never laundered clean) and mints a watch receipt with closed events:
baseline, no_change, verdict_transition, new_finding, finding_resolved,
dead_letter_growth, ack_rate_below_floor, fixture_as_live_named,
ack_claimed_fixed_named, recipient_breach_named, audit_recovered,
audit_rung_down and
`count_total_delta_delta_delta_delta_delta_movement`. The snapshot carries
verdict, finding codes, the closed audit counts, dead letters, the ack
rate re-derived from counts (fixture receipts make it null unknown), and
the fixture-as-live / ack-claimed-fixed / recipient-breach flags, never
laundered. Below-threshold deltas for receipt count, recipient breach,
partial-retry-pending, payload-counts present/unknown, every count total
and every count-total naming level including
`count_total_delta_delta_delta_delta_delta_named_delta_named` ride
int-or-null: int on a comparable poll, null on baseline or rung-down,
never zero-filled into a manufactured no-movement poll. An audit that is
not derivable is a rung-down watch receipt -- carried snapshot, null
deltas, alert outcome -- and the next derivable audit is named recovered.
The watch calls no sender and sends nothing; delivery of a watch alert is
the next seam's job, owed next, and watch is never a fix.

## Verify: exact re-derivation, rehashed forgery refuses

`verify_delivery_audit` re-runs the audit over the same spec, chain and
watch receipt at the audit's sealed as-of instant and requires field-for-
field equality; a resealed but different verdict is a rederive mismatch,
not a pass. `verify_audit_watch` likewise re-observes from spec, audit and
previous watch receipt and requires exact equality. Import is strict:
duplicate JSON keys refuse, closed shape and seal verify before trust, and
export is canonical JSON for caller-owned storage or None. Render is
plain lines naming counts, every naming level, findings and the honesty
flags (`sender_called=false`, `ack_means_fixed=false`,
`watch_means_fixed=false`, `fixture_never_live=true`, unkeyed sha256
consistency not authenticity). CLI is audit/observe/verify only -- there
is no `--send`, `--apply`, `--write` or `--plan` flag -- with
`--spec-json/--chain-json/[--watch-receipt-json]/[--audit-json]` for audit
and verify, and `--watch-spec-json/--observe-audit-json/
[--previous-watch-json]/[--verify-watch-json]` for the watch layer.

## Counts, census and what is owed

Recount is delta-derived and CI-unproven until exact-head measurement
lands: +24 test functions in `tests/test_scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit.py`, counted Python lines and file
counts updated in README and SUITE_RUNTIME by the same delta method as
PR #728, census 1187 unchanged, delegated ceiling None, baseline 16/171.
Measurement workflows gain the new test file and the delegated measurement
entry is added with the ceiling still None -- never blind-pinned, ceilings
down only or untouched. Owed next: exact-head measurement green (queued is
not green), Striker Breaker and Merlin seam clear on the exact head,
delivery of audit-watch alerts as the next successor seam, and
rebase/recount after the stack below lands. No merge, delete or close is
performed by this successor.
