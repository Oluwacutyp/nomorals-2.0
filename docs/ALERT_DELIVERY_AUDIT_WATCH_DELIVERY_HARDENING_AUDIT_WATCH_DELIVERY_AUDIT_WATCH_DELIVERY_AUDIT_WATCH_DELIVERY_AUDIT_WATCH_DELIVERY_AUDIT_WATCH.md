# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch

Stacked successor on PR #366
(`01ca7da786522db58378120f5bd64fe132cfeefa`, itself stacked on
PR #342). This slice adds the receipt-only audit-watch over
the hardening audit-watch delivery audit-watch delivery
audit-watch delivery audit-watch delivery audit receipts PR #366 produces: one audit poll is compared
with caller-owned previous state under sealed thresholds,
the previous receipt is hash-verified strict before any
comparison, closed events name exactly what changed, and
the verify action re-derives the events from the sealed
spec and the snapshots. Action names are distinct from the
parallel proof chain (PR #173/#178/#185/#200/#206/#218/
#223/#238) and from the earlier hardening delivery-audit
watch: nothing here reuses those actions, formats, or
parameter names, no existing action changes meaning, and
the proof chain is untouched. The registry census is
unchanged (1188 tools / 83 departments / 13 surfaces at the
base, delta-derived and CI-unproven until exact-head
measurement lands): this slice adds actions inside the
existing `verify_fabric` organ, not a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` | GET pure read | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` | GET pure read | nothing |

The watch consumes the current poll as either the PR #366
audit receipt
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`,
format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1`)
or the delivery report itself
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`),
in which case the PR #366 audit is re-run over the report
— with the hash-verified watch receipt
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`) and the
allowlist `delivery_policy` re-deriving the expected
envelopes — before any snapshot is taken. A current audit
receipt that does not recompute, a report the audit
refuses, or no current evidence at all is a named
`rung_down` poll carrying the previous snapshot, never a
fabricated clean poll and never a comparison against
unverified state. The watch receipt is returned in format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`,
carried under
`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`,
and the caller owns it as the previous state for the next
poll: there is no scheduler, no persistence, and no
server-side watch state claimed anywhere in the receipt.

## Sealed thresholds

The spec is sealed by hash before comparison:

- `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label`
  — a string of at most 80 characters; a secret-shaped
  label is refused by name and never echoed;
- `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities`
  — a duplicate-free subset of the alert severities
  (default `critical,high`) gating which new findings
  raise `new_finding`; findings below the gate are still
  named as `below_severity`, never silently dropped;
- `hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_growth`
  — an integer 1..100000 (default 1) for the
  `finding_growth` threshold.

Caps refuse named, never clamp: a growth of 0, a boolean,
a growth above the cap, duplicate or unknown severities,
and an over-long label are all named refusals, and no
threshold is ever rounded into range. The sealed spec
rides in the receipt with its `spec_hash`; when the
previous receipt was sealed under a different spec the
receipt names `spec_changed` instead of pretending the
comparison was like-for-like, and verify re-seals the
spec and refuses a spec outside the vocabulary.

## Previous state, hash-verified strict

Previous state
(`previous_hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`)
may be the previous watch receipt or the PR #366 audit
receipt itself. Either way it is verified before it is
compared: a watch receipt must recompute its
`watch_receipt_sha256`, carry the receipt-only delivery
claim, `ack_is_not_fixed` true, and no forged
fixed/external-send claim, and its snapshot must be
internally consistent; an audit receipt must pass the
PR #366 audit verify. Tampered state is refused by name —
`hash mismatch; tampered state refused, never compared
unverified` — and secret-shaped previous state is refused
without echo. The watch never compares against state it
has not recomputed, and a forged previous receipt is
never exempted into a quieter comparison.

## Snapshot and closed events

The snapshot binds the audit receipt hash, the report
receipt hash, the watch receipt hash, and the chain head,
plus `clean`, findings by code, severity counts, outcome
counts and totals, receipts total, prior receipts, partial
delivery, envelopes total, and whether envelopes were
re-derived. Snapshot validation recomputes severity counts
from the closed PR #366 findings vocabulary, checks
`clean` against the findings actually present, and checks
the fixture/ack flags against the finding codes — an
inconsistent snapshot is refused, not repaired. Events are
a closed vocabulary, asserted on emission:

- `baseline` — first comparable poll; the caller owns
  this receipt as previous state;
- `no_change` — no gated change; below-severity new
  findings are named inside the event;
- `new_finding` — gated finding codes grew, with was/now
  counts and the below-severity rows alongside;
- `finding_resolved` — finding codes shrank;
- `finding_growth` — total findings grew at or above the
  sealed threshold;
- `fixture_as_live` — fixture counted as live in the
  audit; alarms every poll it is present, invalidates the
  watch result, and is never normalised by repetition;
- `ack_counted_as_fixed` — ack counted as fixed in the
  audit; alarms every poll, ack is never a fix;
- `recovered` — previous poll rung-down, audit clean
  again;
- `rung_down` — no comparable current audit, with the
  named reason and whether a snapshot was carried;
  `comparison_claimed` is false.

## Verify

The verify action recomputes the watch receipt hash,
re-seals the spec, refuses forged delivery/ack/fixed/
external-send/scheduler/persistence claims and any
authority not starting `none:`, validates both snapshots,
and re-derives the events from the sealed spec, the
previous snapshot, and the current snapshot. Forged event
names, a tampered spec, or a snapshot edited after the
fact — even with the receipt hash recomputed — do not
verify: `events_do_not_rederive`, `spec_seal_mismatch`,
and `snapshot_inconsistent` are findings, never rounded
to valid. Verify is a pure read over the receipt the
caller holds; it sends nothing and mints no authority.

## Surfaces

Plain words name the watch and its verify
(`watch proof alert delivery hardening audit watch
delivery audit watch delivery audit watch delivery
audit`, with `verify`/
`recompute` for the verify action) and never send,
schedule, or authorize; neighbouring plain words for the
PR #366 audit, the delivery plan, and the delivery verify
keep their actions. The endpoint GET is a pure read with
the same parity: capped strict-JSON evidence rides the
query, while plan/deliver and the prior/now delivery
evidence stay POST-only (405 on GET). Status bounds name
the closed event vocabulary and the label cap. The
register description, graph output
(`proof.alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`),
and action list carry the two new actions on the existing
`verify_fabric` tool.

## Honesty

Fixture is never live and ack is never fixed, in the
snapshot, in the events, and in every claim field. The
receipt hash is unkeyed sha256: consistency, not
authenticity — it proves the receipt recomputes from its
own evidence, not that a sender told the truth, and the
receipt says so. The watch is receipt-only: it sends
nothing, schedules nothing, persists nothing, and claims
no external send; delivery of these events is a separate
slice with an injected sender only, strict authorization,
and its own audit. A clean watch proves internal
consistency of caller-supplied audit evidence, nothing
more.

## Tests and counts

Ten new tests cover baseline/no-change/verify (previous
as watch receipt and as audit receipt), report polls and
rung-down/recovered, new-finding/resolved/growth against
the sealed thresholds, fixture/ack alarms every poll,
previous-state hash strictness, sealed-spec refusals with
secret no-echo, verify forgery refusal, plain-word/status/
endpoint GET parity with plan/deliver and prior/now 405s,
spec-changed naming with a rung-down carried snapshot,
and endpoint POST plus secret-label and tamper handling.
Neighbouring delivery/audit/audit-watch classes stay
green. Recounts are delta-derived and CI-unproven until
exact-head measurement lands: +10 tests, +1,164 Python
lines, census unchanged at 1188/83/13. Owed gates:
exact-head measurement result (queued is not green),
Striker Breaker and Merlin seam on the exact head. No
merge, delete, close, or cancel in this slice.

## Failure modes, named

Every way this slice can fail is a named outcome rather
than a silent default. A missing current audit is
`rung_down` with reason
`no_current_delivery_audit_supplied`; a current audit
receipt whose hash or findings do not recompute is
`rung_down` with
`current_delivery_audit_hash_inconsistent`; a report the
PR #366 audit refuses is
`current_delivery_audit_underivable`; and a snapshot that
does not validate against the closed findings vocabulary
is `current_delivery_audit_snapshot_inconsistent`. In each
case the previous snapshot is carried forward unchanged so
the next comparable poll still has honest state to compare
against, `comparison_claimed` stays false, and no event
pretends a comparison happened. Threshold failures refuse
before any comparison: the spec is sealed first, so a
secret-shaped label, an out-of-vocabulary severity, or a
growth outside 1..100000 never reaches the event logic and
never rides into a receipt. Previous-state failures refuse
the whole poll rather than degrading it, because comparing
against tampered state would manufacture events; the
refusal names the hash mismatch and echoes nothing of the
tampered payload. Verify failures are findings in a closed
list — hash mismatch, spec seal mismatch, forged claims,
snapshot inconsistency, events that do not re-derive — and
`valid` is exactly the absence of findings, never a score.
None of these paths send, schedule, persist, or claim an
external effect, and none of them clamp a cap, round a
count, or repair evidence into validity.
