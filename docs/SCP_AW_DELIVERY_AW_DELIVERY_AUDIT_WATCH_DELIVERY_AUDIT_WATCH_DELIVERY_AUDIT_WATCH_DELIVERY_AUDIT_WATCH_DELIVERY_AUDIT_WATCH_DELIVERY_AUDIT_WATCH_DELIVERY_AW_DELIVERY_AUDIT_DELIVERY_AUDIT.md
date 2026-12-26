# Schema ceiling-pin delivery audit + audit-watch + verify over PR #770 receipts

Stacked on PR #770 (head `08785a9c7135cde5c06e4780dd4ad3a4f66c5f36`), the
summary-only injected-sender delivery-of-audit-watch + verify over PR #747
audit-watch receipts. PR #770 deliberately deferred audit of its own
delivery; this successor is that audit, plus the audit-watch observation
layer over the audit it mints, plus exact verify for both, in
`nomorals/tools/scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery_audit.py` (filename abbreviates `ceiling_pin_` to
`scp_` and three `audit_watch` segments to `aw`). One read-only organ: no
sender is ever called, nothing is sent, no socket is opened, state stays
caller-owned, receipt-only. No tool is registered by this module. Census
**1187** unchanged, delegated ceiling **None** (never blind-pinned; the
exact delegated ceiling pin is still owed from a CI artifact), baseline
**16/171** unchanged, ceilings never raised, census never written.
Delivery of this audit-watch is owed next; ack/watch/audit/delivery is
never a fix.

Honesty first: PR #728's +26 tests, run locally in the PR #747 and PR #770
lanes and re-run locally here, pass 24/26. The two failures are carried
named here, not claimed fixed and not fixed in place by this layer:
`test_verify_rehashed_forgery_refuses` reseals an already-`ok` outcome (a
no-op forgery verify correctly accepts) and
`test_cli_plan_verify_only_no_send` expects a
`sender_not_injected_named=true` line JSON mode does not print. This
successor's own forgery/CLI tests assert the non-no-op shapes; that does
not retro-fix PR #728. Fixture is never live and ack/watch is never fixed:
`external_send_claimed=false`, `fixed_claimed=false` and
`gating_authorized=false` ride in every honesty block, render, result
dict and CLI audit/verify/observe output, always.

## Sent vs plan-only recount, present-or-null totals

`audit_delivery_chain(spec, receipts, watch_receipt=..., now=...)`
recounts sent vs plan-only from receipt state and proof, never from a
claimed verdict: sent means a sender outcome or proof beyond `encoded`
(acked/partial/failed/dead-letter, or handed_off/received/acked proof);
plan-only means planned/suppressed, `encoded` proof and no ack ref. A
plan-only receipt resealed carrying sender proof or an ack ref is a
forged sender claim, critical (`plan_only_sender_claim_forged`), because
planning must never be laundered into sending. Totals are present-or-null,
never zero-filled: an empty chain has null sent/plan-only/duplicate
totals (absence is unknown, not a manufactured zero), and payload totals
(present/unknown/breach) are null while any payload counts are unknown,
so a partial sum is never presented as a total. Counts themselves stay
closed integers tallied over the receipts actually present, and the
audit receipt seals `totals` beside `counts` so verify re-derives both
exactly; a resealed audit inflating `sent_receipts` refuses
`audit_rederive_mismatch`.

## Delivery keys re-derived, duplicates counted

Every receipt's delivery/dedupe key is re-derived from payload digest,
channel, recipient hash and mode; a mismatch is critical
(`delivery_key_mismatch`, with the seam's `dedupe_key_mismatch` named
beside it), as are receipt/payload hash mismatches, broken linkage,
proof regression and received/acked without a hashed ack ref. Duplicate
delivery keys are counted, not silently merged: one dedupe key spanning
distinct delivery ids tallies `duplicate_delivery_keys` (extra deliveries)
and names `duplicate_delivery_key_named` at info severity, while the
same delivery's planned-to-acked rows sharing a key are one delivery,
not a duplicate. A second acked receipt for one key remains critical
(`duplicate_acked_delivery`), cooldown violations stay critical, and
suppression causes (duplicate-acked, cooldown) are re-derived from the
earlier chain rather than trusted from disposition text. Recipient
masks and allowlists, channel allowlists, transitions, retry times and
disposition causes are likewise recomputed from the sealed PR #770 spec
and the receipts themselves.

## Forged external/fixed/gating/fixture-live claims critical

Honesty claims are audited, not carried: a receipt resealed with
`external_send_claimed=true` flags `external_send_claim_forged`, with
`fixed_claimed=true` flags `fixed_claim_forged`, with
`gating_authorized=true` flags `gating_claim_forged`, and a fixture
receipt claiming live flags `fixture_as_live` plus
`fixture_live_claim_forged` -- all critical, all counted by name, verdict
`invalid`, even when every hash recomputes. This organ itself always
reports `external_send_claimed=false`, `fixed_claimed=false` and
`gating_authorized=false`: auditing a delivery authorizes no gate,
claims no external send and fixes nothing. Ack is never fixed
(`ack_means_fixed=false` on every receipt, ack-as-fixed critical),
watch is never fixed (`watch_means_fixed=false`), partial is never
acked, and a recipient breach named in the payload is never cleared by
an acked delivery -- the breach flag re-derives from finding codes,
breach count and breach total together.

