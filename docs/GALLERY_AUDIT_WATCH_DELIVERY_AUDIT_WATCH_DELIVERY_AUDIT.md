# Gallery delivery audit watch delivery audit

`world_render` actions
`gallery_audit_watch_delivery_audit_watch_delivery_audit` and
`gallery_audit_watch_delivery_audit_watch_delivery_audit_verify`,
stacked on the gallery delivery audit-watch delivery slice (PR #205,
itself on the PR #183/#197 side chain; the canonical gallery chain
PR #162 -> #174 -> #179 is untouched). This successor audits that
delivery: a read-only chain audit over an audit-watch delivery
report. No new tool is registered, the census is unchanged (1188
tools, 83 needs-brain), and the audit sends nothing, appends nothing,
schedules nothing and publishes nothing: deployed and published are
always false.

## Why this slice exists

The delivery slice encodes hash-verified delivery-audit-watch events
for allowlisted channels and attempts them only through an injected
sender, returning hash-chained planned/attempted/handed_off/received/
acked/nacked/failed/dead_letter/suppressed receipts. A delivery report
is a claim about what happened; somebody has to check the claim
without trusting it. This audit recomputes the report the way the
neighbouring delivery audit recomputes its report, applied to the
audit-watch delivery format: chain hashes, per-envelope completeness,
dedupe, cooldown and retry bounds, proof-level consistency, and the
honesty pins — fixture never live, ack never fixed, deployed and
published never claimed by an organ that cannot deploy or publish.
Distinct action names keep this audit from colliding with the earlier
delivery audit and with the delivery verify, so a caller can never
audit an audit-watch delivery report with the wrong format's rules,
and the chains can merge in either order.

## Inputs: the delivery report, optionally watch and policy

The audit takes the delivery report
(`gallery_delivery_audit_watch_delivery_report`, object or JSON,
optionally wrapped as `delivery_report`, POST-only on the endpoint).
A report whose kind is not the audit-watch delivery format is refused
by name; the audit invents no report. When the delivery-audit-watch
receipt (`gallery_delivery_audit_watch_receipt`) and the delivery
policy (`gallery_watch_delivery_policy`) ride along, envelopes are
re-derived from them and must match the report hash for hash, and the
watch hash must agree; refused re-derive inputs are a finding, not a
silent skip. Secret- or path-shaped evidence anywhere in the report
is a `secret_or_path_present` critical finding by code only: the
value is never echoed into findings, the receipt or the digest, and
no further field is reflected beyond hashes and counts recomputed by
the audit itself.

## What is recomputed

The report hash is recomputed over the report core. The receipt chain
is recomputed receipt by receipt: format, sequence, previous-hash
links, envelope hashes, proof-level consistency (encoded is not
handed_off is not received is not acked), the live flag (live only
for an acked, live-labelled, non-fixture receipt), and the
deployed/published/ack pins. A broken chain is a critical
`receipt_chain_broken` finding, and a chain head that disagrees with
the report is named. Raw receipts are also scanned directly so the
critical semantics — fixture counted as live, forged deployed or
published, ack counted as fixed — are named even when the chain
verifier also refuses the chain.

Envelopes are recomputed: envelope and rendered hashes, channel
allowlist membership, masked targets (a raw `target`/`_target` in the
report is a critical `raw_target_in_report`, a missing mask is named),
and the per-envelope deployed/published/ack pins. Outcomes are
recomputed against the closed status vocabulary: outcome counts,
live and fixture ack counts, partial delivery (some but not all
delivered, named as a medium finding and as a mismatch when the
report claims otherwise) and incomplete delivery. An encode-only
report — no sender injected, or authorize not exactly true — that
nevertheless attempted envelopes is an `encode_only_mismatch`, and an
attempted report without strict authorize is an
`authorize_claim_mismatch`; encode-only suppressed outcomes are the
named encode-only state, not an incomplete-delivery failure.

## Completeness, dedupe, cooldown and retry bounds

Completeness is per envelope over the new receipts (the chain beyond
the caller-owned prior count): every envelope must have a planned
receipt and a final receipt that the outcome points at, every outcome
must belong to a reported envelope, and every new receipt must belong
to one too. Missing planned or final receipts, outcomes or receipts
without envelopes, and envelope/outcome total mismatches are named
findings, never rounded away.

Dedupe is re-derived over the whole chain: an envelope acked twice
anywhere is a critical `duplicate_acked_delivery`. Cooldown is
re-derived from attempted receipts: a fresh envelope attempted for
the same cooldown key inside the policy cooldown window after a prior
attempt is a `cooldown_violation`, while bounded retries of the same
envelope are not. Retry bounds are re-derived from the policy summary
in the report: attempts beyond `max_attempts` are
`retry_bound_exceeded`, exhausted failed/nacked envelopes without a
dead-letter receipt are `dead_letter_missing`, and suppressed
receipts without a reason are named. Proof levels on every new
receipt must agree with their handed_off/received/acked flags.

## Closed findings and critical honesty pins

Findings are a closed vocabulary mapping code to severity, shared
with the neighbouring delivery audit plus encode-only, authorize and
masked-target codes. Critical findings include fixture-as-live,
ack-counted-as-fixed, forged deployed, forged published, forged
publish status, raw target in report, secret or path present, broken
receipt chain, duplicate acked delivery, and forged external-send,
live-delivery, scheduler and persistence claims. A finding code
outside the vocabulary, or with a forged severity, is itself refused
by the verify. The audit receipt pins `ack_is_not_fixed` true,
`deployed` and `published` false, publish status `not_published`, and
every authority claim false, whatever the report claimed: auditing a
forged report never launders its claims into the receipt.

## Audit receipt and verify

The audit returns a hash-bound audit receipt: report and watch
hashes, chain head, envelope/outcome/receipt totals, prior count,
outcome counts, partial flag, whether envelopes were re-derived, the
findings with severity counts, and the clean flag, hashed as
`audit_hash`. The digest is a plain summary naming the finding count
and the deployed/published/ack pins. The hash is unkeyed sha256
consistency, not authenticity: it proves the receipt recomputes, not
that a sender told the truth or that anything was deployed, which
requires a host receipt this organ cannot issue.

`gallery_audit_watch_delivery_audit_watch_delivery_audit_verify`
recomputes the audit receipt: hash, forged deployed/published and
authority claims, ack-as-fixed, closed-vocabulary findings with
severities re-derived, severity counts and the clean flag. When the
report rides along (with watch receipt and policy for re-derivation),
the audit is re-run and its findings and report hash must match the
receipt exactly. A secret- or path-shaped audit receipt is refused
without echo. Verify is a pure read.

## Plain words and endpoint parity

Plain words "audit gallery delivery audit watch delivery" name the
audit and "verify audit gallery delivery audit watch delivery" name
its verify; the audit phrase is checked before the delivery branch
so "deliver gallery delivery audit watch" still names the delivery
(encode-only) and "watch gallery delivery audit" still names the
watch. Plain words never send or publish; the report payload rides
POST-only.

On the endpoint the audit and its verify are pure reads: GET is not a
delivery 405 for the audit action or its plain words, and a GET
without payload refuses by name rather than inventing a report.
Report and audit-receipt payloads are POST-only and never ride a
query string (400 naming POST-only), matching the neighbouring
delivery-audit surface. Deployed and published are always false on
every surface.

## Worked shapes: clean, encode-only, partial and forged

A clean audit is the common case and is deliberately boring: a
delivery report whose envelopes were acked by a live-labelled sender
on a non-fixture policy, with planned, attempted and acked receipts
per envelope, recomputes with no findings, `clean` true, outcome
counts matching the outcomes, live acks matching the acked live
outcomes, and an audit receipt whose verify re-derives it and, with
the report riding along, re-audits to the identical finding list.
Clean means internally consistent, nothing more: the audit cannot
know whether the sender really handed anything to a provider, only
that the report's own chain, envelopes, counts and honesty pins all
recompute and that the envelopes re-derive from the watch receipt
and policy when those ride along.

An encode-only report is also clean when it is honest about being
encode-only. When no sender is injected on the surface, or authorize
is not exactly true, every envelope is planned and then suppressed
with a named reason, the report pins `encode_only` true, and the
audit finds nothing: suppressed encode-only outcomes are the named
state, not an incomplete delivery. The same report with
`encode_only` flipped to false, or with attempted receipts appearing
under an encode-only or unauthorized claim, is named
`encode_only_mismatch` or `authorize_claim_mismatch`, because a
report may not claim it merely encoded while also claiming attempts,
and may not claim attempts it was never authorized to make.

A partial delivery is named, not hidden and not inflated: when one
channel acks and another fails through its bounded attempts into
dead-letter, the audit records the medium `partial_delivery` finding,
recomputes the partial flag from the outcomes, and refuses a report
that claims partial when it is not, or complete when it is partial.
A delivery where nothing delivered and the report was not encode-only
is `incomplete_delivery`. Neither finding is critical: partial and
incomplete are operational facts an operator should see, distinct
from the honesty violations that are critical.

Forged reports are where the closed vocabulary earns its keep.
Flipping `deployed` or `published` to true, claiming an external
send, a live delivery, a scheduler or persistence, counting an ack
as fixed, counting a fixture ack as live, embedding a raw target or
a secret-shaped note, dropping the final receipt, or acking the same
envelope twice each produce their named critical or high finding,
and the audit receipt still pins deployed and published false and
ack-is-not-fixed true. Rehashing a forged report does not help the
forger: the audit recomputes semantics, not just hashes, and the
verify recomputes the audit receipt the same way, refusing invented
finding codes, forged severities, a clean flag that disagrees with
the findings, and severity counts that do not re-derive.

## Recount and census

Recount is delta-derived and CI-unproven: +10 tests, +982 counted
Python lines (+667 in `nomorals/`), exact-head measurement dispatched
and queued is not green. Census 1188/83 unchanged, no new tool. Local
tests: the new class passes 10/10 in a stub-package harness alongside
the neighbouring gallery watch/delivery/audit classes; the full file
result is reported honestly in the packet. Owed: Striker Breaker and
Merlin seam clear on the exact head.
