# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit

Stacked successor on PR #480 (head `a38d58501b90aad7eef2536c0a903ef479ee5b81`).
This slice is the delivery audit over the PR480 gallery
audit-watch delivery receipts, following the gallery pattern
delivery -> audit -> audit-watch -> delivery -> audit.  It
extends the existing `world_render` tool; there is no new
tool and the registry census is unchanged at 1188 tools /
83 declared, delta-derived and CI-unproven until the
exact-head measurement run completes.  Lint ceilings are
never raised and counts are never blindly re-recorded.  The
canonical PR162 chain and PR159 are untouched; do not land
both gallery chains.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` -- read-only audit of a PR480 delivery report.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` -- recompute an audit receipt, re-auditing
  when the report rides along.

Both actions are reads.  The audit sends nothing, appends
nothing, publishes nothing and calls no sender;
`deployed` and `published` are always False on every audit
receipt and verify result, and `publish_status` is always
`not_published`.  Plain words resolve to the audit action
(or the verify action with an explicit verify/recompute
verb) and never send, schedule or publish.  On the endpoint
surface both actions are GET pure reads, while the report
and audit-receipt payloads themselves ride POST-only and
never ride a query string; delivery stays POST-only and a
GET delivery is 405 in every casing, plain-word deliver
included.

## Input: the PR480 delivery report

The report rides in as `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report` (the delivery report
object, or the deliver result carrying it under
`delivery_report`).  The audit first refuses secret-shaped
or filesystem-path evidence by finding code only: a
`secret_or_path_present` finding names the code, and the
secret or path itself is never echoed into the audit
receipt, the digest or any error.  A report whose kind is
not the PR480 delivery format is refused by name; the audit
invents no report.  The report hash is recomputed over the
report core, the policy spec seal is recomputed from the
sealed policy, and the receipt hash chain is recomputed
receipt by receipt against the anchored chain head.

## What is recomputed

Hash-chain recomputation covers the report hash, each
receipt hash, the chain head and the policy spec seal
(`policy_spec_seal_mismatch` when the seal does not
recompute).  Per-envelope completeness requires, for every
planned envelope, a final receipt and a named outcome:
`missing_final_receipt`, `receipt_without_envelope` and
`envelopes_total_mismatch` name the gaps, and a partial
delivery is named `partial_delivery` while an incomplete
one is named `incomplete_delivery`; neither is rounded up
to clean.  Ack, nack, partial and dead-letter outcomes are
counted from the receipts themselves, not from the report's
claimed counts, and a claimed count that disagrees is a
finding.  Encode-only reports audit clean only when the
encode-only, sender-called and authorize claims all
recompute (`encode_only_mismatch`, `sender_called_mismatch`,
`authorize_claim_mismatch`); a rehashed report that flips
any of those claims is caught semantically, not only by
hash.

## Expected envelopes re-derived

When the hash-verified watch receipt rides along as
`gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt` together with the sealed policy, the audit
re-derives the expected envelopes from the sealed policy
spec plus the hash-verified watch classification and
compares them with the report's envelopes.  Envelopes that
do not re-derive are `envelopes_do_not_rederive`; inputs
that refuse re-derivation -- a tampered watch receipt, a
policy that does not seal -- are `rederive_inputs_refused`,
never silently skipped into a clean audit.  Masked targets
are required: a missing masked target is
`masked_target_missing`, and a raw target in evidence is a
critical finding with no raw echo.  The watch classification
is re-derived from the sealed thresholds and snapshots, so
a watch receipt edited after the fact cannot launder a
delivery that should not have happened.

## Dedupe, cooldown and retry bounds

Dedupe and cooldown are re-derived from the receipt chain
and the sealed policy: a duplicate acked delivery inside
the cooldown window is `duplicate_acked_delivery` at
critical severity, a sender attempt inside cooldown is
`cooldown_violation` at critical severity, and attempts
beyond the sealed retry bound are `retry_bound_exceeded`.
A forged prior chain is critical and is never exempted:
prior receipts that do not hash-chain into the report are
`receipt_chain_broken`, and the audit does not treat a
broken prior as a reason to forgive a resend.  Caps in the
sealed policy refuse by name in the delivery layer and are
never clamped; the audit checks the delivered attempts
against the sealed bound as written.

## Critical honesty findings

