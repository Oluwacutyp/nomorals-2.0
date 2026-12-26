# SCP audit-watch of delivery over PR #839

Audit + audit-watch + watch-delivery over PR #839.

PR #839 (head 03e25c178e654a9aa6cb59f7c32c7b1404b824b8)
is the sealed-spec audit-watch-of-delivery over PR #816
delivery receipts; it deliberately deferred audit of its
own delivery. This successor is that layer: a sealed
audit spec, a read-only audit recounting PR #839
delivery receipts (totals present-or-null, never
zero-filled; closed findings at sealed zero thresholds;
dirty is advisory, never gated), a watch diffing sealed
previous/current audit snapshots (verify re-derives its
events, refusing a forged no_change even when rehashed),
and delivery of the watch summary through an injected
sender only under strict-bool authorize exactly True.
Delivery of this watch's own audit is owed next;
ack/watch/audit/delivery is never a fix.

Honesty, always: external_send_claimed=false,
fixed_claimed=false, gating_authorized=false in spec,
audit, watch, delivery receipt, result, render and CLI.
No built-in sender, socket or external send exists here;
a sent/acked state means only that an injected sender
reported that outcome for this watch hash. Fixture mode
is never live (a fixture attempt never calls the sender
and never mints live proof), partial is never acked, a
recipient breach named in a delivery payload is never
cleared by an ack, and dirty/rung-down/dead-letter state
is named, never gated and never rounded quiet. Receipts
are summary-only: delivery receipts are hashed, never
inlined into an audit; the watch receipt is hashed,
never inlined into its delivery receipt; sender results
are hashed, never inlined. Recipients are masked.
Dedupe/cooldown suppression is named, retry is bounded
by the sealed max_attempts cap into dead_letter, caps
refuse named never clamp, secret-shaped input refuses
named and is never echoed. Unkeyed sha256 is
consistency, not authenticity.

Carry-forward honesty (not fixed here): PR #728's +26
tests stand at 24/26 with failures
test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send named, not claimed
fixed; this layer touches no PR #728 file and its own
forgery/CLI tests assert the non-no-op shapes.

Census 1187 unchanged (no tool registered by this
module), delegated ceiling None (exact pin owed from
CI artifact, never blind-pinned or raised), baseline
16/171 unchanged, ceilings never raised.

CLI audit/watch/plan/verify only (no --send/--apply/
--write): --spec-json with --delivery-spec-json and
--chain-json audits; --current-audit-json with optional
--previous-audit-json watches; --plan-watch-json with
--channel/--recipient-ref plans watch delivery;
--verify-audit-json / --verify-watch-json /
--verify-delivery-json verify. Sender is never injected
by the CLI; JSON names sender_not_injected_named=true.

## Sealed audit spec

make_audit_spec seals audit_id, mode (live/fixture), channel allowlist, recipient_refs as sha256 refs (masked in every receipt), max_attempts capped at 5, cooldown capped at 604800 seconds, and finding thresholds sealed at zero for critical/high/medium/low. Caps refuse named, never clamp; bool is not a count; secret-shaped input refuses named and is never echoed. verify_audit_spec re-derives the spec and refuses unknown/missing fields, honesty or threshold drift, and hash mismatch even when rehashed.

## Audit recount

audit_delivery recounts PR #839 delivery receipts itself through the predecessor verify_delivery_chain, never trusting claimed totals. Totals are present-or-null: an absent state category is null, never 0, and a claimed 0 beside a null is the critical zero_filled_total finding, distinct from totals_recount_mismatch. Claimed totals outside the closed key set or with bool/negative values are claimed_totals_invalid. Delivery receipts are hashed into delivery_chain_sha256 and never inlined; the audit receipt is summary-only.

## Closed findings

Findings are a closed vocabulary with sealed severities: empty_delivery_chain, delivery_chain_invalid, duplicate_acked_delivery, totals_recount_mismatch, zero_filled_total, claimed_totals_invalid, dead_letter_present, sender_rung_down_present, partial_present, suppressed_present, rung_down_watch_present, recipient_breach_named, fixture_as_live, ack_claimed_fixed_named, forged_claim_named, fixture_mode_named. Any finding at zero thresholds makes the verdict dirty; dirty is advisory only and gating_authorized stays false always. A recipient breach is never cleared by an ack.

