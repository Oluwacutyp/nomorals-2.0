# Proof alert delivery hardening audit-watch delivery audit

Stacked successor on PR #220 (`156c86c8737441ebdde879c9e645c042bb0bd298`,
itself stacked on PR #204). This slice adds the read-only delivery
audit over the hardening audit-watch delivery report, plus its
verify. Action names are distinct from the parallel
PR #173/#178/#185/#200 delivery-audit chain: nothing here reuses
those actions, formats, or finding vocabularies, and no existing
action changes meaning.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit` | pure read | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_verify` | pure read | nothing |

The audit consumes a `hardening_watch_delivery_report` in format
`proof-alert-delivery-audit-watch-delivery-hardening-audit-watch-delivery/1`
and emits a hash-bound audit receipt in format
`proof-alert-delivery-audit-watch-delivery-hardening-audit-watch-delivery-audit/1`.
Verify consumes that receipt as
`hardening_watch_delivery_audit_receipt` and, when the report also
rides along, re-runs the audit and requires the findings and the
report hash to match exactly. A missing report or receipt is a
named refusal; no report is invented and nothing is trusted
without the evidence the caller holds.

## What the audit recomputes

Hash recomputation comes first and covers every layer the delivery
slice minted: the report receipt hash (plan hash, outcomes, retry
plan, partial flag, chain head), each envelope hash and rendered
hash, the receipt chain (format, sequence, previous-hash linkage,
status vocabulary, proof ordering, live flag), and the chain head
against the last receipt — including the empty-chain case, where
anything but `genesis` is a mismatch. Completeness is per
envelope: every envelope must carry at least one new receipt and a
final receipt whose hash and status match its outcome; outcomes
and new receipts that name an envelope outside the report are
findings, and `prior_receipts` must lie inside the chain.

Dedupe and cooldown are re-derived from the chain itself, not
from the report's claims. An envelope already delivered in the
prior segment must appear as `duplicate_skipped`; any sender
attempt against it is `duplicate_resent`, critical. Cooldown is
checked over attempt receipts sharing a cooldown key: an attempt
for a different envelope inside the sealed `cooldown_s` window is
a violation, while a `suppressed_cooldown` outcome must be backed
by a suppressed envelope with a `cooldown_until` and a reasoned
receipt, otherwise the suppression is unjustified. Retry attempts
must start at 1, increase, stay within the sealed `max_attempts`
bound, and exhausted failed/nacked envelopes must dead-letter.
Policy bounds outside their caps are a finding and the audit
falls back to the hard caps — a wider caller claim is never
honoured, and caps refuse by name rather than clamping.

With the hardening audit-watch receipt and the delivery policy,
the audit also re-derives the envelope set through the same plan
path the delivery slice used and requires the envelope hashes and
the watch receipt hash to match. Supplying only one of the two
inputs is `rederive_inputs_refused`, never a silent skip.

## Critical honesty findings

Three semantics are critical, matching the delivery contract.
Fixture-as-live: a fixture envelope, outcome or receipt marked
live, or a `delivered_live` outcome under a fixture policy.
Ack-as-fixed: `ack_is_not_fixed` not exactly true anywhere it is
stamped, or a forged fixed/external-send/scheduler/persistence/
signed claim. No-change-delivered: a `no_change` event that
produced an envelope, a receipt, or a delivered outcome —
`no_change` is quiet by contract, so any delivery artefact for it
is a contract breach, not a delivery. Raw targets anywhere in the
report and secret-shaped evidence are also critical; both are
reported by code only, with no field of the offending value echoed
into the audit output beyond hashes and counts. Masked targets
must carry the masking marker and must not echo a raw
email-shaped target in the masked field or the rendered payload,
and the renderer must match the per-kind map for the allowlisted
channel kind.

## Closed finding vocabulary

