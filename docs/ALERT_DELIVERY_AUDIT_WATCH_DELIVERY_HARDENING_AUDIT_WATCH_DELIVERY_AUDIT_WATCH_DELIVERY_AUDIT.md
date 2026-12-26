# Proof alert delivery hardening audit-watch delivery audit-watch delivery audit

Stacked successor on PR #254
(`87489636a1e24dcb8da095f5cf100e0485c5afca`, itself stacked on
PR #242). This slice adds the read-only delivery audit of
the hardening audit-watch delivery audit-watch delivery
report PR #254 produces: every receipt hash, envelope hash,
rendered hash, chain head, and report hash is recomputed,
completeness and the dedupe/cooldown/retry bounds are
re-derived, and the result is a hash-bound audit receipt
that the verify action recomputes (re-auditing when the
report rides along). Action names are distinct from the
parallel proof chain (PR #173/#178/#185/#200/#206/#218/
#223/#238) and from the earlier hardening audit-watch
delivery audit: nothing here reuses those actions, formats,
or parameter names, no existing action changes meaning, and
the proof chain is untouched. The registry census is
unchanged (1188 tools / 83 departments / 13 surfaces at the
base, delta-derived and CI-unproven until exact-head
measurement lands): this slice adds actions inside the
existing `verify_fabric` organ, not a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit` | GET pure read | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_verify` | GET pure read | nothing |

The audit consumes a
`hardening_watch_delivery_audit_watch_delivery_report` in
format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`
and returns an audit receipt in format
`proof-alert-delivery-audit-watch-delivery-hardening-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1`,
carried under
`hardening_watch_delivery_audit_watch_delivery_audit_receipt`.
Given the hash-verified watch receipt
(`hardening_watch_delivery_audit_watch_receipt`) and the
allowlist `delivery_policy` again, the audit also
re-derives the expected envelopes from the watch events
and refuses any envelope set that does not match; a
tampered watch or a policy that derives different
envelopes is named (`rederive_inputs_refused` /
`envelopes_do_not_rederive`), never excused. A missing or
wrong-format report is a named refusal: no report is
invented, no poll is fabricated, and nothing is trusted
without the evidence the caller holds.

## Hash recomputation

The audit recomputes, from the report alone:

- the receipt chain: sequence numbers, previous-receipt
  links, per-receipt hashes, statuses inside the closed
  delivery vocabulary, proof-level consistency
  (encoded != handed_off != received != acked), the
  ack-is-not-fixed claim on every receipt, and the live
  flag against status and fixture — a broken chain is
  `receipt_chain_broken`, critical, never exempted;
- the chain head against the last receipt
  (`chain_head_mismatch`);
- every envelope hash over its body and every rendered
  hash over the rendered payload
  (`envelope_hash_mismatch`);
- the report receipt hash over plan hash, outcomes,
  retry plan, partial flag, and chain head
  (`report_hash_mismatch`);
- outcome counts, live/fixture delivery counts, partial
  delivery, and envelopes total against the rows actually
  present.

Recomputation is the whole point: a report that merely
*claims* counts, a chain head, or a clean outcome is
checked against its own evidence, and every disagreement
is a named finding rather than a silent correction. The
audit never repairs, clamps, or rounds a report into
validity.

## Completeness

Every envelope must carry a planned/first receipt and a
final receipt whose hash and status match its outcome row
(`missing_planned_receipt`, `missing_final_receipt`).
Outcomes without envelopes and new receipts without
envelopes are findings (`outcome_without_envelope`,
`receipt_without_envelope`), so evidence cannot be padded
with rows that belong to no envelope. Partial delivery is
named (`partial_delivery`), an all-failed/nacked/
dead-letter outcome set is `incomplete_delivery`, and a
failed or nacked final receipt at the retry bound without
a dead-letter is `dead_letter_missing`. Attempt counts
above the sealed `max_attempts` bound are
`retry_bound_exceeded`, and attempt sequences that do not
start at one or do not ascend are
`attempt_sequence_inconsistent`.

## Dedupe and cooldown

A delivered envelope (delivered live or delivered fixture
in the caller-owned prior chain) that is attempted again
is `duplicate_resent`, critical: delivered envelopes are
never re-sent, and the audit re-derives that from the
chain rather than trusting the duplicate-skip outcome. A
sender attempt inside the sealed cooldown window for the
same cooldown key on a different envelope is
`cooldown_violation`; a cooldown suppression that the
envelope does not justify (no suppression marker, no
cooldown-until) is `cooldown_suppression_unjustified`, and
a suppression without a stated reason is
`suppressed_without_reason`. Policy bounds outside the
vocabulary (cooldown, max attempts, backoff, fixture flag)
are `bounds_outside_vocabulary` and are audited at the
nearest in-vocabulary bound rather than trusted.

## Critical semantics and closed vocabulary

Three semantics are critical findings, never warnings:

- `fixture_as_live` — a fixture envelope, outcome, or
  receipt counted as live, or a delivered-live outcome
  under a fixture policy. Fixture is never live.
- `ack_counted_as_fixed` — the ack-is-not-fixed claim
  missing or false on the report, an envelope, or a
  receipt. An ack is receipt evidence, never a fix.
- `no_change_delivered` — a `no_change` event that
  produced an envelope, a delivered outcome, or a receipt.
  `no_change` stays quiet.

Forged authority claims (`signed`, `authenticated`,
`signature`, `authority_granted`, `fixed_claimed`,
`external_send_claimed`, `scheduler_claimed`,
`persistence_claimed`, or an authority string that does
not start `none:`) are `forged_authority_claim`, critical.
A raw target in the report is `raw_target_in_report` and a
masked target that echoes a raw address is
`masked_target_raw_echo`, both critical; channels outside
the allowlist kinds and renderer mismatches are named.
Secret-shaped evidence anywhere in the report is
`secret_or_path_present`, a finding by code only: the
secret is never echoed into the audit receipt, the digest,
or any error. All findings come from the closed
vocabulary published in status bounds as
`hardening_audit_watch_delivery_audit_watch_delivery_audit_findings`;
there is no free-text finding and no severity a caller can
choose.

## Verify re-derives

`..._audit_watch_delivery_audit_verify` recomputes the
audit receipt hash over its core, refuses forged
fixed/external-send/scheduler/persistence claims, a
missing ack-is-not-fixed claim, and authority that does
not start `none:`, checks every finding code and severity
against the closed vocabulary, and recomputes severity
counts and the clean claim. When the report rides along,
verify re-runs the audit and requires the findings and
report hash to match exactly (`reaudit_findings_mismatch`
otherwise; a report the audit refuses is
`reaudit_refused`). A receipt with findings outside the
vocabulary, forged severities, or counts that do not
recompute is invalid, never rounded to valid.

## Surfaces

Plain words: "audit proof alert delivery hardening audit
watch delivery audit watch delivery" names the audit and
"verify audit proof alert delivery hardening audit watch
delivery audit watch delivery" names verify; plain words
never send, schedule, or authorize, and the neighbouring
plan/verify delivery words keep their actions. On the
endpoint, audit and audit-verify are GET pure reads with
capped strict-JSON evidence in the query (report, watch
receipt, policy, audit receipt), with POST parity.
Plan/deliver stay POST-only, and prior/now delivery
evidence stays POST-only: a GET carrying
`hardening_watch_delivery_audit_watch_delivery_prior` or
`hardening_watch_delivery_audit_watch_delivery_now` is
405, as is any GET plan or deliver, every casing. The
tool surface has no sender, so nothing here can send: the
audit is receipt-only over caller-held evidence.

## Honesty

Fixture is never live and ack is never fixed, in the
report, the audit receipt, and the verify result alike.
The audit sends nothing, appends nothing, schedules
nothing, and persists nothing; `fixed_claimed`,
`external_send_claimed`, `scheduler_claimed`, and
`persistence_claimed` are always false in its receipt.
The receipt hash is unkeyed sha256: it proves internal
consistency against recomputation, not authenticity, not
live delivery, and not that any sender ever ran. Delivery
itself remains an injected-sender seam on the PR #254
slice; this audit only checks the receipts that seam
produced, and a clean audit means the evidence recomputes,
not that a human was reached.

## Parameters

- `hardening_watch_delivery_audit_watch_delivery_report`
  — the PR #254 delivery report to audit (required for
  audit; optional re-audit evidence for verify).
- `hardening_watch_delivery_audit_watch_delivery_audit_receipt`
  — the audit receipt to recompute (required for verify).
- `hardening_watch_delivery_audit_watch_receipt` — the
  hash-verified watch receipt, for envelope re-derivation
  (with `delivery_policy`).
- `delivery_policy` — the allowlist policy, for envelope
  re-derivation (with the watch receipt).
- `hardening_watch_delivery_audit_watch_delivery_prior`
  — caller-owned prior delivery, POST-only.
- `hardening_watch_delivery_audit_watch_delivery_now`
  — clock override for re-derivation, POST-only.

## Findings vocabulary (closed)

Critical: `fixture_as_live`, `ack_counted_as_fixed`,
`no_change_delivered`, `raw_target_in_report`,
`masked_target_raw_echo`, `secret_or_path_present`,
`forged_authority_claim`, `receipt_chain_broken`,
`duplicate_resent`. High: `report_hash_mismatch`,
`chain_head_mismatch`, `envelope_hash_mismatch`,
`channel_outside_allowlist`, `renderer_mismatch`,
`masked_target_mismatch`, `envelopes_do_not_rederive`,
`rederive_inputs_refused`, `watch_hash_mismatch`,
`missing_planned_receipt`, `missing_final_receipt`,
`outcome_without_envelope`, `receipt_without_envelope`,
`outcome_counts_mismatch`, `partial_delivery_mismatch`,
`live_deliveries_mismatch`, `fixture_deliveries_mismatch`,
`retry_bound_exceeded`, `dead_letter_missing`,
`proof_level_inconsistent`, `bounds_outside_vocabulary`,
`cooldown_violation`, `cooldown_suppression_unjustified`.
Medium: `attempt_sequence_inconsistent`,
`suppressed_without_reason`, `incomplete_delivery`,
`partial_delivery`, `envelopes_total_mismatch`.

## Failure modes this slice refuses

- Auditing a report that is not in the PR #254 delivery
  format, or inventing one when none is supplied.
- Excusing a broken receipt chain, a forged authority
  claim, or a fixture counted as live because the rest of
  the report looks clean.
- Echoing secret-shaped evidence or a raw target into any
  output while naming the finding.
- Re-deriving envelopes from a tampered watch receipt or
  a mismatched policy and calling the result verified.
- Treating a clean audit as proof of live delivery, a
  fix, or authenticity: the hash is unkeyed consistency
  only, ack is not fixed, and fixture is not live.
- Sending, scheduling, or persisting anything from the
  audit or verify actions, on any surface.
