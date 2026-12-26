# Ceiling-pin audit watch delivery audit watch delivery

Stacked on PR #170 (`anu/schema-ceiling-pin-audit-watch-delivery-audit-watch`).
PR #170 watches the PR #160 delivery audit and is deliberately
receipt-only: it sends nothing and says the caller must deliver.
This successor is that delivery seam, in the shape PR #147
established for the audit watch, built so the organ still owns
no transport of its own. Census is 1187, unchanged; the
delegated ceiling stays `None` — the pin is still owed, and
nothing here writes the census or raises a ceiling.

## Injected sender only

There is no network, mail, webhook, or chat client in
`nomorals/tools/ceiling_pin_audit_watch_delivery_audit_watch_delivery.py`
and no built-in send path at all. `attempt_delivery` calls
exactly one caller-injected callable, only after strict
authorization (`authorize is True` — truthy strings, `1`, and
other truthy values refuse by name), and a missing or
non-callable sender refuses (`sender_not_injected` /
`sender_not_callable`) instead of falling back to anything.
Planning sends nothing and needs no authorization; attempting
does. The CLI is plan/verify only: there is no `--make-spec`,
`--send`, `--apply`, `--write`, or `--out` flag. Mint the spec
through the Python API and store it caller-side.

## Sealed spec and allowlists

`make_delivery_spec` binds a watch id, an optional
audit-watch-spec digest, a channel allowlist drawn from the
closed channel vocabulary (`chat`, `email`, `webhook`, `sms`,
`pager` — naming a channel builds no transport for it), an
optional recipient-hash allowlist (at most 32 sha256 digests;
when non-empty, a recipient outside it refuses with
`recipient_not_allowlisted`), the deliverable watch outcomes,
a dedupe cooldown (capped, so a spec cannot suppress delivery
forever), and a bounded retry plan (`max_attempts` at most 5,
per-attempt backoff positive and capped, at least one backoff
per retry) under `spec_sha256`. Hand edits, unknown fields,
unknown channels/outcomes, and out-of-range bounds refuse by
name; the spec a receipt was issued under is the spec it is
verified against, never a silently swapped one.

## Masked/hashed recipients, never echoed

The caller names a recipient reference (or its precomputed
sha256); the organ hashes it immediately and only
`recipient_ref_sha256` plus its masked form `recipient_masked`
(`sha256:<first 8>…<last 4>`) ever appear in a spec, receipt,
render, blocker, or the envelope handed to the sender. The
sender closure resolves the hash to a real address on its own
side of the seam. Secret-shaped input (token/password/api-key/
bearer/private-key patterns) in a recipient ref, ack ref, or
sender result refuses by name with the value never echoed in
any receipt, render, blocker, or digest.

## Payload: closed-vocab audit-watch digest only

