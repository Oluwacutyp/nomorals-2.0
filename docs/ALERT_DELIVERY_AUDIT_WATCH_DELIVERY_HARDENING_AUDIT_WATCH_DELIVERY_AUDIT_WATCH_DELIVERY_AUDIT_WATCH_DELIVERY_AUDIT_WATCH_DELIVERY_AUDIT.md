# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Stacked successor on PR #342
(`c3d5f64579bdde9c654023c480aae674209f2e4b`). This slice adds
the read-only delivery audit over the hardening audit-watch
delivery audit-watch delivery audit-watch delivery reports
PR #342 produces: the report hash, envelope hashes, rendered
hashes, and receipt chain head are recomputed from the
evidence itself, completeness and dedupe/cooldown/retry
bounds are re-derived, and every dishonest claim the report
could carry is named in a closed findings vocabulary. Action
names are distinct from the parallel proof chain and from
every earlier hardening delivery audit: nothing here reuses
those actions, formats, or parameter names, no existing
action changes meaning, and the parallel proof chain is
untouched. The registry census is unchanged (1188 tools /
83 departments / 13 surfaces at the base, delta-derived and
CI-unproven until exact-head measurement lands): this slice
adds actions inside the existing `verify_fabric` organ, not
a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` | GET pure read | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` | GET pure read | nothing |

The audit consumes the PR #342 delivery report
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report`).
When the hash-verified watch receipt
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`)
and the explicit allowlist `delivery_policy` ride along, the
expected envelopes are re-derived from them and compared
hash-for-hash with the envelopes in the report, and the
report watch hash must match the re-derived plan. Verify
consumes the audit receipt
(`hardening_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`)
and, when the report rides along, re-runs the audit and
requires the findings to match exactly. Neither action
invents a report, a watch receipt, or a policy: missing
evidence is refused by name, and nothing is sent, appended,
scheduled, or persisted by either action.

## Hash recomputation

The audit recomputes the report receipt hash over the report
core, each envelope hash over the envelope body, each
rendered payload hash, and the receipt chain: every receipt
must link to its predecessor hash and recompute its own, and
the chain head named in the report must be the last receipt
hash (or the named empty-chain value when there are no
receipts). A mismatch is a named finding
(`report_hash_mismatch`, `envelope_hash_mismatch`,
`receipt_chain_broken`, `chain_head_mismatch`), never a
silent repair and never rounded to clean. The audit receipt
itself is hash-bound over its core, and verify recomputes
that hash, the severity counts, and the clean flag; a forged
clean flag or a severity outside the closed map fails verify
by name. All hashes here are unkeyed sha256: they prove
internal consistency against an anchored value, not
authenticity, not authorship, and not live delivery.

## Completeness

Every envelope in the report must carry a planned or first
receipt and a final receipt whose status matches its recorded
outcome; an outcome without an envelope, a new receipt
without an envelope, or a missing planned/final receipt is a
named high-severity finding. Outcome counts are recomputed
from the outcomes and compared with the header counts, the
envelopes total is recomputed, and the partial-delivery flag
must agree with the delivered-versus-total arithmetic: a
partial delivery is named, never hidden, and an incomplete
delivery (outcomes present, none delivered, attempts made) is
named at medium severity. Attempt sequences must start at one
and increase monotonically; a gap or a restart is
`attempt_sequence_inconsistent`. A dead-letter outcome must
follow exhausted bounded attempts, and exhausted attempts
without a dead-letter are incomplete by name.

## Dedupe, cooldown, and retry bounds

Dedupe and cooldown are re-derived from the chain, including
the caller-owned prior receipts the report carries: an
envelope already delivered in the prior chain that is
attempted again is `duplicate_resent` at critical severity,
and a sender attempt inside the sealed cooldown window for
the same channel and envelope is a `cooldown_violation`. A
cooldown suppression is only justified when a prior attempt
inside the window actually exists; an unjustified suppression
is named, as is a suppression with no recorded reason. Retry
bounds come from the sealed policy bounds in the report:
attempts beyond the maximum, a backoff outside the vocabulary,
or bounds outside their closed ranges are findings, and the
audit falls back to safe bounds for its own arithmetic rather
than trusting out-of-vocabulary values. Caps refuse named and
are never clamped into a wider policy than the one sealed.

## Critical semantics

Fixture-as-live is critical: a fixture envelope or outcome
claiming live delivery is named at critical severity, because
fixture evidence can never become live by being delivered.
Ack-as-fixed is critical: an ack counted as a fix, or
`ack_is_not_fixed` not exactly true, is named. A delivered
`no_change` envelope is critical: a quiet poll must stay
quiet, and encoding it for a channel pages people for
nothing. Forged authority claims are critical: fixed-claimed,
external-send-claimed, scheduler-claimed, or
persistence-claimed flags, or an authority line that does not
name the unkeyed-consistency boundary, are named from a raw
scan first so the critical semantics surface even when the
chain verifier also refuses. Proof levels are checked for
ordering consistency: encoded is not handed_off, handed_off
is not received, and received is not acked, and a receipt
claiming a higher proof level than its status supports is
`proof_level_inconsistent`.

## Secret and raw-target refusal

