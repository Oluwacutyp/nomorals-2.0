# Ceiling-pin delivery audit (stacked on PR #348)

## Semantics

Stacked on PR #348 (`anu/schema-ceiling-pin-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery` @ 75d78f9b361e373706cf47c535864989a89e5418, itself stacked on PR #325). PR #348 is the injected-sender delivery seam for the PR #325 audit-watch receipt; this successor is the read-only delivery audit + verify that seam deferred. It registers no tool, writes no census, raises no ceiling and sends nothing.

The auditor takes a caller-owned sealed delivery spec, a caller-owned hash-chained receipt chain, an optional hash-verified PR #325 watch receipt for payload cross-binding, and an optional caller-supplied as-of instant. It returns a sealed audit receipt plus closed-vocabulary findings. The caller keeps the chain and the audit receipt; the organ persists nothing, calls no sender, opens no socket and schedules nothing.

## Hash recomputation

Every seal is recomputed from the receipts themselves, never trusted from a claimed verdict: the spec seal and closed spec shape through the delivery seam's own spec verify, each receipt seal over its unsigned body, each payload digest over the closed-vocab watch digest, each dedupe key from payload digest + channel + recipient-ref hash + mode, each recipient mask from the recipient-ref hash, chain sequence and prev-receipt linkage, spec binding per receipt, clock monotonicity, legal state transitions per delivery, proof ordering (encoded < handed_off < received < acked, four distinct claims; received only with a hashed ack ref in live mode, acked proof only on an acked live receipt with a hashed ack ref, never on a partial or fixture receipt), attempt bounds and retry times from the sealed backoff plan, and channel/recipient allowlist membership. The delivery seam's own chain re-derivation is also run and its blockers are mapped onto closed audit findings, so no free-form blocker text reaches the audit receipt and nothing the seam re-derives is silently dropped. When a watch receipt is supplied it is hash-verified through its own import seam and every payload bound to it must equal the re-derived digest, including the recipient-breach, underlying fixture-as-live and payload dead-letter naming the delivery seam carries; an ack never launders those fields.

## Partial state, acked proof, below-threshold movement

Carried from the predecessor audit, auditing what PR #302 added: a sender-claimed partial acknowledgement is its own non-terminal `partial` state, and the audit never rounds it up. A delivery ending in `partial` with a future sealed retry time is `partial_retry_pending_named` at info severity; once the as-of instant reaches that retry time with no later attempt it is `partial_retry_overdue_unattempted` at major severity; a partial that exhausts into dead-letter is `partial_dead_letter_unresolved` alongside `dead_letter_unresolved`. Counts name `partial`, `partial_retry_pending` and `proof_acked` separately from `acked` and `proof_received`, and honesty seals `partial_never_acked` and `proof_levels_distinct` (`encoded!=handed_off!=received!=acked`). Acked proof forged onto a partial, fixture or ack-ref-less receipt -- even honestly resealed, because unkeyed sha256 is consistency, not authenticity -- is the critical closed finding `acked_without_ack_ref`. The closed payload's below-threshold movement naming (`verdict_transition_named`, `chain_head_changed_named`, `receipt_count_delta_named`) is audited for presence on every receipt: a payload that drops it is `below_threshold_movement_missing`, and receipts carrying it are counted under `below_threshold_movement_named`, so movement under a sealed threshold cannot be silently dropped between watch and delivery. The audit calls no sender, so there is no sender to authorize; fixture is never live and ack is never fixed, at critical severity, exactly as before.

## Recipient-breach naming and payload counts

New in this successor, auditing what PR #348 added: the closed payload now carries the PR #325 watch snapshot's `partial`, `partial_retry_pending` and `proof_acked` counts plus `recipient_breach_named`, the strict flag that is true exactly when the snapshot finding codes include `recipient_not_allowlisted` or `recipient_mask_mismatch`. The audit re-derives that agreement from the payload itself: a breach flag forged true over clean finding codes, forged false over a recipient finding, or non-boolean is the closed finding `recipient_breach_flag_mismatch`, and receipts carrying a true flag are counted under `recipient_breach_named`, so a recipient breach cannot be laundered between watch and delivery by resealing -- unkeyed sha256 is consistency, not authenticity, and the audit checks the naming, not just the seal. Carried counts must also be internally consistent: `partial_retry_pending` above `partial` (or negative) is `payload_counts_inconsistent`. The audit calls no sender, so there is no sender to authorize; fixture is never live and ack is never fixed, at critical severity, exactly as before.

