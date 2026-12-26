# SCP delivery of audit-watch over PR #933

Delivery-of-audit-watch over PR #933, the alternating
successor layer. PR #933 (head
f1f013df7b19654ac5cac6a6a15b7a0f15cf38ef, branch
anu/scp-audit-watch-of-delivery-pr839) is the sealed-spec
schema audit + audit-watch + watch-delivery over PR #915
watch-delivery receipts; it deliberately deferred delivery
of its own audit-watch summary as a standalone layer. This
successor is that delivery layer: a sealed delivery spec,
plan-only and injected-sender attempt receipts over one
hash-verified PR #933 watch receipt, and exact chain
verification. Audit of this delivery is owed next;
ack/watch/audit/delivery is never a fix, and no state in
this layer claims otherwise.

Honesty, always: external_send_claimed=false,
fixed_claimed=false, gating_authorized=false in spec,
payload, receipt, result, render and CLI JSON. There is
no built-in sender, socket, queue client or external send
in this module: the only sender is a receipt-only injected
callable supplied by the caller, called only when
authorized is exactly True (strict bool; 1 and "yes" are
not authorization), the spec mode is live, and the sender
is callable. No sender, a non-callable sender, non-True
authorization, or fixture mode each produce a plan-only
receipt with the cause named (sender_not_injected_named,
sender_not_callable, not_authorized_named,
fixture_sender_never_called) and the sender is never
called. A sent/acked status therefore means only that an
injected sender reported that outcome for this payload
hash; it is never evidence of an external send by this
code, and fixture mode is never live.

Payload derivation is summary-only. watch_digest_payload
re-checks the PR #933 watch receipt field set, kind and
version, its unkeyed sha256 receipt hash, its exact
honesty block, and its closed events with severity and
alert re-derived from the predecessor EVENTS table (a
rehashed event with a forged severity refuses). Snapshot
totals and severity counts are carried present-or-null,
never zero-filled: a zero total beside a null, or any
zero-filled total, refuses named as watch_totals_invalid,
because the predecessor mints totals as count-or-null and
a zero is therefore a forgery shape, not data. Finding
codes must belong to the predecessor closed FINDINGS set.
The inline watch receipt and its snapshot are never
carried into a delivery receipt; only the watch receipt
hash, audit_id, outcome, rung_down flag, closed events,
finding codes, totals, severity counts, chain_valid,
chain blockers, delivery/audit modes and acked_keys are
carried, under this layer's own honesty block.

A rung-down watch (snapshot null, outcome rung_down)
still digests and is delivered as a named alarm, never
rounded quiet and never gated: totals and severity
counts stay null in the payload, rung_down stays true,
and the rung_down event stays in the closed event list.
Dirty watch state is likewise delivered named; this
layer has no gate, no threshold and no suppression of
bad news. The only suppressions are duplicate delivery
of the same delivery key (duplicate_suppressed, cause
duplicate_delivery_key_named) and cooldown suppression
(cooldown_suppressed) inside the sealed cooldown window,
both minted as suppressed receipts so the suppression
itself is auditable, never silent.

Delivery and dedupe keys re-derive from spec hash +
payload hash + channel + recipient reference; verify
re-derives them and a rehashed key mismatch refuses
(delivery_key_mismatch). Chain verification is exact:
sequence, previous-receipt link, receipt hash, honesty,
payload field set/kind/honesty, payload hash, channel
and recipient allowlists, state transitions, proof
ordering (encoded < handed_off < received < acked),
partial never acked, acked requires ack proof and an
ack reference, duplicate acked delivery of one key
refuses, fixture chains may contain only planned or
suppressed encoded receipts, and plan-only receipts may
not carry a sender result hash. A rehashed forgery that
flips fixed_claimed, external_send_claimed or
gating_authorized refuses as forged_claim_present; the
verify path is not a no-op over rehashed input.

Retry is bounded by the sealed max_attempts cap (cap 5,
refused named above it, never clamped) into dead_letter;
cooldown is capped at 604800 seconds, refused named
above it, never clamped. Sender exceptions and
secret-shaped or malformed sender results are rung-down
named (sender_rung_down, sender_result_invalid_named)
into nack_failed or dead_letter by attempt count; the
sender result is hashed, never inlined, and secret-shaped
input anywhere (spec, watch, channel, recipient, sender
result) refuses named as secret_like_input_refused and is
never echoed in results, renders or CLI output.
Recipient references are hex64 allowlisted and masked in
receipts. Caps on chain length (500) and recipients (64)
refuse named. Unkeyed sha256 throughout is consistency,
not authenticity: it proves a receipt was not altered
since sealing by whoever sealed it, nothing more.

The CLI is plan/verify only: --spec-json with
--watch-json, --channel, --recipient-ref, optional
--chain-json and --now mints a plan-only receipt; or
--verify-chain-json with --spec-json verifies a chain.
There is no --send, --apply or --write flag, the CLI
never injects a sender, and its JSON always names
sender_not_injected_named=true alongside
external_send_claimed=false, fixed_claimed=false and
gating_authorized=false. Import is strict JSON with
duplicate keys refused named; export is the sealed
receipt chain only.

