# Proof alert delivery hardening audit-watch delivery audit-watch

Stacked successor on PR #233
(`35521ba4b79cb5d43a3989d1c114ef5e13f0fa90`, itself stacked on
PR #220). This slice adds the receipt-only audit-watch over the
hardening audit-watch delivery audit, plus its verify. Action names
are distinct from the parallel delivery-audit chain and from the
earlier hardening audit-watch: nothing here reuses those actions,
formats, or event vocabularies, and no existing action changes
meaning. The registry census is unchanged (1188 tools / 83
departments / 13 surfaces at the base, delta-derived and
CI-unproven until exact-head measurement lands): this slice adds
actions inside the existing `verify_fabric` organ, not a new tool.

## Actions

| Action | Kind | Sends |
|---|---|---|
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch` | pure read | nothing |
| `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_verify` | pure read | nothing |

The watch consumes one current poll — either a
`hardening_watch_delivery_audit_receipt` in format
`proof-alert-delivery-audit-watch-delivery-hardening-audit-watch-delivery-audit/1`,
or a `hardening_watch_delivery_report` that is audited on the spot —
and compares it against caller-owned previous state supplied as
`previous_hardening_watch_delivery_audit_watch`. It emits a
hash-bound watch receipt in format
`proof-alert-delivery-audit-watch-delivery-hardening-audit-watch-delivery-audit-watch/1`
under the key `hardening_watch_delivery_audit_watch_receipt`.
Verify consumes that receipt and re-derives the events from the
sealed spec and the two snapshots embedded in it. A missing
receipt on verify is a named refusal; nothing is trusted without
the evidence the caller holds, and no poll is invented.

## Sealed thresholds

Thresholds are sealed into the receipt spec with a `spec_hash`
over the canonical spec, and verify reseals them: a spec whose
hash does not recompute, or whose values fall outside the
vocabulary, is a finding, never rounded to valid.

| Parameter | Vocabulary | Default |
|---|---|---|
| `hardening_watch_delivery_audit_watch_label` | string, at most 80 chars, secret-shaped refused without echo | empty |
| `hardening_watch_delivery_audit_watch_finding_severities` | duplicate-free subset of critical/high/medium/low/info (csv or list) | critical,high |
| `hardening_watch_delivery_audit_watch_finding_growth` | integer 1..100000, bool refused | 1 |

Caps refuse by name and are never clamped: an out-of-range growth
threshold, a duplicated severity, an unknown severity, an
over-long label, or a secret-shaped label all refuse, and the
secret value is never echoed in the refusal. When the previous
receipt carries a different `spec_hash`, the new receipt names
`spec_changed` instead of silently rebasing the comparison.

## Previous receipt: hash-verified strict

Previous state is never compared unverified. Two shapes are
accepted, both strict:

- A previous watch receipt in this slice's format: its
  `watch_receipt_sha256` must recompute over the receipt core, its
  delivery claim must be exactly `receipt_only_no_external_send`,
  `ack_is_not_fixed` must be exactly True, and the
  fixed/external-send claims must be exactly False. Its snapshot
  must validate (below), unless the previous poll itself was
  rung-down.
- A previous delivery-audit receipt: it must pass the audit
  verify recomputation (`valid` exactly), and the snapshot
  derived from it must validate.

Anything else — a tampered snapshot, a forged fixed claim, a
receipt in another format, secret-shaped evidence — refuses by
name. The refusal never echoes secret-shaped values. This is the
same discipline as the earlier hardening audit-watch, applied to
the delivery-audit receipt so a forged "clean" past cannot make a
dirty present look like no change, and a forged dirty past cannot
manufacture a resolution.

## Snapshot validation

The snapshot is derived from the audit receipt, not trusted from
the caller: findings by code, severity counts, outcome counts,
envelopes/outcomes/receipts totals, prior receipt count, partial
delivery, rederived-envelopes flag, and the fixture/ack alarm
flags. Validation requires every finding code to be in the closed
delivery-audit vocabulary with severity counts recomputing from
the code counts, `clean` to agree with an empty findings map,
outcome counts to sum to `outcomes_total`, prior receipts to lie
inside the chain, totals inside their caps, the audit receipt
hash to be a full sha256, and the report/watch/chain hashes to be
full sha256 or absent. An inconsistent current snapshot is a
rung-down, not a comparison; an inconsistent previous snapshot
refuses.

## Closed events

Events are a closed vocabulary; the watch asserts every emitted
event is in it, and verify re-derives the exact event list.

| Event | Meaning |
| `baseline` | First comparable poll; the caller owns this receipt as previous state and no comparison against an invented past is claimed. |
| `no_change` | No gated change versus the previous snapshot; below-severity new findings are named in the event detail, never hidden. |
| `new_finding` | A gated-severity finding code count grew versus previous; the event lists each code with was/now counts. |
| `finding_resolved` | A finding code count fell versus previous. Resolution is a count change in caller-held evidence, not proof a sender fixed anything. |
| `finding_growth` | Total findings grew at or above the sealed finding_growth threshold. |
| `fixture_as_live` | The current delivery audit carries fixture_as_live findings; alarms every poll and the watch is not valid. Fixture evidence is never live proof. |
| `ack_counted_as_fixed` | The current delivery audit carries ack_counted_as_fixed findings; alarms every poll. An acknowledgement is receipt evidence, never a fix. |
| `recovered` | Previous poll was rung-down and the current delivery audit is clean again; no baseline was silently carried across the gap. |
| `rung_down` | No current delivery audit supplied, the current audit receipt does not recompute, or its snapshot is inconsistent; no comparison is claimed and the previous snapshot is carried. |

The fixture and ack alarms are deliberately not transition-only:
`fixture_as_live` and `ack_counted_as_fixed` fire on every poll
whose current audit carries them, including the baseline poll and
every no-change poll after it, and the watch receipt's `valid`
flag is False while either alarm is present. A fixture counted as
live does not become acceptable by persisting, and an ack counted
as a fix does not become a fix by persisting either. Ack is never
fixed and fixture is never live, in the events, in the snapshot,
and in every claim field on the receipt.

## Findings vocabulary watched

The watch gates `new_finding` on the sealed severities over this
closed delivery-audit finding vocabulary (code: severity):

`fixture_as_live` (critical), `ack_counted_as_fixed` (critical), `no_change_delivered` (critical), `raw_target_in_report` (critical), `masked_target_raw_echo` (critical), `secret_or_path_present` (critical), `forged_authority_claim` (critical), `receipt_chain_broken` (critical), `duplicate_resent` (critical), `report_hash_mismatch` (high), `chain_head_mismatch` (high), `envelope_hash_mismatch` (high), `channel_outside_allowlist` (high), `renderer_mismatch` (high), `masked_target_mismatch` (high), `envelopes_do_not_rederive` (high), `rederive_inputs_refused` (high), `watch_hash_mismatch` (high), `missing_planned_receipt` (high), `missing_final_receipt` (high), `outcome_without_envelope` (high), `receipt_without_envelope` (high), `outcome_counts_mismatch` (high), `partial_delivery_mismatch` (high), `live_deliveries_mismatch` (high), `fixture_deliveries_mismatch` (high), `retry_bound_exceeded` (high), `dead_letter_missing` (high), `proof_level_inconsistent` (high), `bounds_outside_vocabulary` (high), `cooldown_violation` (high), `cooldown_suppression_unjustified` (high), `attempt_sequence_inconsistent` (medium), `suppressed_without_reason` (medium), `incomplete_delivery` (medium), `partial_delivery` (medium), `envelopes_total_mismatch` (medium).
Below-severity growth is named in the event detail rather than
dropped, so lowering the gate later cannot rewrite what a poll
saw.

## Surfaces: plain words and endpoint GET are pure reads

Plain words: `watch proof alert delivery hardening audit watch
delivery audit` names the watch and `verify watch proof alert
delivery hardening audit watch delivery audit` names verify.
Neighbouring phrases keep their actions: `audit proof alert
delivery hardening audit watch delivery` is still the delivery
audit, `proof alert delivery hardening audit watch delivery plan`
is still the delivery plan, and `verify proof alert delivery
hardening audit watch delivery` is still delivery verify. Plain
words never send, schedule, or authorize.

On the endpoint, watch and verify are GET pure reads: the current
audit receipt, the previous receipt, and the watch receipt ride
JSON-encoded in the query under the existing GET evidence cap,
with the sealed label/severities/growth as plain fields. Plan and
deliver stay POST-only exactly as before, and
`hardening_watch_delivery_prior` / `hardening_watch_delivery_now`
still refuse on GET with 405 — delivery evidence never rides a
query string. The status action names both new actions, the
closed event vocabulary, and the label cap.

## Honesty bounds

The watch is receipt-only: it sends nothing, schedules nothing,
persists nothing, and claims no external send, no scheduler, and
no persistence. The receipt hash is an unkeyed sha256 over the
canonical core: it proves internal consistency of caller-held
evidence, not authenticity, not that a sender told the truth, and
not live delivery. Encoded is not handed_off, received, or acked;
that proof ladder belongs to the delivery slice and the watch
does not upgrade it. A clean watch means the audit evidence the
caller supplied recomputes and did not regress against the
previous evidence the caller supplied — nothing more.

## Tests

Eight new tests cover baseline/no-change/verify (including
previous-as-audit-receipt), report poll and rung-down/recovered,
new-finding/resolved/growth with sealed thresholds, fixture and
ack alarms on every poll, previous hash-verified strict refusal,
sealed spec strictness with secret no-echo, verify forgery
refusal (delivery/ack/fixed/external claims, spec tamper, event
tamper, all rehashed), and plain-word/status/endpoint GET parity
with plan/deliver and prior/now GET still 405. Local partial-tree
results are reported in the PR packet; exact-head measurement is
queued, not green, until CI proves it, and Striker Breaker plus
Merlin seam review are owed on the exact head.
