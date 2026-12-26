# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch

Successor slice stacked on PR #725 (head
`579df16e6a8b5b0118352d2ddd8c417d75bb642a`), canonical PR #162
gallery chain; PR #159/#162 untouched. Audit + audit-watch in
one slice, mirroring PR #712. No new tool: the existing
`world_render` tool and `/v1/devon/world-render` endpoint gain
four actions, census unchanged at 1188 tools / 83 needs-brain.
Branch and this filename abbreviate the first three
delivery-audit-watch cycles to `gal-dawdawdaw-` / `GAL_DAWDAWDAW_` so
the full git ref stays within 255 bytes; action, kind and
receipt names stay full.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` — read-only delivery audit over a caller-owned
  sequence of PR #725 delivery receipts.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` — pure-read re-derivation of the audit
  receipt (re-auditing when receipts ride along).
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` — sealed-threshold watch over that audit.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` — pure-read re-derivation of the watch
  receipt (re-watching when previous/current ride along).

Plain words: "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipts" with the packet / "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"
with the packet. Plain words name the action only; receipts,
previous state and thresholds ride POST-only, nothing is sent
by plain words, and nothing is published.

## Audit semantics

The audit recomputes delivery, spec-seal and attempt hash
chains and re-derives expected envelopes from the sealed spec
plus the hash-verified predecessor watch/audit classification
(the PR #712 audit-watch receipt cross-binds when it rides
along and hash-verifies; raw target refs never ride a receipt,
so envelopes bind sealed target hashes only). It checks
ack/nack/partial/dead-letter completeness against the seam
status algebra, bounded retry and dead-letter exhaustion,
attempt sequence and terminal-state rules, dedupe/cooldown
violations with the standing `fixture_as_live` forged claim
exempt (it alarms every poll, so suppressing one is itself
critical), and prior-chain continuity when a prior anchor
rides along. Fixture-as-live and ack-as-fixed are critical;
forged deployed/published/live/publish-status/authority claims
are critical even if rehashed, because re-derivation disagrees
with them. Tampered receipts are refused named through closed
findings, never silently repaired or clamped. Secret or
filesystem-path input refuses with no echo. Caps refuse named,
never clamp: at most 50 delivery receipts per audit. No sender
is called, no socket is opened, and nothing is sent, fixed,
deployed or published by auditing a delivery: `deployed` and
`published` are always false, a fixture is never live, and an
ack is never fixed. The audit receipt is hash-bound; the
verify action re-derives it pure-read and refuses forged
authority. Unkeyed sha256 is consistency, never authenticity:
a rehashed forgery is caught only where re-derivation
disagrees, and no hash here is a signature.

### Closed findings vocabulary

| Finding | Severity |
| --- | --- |
| `deployed_claim_forged` | critical |
| `published_claim_forged` | critical |
| `publish_status_claim_forged` | critical |
| `live_claim_forged` | critical |
| `fixture_as_live` | critical |
| `ack_as_fixed_claim` | critical |
| `forged_claim_suppressed` | critical |
| `forged_authority_claim` | critical |
| `receipt_kind_mismatch` | high |
| `receipt_shape_invalid` | high |
| `delivery_hash_mismatch` | high |
| `spec_seal_mismatch` | high |
| `spec_shape_invalid` | high |
| `channel_outside_allowlist` | high |
| `status_outside_vocabulary` | high |
| `reason_outside_vocabulary` | high |
| `reason_status_inconsistent` | high |
| `attempts_missing` | high |
| `attempt_row_invalid` | high |
| `attempt_hash_mismatch` | high |
| `attempt_chain_mismatch` | high |
| `attempt_chain_hash_mismatch` | high |
| `attempt_outcome_outside_vocabulary` | high |
| `attempt_sequence_gap` | high |
| `attempt_after_terminal` | high |
| `retry_missing` | high |
| `retry_bound_exceeded` | high |
| `attempts_on_unattempted_status` | high |
| `attempted_status_without_attempts` | high |
| `status_inconsistent` | high |
| `target_status_inconsistent` | high |
| `target_missing_attempts` | high |
| `dead_letter_without_exhaustion` | high |
| `envelope_mismatch` | high |
| `dedupe_key_mismatch` | high |
| `classification_mismatch` | high |
| `event_outside_vocabulary` | high |
| `events_out_of_precedence` | high |
| `primary_event_mismatch` | high |
| `alert_mismatch` | high |
| `severity_mismatch` | high |
| `forged_exempt_mismatch` | high |
| `watch_binding_mismatch` | high |
| `watch_receipt_unverifiable` | high |
| `severity_gate_violation` | high |
| `suppressed_without_cause` | high |
| `dedupe_cooldown_violation` | high |
| `prior_chain_break` | high |
| `duplicate_delivery_receipt` | high |
| `fixture_flag_mismatch` | high |
| `authorized_flag_inconsistent` | high |
| `unknown_field_present` | medium |
| `spec_changed_unmarked` | medium |
| `delivery_now_regression` | medium |
| `retry_delays_mismatch` | medium |
| `carried_prior_mismatch` | medium |
| `ack_ref_hash_shape_invalid` | low |