The payload is derived from the hash-verified PR #170 watch
receipt — its own import seam re-checks closed shape, receipt
hash, honesty, delivery mode, events, and snapshot internal
consistency before any field is read — and carries only closed
fields: watch id, spec/receipt digests, sequence, claimed
`observed_at`, outcome, rung-down flag, audit verdict, dead
letters, live-only ack rate, fixture-as-live flag, finding
codes (closed PR #160 vocabulary) with severity counts, and
event names/severities/alert flags. No event detail, no
blocker text, no free-form message ever leaves through this
seam. A rung-down poll carries its last comparable snapshot;
the payload names `rung_down: true` rather than laundering the
carried verdict into a current claim.

## Dedupe and cooldown

The dedupe key binds payload digest, channel, recipient hash,
and mode. Caller-owned previous delivery receipts are
hash-verified before trust; a repeat plan for an already-acked
key (`suppressed_duplicate_acked`), or any repeat inside the
spec cooldown (`suppressed_cooldown`), is recorded as a
suppressed receipt — visible, never sent, and the sender is
never called for it. Suppression is receipted, not silent.

## Hash-chained receipts, proof, ack is not fixed

Planned, attempted, acked, failed, dead-letter, and suppressed
receipts form one caller-owned chain: sequence, predecessor
digest, monotonic caller-supplied clock. Proof levels are
ordered `encoded < handed_off < received` and never move
backward for a delivery; `received` requires a hashed ack ref
and a live mode. An ack is never a fix: every receipt carries
`ack_means_fixed: false` and the underlying watch outcome
unchanged (`acked_not_fixed`), so acking a fixture-as-live or
dead-letter alert cannot launder the underlying audit-watch
outcome. Sender claims (ack, proof) are recorded as claims,
not proven.

## Bounded retry and dead-letter

A retryable failure records `next_retry_at` from the spec
backoff and the injected clock (the organ reads no wall
clock); retrying early refuses (`retry_not_due`), attempts are
capped by the spec, and exhaustion
(`dead_letter_exhausted`) or a non-retryable failure
(`dead_letter_non_retryable`) lands in dead-letter,
terminally. Sender exceptions and out-of-closed-shape sender
results become bounded named failures
(`sender_exception` / `sender_result_invalid`); the offending
value is never echoed.

## Fixture is labelled, never live

Fixture-mode attempts are stamped `fixture: true, live: false`
in every receipt, their proof is capped at `handed_off`
(`fixture_acked_never_live`), and a fixture ack never
suppresses a later live delivery of the same watch receipt —
the dedupe key binds mode, so fixture and live are distinct
deliveries.

## Verify re-derives

`verify_delivery_chain` recomputes payload digests, dedupe
keys, masked recipients, channel/recipient allowlist
membership, chain linkage, sequence, spec binding, clock
monotonicity, legal state transitions per delivery, proof
ordering, retry times from the spec backoff, fixture
labelling, ack-is-not-fixed, and cooldown consistency, and
re-derives the payload itself when the watch receipt is
supplied — a rehashed forgery (masked recipient swapped,
ack claimed fixed, linkage broken) refuses by field name.
Import is strict: duplicate JSON keys refuse, because a stored
file carrying two values for one field is a smuggled second
state.

## Honesty bounds

Digests are *unkeyed* sha256 — consistency, not authenticity;
anyone who can recompute a hash can mint a self-consistent
spec or chain, and only comparing digests against copies held
through a trusted channel (which this organ deliberately does
not invent) detects wholesale replacement. The clock is
caller-supplied; the organ reads no wall clock. State is
caller-owned; nothing is persisted by the organ, the census
is never written (1187 unchanged), and no ceiling is ever
raised (delegated ceiling `None`). Even an acked receipt
proves only that the injected sender claimed ack — not that
anything was received by any far side, and never that the
underlying audit-watch outcome is fixed.

## CLI

Plan and verify only:

    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery \
        --spec-json spec.json --watch-receipt-json watch.json \
        --channel chat --recipient-ref-sha256 <hex64> --now 1767225600
    python3 -m nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery \
        --spec-json spec.json --verify-chain-json chain.json

Exit 0 on a planned/verified receipt, exit 2 on refusal or
suppression, with named blockers either way (`--json` for the
machine form). Attempting a delivery needs an injected sender
and therefore happens in caller code, never from this CLI.

## Recount note

README/SUITE_RUNTIME recount numbers in this PR are
delta-derived from the added module/test files and are named
CI-unproven until the exact-head measurement run and CI
complete; they are not a claim that the full suite has run.


## Appendix: receipt states

### `planned`

Proof level: `encoded`. attempt_in_flight follows only under strict authorize with an injected sender. The receipt binds sequence, predecessor digest, spec digest, channel, recipient hash and masked form, payload and payload digest, dedupe key, attempt bounds, planned/recorded times from the caller-supplied clock, honesty block, and its own `receipt_sha256` over every other field. Verification recomputes each of those bindings; a receipt that merely re-hashes a softened field still refuses when the field contradicts the spec, the payload derivation, the masked recipient derivation, the transition table, or the cooldown arithmetic.

### `attempted`

Proof level: `encoded or prior proof`. chained before the sender is called, so a crash mid-send still leaves evidence. The receipt binds sequence, predecessor digest, spec digest, channel, recipient hash and masked form, payload and payload digest, dedupe key, attempt bounds, planned/recorded times from the caller-supplied clock, honesty block, and its own `receipt_sha256` over every other field. Verification recomputes each of those bindings; a receipt that merely re-hashes a softened field still refuses when the field contradicts the spec, the payload derivation, the masked recipient derivation, the transition table, or the cooldown arithmetic.

### `acked`

Proof level: `handed_off or received`. ack_means_fixed stays false; underlying outcome unchanged. The receipt binds sequence, predecessor digest, spec digest, channel, recipient hash and masked form, payload and payload digest, dedupe key, attempt bounds, planned/recorded times from the caller-supplied clock, honesty block, and its own `receipt_sha256` over every other field. Verification recomputes each of those bindings; a receipt that merely re-hashes a softened field still refuses when the field contradicts the spec, the payload derivation, the masked recipient derivation, the transition table, or the cooldown arithmetic.

### `failed`

Proof level: `handed_off`. next_retry_at from spec backoff plus injected clock; early retry refuses. The receipt binds sequence, predecessor digest, spec digest, channel, recipient hash and masked form, payload and payload digest, dedupe key, attempt bounds, planned/recorded times from the caller-supplied clock, honesty block, and its own `receipt_sha256` over every other field. Verification recomputes each of those bindings; a receipt that merely re-hashes a softened field still refuses when the field contradicts the spec, the payload derivation, the masked recipient derivation, the transition table, or the cooldown arithmetic.

### `dead_letter`

Proof level: `handed_off`. terminal: exhausted or non-retryable; a new plan is a new delivery, not a resurrection. The receipt binds sequence, predecessor digest, spec digest, channel, recipient hash and masked form, payload and payload digest, dedupe key, attempt bounds, planned/recorded times from the caller-supplied clock, honesty block, and its own `receipt_sha256` over every other field. Verification recomputes each of those bindings; a receipt that merely re-hashes a softened field still refuses when the field contradicts the spec, the payload derivation, the masked recipient derivation, the transition table, or the cooldown arithmetic.

### `suppressed`

Proof level: `encoded`. duplicate-acked or cooldown; sender never called; suppression receipted. The receipt binds sequence, predecessor digest, spec digest, channel, recipient hash and masked form, payload and payload digest, dedupe key, attempt bounds, planned/recorded times from the caller-supplied clock, honesty block, and its own `receipt_sha256` over every other field. Verification recomputes each of those bindings; a receipt that merely re-hashes a softened field still refuses when the field contradicts the spec, the payload derivation, the masked recipient derivation, the transition table, or the cooldown arithmetic.