Carry-forward honesty (not fixed here): PR #728's +26
tests stand at 24/26 with failures
test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send named, not claimed
fixed; this layer touches no PR #728 file, and its own
forgery/CLI tests assert the non-no-op shapes (a
rehashed non-ok forgery refuses; CLI JSON names
sender_not_injected_named=true).

Census and ceilings: this module registers no tool, so
the tool census stays 1187 and the same tool surface is
preserved. The delegated ceiling stays None: the exact
pin is still owed from a CI artifact and is never
blind-pinned or raised here. Baseline 16/171 is
unchanged, ceilings are never raised, and the registry
census file gains only a comment recording this layer.
The measurement workflows gain this layer's test file,
and the measurement report gains a delegated-ceiling
entry that names the pin as owed while the ceiling is
None. Test-count recount is delta-derived and
CI-unproven (+22 tests, 62,059 -> 62,081); full-tree and
exact-head CI proof is owed, and a queued measurement
run is not green. Stacked unmerged on PR #933; rebase
and recount after the stack below lands; Striker
Breaker and Merlin seam exact-head clear owed. No merge,
delete, close or cancel is performed by this layer.


## Receipt shapes

Spec kind scp_delivery_of_audit_watch_pr933_spec, payload
kind scp_delivery_of_audit_watch_pr933_payload, receipt
kind scp_delivery_of_audit_watch_pr933_receipt, all
version 1 and sealed with unkeyed sha256 over the
canonical JSON body. States are planned, attempted,
acked, partial, nack_failed, dead_letter and suppressed;
terminal states are acked, dead_letter and suppressed.
Proof levels are encoded, handed_off, received and
acked, in that order, and proof never regresses within
one delivery key except for plan-only receipts, which
stay encoded. Sender statuses accepted from an injected
sender are delivered, handed_off, received, acked,
partial, nacked and failed; acked without a well-formed
ack reference does not mint an acked receipt. Channels
are chat, email, webhook, sms and pager, allowlisted by
the sealed spec. Every blocker this layer emits is a
closed named blocker (or a spec/receipt unknown/missing
field prefix), checkable through
is_known_delivery_blocker, so a caller can distinguish a
named refusal from an unexpected string.

## What this layer does not do

It does not send anything, schedule anything, retry on
a timer, persist receipts, read the network, read the
clock except through the caller-supplied now, or decide
that any finding is fixed, gated, cleared or closed. It
does not re-audit PR #915 receipts and does not re-derive
PR #933 audit snapshots; it consumes exactly one sealed
PR #933 watch receipt and proves its own delivery chain.
The next alternating layer, audit of this delivery, is
owed and must recount these receipts present-or-null
through this layer's verify, exactly as this layer
consumed the watch receipt through its hash, honesty and
closed-event checks. Until that audit exists, delivery
here is a claim about an injected sender's report, never
about the underlying findings.

## Test coverage

Twenty-two tests cover: plan-only naming with no send
claim and masked recipient; summary-only payload with
present-or-null totals and severity counts; rung-down
watch delivered named with null totals; duplicate plan
suppression; cooldown suppression; acked attempt with
cause ack_is_not_fixed and summary-only sender input;
partial never acked; no-sender, non-callable and
non-strict-bool authorization all plan-only with the
sender never called; fixture never live and a forged
fixture acked receipt refusing verify; dead letter at
the sealed attempt cap; sender exception and
secret-shaped sender result rung down without echo;
rehashed honesty forgery refusing verify; rehashed
delivery-key mismatch refusing; duplicate acked
delivery refusing; watch tamper, forged watch honesty,
forged event severity and zero-filled totals refusing
payload derivation; spec caps refusing named never
clamped; channel and recipient allowlists; secret input
refused without echo; strict import/export including
duplicate JSON keys; CLI plan/verify only with
sender_not_injected_named=true and no --send flag;
render honesty; and README, SUITE_RUNTIME, ARCHITECTURE
and this document each asserted over 10KB with census
1187 present. Local partial-tree results and the
predecessor carry-forward failures are reported in the
pull request body exactly as measured; nothing local is
claimed as full-tree or CI proof.

## Alternation invariant

The schema chain alternates audit-watch and delivery so
that no layer both produces a summary and vouches for
its own delivery: PR #788 audited and watched, PR #816
delivered that watch, PR #915 audited that delivery and
watched the audit, PR #933 audited PR #915's watch
delivery and watched again, and this layer delivers the
PR #933 audit-watch summary without auditing itself.
Each layer consumes only sealed receipts from the layer
below, re-derives every key and hash it relies on, names
every suppression, rung-down and refusal, and leaves the
next layer a receipt chain it can recount present-or-null
without trusting this layer's prose. That invariant, not
any single receipt, is what the stack proves.



Successor note (stacked on PR #933): this delivery layer delivers the PR #933 audit-watch summary only; audit of this delivery is owed next, and ack/watch/audit/delivery is never fixed. Recount delta-derived CI-unproven (+22 tests 62,151->62,173); census 1187 unchanged, delegated ceiling None (never blind-pinned or raised), baseline 16/171 unchanged. Fixture is never live, receipt-only injected sender, unkeyed sha256 is consistency not authenticity, secret refusal no echo, caps refuse named never clamp, totals present-or-null never zero-filled.