Secret-shaped evidence anywhere in the report or audit
receipt is a finding by code only (`secret_or_path_present`);
the offending value is never echoed into findings, digests,
errors, or receipts. Raw targets are critical: only masked
targets may appear in a report, a masked target that still
contains a raw address is `masked_target_raw_echo`, and a
masked target that does not match the envelope is named.
Channels outside the allowlist vocabulary and renderers that
do not match their channel kind are high findings. Verify
refuses a secret-carrying audit receipt without echo for the
same reason. Findings carry only a code, a severity from the
closed map, an envelope hash when it is a well-formed hash,
and a channel when it is allowlisted; nothing else from the
evidence rides into the audit output.

## Closed findings

The finding vocabulary is closed and severity-mapped,
carrying the earlier hardening delivery-audit findings
forward unchanged in meaning: critical for fixture-as-live,
ack-counted-as-fixed, no_change-delivered, raw target,
masked-target raw echo, secret-or-path presence, forged
authority, broken receipt chain, and duplicate resend; high
for hash mismatches, allowlist and renderer mismatches,
envelopes that do not re-derive, refused re-derive inputs,
watch hash mismatch, missing receipts, outcome mismatches,
retry bound and dead-letter gaps, proof-level inconsistency,
bounds outside vocabulary, and cooldown violations; medium
for attempt-sequence inconsistency, unjustified or
reasonless suppression, incomplete delivery, partial
delivery, and envelope-total mismatch. A finding outside the
vocabulary, or with a severity other than the mapped one,
fails verify by name. Clean means exactly zero findings;
severity counts are recomputed, never trusted, and the
status surface exposes the closed map so a reviewer can see
the whole vocabulary without reading the organ.

## Re-derivation inputs

Re-derivation needs both the watch receipt and the policy;
exactly one of them is named as refused re-derive inputs
rather than silently skipped, because half an input set
would let a report claim envelopes it never derived. The
watch receipt is hash-verified strict before its events are
used, so a tampered watch cannot launder forged envelopes
into a clean audit, and the prior delivery and clock inputs
ride POST-only exactly as they do for plan and deliver. When
neither input rides along, the audit still recomputes the
chain, completeness, bounds, and critical semantics from the
report alone, and records that envelopes were not
re-derived (`rederived_envelopes` false), so a clean audit
without re-derivation is visibly weaker than one with it.

## Surfaces

Plain words name the audit: "audit proof alert delivery
hardening audit watch delivery audit watch delivery audit
watch delivery" resolves to the audit action and the
verify-prefixed form to audit verify; the neighbouring
delivery plan and delivery verify phrases keep resolving to
the PR #342 actions, and plain words never send or
authorize. Endpoint GET is a pure read for both actions:
their evidence rides JSON-encoded in the query under the
existing capped, strict-parsed evidence rule, while
prior/now delivery evidence stays POST-only and never rides
a query string. Plan and deliver stay POST-only exactly as
PR #342 left them, and the tool surface still has no
injected sender, so no external send is claimed anywhere in
this slice.

## Honesty boundaries

- The audit is read-only: it sends nothing, appends
  nothing, schedules nothing, and holds no server-side
  state; the caller owns the report and the audit receipt.
- Fixture is never live and ack is never fixed, in the
  report, the audit, and the verify receipt alike.
- Encoded, handed_off, received, and acked are distinct
  proof levels; the audit checks their ordering and never
  upgrades one into another.
- Unkeyed sha256 receipts are consistency, not
  authenticity, and not proof that any external system
  received, persisted, or acted on a message.
- Counts in README and SUITE_RUNTIME are delta-derived
  (+10 tests, +1,070 Python lines) and CI-unproven until
  the exact-head measurement result lands; queued is not
  green. Striker Breaker and Merlin seam review on the
  exact head are owed before any merge decision.
- No merge, delete, close, or CI cancel is part of this
  slice, and the parallel proof chain remains untouched.

## Tests

Ten new tests cover a clean audit receipt with verify,
envelope re-derivation from watch plus policy (including a
mismatched-policy refusal), fixture-as-live and ack-as-fixed
critical findings, no_change-delivered critical, hash and
completeness findings, dedupe and cooldown auditing over
prior delivery, retry dead-letter and partial naming, secret
and raw-target refusal without echo, verify refusing forged
receipts, and plain-word, status, and endpoint GET pure-read
parity with plan/deliver and prior/now POST-only preserved.
Neighbouring delivery, audit, and audit-watch classes pass
alongside the new class, and the full verification-fabric
test file shows only the pre-existing partial-tree import
errors locally.

## What a clean audit does not prove

A clean audit proves internal consistency: the chain
recomputes, the envelopes re-derive when inputs ride along,
the outcomes are complete, dedupe and cooldown were honoured,
and no critical claim is forged. It does not prove a human
received anything, that a finding is fixed, that fixture
evidence became live, or that any external system persisted
the message. Operators who need stronger proof anchor the
audit receipt hash and the delivery chain head externally
and treat the unkeyed hashes as tamper-evidence against
those anchors, which is the strongest claim this organ makes
anywhere. The next slice in this chain watches these audit
receipts over time; this audit is the poll it will compare,
which is why clean, findings, severity counts, and the audit
hash are all recomputed here rather than trusted.