Three claim classes are critical even if the report is
rehashed to match its own lies, because the checks are
semantic: fixture evidence presented as live is
`fixture_as_live`, acknowledgement counted as a fix is
`ack_counted_as_fixed` (the audit requires
`ack_is_not_fixed` to be exactly True on the report and on
every receipt), and forged deployment or publication
claims are `deployed_claim_forged` and
`published_claim_forged`, with the same treatment for
external-send, live-delivery, scheduler and persistence
claims and for a forged `publish_status`.  Fixture is never
live, ack is never fixed, watch and cleared are never
fixed, and deployed/published are always False from this
organ: deployment requires a host receipt this organ cannot
issue, and the audit receipt says so.

## Closed findings vocabulary and the audit receipt

Findings come from a closed vocabulary with fixed
severities, exposed in describe caps; a finding code
outside the vocabulary, or a severity that does not match
the vocabulary, is itself a verify finding
(`finding_outside_vocabulary`, `finding_severity_forged`).
Each finding carries only its code, severity, envelope hash
and channel where applicable -- never a raw target, secret
or path.  The audit returns a hash-bound audit receipt:
findings, severity counts, clean flag, report hash and the
honesty flags, sealed by an unkeyed sha256 audit hash.
Unkeyed sha256 is consistency, not authenticity: it proves
the receipt recomputes and is tamper-evident against an
anchored hash, not that any authority issued it.

## Verify

`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` takes the audit receipt as `gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt` and,
optionally, the report, watch receipt and policy.  It
recomputes the audit hash, severity counts and clean claim,
refuses secret/path evidence in the receipt without echo,
and re-audits when the report rides along: a re-audit whose
findings or report hash disagree with the receipt is
`reaudit_findings_mismatch`, and a report that refuses
re-audit is `reaudit_refused`.  Verify is a pure read with
the same deployed/published-always-False bound; it mints no
authority and certifies no deployment.

## Endpoint and plain-word parity

On `/v1/devon/world-render`, the audit and verify actions
are GET pure reads; the report and audit-receipt payloads
are POST-only and a GET carrying either field refuses 400
naming the POST-only rule, while a GET audit without
payload is a named refusal, never a 405 and never a
fabricated clean audit.  Delivery remains POST-only
encode-only on this surface with no sender injected, GET
405 in every casing including plain-word deliver.  Unknown
fields refuse by name.  Plain-word audit and verify phrases
resolve to these actions and every neighbouring phrase --
watch, delivery and the earlier audit -- keeps resolving to
its neighbour.

## Bounds, census and owed gates

Describe caps expose the closed findings vocabulary for
this slice.  Recount is delta-derived (+10 tests,
+1,030 counted Python lines across the tool,
endpoint and test files), exact-head measurement is owed
and a queued measurement run is not green.  Census is
unchanged at 1188/83 delta-derived, CI-unproven; no new
tool is registered and ceilings never raise.  Owed before
any merge: measurement green on the exact head, Striker
Breaker and Merlin seam review on the exact head, and
rebase/recount as the stack below lands.  No merge, delete,
close or CI cancel is part of this slice, and PR159/PR162
are untouched.

## Test inventory

The ten new tests in the stacked audit class cover, by
name: clean audit receipt and verify
(`test_clean_audit_receipt_and_verify`), re-derivation with
watch and policy including tampered-watch refusal
(`test_audit_rederives_with_watch_and_policy`), encode-only
report auditing clean with rehashed claim flips caught
(`test_encode_only_report_clean`), fixture-as-live critical
(`test_fixture_as_live_critical`), forged claims critical
(`test_forged_claims_critical`), secret and path evidence
with no echo and no raw target
(`test_secret_path_no_echo_raw_target`), completeness with
missing receipts (`test_completeness_missing_receipts`),
partial and incomplete delivery naming
(`test_partial_and_incomplete_named`), dedupe, cooldown
and retry bounds (`test_dedupe_cooldown_retry_bounds`),
and plain words, describe caps and endpoint GET pure-read
parity (`test_plain_describe_endpoint_get_pure_read`).  The
neighbouring PR480 delivery, PR461 watch and PR452 audit
classes run alongside the new class so a plain-phrase,
dispatch or guard collision with any neighbour fails
loudly in the same run, and the full world_render file runs
locally in the partial tree with the result recorded in
the PR packet.
