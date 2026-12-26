# Proof alert delivery audit watch delivery hardening audit

`verify_fabric` actions
`alert_delivery_audit_watch_delivery_hardening_audit` and
`alert_delivery_audit_watch_delivery_hardening_audit_verify`,
stacked on the watch-delivery hardening slice (PR #182, itself
stacked on PR #164). This successor is the read-only audit
that verifies the hardening semantics themselves. No new tool
is registered, the census is unchanged (1188 tools, 83
needs-brain, 13 in the pinned classification the base packet
carried), and the audit sends nothing, appends nothing,
schedules nothing and mints no authority.

## Why distinct action names

A parallel chain already exists on PR #164 without the
hardening: PR #173 (`..._delivery_audit`) audits the
unhardened watch-delivery receipts and PR #178
(`..._delivery_audit_watch`) watches that audit. Those
actions keep their names, semantics and receipts untouched.
This slice deliberately uses distinct names —
`alert_delivery_audit_watch_delivery_hardening_audit` and
`alert_delivery_audit_watch_delivery_hardening_audit_verify`
— so a caller can never confuse an audit of the hardened
shape (cooldown/prior suppression, bounded retry with an
injected clock, masked-target renderers, distinct proof
levels) with the parallel chain's audit of the earlier
shape, and so the two chains can merge in either order
without an action-name collision. Plain words follow the
same rule: "proof alert delivery audit watch delivery
hardening audit" names this audit, "verify proof alert
delivery audit watch delivery hardening audit" names its
verify, and the neighbouring plain-word phrases keep
resolving to plan/deliver/verify exactly as before. The
hardening keyword is checked before the generic
watch-delivery branch so the longer phrase can never be
truncated into a plan, and plain words never send, never
authorize and never inject a sender.

## What the audit verifies

The input is a caller-owned watch-delivery report in the
`proof-alert-delivery-audit-watch-delivery/1` format (the
report object or its JSON). Anything else is refused by
name; no report is invented. The audit then recomputes,
rather than trusts, every claim the hardening slice makes:

- **Receipt chain and envelope hashes.** The hash-chained
  receipts are recomputed (sequence, previous-hash link,
  receipt hash, live/fixture consistency, proof shape). A
  broken chain is a critical `receipt_chain_broken` finding,
  but the audit does not stop there: the semantic checks
  below still run over the raw rows, so a proof-ordering or
  fixture-as-live violation is named by its own code instead
  of being hidden behind the hash failure. Each receipt's
  envelope hash is re-derived from both the hardened body
  (renderer, masked target, rendered hash, dedupe/cooldown
  keys, fixture flag) and the legacy PR #164 body, including
  the fixture-labelled-sender variant; a mismatch is
  `envelope_hash_mismatch`. Receipts missing the hardened
  fields are `legacy_receipt_unhardened` (medium): they may
  be honest legacy evidence, but masking and cooldown cannot
  be verified for them, and the audit says so instead of
  rounding them up to hardened.
- **Cooldown suppression correctness.** The sealed bounds
  ride the report policy (`cooldown_s` 0..86400,
  `max_attempts` 1..5, `retry_backoff_s` 0..3600, strict
  `fixture` bool); out-of-vocabulary bounds are a
  `bounds_outside_vocabulary` finding and the audit falls
  back to the hard caps, never to a wider caller claim. A
  `suppressed_cooldown` receipt in the new slice of the
  chain is justified only when a prior attempt for the same
  cooldown key (event + channel + target hash) landed inside
  the cooldown window before the suppression instant;
  otherwise it is `cooldown_suppression_unjustified` — a
  suppression with no prior attempt is a silent drop wearing
  a cooldown label. The converse is also checked: a fresh
  sender attempt for a new envelope whose cooldown key was
  attempted inside the window is
  `cooldown_violation_sender_called`, and a suppressed
  receipt carrying handed_off/received/acked proof is the
  same finding, because suppressed means the sender was not
  called. Retries of the same envelope are bounded retry,
  not a cooldown violation. A suppressed receipt whose
  detail does not name the cooldown is
  `suppressed_without_reason`. An envelope already delivered
  in the prior slice and attempted again in the new slice
  is `duplicate_resent` (critical): delivered envelopes are
  never re-sent, and duplicate wins over cooldown.
- **Bounded retry and injected-clock arithmetic.** Per
  envelope, attempt receipts in the new slice must be a
  contiguous 1..n sequence (`attempt_sequence_inconsistent`
  otherwise) inside the sealed `max_attempts` bound
  (`retry_bound_exceeded`). Every retryable attempt below
  the bound must carry `retry_at` exactly equal to
  `attempted_at + retry_backoff_s * 2**(attempt-1)` — the
  exponential nominal backoff stamped from the injected
  clock — and the report `retry_plan` rows must match the
  receipts row for row (backoff, next attempt, retry
  instant); any disagreement is `retry_clock_inconsistent`
  or `retry_plan_mismatch`. A `retry_at` on a non-retryable
  or final attempt is likewise inconsistent. Dead-letter is
  checked in both directions: exhausted failed/nacked
  attempts at a bound above one with no dead-letter receipt
  is `dead_letter_missing`, and a dead-letter without
  exhaustion is `dead_letter_without_exhaustion`. Receipt
  instants must be non-decreasing along the chain; a
  regression is `clock_regression`, because an injected
  clock that runs backwards cannot stamp honest retry or
  cooldown arithmetic. Retry times remain nominal: the
  audit verifies the arithmetic, and neither the delivery
  slice nor this audit sleeps, schedules or claims a
  scheduler.
- **Masked targets, no raw echo.** Any `target_ref` key
  anywhere in the report is critical
  `raw_target_in_report`: the raw target rides only in the
  envelope handed to the injected sender, never in a plan,
  receipt or report. Every receipt and outcome
  `target_masked` must contain the `***` mask, and
  detail/provider-ref text carrying an unmasked email-shaped
  or URL-with-path target is `masked_target_raw_echo`
  (critical). The finding rows carry only the code, severity,
  envelope hash and channel id — the raw value is never
  echoed into audit output, the digest or the receipt. The
  per-kind renderer must match the sealed map (team_chat and
  email render `plain_text`, webhook_digest renders `json`,
  incident_queue renders `plain_short`); a mismatch is
  `renderer_mismatch`, and a missing or malformed rendered
  hash is `rendered_hash_missing`. Secret-shaped evidence
  anywhere in the report is `secret_or_path_present` by code
  only, with no echo.
- **Proof-level ordering.** Proof is a ladder, not a label:
  encoded is the floor, acked implies received, received
  implies handed_off, and the recorded level must be exactly
  the level derived from the flags. The status may not claim
  more proof than it carries: unsent statuses
  (duplicate-skipped, cooldown-suppressed, blocked,
  rung-down-no-sender) must sit at encoded;
  delivered_live/delivered_fixture must have reached at
  least received (a legacy `delivered` is received, not
  acked); a handed_off status must sit at handed_off, a
  received status at received; nacked and dead_letter may
  never carry acked. Every violation is
  `proof_level_ordering_violation` (high). Encoded is not
  handed_off is not received is not acked, and the audit
  enforces the distinctions the hardening slice introduced
  instead of collapsing them back into "delivered".
- **Fixture capped below live.** A fixture receipt or
  outcome claiming live, a delivered_live receipt without a
  live evidence label or with the fixture flag set, and any
  live claim under a fixture policy are critical
  `fixture_as_live`. Fixture evidence stays fixture at every
  row, in the counts and in the delivery claim; there is no
  rounding fixture up to live anywhere in the audit.
- **Ack is never fixed.** `ack_is_not_fixed` other than
  exactly true, a `fixed_claimed` claim, or detail text
  claiming the alert was marked/counted/is/was fixed is
  critical `ack_counted_as_fixed`. Signed, authenticated,
  signature, authority-granted, external-send, scheduler and
  persistence claims, and an authority string that does not
  read `none: ...`, are critical `forged_authority_claim`:
  these receipts are unkeyed sha256 consistency hashes, not
  signatures and not authenticity.
- **Counts, partial flag and report receipt.** Outcome
  counts, live/fixture delivery counts, the partial-delivery
  flag, the chain head and the report receipt hash are all
  recomputed from the outcomes and receipts; disagreements
  are `outcome_counts_mismatch`,
  `partial_delivery_mismatch`, `chain_head_mismatch` and
  `report_receipt_mismatch`. Partial delivery itself is not
  a finding — it is a correctly named state, carried in the
  audit receipt — but a partial flag that disagrees with
  the outcomes is.

## Re-derivation with watch receipt and policy

When the hash-verified audit-watch receipt and the allowlist
delivery policy ride along, the audit re-derives the plan
envelopes from them (prior history taken from the report's
own prior slice unless the caller supplies
`prior_receipts`/`prior_delivery`, which must agree) and
requires the outcome envelope set to match the planned set
(`envelopes_do_not_rederive`) and every new receipt's masked
target, renderer, rendered hash and cooldown key to match
the re-derived envelope (`masked_target_mismatch`). One of
the pair without the other, or inputs the planner refuses,
is `rederive_inputs_refused` — re-derivation is never
half-claimed. The audit receipt records
`rederived_envelopes` so a reader can tell a recomputation
over the report alone from a full re-derivation.

## Audit receipt and verify

The audit returns a receipt in the
`proof-alert-delivery-audit-watch-delivery-hardening-audit/1`
format: report/watch/chain hashes, receipt and outcome
totals, outcome counts, partial flag, the sealed bounds as
audited, the re-derivation flag, the closed-vocabulary
findings with severities, severity counts, a `clean` flag
that is true only with zero findings, the proof-level
ladder, `ack_is_not_fixed: true`, every external claim
false, and an authority string that reads `none: ...`. The
`audit_receipt_sha256` is an unkeyed sha256 over that core:
consistency, not authenticity. A clean audit proves the
hardening semantics are internally consistent over the
caller-owned evidence; it does not prove a sender told the
truth or that any external system received anything, and
the plain summary says so.

`alert_delivery_audit_watch_delivery_hardening_audit_verify`
recomputes the receipt hash, refuses findings outside the
closed `WATCH_DELIVERY_HARDENING_AUDIT_FINDINGS` vocabulary
or with a forged severity, refuses forged claim fields and
ack-as-fixed, and recomputes severity counts and the clean
flag. When the delivery report (plus watch receipt/policy)
rides along, verify re-runs the audit and requires the
findings and report hash to match exactly
(`reaudit_findings_mismatch` otherwise). Verify mints no
authority either.

## Surfaces

- Tool: `verify_fabric` read actions
  `alert_delivery_audit_watch_delivery_hardening_audit` /
  `..._hardening_audit_verify`; status bounds name the
  closed finding vocabulary. The report rides as
  `watch_delivery_report`, the audit receipt as
  `watch_delivery_hardening_audit_receipt`, with
  `audit_watch_receipt` + `delivery_policy` for
  re-derivation and `watch_delivery_prior` /
  `watch_delivery_now` for the caller-owned prior history
  and injected clock.
- Endpoint `/v1/devon/verify-fabric`: both actions are pure
  reads with GET/POST parity — on GET the evidence rides
  JSON-encoded in the query under the existing cap and
  strict parsing, on POST in the body.
  `watch_delivery_prior`/`watch_delivery_now` remain
  POST-only and never ride a query string (GET 405), plan
  and deliver remain POST-only, and plain words remain
  POST-only in every casing. No sender is injected on this
  surface, so nothing here can send.
- Plain words: "proof alert delivery audit watch delivery
  hardening audit" and its verify form; explicit tool wins;
  plain words never send or authorize.

## Counts

Recount delta-derived (+10 tests, +1,264 counted Python
lines, +852 in `nomorals/`), exact-head measurement owed,
CI-unproven at packet time. No new tool, census 1188/83/13
unchanged. No live delivery, fix, signature or authority is
claimed by this slice; fixture is never live and ack is
never fixed.