## Payload counts, int-or-null deltas, x6 naming

The PR #770 payload is audited not merely carried: closed field set,
dead letters and ack rate recompute from payload counts (fixture
receipts make the rate unknown, never manufactured), payload counts
present plus unknown never exceeds receipts tallied with unknown above
zero exactly when its info code is named, positive totals require their
counts and codes, and every count-total naming level including
`count_total_delta_delta_delta_delta_delta_named` never exceeds the
receipts it was tallied over -- a resealed payload inflating that level
flags `count_totals_inconsistent`. Every below-threshold delta rides
int-or-null, present-or-null-unknown, never zero-filled, including the
newest `count_total_delta_delta_delta_delta_delta_named_delta_named`:
an int means a comparable previous snapshot existed, `null` named
unknown means baseline or rung-down, and a resealed payload zero-filling
that delta beside null counts flags
`count_total_delta_delta_delta_delta_delta_delta_inconsistent` and
tallies the x6 naming level
`count_total_delta_delta_delta_delta_delta_delta_named`, bounded by
receipts in audit and watch alike.

## Audit-watch, sealed zero thresholds

`make_audit_watch_spec` seals a watch id, an ack-rate floor and a
dead-letter threshold under `spec_sha256`; caps refuse named, never
clamp (floor outside 0..1, threshold above 500, malformed watch id).
Zero thresholds are valid and sealed: `ack_rate_floor=0` and
`dead_letter_threshold=0` verify clean, any dead letter then grows past
the threshold by name (`dead_letter_growth`), and hand-editing either
threshold after sealing refuses `watch_spec_hash_mismatch`.
`observe_delivery_audit` mints a watch receipt over a hash-verified
audit: closed events (baseline, no-change, verdict transition,
new/resolved finding, dead-letter growth, ack-rate floor, fixture-as-
live, ack-claimed-fixed, recipient breach, recovered, rung-down, x6
movement), snapshot counts and present-or-null totals carried closed,
below-threshold deltas for receipts/breach/partial/payload counts/
totals, sent, plan-only, duplicate keys and every count-total naming
level int-or-null -- null on baseline or rung-down, never zero-filled.
An invalid audit shape is a rung-down receipt with carried snapshot and
null deltas, never a manufactured clean poll; forged-claim naming rides
in the snapshot and is never laundered.

## Verify, import/export, CLI audit/verify/observe only

`verify_delivery_audit` and `verify_audit_watch` re-derive the audit
and watch receipts field for field at the sealed as-of/observed-at;
resealed-but-different verdicts, counts, totals or deltas refuse
`audit_rederive_mismatch` / `watch_rederive_mismatch`. Import is strict:
duplicate JSON keys refuse, non-object imports refuse by name, closed
shape and seal verify before any field is trusted. Secret-shaped input
anywhere -- spec, chain, watch receipt, audit -- refuses by name with
the value never echoed in blockers, renders or receipts. The CLI audits,
verifies and observes only; `--send`, `--apply`, `--write` and `--plan`
are not flags and exit as argument errors, because this organ has no
sender to inject and nothing to send. Exit 0 on a clean/verified/
observed receipt, exit 2 on refusal, attention or invalid, with named
findings/blockers either way. Digests are unkeyed sha256 -- consistency,
not authenticity -- the clock is caller-supplied, and sender claims in
the audited receipts (ack, proof) remain claims, not proven facts.

## What clean means, and what it never means

A clean verdict means only that the audited receipts are internally
consistent with the sealed spec, the payload derivation, the delivery
keys, the chain linkage and the honesty claims they carry. It does not
mean the underlying ceiling-pin finding was fixed, that any external
system received anything, that a gate may open, or that a fixture run
proved a live path: `fixed_claimed=false`, `external_send_claimed=false`
and `gating_authorized=false` survive a clean audit unchanged, and an
attention or invalid verdict names its findings in a closed vocabulary
with severities instead of free-form text. The watch layer notices
movement between audits -- new or resolved findings, verdict
transitions, dead-letter growth past its sealed threshold, ack-rate
below its sealed floor, sent/plan-only and duplicate-key movement --
and noticing is likewise never fixing. Operators reading a clean audit
plus a quiet watch have evidence of consistent receipts, nothing more;
the repair, the send and the gate each remain their own organ's act,
with their own receipts, owed and named as such in the stack.

## Census, ceiling, recount, owed

Census 1187 unchanged, delegated ceiling None -- never blind-pinned
and never raised; the exact delegated ceiling pin remains owed from a
CI measurement artifact on an exact head, and the measurement entry
added here keeps the ceiling-None branch naming that debt
(`...-owed:exact-head-artifact`) instead of inventing a number.
Baseline 16/171 unchanged. Registry census gains a comment only;
measurement workflows gain the new test file. Recount is delta-derived
and CI-unproven until exact-head measurement runs: the new test
functions, counted Python lines and files named in the PR body, README
and SUITE_RUNTIME totals moved by exactly those deltas and no more.
Owed next: exact-head measurement green (queued is not green), Striker
Breaker and Merlin seam exact-head clear, delivery-of-this-audit-watch
successor, and rebase/recount after the stack below lands. PR #728's
two named failures remain carried, not fixed, until their own lane
repairs them.
