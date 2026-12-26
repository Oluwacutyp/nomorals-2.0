# Transit delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Stacked on PR #349 (`anu/transit-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery` @ 48af3a9ef7c73087f4532dc5cfa27c9aa1028c00, itself stacked on PR #328). New action `transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` on route_place_chem, actions 45->46, capability MEM_READ, endpoint GET pure-read, delivery POST-only preserved. Census 1188 unchanged. Recount delta-derived, CI-unproven: +1,156 nomorals lines, +229 test lines, +8 test functions (totals 2,900,361 -> 2,901,746; nomorals 1,948,294 -> 1,949,450; tests 61,255 -> 61,263).

## Encode-only naming

New in this successor, auditing what PR #349 added: the delivery result's `encode_only_without_injected_sender_named` flag is the exact sender-not-injected claim -- the endpoint/CLI surface cannot inject a sender, so proof stays `encoded` and no external send is claimed. The audit re-derives that agreement: a result that flips the encode-only flag without flipping `sender_not_injected_named` (or the reverse) is the closed finding `encode_only_flag_mismatch`, so an encode-only handoff cannot be laundered into a claimed send by resealing -- unkeyed sha256 is consistency, not authenticity, and the audit checks the naming, not just the seal. Proof `encoded != handed_off != received != acked` is re-derived per channel row; fixture is never live, ack is never fixed, and a clean verdict proves only internal consistency of caller-owned receipts, not far-side receipt.

## Sender-not-injected, rung-down, below-threshold movement

New in this successor, auditing what PR #349 added: every delivery receipt's `below_threshold_movement_named` naming (verdict-transition, chain-head-changed, receipt-count-delta from the PR #328 watch poll) is audited for presence -- a receipt that drops it is the closed finding `below_threshold_movement_missing`, and receipts carrying it are counted, so movement under a sealed threshold cannot be silently dropped between watch and delivery. `rung_down_named` must be a strict bool consistent with the delivered event names (`rung_down_flag_mismatch`), and the result's `sender_not_injected_named` must be the exact negation of `sender_injected_named` (`sender_not_injected_flag_mismatch`), with both counted in completeness. The audit itself calls no sender: MEM_READ, GET pure-read, receipt-only; fixture is never live, ack is never fixed, proof `encoded != handed_off != received != acked` is re-derived per channel row, and a clean verdict proves only internal consistency under unkeyed sha256 -- consistency, not authenticity, not far-side receipt.

## Semantics

PR #349 is the delivery seam for the PR #328 audit-watch receipt: hash-verified events encoded per allowlisted channel (telegram/whatsapp/http/file), handed only under strict boolean authorization to a caller-injected sender, endpoint encode-only, masked targets, dedupe/cooldown via caller-owned prior_delivery, bounded retry via injected clock, partial/dead-letter named, proof encoded != handed_off != received != acked, fixture labelled never live, ack never means fixed. This successor is the read-only delivery audit + verify that seam deferred, in the exact shape the earlier delivery audits established for their seams. It registers no new tool, writes no census, raises no ceiling, calls no sender, opens no socket, persists nothing and schedules nothing. The caller keeps the delivery receipts, the optional prior_delivery anchor, the optional audit-watch result and the audit receipt; the organ stores none of them.

Inputs are `delivery_receipts` (one delivery result/receipt or a list, object or JSON), optional `prior_delivery` chain anchor, optional `audit_watch_result` for cross-binding, optional `delivery_audit_receipt` to verify, `audit_cooldown_s` and `audit_as_of_epoch`. Caps refuse named, never clamp or truncate: more than the receipt cap is refused, an over-cap cooldown is refused, and a missing delivery_receipts with no audit receipt to verify is refused by name. Secret-shaped payloads anywhere in the inputs refuse before any finding is minted, with paths only and never values in findings, digest or receipt, so an audit can be pasted into an incident thread without leaking a credential.

## Hash recomputation

