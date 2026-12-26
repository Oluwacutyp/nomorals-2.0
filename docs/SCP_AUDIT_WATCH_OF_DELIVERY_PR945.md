# SCP audit-watch of delivery over PR #945

## Purpose

PR #945 (head 8e911b484cf8a275aa8b8d928f2673e6116dc805, branch anu/scp-delivery-of-audit-watch-pr933) is the sealed-spec delivery-of-audit-watch over PR #933 audit-watch receipts. It deliberately deferred audit of its own delivery. This successor, stacked unmerged on that exact head, is the next alternating layer: a sealed audit spec, a read-only audit recounting PR #945 delivery receipts through the PR #945 predecessor verify, a watch diffing sealed previous/current audit snapshots, and delivery of the watch summary through an injected sender only. Audit of this watch delivery is owed next. Ack, watch, audit and delivery are never a fix, and no state in this layer clears a finding named below it.

## Honesty invariants

external_send_claimed=false, fixed_claimed=false and gating_authorized=false in spec, audit, watch, delivery receipt, result, render and CLI JSON, always. No built-in sender, socket or external send exists in this module; a sent or acked state means only that an injected sender reported that outcome for this watch hash. Fixture mode is never live: a fixture attempt never calls the sender and never mints live proof. Partial is never acked. A rung-down or forged-claim event named in a PR #945 delivery receipt payload is never cleared by an ack. Dirty, rung-down and dead-letter state is named, never gated and never rounded quiet. Unkeyed sha256 is consistency, not authenticity, and the honesty block says so in every sealed body.

## Sealed audit spec

make_audit_spec seals audit_id, mode (live or fixture), channels, recipient_refs, max_attempts, cooldown_seconds and zero thresholds for critical, high, medium and low findings. Caps refuse named and never clamp: max_attempts beyond the cap, a negative or oversized cooldown, an unknown mode, a channel outside the allowlist, or a malformed recipient reference each return a named blocker from the closed blocker set instead of a silently adjusted spec. verify_audit_spec re-derives the field set, kind, hash, honesty block and thresholds; any drift refuses. Recipient references are masked to an eight-character prefix plus an ellipsis in delivery receipts, and the full reference never appears in renders.

## Audit recount

audit_delivery is read-only. It verifies the audit spec, verifies the PR #945 delivery spec through the predecessor verify_delivery_spec, bounds the chain length, and recounts receipts by state: receipts, planned, attempted, acked, partial, nack_failed, dead_letter and suppressed, plus sent_receipts and plan_only_receipts groupings. Totals are present-or-null and never zero-filled: a state with no receipts counts as null, not zero, so absence of evidence is never dressed as evidence of absence. Claimed totals supplied by a caller are checked against the recount; a zero claimed where the recount is null is a zero_filled_total finding, a differing number is totals_recount_mismatch, and a malformed claim is claimed_totals_invalid.

## Closed findings

Findings are a closed set with sealed severities: empty_delivery_chain, delivery_chain_invalid, duplicate_acked_delivery, totals_recount_mismatch, zero_filled_total, claimed_totals_invalid, dead_letter_present, sender_rung_down_present, partial_present, suppressed_present, rung_down_watch_present, recipient_breach_named, fixture_as_live, ack_claimed_fixed_named, forged_claim_named and fixture_mode_named. The audit reads the PR #945 payload summary inside each delivery receipt - outcome, rung_down flag, closed events and the fixture/ack/forged named flags - without inlining receipts into the audit. Delivery receipts are hashed into delivery_chain_sha256, never carried. Severity counts are present-or-null like totals. The verdict is dirty when any severity count exceeds its sealed zero threshold, and dirty is advisory, never gated.

## Verify audit

verify_audit re-derives the entire audit from spec, delivery spec, receipts and claimed totals at the sealed created_at, and compares the rebuilt receipt byte-for-byte with the presented one. A rehashed forgery - a tampered snapshot or verdict resealed with a correct hash - therefore still refuses with audit_rederive_mismatch, because the hash proves only internal consistency while re-derivation proves the recount. Field-set, kind, hash and honesty mismatches refuse with their own named blockers before re-derivation is attempted.

## Watch

watch_audit diffs sealed previous and current audit snapshots. Events are a closed set: baseline, no_change, new_finding, finding_resolved, finding_growth, critical_present, recovered, rung_down, fixture_as_live, ack_counted_as_fixed and forged_claim_present, each with a sealed severity and alert flag. A missing current audit is a rung-down watch: named, outcome rung_down, never rounded quiet and never treated as no_change. The watch receipt carries the current snapshot and the carried previous snapshot summary-only; verify_watch re-derives events from those snapshots, so a forged no_change resealed with a correct hash refuses with watch_events_mismatch. Outcome is alert when any event alerts, otherwise quiet, and quiet never means fixed.

## Watch delivery