| Code | Severity | Meaning |
|---|---|---|
| `fixture_as_live` | critical | A fixture envelope, outcome or receipt is also marked live, or a delivered_live outcome rides a fixture policy. |
| `ack_counted_as_fixed` | critical | ack_is_not_fixed is not exactly True on the report, an envelope or a receipt. |
| `no_change_delivered` | critical | A no_change event produced an envelope, a receipt, or a delivered outcome; no_change is quiet by contract. |
| `raw_target_in_report` | critical | A raw target_ref rides anywhere in the report; targets stay masked outside the sender envelope. |
| `masked_target_raw_echo` | critical | The masked target or rendered payload still contains a raw email-shaped target. |
| `secret_or_path_present` | critical | Secret-shaped evidence is present; the finding is by code only and the value is never echoed. |
| `forged_authority_claim` | critical | Signed/authenticated/fixed/external-send/scheduler/persistence claims, or an authority string not starting with none:. |
| `receipt_chain_broken` | critical | The hash-chained receipt history does not recompute (format, sequence, prev-hash, status, proof or live flag). |
| `duplicate_resent` | critical | An envelope already delivered in the prior history was attempted again instead of duplicate_skipped. |
| `report_hash_mismatch` | high | report_receipt_sha256 does not recompute from plan hash, outcomes, retry plan, partial flag and chain head. |
| `chain_head_mismatch` | high | chain_head_sha256 is not the last receipt hash (or genesis for an empty chain). |
| `envelope_hash_mismatch` | high | Envelope hash or rendered hash does not recompute from the envelope body. |
| `channel_outside_allowlist` | high | Envelope channel_kind is outside the allowlisted channel kinds. |
| `renderer_mismatch` | high | Renderer does not match the per-kind renderer map. |
| `masked_target_mismatch` | high | Masked target is missing or carries no masking marker. |
| `envelopes_do_not_rederive` | high | With watch receipt + policy, re-derived envelope hashes differ from the report. |
| `rederive_inputs_refused` | high | Only one of watch receipt / policy was supplied, or re-derivation refused the inputs. |
| `watch_hash_mismatch` | high | Report watch_receipt_sha256 differs from the re-derived plan. |
| `missing_planned_receipt` | high | An envelope has no receipt in the new chain segment. |
| `missing_final_receipt` | high | The last receipt for an envelope does not match its outcome receipt/status, or the outcome is absent. |
| `outcome_without_envelope` | high | An outcome names an envelope hash not present in the report. |
| `receipt_without_envelope` | high | A new receipt names an envelope hash not present, or prior_receipts is out of range. |
| `outcome_counts_mismatch` | high | Outcome statuses are outside the vocabulary or outcome_counts does not recompute. |
| `partial_delivery_mismatch` | high | partial_delivery does not recompute from delivered vs total outcomes. |
| `live_deliveries_mismatch` | high | live_deliveries does not equal the delivered_live count. |
| `fixture_deliveries_mismatch` | high | fixture_deliveries does not equal the delivered_fixture count. |
| `retry_bound_exceeded` | high | An attempt number exceeds the sealed max_attempts bound. |
| `dead_letter_missing` | high | Attempts exhausted on failed/nacked without a dead_letter final receipt. |
| `proof_level_inconsistent` | high | Receipt proof is not encoded, or its level does not follow acked>received>handed_off>encoded. |
| `bounds_outside_vocabulary` | high | Policy bounds (cooldown, attempts, backoff, fixture) are outside their caps; the audit falls back to hard caps, never wider. |
| `cooldown_violation` | high | A sender attempt for a different envelope landed inside the sealed cooldown window. |
| `cooldown_suppression_unjustified` | high | suppressed_cooldown without a suppressed envelope and cooldown_until. |
| `attempt_sequence_inconsistent` | medium | Attempt numbers do not start at 1 or are not increasing. |
| `suppressed_without_reason` | medium | A suppressed receipt carries no detail reason. |
| `incomplete_delivery` | medium | No delivered outcome and at least one failed/nacked/dead_letter outcome. |
| `partial_delivery` | medium | Some but not all outcomes delivered; partial is named, never rounded up. |
| `envelopes_total_mismatch` | medium | envelopes is not a list or envelopes_total does not match its length. |

A finding code outside this map, or with a different severity in a
receipt presented to verify, is forged. Severity counts and the
`clean` flag must recompute from the findings list. Partial and
incomplete delivery are named at medium severity: a partial
delivery is never rounded up to delivered, and an all-failed
delivery is incomplete, not quiet.

## Receipt and verify semantics

The audit receipt binds the report hash, watch receipt hash,
chain head, envelope/outcome/receipt totals, prior receipt count,
outcome counts, partial flag, whether envelopes re-derived, the
findings with severity counts, and the honesty stamps
(`ack_is_not_fixed` true; fixed/external-send/scheduler/
persistence claimed false; authority `none:`). Its
`audit_receipt_sha256` is an unkeyed sha256 over that core:
consistency evidence that detects tampering against an anchored
hash, not authenticity, not a signature, and not live-delivery
proof. Proof levels stay ordered and distinct —
encoded != handed_off != received != acked — and an ack is never
a fix. Verify refuses secret-shaped receipts without echo,
recomputes the receipt hash, the closed vocabulary, severity
counts and clean flag, and re-audits when the report is supplied.

## Plain words and endpoint parity

Plain words: "audit proof alert delivery hardening audit watch
delivery" resolves to the audit, and "verify audit proof alert
delivery hardening audit watch delivery" to verify. Neighbouring
phrases keep their actions: the delivery plan phrase still plans,
and "verify proof alert delivery hardening audit watch delivery"
still verifies the delivery report, not the audit. Plain words
never send or authorize.

On the endpoint, audit and audit-verify are GET pure reads with
the report, watch receipt, policy and audit receipt riding as
capped JSON-encoded query evidence, exactly like the delivery
verify they sit beside; POST carries the same fields in the body.
Plan and deliver remain POST-only, and prior/now delivery
evidence remains POST-only and never rides a query string —
those GETs still 405. The tool surface injects no sender, so
surface deliver remains a named rung-down per envelope; the audit
itself sends nothing on any surface.

## Tests and recount

Ten new tests cover: clean audit receipt + verify; re-derivation
with watch receipt + policy and mismatch under a changed target;
fixture-as-live and ack-as-fixed critical; no-change-delivered
critical; hash and completeness findings; dedupe and cooldown
audited clean over real prior histories; retry/dead-letter bounds
with incomplete named; secret and raw-target findings with no
echo; verify refusing forged clean/ack/fixed/vocabulary receipts;
and plain-word, status and endpoint GET parity with plan/deliver
and prior/now GET still 405. Recount is delta-derived (+10 tests,
+1,020 counted Python lines, +731 in `nomorals/`), labelled
CI-unproven; exact-head measurement is dispatched and queued is
not green. No new tool; census 1188/83/13 unchanged. Owed:
Striker Breaker and Merlin seam clear on the exact head.
