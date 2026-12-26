# Schema ceiling-pin delivery-of-audit-watch + verify over PR #747 receipts

Stacked on PR #747 (head `b8fcfa78fed275f95b62209181d290c1f524ce6e`), the
read-only delivery audit + audit-watch + verify over PR #728 delivery
receipts. PR #747 deliberately sends nothing and named delivery of its
audit-watch alerts as owed next; this successor is that delivery seam,
plus exact verify, in `nomorals/tools/scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery.py` (filename abbreviates
`ceiling_pin_` to `scp_` and three `audit_watch` segments to `aw`; the
unabbreviated chain name exceeds the 255-byte filename limit once the
test-file prefix is added). No tool is registered by this module. Census
**1187** unchanged, delegated ceiling **None** (never blind-pinned; the
exact delegated ceiling pin is still owed from a CI artifact), baseline
**16/171** unchanged, ceilings never raised, census never written.

Honesty first: PR #728's +26 tests, run locally in the PR #747 lane,
pass 24/26. The two failures are carried named here, not claimed fixed
and not fixed in place by this layer: `test_verify_rehashed_forgery_refuses`
reseals an already-`ok` outcome (a no-op forgery verify correctly
accepts) and `test_cli_plan_verify_only_no_send` expects a
`sender_not_injected_named=true` line JSON mode does not print. This
successor's own CLI test asserts plan-only naming in the mode that
prints it; that does not retro-fix PR #728. Fixture is never live and
ack/watch/audit/delivery is never fixed: `fixed_claimed=false` and
`external_send_claimed=false` ride in every spec, receipt, render and
CLI plan/verify output. Receipt-only from the organ itself; handoff,
when it happens, is the caller-injected sender's act, receipted here.

## Summary-only delivery to an injected sender

`attempt_delivery(spec, watch_receipt, chain, sender=..., authorize=...,
now=...)` calls exactly one caller-injected callable, only after strict
authorization (`authorize is True`; truthy `1` or `"yes"` refuse by name
as `authorization_not_strict_bool`, missing authorization refuses as
`authorization_required`). A missing sender refuses `sender_not_injected`
and a non-callable refuses `sender_not_callable`; there is no built-in
send path, no network/mail/webhook/chat client in the module, and no
`--send` flag -- plan-only is named in honesty
(`plan_only_named=cli_plan_verify_only_no_send_flag`), in render output,
and in CLI output (`cli_plan_verify_only=true`,
`sender_not_injected_named=true`). The envelope handed to the sender is
summary-only: the closed-vocab watch digest payload, channel, masked
recipient hash and dedupe key. No inline detail, no event detail, no
blocker text and no free-form message ever leaves through this seam; a
payload resealed with an inline `detail` field refuses verify as
`chain_payload_invalid` because the payload field set is closed.

## Sealed spec, allowlists, caps refuse named

`make_delivery_spec` binds a watch id, an optional PR #747 watch-spec
digest, a channel allowlist from the closed vocabulary
(chat/email/webhook/sms/pager), an optional recipient-hash allowlist,
deliverable outcomes (ok/alert), a dedupe cooldown and a bounded retry
plan (max attempts, per-attempt backoff) under `spec_sha256`. Hand edits
refuse by name (`spec_hash_mismatch`, unknown/missing field names);
caps refuse named, never clamp: attempts above the cap, cooldown or
backoff above their caps, unknown channels and unknown outcomes each
refuse with their own blocker. Recipients are masked/hashed only: the
caller names a reference or its precomputed sha256 and only
`recipient_ref_sha256` plus its masked form appear in spec, receipt,
render, blocker or sender envelope. Secret-shaped input anywhere --
spec, watch receipt, prior chain, recipient ref, ack ref, sender result
-- refuses by path/name with the value never echoed, including a sender
exception whose message is secret-shaped.

## Payload: closed digest, dirty advisory never gate

`watch_digest_payload` derives the payload only after the PR #747
audit-watch receipt passes its own strict import seam (closed shape,
honesty, `receipt_sha256`), before any field is read; a tampered watch
receipt refuses `watch_receipt_invalid` before any sender call. Only
closed fields survive: watch id, spec/receipt digests, sequence, claimed
`observed_at`, outcome, rung-down naming, event names/severities/alert
flags, finding codes, verdict, dead letters, ack rate, blocker count,
the fixture-as-live / ack-claimed-fixed / recipient-breach flags (never
laundered), counts, and every below-threshold delta. A dirty advisory --
alert outcome, rung-down naming, breach/fixture/ack-as-fixed flags in
the summary -- is carried named and never gates planning by itself
(`dirty_advisory_never_gate=true`); only the sealed spec's deliverable
outcomes, channel allowlist and recipient allowlist gate, each refusing
by name (`outcome_not_deliverable`, `channel_not_allowlisted`,
`recipient_not_allowlisted`).

## Int-or-null deltas, newest naming level