## Watch semantics

The watch diffs a current audit — a hash-verified audit
receipt, or fresh PR #725 delivery receipts re-audited through
the audit above — against the caller's previous delivery-audit
or audit-watch receipt. The previous receipt is hash-verified
strict before any diff; a tampered previous refuses named and
never diffs. Movement is classified into the closed events
`baseline`, `no_change`, `new_finding`, `finding_resolved`,
`dead_letter_growth`, `ack_rate_drop`, `fixture_as_live`,
`recovered` and `rung_down` under sealed, hashed thresholds:
label, ack-rate floor, ack-rate drop, dead-letter growth and
gated finding severities. A threshold-spec change is named,
never silent. An underivable or hash-inconsistent current
audit is `rung_down` with the last comparable snapshot
carried, never clean. Receipt-only: no scheduler, persistence
or sender; nothing is sent, fixed, deployed or published, and
no sender is called. Ack/watch is not fixed, a fixture is
never live, secret/path input refuses with no echo,
deployed/published are always false, and caps refuse named,
never clamp. The verify action re-derives the watch receipt
pure-read (re-watching when previous/current ride along) and
refuses forged deployed/published/live/authority claims.
Unkeyed sha256 is consistency, never authenticity.

## Parameters

All payload parameters are POST-only at the endpoint and never
ride a query string. GET is pure-read for the audit, watch and
both verify actions (named `rung_down` with no payload);
delivery itself stays POST-only and plans only, with no sender
injected by the endpoint.

- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipts` — JSON list of PR #725 delivery receipts to
  audit; ack never means fixed or live.
- `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt` — delivery audit receipt JSON to
  re-derive; valid never means deployed or published.
- `previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt` — previous delivery audit / audit-watch receipt
  JSON, hash-verified strict before diff; tampered previous
  refused named.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt` — delivery audit watch receipt JSON to
  re-derive; valid never means deployed or published.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt` — predecessor PR #712 audit-watch receipt,
  cross-bound when it rides along.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_label` — sealed watch label.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_floor` — sealed ack-rate floor, 0..1, refused never
  clamped.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ack_rate_drop` — sealed ack-rate drop, 0..1, refused never
  clamped.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_dead_letter_growth` — sealed dead-letter growth threshold, refused
  never clamped.
- `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_finding_severities` — comma list of gated finding severities (empty
  means critical,high).

Inapplicable parameters refuse named for the action they do
not apply to, never silently ignored. Threshold values outside
their sealed ranges refuse named, never clamped or coerced;
booleans are not numbers.

## Endpoint parity

`GET /v1/devon/world-render?action=gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`,
`?action=gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify`, `?action=gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` and
`?action=gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` are pure-read and return the named
`rung_down` receipt with `deployed`/`published` false when no
payload rides along. Any payload parameter on GET refuses
400 POST-only. POST carries the same actions with payloads and
returns the identical receipt shapes the tool returns; POST
verify parity holds for both verify actions. Unknown fields
refuse named. The endpoint injects no sender, opens no socket
and makes no send, deploy or publish claim.

## Honesty boundaries

- Fixture is not live; a fixture sender or fixture delivery
  never upgrades to a live claim.
- Ack is not fixed; watch is not fixed; audit is not repair.
- Deployed and published are always false from this organ; a
  host deployment would need a host receipt this organ cannot
  issue.
- Hashes are unkeyed sha256 consistency checks, not
  signatures and not authenticity.
- Counts in README/docs for this slice are delta-derived and
  CI-unproven until exact-head measurement lands; census is
  unchanged and lint ceilings never raise.

## Tests

Sixteen new tests (eight audit, eight watch) cover the clean
sequence with envelope re-derivation and re-audit verify,
tamper and rehashed-forgery findings, forged-claim criticals,
dedupe/cooldown with the forged claim exempt,
ack/nack/partial/dead-letter completeness, empty/secret/path
refusals and watch binding, verify refusal of forged audit and
watch receipts, baseline/no-change/recovered watch movement,
sealed ack-rate and dead-letter thresholds, fixture rung-down
and previous-receipt strictness, wrapper/JSON forms, and
plain-word/describe/register/endpoint parity including GET
pure-read and POST-only payload refusal.