Every hash the PR #349 seam issued is recomputed exactly as issued: the delivery receipt hash from the audit-watch receipt hash, event names, channel receipt hashes, suppressed event names and the authorized flag; each channel receipt hash from previous delivery hash, dedupe key, channel, target hash, payload hash, proof level, status and attempt; each dedupe key from the audit-watch receipt hash, deliverable event names, channel and target hash; each payload hash and character count against the per-channel payload caps. Chain linkage is checked receipt to receipt and against the prior_delivery anchor when supplied, with an unanchored chain head named at info severity rather than silently trusted. A prior receipt from another seam is `prior_receipt_kind_mismatch` and does not dedupe this seam; a tampered prior is flagged, never trusted. The optional audit-watch result is cross-bound leniently: its receipt hash is recomputed from spec, previous hash, snapshot and event names, and a delivery binding a different audit-watch receipt than the one supplied is a critical finding, because naming the break is the audit's job rather than refusing to audit.

Event names must come from the PR #328 audit-watch event vocabulary, suppressed events must not overlap deliverable events, channel rows must match the receipt's channel hashes and delivered dedupe keys, and the claimed delivery state (handed-to-sender seam, partial, dead-letter, suppressed, encoded-not-authorized, encoded-no-sender) must equal the state re-derived from the rows. Bare receipts without channel rows are auditable for hash and linkage but named `channel_rows_absent_named`, because ack/nack/retry completeness is unverifiable without rows and the audit never rounds that up to verified.

## Completeness

Ack/nack/partial/retry/dead-letter completeness is re-derived per channel row. Proof levels are the closed encoded/handed_off/received/acked ladder with matching ranks; a handed row must carry a sender status from the closed vocabulary, a strict-bool authorized flag, an injected sender kind, and a masked target with hash only -- a raw target in a row is critical. Nack rows must name their error and carry exactly one disposition: a retry plan (next attempt, bounded delay, not-before from the injected clock, attempt below the sealed maximum) or exhausted/non-retryable dead-letter; a retry plan on an exhausted row, a terminal nack not dead-lettered, and an over-cap payload not dead-lettered are all named. Dead letters are listed unresolved with operator action required, retry-pending rows are listed with their not-before instant, and a retry whose not-before has passed at the as-of instant with no later attempt for the same dedupe key is `retry_overdue_unattempted`. Partial receipts -- some channels handed, some still encoded -- are counted as partial, and a claimed partial flag that disagrees with the rows is a finding. Attempt sequences per dedupe key must not replay or gap, and attempts inside one receipt must agree.

## Dedupe, cooldown and critical claims

Dedupe is audited across the sequence and against prior_delivery: a second handoff of an already-handed dedupe key without a justified redelivery-after-cooldown naming is critical, a handoff of a key the prior chain already delivered is critical, and duplicate/cooldown suppressions without a prior delivered key are named. Cooldown rows must satisfy retry-after equals prior issued plus cooldown, redelivery must show the cooldown actually elapsed, and two handoffs to the same channel and target inside the audit cooldown are a cooldown violation. Fixture-as-live and ack-as-fixed are critical: a fixture sender behind any live/external claim flag, a fixture_as_live event delivered without never-live naming, a built-in sender claim, any external/live/scheduler/persistence claim flag, and `ack_means_fixed_named` not exactly false all make the verdict invalid. An ack proves at most that an injected sender claimed receipt at the named proof level; it never proves the underlying audit findings are fixed, and a fixture sender is never live however it is labelled by a forged receipt.

## Verify, plain words and endpoint parity

Supplying `delivery_audit_receipt` verifies it: the audit receipt hash is recomputed from audited receipt hashes, prior hash, audit-watch receipt hash, audit digest, validity and verdict, and when receipts are also supplied the receipt must bind exactly those receipts and digest; a resealed but different verdict fails binding. Unkeyed sha256 is consistency, not authenticity: even a clean verdict proves only that caller-owned receipts are internally consistent, not that any far side received anything and never that findings are fixed. Plain words route to the same action -- "audit audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts", "verify audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery chain" -- while predecessor audit and delivery phrases keep routing to their own seams, and ask carries delivery_receipts, prior_delivery, audit_watch_result and delivery_audit_receipt alongside. The Devon endpoint is GET pure-read for this action (MEM_READ, no sender parameter exists to inject, nothing to authorize), with the same parameters as the tool action; POST deliver remains the PR #349 seam's shape, encode-only without an injected sender. Status names the action, its closed finding vocabulary and its MEM_READ pure-read nature; sources names its local provenance; the register description, plain-word list, action list, capability map, graph output and parameter list all carry the new action.

## Census, counts and merge condition