Every PR #747 below-threshold movement delta rides in the payload
int-or-null, present-or-null-unknown, never zero-filled: receipt-count,
recipient-breach, partial-retry-pending, payload-counts present/unknown,
their totals, and every count-delta / count-total-delta naming delta
including the newest
`count_total_delta_delta_delta_delta_delta_named_delta_named`. An int
means a comparable previous snapshot existed; `null` named unknown means
baseline or rung-down, and a resealed payload zero-filling a null delta
refuses in plan and in verify alike (`chain_payload_invalid`). The
verdict-transition and chain-head-changed namings ride bool-or-null the
same way. Counts are carried closed and re-derived: dead letters and
ack rate recompute from the counts (fixture receipts make the rate
unknown, never manufactured), recipient-breach count and code agree
exactly and an acked count never clears the breach flag, payload counts
present plus unknown never exceeds receipts tallied with unknown above
zero exactly when its info code is named, positive totals require their
counts, and every count-total naming level including
`count_total_delta_delta_delta_delta_delta_named` never exceeds the
receipts it was tallied over -- a resealed watch receipt inflating that
level refuses before planning. Partial is never acked; fixture is never
live; counts present-or-null-unknown on a rung-down poll with no
comparable snapshot, with every delta null beside them.

## Chain, dedupe, retry, proof ordering

Planned, attempted, acked, partial, failed (nack), dead-letter and
suppressed receipts form one caller-owned hash chain: sequence,
predecessor digest, monotonic caller-supplied clock (the organ reads no
wall clock). The dedupe key binds payload, channel, recipient hash and
mode; caller-owned prior receipts are hash-verified before trust, a
repeat for an already-acked key or inside the spec cooldown is recorded
as a suppressed receipt (`suppressed_duplicate_acked` /
`suppressed_cooldown`) and the sender is never called for it --
suppression is visible, never silent. A sender-claimed partial ack is
its own non-terminal state with bounded retry, never rounded up to
acked; retrying early refuses `retry_not_due`, attempts are capped by
the spec, and exhaustion or a non-retryable failure lands in dead-letter
terminally. Proof levels are ordered `encoded < handed_off < received <
acked`, four distinct claims never conflated and never moving backward;
received and acked proof each require a hashed ack ref and a live mode,
and acked proof only ever sits on an acked receipt. Fixture-mode
attempts stamp `fixture: true, live: false`, proof capped at
`handed_off`, disposition `fixture_acked_never_live`, and a fixture ack
never suppresses a later live delivery of the same watch receipt. Every
receipt carries `ack_means_fixed: false` and the underlying watch
outcome unchanged, so acking a fixture-as-live or dead-letter alert
cannot launder it.

## Verify re-derives; forgery, inline, no sender hash refuse

`verify_delivery_chain` recomputes payload digests, dedupe keys,
recipient masks, chain linkage, legal state transitions, proof
ordering, retry times and cooldown consistency, and re-derives the
payload itself when the watch receipt is supplied. Three refusal shapes
are tested by name: a rehashed forgery (payload outcome flipped and
every hash resealed) refuses because re-derivation disagrees; an inline
detail field resealed into the payload refuses `chain_payload_invalid`
because the payload is summary-only and closed; and a sent/acked claim
without the sender ack hash (ack ref removed, receipt resealed) refuses
`chain_acked_without_ack_ref` / `chain_received_without_ack`. Import and
export are strict: duplicate JSON keys refuse, non-object/non-list
imports refuse by name, and a spec round-trips only through its sealed
shape. Digests are unkeyed sha256 -- consistency, not authenticity --
the clock is caller-supplied, and sender claims (ack, proof) are
recorded as claims, not proven.

## CLI plan/verify only

The CLI makes specs, plans deliveries and verifies chains; it cannot
attempt a delivery because attempting needs an injected sender in caller
code. Plan and verify output name `sender_not_injected_named=true`,
`cli_plan_verify_only=true`, `external_send_claimed=false` and
`fixed_claimed=false`, plus rung-down naming on plan. `--send`,
`--apply`, `--write` and `--plan` are not flags and exit as argument
errors. Exit 0 on a planned/verified receipt, exit 2 on refusal or
suppression, with named blockers either way. Nothing is persisted by
the organ; state is caller-owned.

## Census, ceiling, recount, owed

Census 1187 unchanged, delegated ceiling None -- never blind-pinned
and never raised; the exact delegated ceiling pin remains owed from a
CI measurement artifact on an exact head, and the measurement entry
added here keeps the ceiling-None branch naming that debt
(`...-owed:exact-head-artifact`) instead of inventing a number.
Baseline 16/171 unchanged. Registry census gains a comment only;
measurement workflows gain the new test file. Recount is delta-derived
and CI-unproven until exact-head measurement runs: +28 test functions,
the counted Python lines and files named in the PR body, README and
SUITE_RUNTIME totals moved by exactly those deltas and no more. Owed
next: exact-head measurement green (queued is not green), Striker
Breaker and Merlin seam exact-head clear, the audit-of-this-delivery
successor, and rebase/recount after the stack below lands. PR #728's
two named failures remain carried, not fixed, until their own lane
repairs them.