plan_watch_delivery and attempt_watch_delivery deliver the watch summary, hashed, never inlined. Planning is plan-only and names sender_not_injected_named. Attempting calls an injected sender only when authorized is strictly the boolean True: no sender, a non-callable sender, a non-True authorize value (including 1 or a truthy string), or fixture mode all stay plan-only, named, and the sender is never called. The sender receives only the watch receipt hash, outcome, event names, payload hash, channel, masked recipient and attempt number. Its result is hashed, never inlined. Acked requires an ack reference and carries cause ack_is_not_fixed; partial stays partial with received proof, never acked proof; retry is bounded by the sealed max_attempts cap into dead_letter; duplicate delivery of the same key and cooldown-window repeats are suppressed named, never silently dropped.

## Chain verify

verify_watch_delivery_chain re-derives every delivery key and payload hash from spec, watch hash, channel and recipient, checks sequence and previous-receipt linkage, field sets, honesty, allowlists, masking, state transitions and proof ordering (encoded below handed_off below received below acked), refuses duplicate acked delivery of one key, refuses fixture chains claiming sent states, and refuses forged honesty even when resealed. Proof regression and invalid transitions are named blockers, not warnings.

## Secret handling

Secret-shaped input - api keys, tokens, passwords, bearer material, private-key blocks and similar patterns - refuses named with secret_like_input_refused and is never echoed into receipts, results, renders or CLI output. A sender that raises, returns a malformed result, or returns secret-shaped material produces a sender_rung_down disposition with the cause named; the exception text and result body never enter the receipt, only a hash of a well-formed result does.

## CLI

The CLI is audit/watch/plan/verify only. There is no --send, --apply or --write flag, and passing one is an argparse error. --spec-json with --delivery-spec-json and --chain-json audits; --current-audit-json with optional --previous-audit-json watches; --plan-watch-json with --channel and --recipient-ref plans watch delivery; --verify-audit-json, --verify-watch-json and --verify-delivery-json verify. The sender is never injected by the CLI, and every JSON emission names sender_not_injected_named=true alongside the honesty flags and render line.

## Import and export

import_audit_spec accepts a dict or strict JSON text, refusing duplicate JSON keys, non-object payloads and non-JSON input with named blockers, then verifies the spec seal. export_receipt_json serializes a receipt summary-only and refuses secret-shaped bodies by returning None rather than emitting them.

## Census and ceilings

Census 1187 unchanged: this module registers no tool and the registry census comment records the layer without writing the census. The delegated ceiling stays None; the exact pin is still owed from a CI artifact and is never blind-pinned or raised by this change. Baseline 16/171 unchanged, ceilings never raised, and the measurement delegated entry for this layer names the owed exact-head artifact while the ceiling is None. Test-function recount is delta-derived and CI-unproven until the exact-head measurement artifact lands; queued is not green.

## Carry-forward honesty

PR #728's +26 tests stand at 24/26 with failures test_verify_rehashed_forgery_refuses and test_cli_plan_verify_only_no_send named, not claimed fixed. This layer touches no PR #728 file. Its own forgery and CLI tests assert the non-no-op shapes: a rehashed forgery refuses on re-derivation, and CLI JSON names sender_not_injected_named=true with no send flag accepted.

## Stack discipline

This change is a single commit stacked unmerged on PR #945 at 8e911b484cf8a275aa8b8d928f2673e6116dc805. It does not merge, close or cancel anything. Rebase and recount are owed after the stack below lands, Striker Breaker and Merlin seam exact-head clear are owed on the final head, and the exact-head measurement dispatch is evidence to read, not a green claim while queued. The next layer owed is delivery of this audit-watch, continuing the alternation without ever treating ack, watch, audit or delivery as a fix.

## Kinds and fields

Spec kind scp_audit_watch_of_delivery_pr945_spec, audit kind scp_audit_watch_of_delivery_pr945_audit, watch kind scp_audit_watch_of_delivery_pr945_watch and delivery kind scp_audit_watch_of_delivery_pr945_delivery, all version 1 with exact field sets. Unknown or missing fields refuse by name. Every sealed body carries the honesty block verbatim, so a body claiming external send, fixed state or gating authorization cannot verify, however correctly it is hashed.

## Reading the evidence

A reviewer reading this layer should check four things in order. First, the base: the branch stacks on PR #945 at the exact head named above, with no duplicate successor open on that base. Second, the recount: totals and severity counts are present-or-null, claimed zero where the recount is null is a finding, and the audit verdict follows sealed zero thresholds without gating anything. Third, the forgery shapes: rehashed audit, watch and delivery forgeries refuse on re-derivation, not merely on hash mismatch. Fourth, the honesty surface: every emitted body and CLI payload carries external_send_claimed=false, fixed_claimed=false, gating_authorized=false and sender_not_injected_named where the CLI is concerned. Measurement evidence is read from the exact-head artifact when it lands; a queued run is recorded as queued, never reported as green, and the delegated ceiling remains None until that artifact supplies the exact pin.


Successor note (stacked on PR #945): this audit layer audits the PR #945 delivery receipts only; delivery of this audit-watch is owed next, and ack/watch/audit/delivery is never fixed. Recount delta-derived CI-unproven (+24 tests 62,173->62,197); census 1187 unchanged, delegated ceiling None (never blind-pinned or raised), baseline 16/171 unchanged. Fixture is never live, receipt-only injected sender, unkeyed sha256 is consistency not authenticity, secret refusal no echo, caps refuse named never clamp, totals present-or-null never zero-filled.