## Watch

watch_audit diffs sealed previous/current audit snapshots into closed events: baseline, no_change, new_finding, finding_resolved, finding_growth, critical_present, recovered, rung_down, fixture_as_live, ack_counted_as_fixed, forged_claim_present. A missing current audit is a rung-down watch, named with snapshot null, never rounded quiet. verify_watch re-derives events from the sealed snapshots (or from the audits themselves when supplied), so a forged no_change or quiet outcome refuses even when rehashed.

## Watch delivery

plan_watch_delivery is plan-only and names sender_not_injected_named. attempt_watch_delivery calls an injected sender only when authorized is exactly True (strict bool; 1, 'yes', None and False are plan-only named), the sender is callable, and mode is live; fixture mode never calls the sender and never mints live proof. The sender receives only the watch receipt hash, outcome, event names, payload hash, channel, masked recipient and attempt number. Its result is hashed, never inlined; exception, non-dict, unknown status or secret-shaped results are sender_rung_down named with no echo.

## Dedupe cooldown retry dead-letter

The delivery/dedupe key re-derives from spec hash, watch hash, channel and recipient ref; a duplicate planned/acked/attempted key is suppressed named, and a retry inside the sealed cooldown is cooldown_suppressed named. Failed/nacked attempts retry bounded by max_attempts with next_retry_at named, then dead_letter terminal. Partial is never acked, ack requires an ack_ref and carries cause ack_is_not_fixed, proof levels order encoded < handed_off < received < acked, and duplicate acked delivery refuses in chain verification.

## Verify

verify_audit re-derives the whole audit receipt from spec, delivery spec, receipts and claimed totals; verify_watch re-derives watch events; verify_watch_delivery_chain re-derives keys, payload hashes, masked recipients, transitions, proof ordering, fixture honesty and duplicate-acked refusal. Rehashed forgery (flipped totals, forged acked state, honesty drift, forged no_change) refuses in every verifier. Unkeyed sha256 is consistency, not authenticity.

## CLI

The CLI is audit/watch/plan/verify only: no --send, --apply or --write flag exists, the sender is never injected, and every JSON output names sender_not_injected_named=true with external_send_claimed=false, fixed_claimed=false and gating_authorized=false. Import is strict JSON with duplicate-key refusal.

## Honesty and carry-forward

external_send_claimed=false, fixed_claimed=false and gating_authorized=false always, in spec, audit, watch, delivery receipt, result, render and CLI. Ack/watch/audit/delivery is never a fix; fixture is never live; dirty is advisory, never gated. PR #728's +26 tests stand at 24/26 with test_verify_rehashed_forgery_refuses and test_cli_plan_verify_only_no_send named, not claimed fixed; no PR #728 file is touched. Census 1187 unchanged, delegated ceiling None with the exact pin owed from a CI artifact (never blind-pinned, never raised), baseline 16/171 unchanged, ceilings never raised. Audit of this watch delivery is owed next.

## API surface

- `make_audit_spec` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `verify_audit_spec` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `audit_delivery` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `verify_audit` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `watch_audit` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `verify_watch` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `plan_watch_delivery` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `attempt_watch_delivery` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `verify_watch_delivery_chain` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `import_audit_spec` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `export_receipt_json` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `render_result` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `is_known_blocker` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.
- `main` — sealed, summary-only, receipt-only; honesty fields always external_send_claimed=false, fixed_claimed=false, gating_authorized=false; fixture never live; ack/watch/audit never fixed; secret refusal never echoes; verify re-derives and refuses rehashed forgery.

## Closed findings table