## Completeness

Ack/nack/partial/retry/dead-letter completeness is re-derived per delivery, grouped by delivery id. A delivery whose last receipt is planned is `planned_without_attempt`; attempted with no outcome is `attempted_without_outcome`; both count as partial deliveries and are never rounded up to done. A failed (nack) delivery with a future retry time is `failed_retry_pending_named` at info severity, and once the as-of instant reaches the sealed retry time with no later attempt it becomes `retry_overdue_unattempted`. A dead-letter delivery is `dead_letter_unresolved`: terminal for the seam, still unresolved for the operator, and named rather than hidden. Suppressed deliveries must show their cause in the earlier chain: duplicate suppression requires an earlier acked receipt with the same dedupe key, cooldown suppression requires an earlier non-suppressed receipt inside the sealed cooldown; a suppression without its cause is `disposition_cause_missing`, and a suppressed receipt carrying an unknown disposition is `disposition_unknown`. Counts name receipts, deliveries, planned/attempted/acked/partial/nack-failed/dead-letter/suppressed, duplicate and cooldown suppressions, retry pending and overdue, partial deliveries, fixture and live receipts, and proof-level totals, so partial progress is visible as partial.

## Dedupe and cooldown

Dedupe is audited, not assumed. A second acked receipt for an already-acked dedupe key is `duplicate_acked_delivery` at critical severity: the seam suppresses duplicates, so a second ack means the chain was forged, replayed or built by something else. A fresh planned receipt for the same dedupe key inside the sealed cooldown is `cooldown_violation`, also critical. Fixture and live dedupe keys are distinct by construction (mode is inside the key), so a fixture ack never suppresses or satisfies a live delivery, and the audit preserves that separation. Recipients are audited only as hashes and masks; raw recipient refs are never needed, never accepted and never echoed.

## Critical findings

Fixture-as-live and ack-as-fixed are critical closed findings. A fixture receipt claiming live, a live receipt claiming fixture, or a receipt with an unknown mode is `fixture_as_live`: fixture is never live. Any receipt whose `ack_means_fixed` is not exactly false, or an acked receipt that drops the underlying watch outcome, is `ack_as_fixed`: an ack is a sender claim recorded as a claim, never proof the underlying audit findings are fixed, and never proof of far-side receipt beyond the proof level the receipt actually carries. Hash mismatches (spec, receipt, payload, dedupe, chain linkage), watch-payload mismatch, proof regression and received-without-ack are likewise critical. Verdicts are closed: `invalid` when any critical finding stands, `attention` when only major findings stand, `clean` otherwise; info findings (empty chain, retry pending, partial retry pending) are named without dirtying the verdict. A clean audit proves only that the receipts are internally consistent under unkeyed sha256 -- consistency, not authenticity, not far-side receipt, and never that the underlying outcome is fixed.

## Refusals, caps and secrets

The audit refuses by name, minting no audit receipt, only where auditing itself would be dishonest: secret-shaped input anywhere in the spec, chain, watch receipt or supplied audit receipt (`secret_like_input_refused`, with the offending key or value never echoed into a finding, digest, receipt or error), a non-list chain, an over-cap chain (`chain_too_large_refused_not_truncated`; caps refuse named, never clamp or truncate), or an invalid as-of clock. Everything else -- a tampered spec, a broken hash, an unknown field, an incomplete delivery -- is a finding, because naming the break is the audit's job. Unknown receipt fields are `unknown_field_present` and missing fields `missing_field_present`, without echoing field names into the receipt. Strict authorize and injected-sender rules belong to the delivery seam and are unchanged; this audit has no sender parameter at all, so there is nothing to authorize and nothing that could send.

## Verify and CLI

