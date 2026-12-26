# Gallery delivery audit-watch delivery audit-watch delivery audit

Stacked successor on PR #244
(`fd9bae4fce427672b8b798f8127be52ad7ce3b12`, itself stacked on
PR #235; the canonical PR #162 -> #174 -> #179 chain and PR
#159 are untouched). This slice adds the read-only audit of
the delivery-audit-watch delivery report, plus its verify,
inside the existing `world_render` organ. The registry census
is unchanged (1188 tools / 83 departments, delta-derived and
CI-unproven until exact-head measurement lands): no new tool
is registered, only actions inside `world_render`.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` | pure read | nothing |
| `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` | pure read | nothing |

The audit consumes the delivery report as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_report`
(format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`)
and emits a hash-bound audit receipt in format
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1`.
Verify consumes that receipt as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt`
and recomputes it, re-auditing when the report rides along.
The watch receipt
(`gallery_delivery_audit_watch_delivery_audit_watch_receipt`)
and the sealed channel policy (`gallery_watch_delivery_policy`)
may ride along with either action so the expected envelope
set can be re-derived exactly. A missing or wrong-format
report or audit receipt is a named refusal; the audit invents
no report, sends nothing, appends nothing, and publishes
nothing. Deployed and published are always false.

## Hash-chain recomputation

Every receipt in the report chain is recomputed: sequence,
previous-receipt hash link, status vocabulary, envelope hash
shape, the receipt hash itself, proof-level consistency
(encoded is not handed_off, handed_off is not received,
received is not acked, and only an acked receipt carries ack
proof), the live flag (live only for an acked, live-labelled,
non-fixture receipt; fixture is never live), and the
deployed/published/ack claims on each receipt. A broken
chain is a critical `receipt_chain_broken` finding, never
exempted: a forged prior chain cannot be laundered into a
clean audit, and tampered delivery history is named rather
than trusted. The chain head, the report hash, and the
sealed policy spec hash are each recomputed and compared;
mismatches are named findings (`chain_head_mismatch`,
`report_hash_mismatch`, `policy_spec_seal_mismatch`), never
rounded to valid. The hashes are unkeyed sha256: consistency
and tamper-evidence against an anchored head, not
authenticity, and the audit mints no authority.

## Expected envelopes re-derived

When the watch receipt and policy ride along, the watch
receipt is hash-verified first — format, watch hash, sealed
spec, snapshot consistency, event re-derivation, and the
deployed/published/ack claims — so the classification the
envelopes were built from is re-derived, not trusted. The
expected envelopes are then re-derived from that verified
classification plus the sealed policy spec (channel
allowlist, masked/hashed targets, per-channel and global
minimum severity, fixture flag) and compared hash-for-hash
with the envelopes in the report. Envelopes that do not
re-derive, a watch hash that does not match the report, or
re-derive inputs that refuse (a tampered watch receipt, an
out-of-contract policy) are named findings
(`envelopes_do_not_rederive`, `watch_hash_mismatch`,
`rederive_inputs_refused`); the audit never encodes or
excuses envelopes from unverified watch state. Each envelope
in the report is also checked on its own: envelope and
rendered hashes recompute, the channel is on the allowlist,
the target is masked (a raw target in the report is a
critical `raw_target_in_report`), and the
deployed/published/ack claims hold.

## Ack/nack/partial/dead-letter completeness

Completeness is per envelope: every envelope must carry a
planned receipt, a final receipt whose hash matches its
outcome, and exactly one outcome in the closed status
vocabulary. Missing planned or final receipts, outcomes
without envelopes, and receipts without envelopes are named
findings. Outcome counts, live acks, fixture acks, the
partial-delivery flag, and the envelopes total are recomputed
from the outcomes and compared with the report's claims;
partial delivery is named as its own finding, and a report
that delivered less than everything without being partial or
encode-only is `incomplete_delivery`. Encode-only and
authorize consistency are audited: an encode-only or
unauthorized report attempted nothing, attempted receipts
under an encode-only or unauthorized claim are findings, and
the `sender_called` claim must match whether any attempt
receipt exists. Retry bounds are re-derived from the sealed
policy summary: attempts beyond `max_attempts` are
`retry_bound_exceeded`, exhausted failed/nacked envelopes
without a dead-letter receipt are `dead_letter_missing`,
suppressed receipts without a reason are named, and proof
levels must be internally consistent on every receipt.

## Dedupe and cooldown, forged-exempt

Dedupe is audited across the whole chain, prior receipts
included: an envelope acked more than once is a critical
`duplicate_acked_delivery`, because a delivered envelope must
never be re-sent. Cooldown is audited from the attempt
timestamps: a new attempt inside the sealed cooldown window
after a prior attempt on the same cooldown key (for a
different envelope) is a `cooldown_violation`. Neither check
exempts forged history: if the chain does not recompute, the
audit names the break critically instead of deduping or
cooling down against tampered state, and a prior-receipts
count that cannot be reconciled with the chain is named
rather than silently rebased.

## Critical semantics and closed vocabulary

Fixture-as-live, ack-counted-as-fixed, forged deployed,
forged published, forged publish status, forged
external-send, live-delivery, scheduler, and persistence
claims, raw targets, secret-or-path evidence, broken chains,
and duplicate acked deliveries are critical findings. The
findings vocabulary is closed: every finding carries a code
from the sealed findings map with its mapped severity, the
envelope hash and channel where they are well-formed, and
nothing else. Secret-shaped or filesystem-path evidence in
the report is a `secret_or_path_present` finding by code
only; the secret value and any raw target are never echoed
in the audit receipt, the digest, or a refusal. Severity
counts and the clean flag are derived from the findings, and
verify refuses an audit receipt whose findings leave the
vocabulary, whose severities were forged, whose counts or
clean claim disagree, or whose claims forge deployed,
published, external-send, live-delivery, scheduler,
persistence, publish-status, or ack-as-fixed authority.

## Verify re-derives

Verify recomputes the audit receipt hash, the claim fields,
the findings vocabulary and severities, the severity counts,
and the clean claim. When the report rides along it re-audits
the report from scratch — with the watch receipt and policy
when they ride along too — and refuses if the re-audit
refuses or its findings or report hash disagree with the
receipt. A secret-shaped audit receipt is refused without
echo. Valid means the receipt recomputes and, where evidence
was supplied, re-derives; it never means deployed, published,
fixed, or live.

## Surfaces

Plain words name the read: "audit gallery delivery audit
watch delivery audit watch delivery" resolves to the audit
and the verify phrasing to verify; neighbouring phrasings
keep their actions (the earlier delivery audit still audits,
the delivery words still encode-only deliver). On the
endpoint the audit and verify are GET pure reads, while the
report and audit-receipt payloads are POST-only and never
ride a query string; delivery itself stays POST-only
encode-only on this surface (GET 405 any casing, plain-word
deliver GET 405). Inapplicable parameters refuse by name
rather than being silently ignored.

## Honesty

Fixture is not live, ack is not fixed, deployed and
published are always false, the audit sends nothing and
publishes nothing, secret/path evidence is refused or named
by code without echo, and unkeyed sha256 is consistency, not
authenticity. A clean audit proves the report recomputes from
the evidence the caller holds; it does not prove a sender
told the truth about the outside world, and deployment still
requires a host receipt this organ cannot issue. Recount
delta-derived (+10 tests, +1,006 Python lines), exact-head
measurement owed, CI-unproven; census unchanged 1188/83.

## Parameters

| Parameter | Surface | Meaning |
|---|---|---|
| `gallery_delivery_audit_watch_delivery_audit_watch_delivery_report` | POST-only | the delivery report to audit (object or its JSON) |
| `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt` | POST-only | the audit receipt verify recomputes |
| `gallery_delivery_audit_watch_delivery_audit_watch_receipt` | POST-only | hash-verified watch receipt for envelope re-derivation |
| `gallery_watch_delivery_policy` | POST-only | sealed channel policy for envelope re-derivation |

Inapplicable parameters refuse by name: the report applies
only to delivery verify, this audit, and this audit verify;
the audit receipt applies only to audit verify; the watch
receipt and policy apply only where they can re-derive
something. Nothing is silently ignored, because an ignored
parameter would let a caller believe evidence was checked
when it was not.

## Findings vocabulary (closed)

Critical: `fixture_as_live`, `deployed_claim_forged`,
`published_claim_forged`, `publish_status_claim_forged`,
`ack_counted_as_fixed`, `raw_target_in_report`,
`secret_or_path_present`, `receipt_chain_broken`,
`duplicate_acked_delivery`, `external_send_claim_forged`,
`live_delivery_claim_forged`, `scheduler_claim_forged`,
`persistence_claim_forged`. High: `report_hash_mismatch`,
`chain_head_mismatch`, `envelope_hash_mismatch`,
`channel_outside_allowlist`, `envelopes_do_not_rederive`,
`watch_hash_mismatch`, `rederive_inputs_refused`,
`missing_planned_receipt`, `missing_final_receipt`,
`outcome_without_envelope`, `receipt_without_envelope`,
`outcome_counts_mismatch`, `live_acks_mismatch`,
`fixture_acks_mismatch`, `partial_delivery_mismatch`,
`proof_level_inconsistent`, `retry_bound_exceeded`,
`dead_letter_missing`, `encode_only_mismatch`,
`authorize_claim_mismatch`, `masked_target_missing`,
`policy_spec_seal_mismatch`, `sender_called_mismatch`.
Medium: `cooldown_violation`, `partial_delivery`,
`incomplete_delivery`, `suppressed_without_reason`,
`envelopes_total_mismatch`. A finding outside this
vocabulary, or with a severity other than the mapped one,
makes the audit receipt itself invalid under verify.

## Failure modes this slice refuses

- A report whose chain, hashes, counts, partial flag, or
  policy seal do not recompute: named findings, never a
  clean audit.
- Envelopes that do not re-derive from the sealed spec and
  the hash-verified watch classification, or a tampered
  watch receipt offered as re-derive evidence: named, never
  excused.
- Fixture counted as live, ack counted as fixed, or forged
  deployed/published/external/live/scheduler/persistence
  claims anywhere in the report or audit receipt: critical.
- Secret-shaped or path-shaped evidence, or a raw target in
  the report: named by code, never echoed.
- Duplicate acked delivery or a cooldown violation hidden in
  prior receipts: audited across the whole chain, forged
  history never exempted.
- An audit receipt whose findings, severities, counts, or
  clean claim were forged after issuance: verify recomputes
  and re-audits, and refuses.