| code | severity |
|---|---|
| ack_claimed_fixed_named | critical |
| claimed_totals_invalid | high |
| dead_letter_present | high |
| delivery_chain_invalid | critical |
| duplicate_acked_delivery | critical |
| empty_delivery_chain | high |
| fixture_as_live | critical |
| fixture_mode_named | low |
| forged_claim_named | critical |
| partial_present | medium |
| recipient_breach_named | high |
| rung_down_watch_present | medium |
| sender_rung_down_present | medium |
| suppressed_present | low |
| totals_recount_mismatch | critical |
| zero_filled_total | critical |

## Closed watch events

| event | severity |
|---|---|
| ack_counted_as_fixed | critical |
| baseline | low |
| critical_present | critical |
| finding_growth | high |
| finding_resolved | low |
| fixture_as_live | critical |
| forged_claim_present | critical |
| new_finding | high |
| no_change | low |
| recovered | low |
| rung_down | medium |

## Closed blockers

- `audit_field_set_mismatch`
- `audit_hash_mismatch`
- `audit_honesty_mismatch`
- `audit_id_malformed`
- `audit_missing`
- `audit_not_a_dict`
- `audit_rederive_mismatch`
- `chain_invalid`
- `chain_link_mismatch`
- `chain_sequence_broken`
- `chain_too_large`
- `channel_not_allowlisted`
- `channels_invalid`
- `cooldown_invalid`
- `delivery_key_mismatch`
- `delivery_spec_invalid`
- `duplicate_acked_delivery`
- `fixture_sender_never_called`
- `forged_claim_present`
- `import_duplicate_json_keys`
- `import_not_an_object`
- `import_not_json`
- `max_attempts_invalid`
- `mode_unknown`
- `not_authorized_named`
- `now_invalid`
- `payload_hash_mismatch`
- `proof_regression`
- `receipt_hash_mismatch`
- `recipient_not_allowlisted`
- `recipient_ref_malformed`
- `recipient_refs_invalid`
- `secret_like_input_refused`
- `sender_not_callable`
- `sender_not_injected_named`
- `spec_hash_mismatch`
- `spec_honesty_mismatch`
- `spec_kind_unknown`
- `spec_missing`
- `spec_not_a_dict`
- `spec_thresholds_mismatch`
- `spec_version_unknown`
- `transition_invalid`
- `watch_events_mismatch`
- `watch_field_set_mismatch`
- `watch_hash_mismatch`
- `watch_honesty_mismatch`
- `watch_missing`
- `watch_not_a_dict`

## Honesty record

- `hash`: `unkeyed_sha256_consistency_not_authenticity`
- `authenticity`: `not_proven_without_key_or_trusted_channel`
- `built_in_send`: `False`
- `external_send_claimed`: `False`
- `fixed_claimed`: `False`
- `gating_authorized`: `False`
- `ack_means_fixed`: `False`
- `watch_means_fixed`: `False`
- `audit_means_fixed`: `False`
- `fixture_never_live`: `True`
- `partial_never_acked`: `True`
- `recipient_breach_never_cleared_by_ack`: `True`
- `dirty_advisory_never_gated`: `True`
- `totals_present_or_null_never_zero_filled`: `True`
- `keys_rederived_mismatch_refuses`: `True`
- `summary_only_no_inline_receipts`: `True`
- `sender_result_hashed_never_inlined`: `True`
- `recipient_masked`: `True`

## Successor layer note (PR #839 stack)

This document describes the audit-watch layer stacked
directly on PR #839 head
03e25c178e654a9aa6cb59f7c32c7b1404b824b8. The audit
recounts PR #839 watch-delivery receipts through the
predecessor verify, never inlining them; totals are
present-or-null and a claimed zero beside a null total
is a critical zero_filled_total finding. The watch
re-derives events from sealed snapshots, so a rehashed
forged no_change refuses. Delivery is injected-sender
only under strict-bool authorize exactly True; fixture
is plan-only and never live, ack is never fixed, and
external_send_claimed=false, fixed_claimed=false and
gating_authorized=false hold in every receipt, render
and CLI payload. Census stays 1187, the delegated
ceiling stays None pending an exact-head CI artifact
(never blind-pinned, never raised), and baseline
16/171 is preserved. Audit of this layer's own watch
delivery is owed next; queued measurement is not green.