`verify_delivery_audit` re-runs the audit over the same spec, chain and watch receipt at the audit receipt's sealed as-of instant (or a supplied now) and requires field-for-field equality with the supplied audit receipt, on top of closed shape, honesty and seal checks. A resealed but different verdict is `audit_rederive_mismatch`, not a pass; unkeyed sha256 remains consistency, not authenticity, so verify proves the audit matches these receipts, not that the receipts came from a trusted source. Import is strict JSON with duplicate-key refusal; export is canonical JSON or None. The CLI is verify-only: `--spec-json`, `--chain-json`, optional `--watch-receipt-json`, `--audit-json`, `--now` and `--json`. There is no `--plan`, `--make-spec`, `--send`, `--apply`, `--write` or `--out` flag; planning and attempting stay in PR #348's seam under strict authorize with a caller-injected sender, and auditing a delivery never re-sends it. Exit code is 0 only for a valid clean audit or a verified valid audit receipt, 2 otherwise, with findings and blockers named in closed vocabulary.

## Census, counts and merge condition

Census 1187 unchanged, ceiling None, baseline 16/171; this module registers no tool and the registry census file is untouched. Doc counts in README and SUITE_RUNTIME are delta-derived from the exact added non-blank non-comment lines and labelled CI-unproven until exact-head measurement lands; recount is owed at merge. Recount is delta-derived and CI-unproven: +814 nomorals lines, +504 test lines, +20 test functions (totals 2,876,422 -> 2,877,740; nomorals 1,931,845 -> 1,932,659; tests 61,336 -> 61,356; files 7,205 -> 7,207).

## Closed finding vocabulary

Every finding code the audit can emit, with its severity. Codes outside this list cannot appear in an audit receipt; the test suite asserts closure. Critical codes make the verdict `invalid`, major codes make it `attention`, and the three info codes (`chain_empty_named`, `failed_retry_pending_named`, `partial_retry_pending_named`) are named without dirtying a clean verdict.

- `spec_invalid` -- major.
- `spec_hash_mismatch` -- critical.
- `chain_empty_named` -- info.
- `receipt_entry_not_object` -- major.
- `unknown_field_present` -- major.
- `missing_field_present` -- major.
- `receipt_hash_mismatch` -- critical.
- `payload_hash_mismatch` -- critical.
- `payload_invalid` -- major.
- `watch_payload_mismatch` -- critical.
- `watch_receipt_invalid` -- major.
- `dedupe_key_mismatch` -- critical.
- `recipient_mask_mismatch` -- major.
- `recipient_not_allowlisted` -- major.
- `channel_not_allowlisted` -- major.
- `chain_sequence_broken` -- major.
- `chain_link_mismatch` -- critical.
- `chain_spec_mismatch` -- major.
- `clock_regression` -- major.
- `state_unknown` -- major.
- `transition_invalid` -- major.
- `disposition_unknown` -- major.
- `disposition_cause_missing` -- major.
- `proof_regression` -- critical.
- `received_without_ack` -- critical.
- `acked_without_ack_ref` -- critical.
- `partial_retry_pending_named` -- info.
- `partial_retry_overdue_unattempted` -- major.
- `partial_dead_letter_unresolved` -- major.
- `below_threshold_movement_missing` -- major.
- `recipient_breach_flag_mismatch` -- major.
- `payload_counts_inconsistent` -- major.
- `fixture_as_live` -- critical.
- `ack_as_fixed` -- critical.
- `honesty_mismatch` -- major.
- `attempt_invalid` -- major.
- `retry_time_mismatch` -- major.
- `retry_overdue_unattempted` -- major.
- `planned_without_attempt` -- major.
- `attempted_without_outcome` -- major.
- `failed_retry_pending_named` -- info.
- `dead_letter_unresolved` -- major.
- `duplicate_acked_delivery` -- critical.
- `cooldown_violation` -- critical.
- `audit_receipt_hash_mismatch` -- critical.
- `audit_receipt_binding_mismatch` -- critical.

Blockers (refusals that mint no audit receipt) are likewise closed: `secret_like_input_refused`, `chain_not_a_list`, `chain_too_large_refused_not_truncated`, `now_invalid`, the `audit_*` shape/seal/rederive blockers, and the strict-import blockers. A blocker never carries the offending value, field content or secret-shaped text; it names the refusal and nothing else. That discipline is what lets an operator paste an audit receipt or a refusal into an incident thread without leaking a credential, a raw recipient or a payload the closed digest never contained.