Census 1188 unchanged (same tool, one new MEM_READ action); no new hosts, keys or tools, and the allowlist is untouched. Doc counts in README and SUITE_RUNTIME are delta-derived from the exact added non-blank non-comment lines and labelled CI-unproven until exact-head measurement lands; recount is owed at merge and ceilings are never raised. README, SUITE_RUNTIME and ARCHITECTURE are each asserted over 10KB before push, and this document is asserted over 10KB by the new tests. Merge condition: the PR #349 stack lands, rebase and recount on the then-current base, exact-head measurement green (or recorded pre-existing exceptions) on the exact final head, and Striker Breaker plus Merlin seam clear on that exact head. Queued measurement is not green, a clean audit is not a fix, and no merge, delete, close or cancel is requested by this slice.

## Closed finding vocabulary

Every finding code this audit can emit, with severity. Critical codes make the verdict `invalid`, major codes make it `attention`, info codes are named without dirtying a clean verdict. Codes outside this list cannot appear in an audit receipt.


- `receipt_entry_not_object` -- major.
- `delivery_receipt_hash_missing` -- major.
- `delivery_receipt_hash_mismatch` -- critical.
- `receipt_kind_mismatch` -- major.
- `receipt_version_unsupported` -- major.
- `duplicate_receipt_hash` -- major.
- `chain_link_mismatch` -- critical.
- `chain_head_unanchored` -- info.
- `prior_receipt_hash_mismatch` -- critical.
- `prior_receipt_kind_mismatch` -- critical.
- `audit_watch_receipt_hash_missing` -- major.
- `audit_watch_receipt_mismatch` -- critical.
- `audit_watch_receipt_hash_mismatch` -- critical.
- `event_names_outside_vocab` -- major.
- `event_names_mismatch` -- major.
- `suppressed_overlap_deliverable` -- major.
- `suppressed_not_receipted` -- major.
- `authorized_not_bool` -- major.
- `handoff_without_authorization` -- critical.
- `delivered_dedupe_keys_mismatch` -- major.
- `delivery_state_mismatch` -- major.
- `partial_flag_mismatch` -- major.
- `channel_rows_absent_named` -- info.
- `channel_receipt_count_mismatch` -- major.
- `channel_receipt_hashes_mismatch` -- critical.
- `channel_receipt_hash_mismatch` -- critical.
- `channel_outside_allowlist` -- major.
- `duplicate_channel_row` -- major.
- `proof_level_outside_vocab` -- major.
- `proof_rank_mismatch` -- major.
- `status_proof_mismatch` -- major.
- `sender_status_proof_mismatch` -- major.
- `ack_without_sender_status` -- major.
- `sender_kind_missing_on_handoff` -- major.
- `built_in_sender_claimed` -- critical.
- `nack_without_error_named` -- major.
- `retry_disposition_missing` -- major.
- `retry_plan_invalid` -- major.
- `retry_not_before_mismatch` -- major.
- `retry_attempt_exceeds_max` -- major.
- `attempt_outside_bounds` -- major.
- `attempt_mismatch_within_receipt` -- major.
- `retries_exhausted_with_retry_plan` -- major.
- `dead_letter_named_unresolved` -- major.
- `dead_letter_flag_mismatch` -- major.
- `retry_overdue_unattempted` -- major.
- `attempt_replay` -- major.
- `attempt_sequence_gap` -- major.
- `duplicate_handoff_dedupe_key` -- critical.
- `dedupe_violation_prior_delivery` -- critical.
- `duplicate_suppressed_without_prior` -- major.
- `cooldown_row_mismatch` -- major.
- `redelivery_not_justified` -- major.
- `dedupe_key_mismatch` -- critical.
- `target_hash_missing` -- major.
- `raw_target_present` -- critical.
- `payload_on_suppressed_row` -- major.
- `payload_hash_mismatch` -- major.
- `payload_chars_mismatch` -- major.
- `payload_over_cap` -- major.
- `cooldown_violation` -- major.
- `issued_at_missing` -- major.
- `issued_at_regression` -- major.
- `issued_at_in_future` -- major.
- `external_claim_flag_true` -- critical.
- `fixture_sender_claimed_live` -- critical.
- `fixture_labelling_mismatch` -- major.
- `fixture_as_live_not_named` -- critical.
- `ack_claimed_fixed` -- critical.
- `audit_receipt_hash_mismatch` -- critical.
- `audit_receipt_binding_mismatch` -- critical.
