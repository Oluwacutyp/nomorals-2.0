# Ceiling-pin audit-watch delivery (stacked on PR #325)

## Purpose

This successor is the delivery layer over the PR #325 audit-watch receipts. The audit watch notices and records; it deliberately sends nothing. This layer plans and, only through a caller-injected sender under strict authorization, attempts delivery of the closed-vocabulary watch digest, and receipts every state transition in a caller-owned hash chain. It owns no transport: there is no built-in sender, no socket, no mail, webhook, chat, or file client in the organ, and no surface flag that can conjure one. Where a surface cannot inject a sender (the CLI for the pin organ; the HTTP endpoint for the transit organ), the result is encode-only and named as such: sender_not_injected, rung_down named where the underlying watch was rung down, proof level encoded, and no external send claimed. Encoded is not handed off, handed off is not received, and received is not acked; the four proof levels are distinct claims and are never conflated or rounded up.

## Hash-verified watch input

The watch receipt is verified before any field is trusted: closed shape, kind, honesty block, snapshot internal consistency, and the receipt hash are all recomputed through the PR #325 organ's own strict import seam. A tampered, rehashed-but-inconsistent, wrong-seam, or wrong-kind receipt refuses by name and the sender is not called; nothing is encoded from unverified event text. Events supplied alongside the receipt must match the hash-bound event names in order; a bare receipt carries names only, with detail absent named rather than invented. The payload that leaves through the seam is only the closed-vocabulary digest: watch identity and digests, sequence, claimed observation time, outcome, rung-down naming, event names with severities and alert flags, finding codes, verdict, dead letters, ack rate, fixture-as-live and ack-claimed-fixed flags, below-threshold movement naming, and the partial/proof/movement counts. No event detail, no blocker text, and no free-form message ever leaves through this seam, so caller-controlled text cannot forge lines or markup in a rendered alert.

## Sealed spec and allowlists

Delivery is governed by a sealed specification binding the watch identity, an optional watch-spec digest, a channel allowlist drawn from a closed channel vocabulary, an optional recipient-hash allowlist, the deliverable outcomes, a dedupe cooldown, and a bounded retry plan (maximum attempts and per-attempt backoff) under a spec hash. Hand edits, unknown fields, unknown channels or outcomes, and out-of-range caps refuse by name; caps refuse named and are never clamped. Naming a channel builds no transport for it; the injected sender is the transport, and a channel outside the allowlist refuses before any sender call.

## Masked and hashed targets

Recipients and targets are masked and hashed only. The caller names a recipient reference or its precomputed sha256; the organ hashes it immediately and only the digest and its masked form ever appear in a spec, receipt, render, blocker, status surface, or the envelope handed to the sender. The sender closure resolves the hash to a real address on its own side of the seam. A recipient outside the sealed allowlist refuses by name. Secret-shaped input anywhere (spec, watch receipt, prior chain, recipient reference, target, ack reference, sender result) refuses by path or name with the value never echoed in any event, receipt, render, blocker, or error.

## Strict authorization and injected sender only

Attempting delivery requires strict boolean authorization: authorize is True, exactly. Truthy values such as the string "true", the number 1, or a non-empty list refuse by name as non-boolean, and a missing or non-callable sender refuses instead of falling back to anything. Planning needs no authorization and sends nothing. The sender receives only the closed payload, channel, mode, attempt number, dedupe key, and the recipient reference hash. Its claims are validated against a closed shape, hashed where they name references, and recorded as claims, not proven facts.

## Dedupe and cooldown, caller-owned

State is caller-owned. Prior delivery receipts are hash-verified before they are trusted for dedupe, cooldown, or chain linkage; a tampered prior, or a receipt from another seam, refuses by name rather than suppressing a real delivery. The dedupe key binds payload, channel, recipient hash, and mode. A repeat plan for an already-acked key, or any repeat inside the sealed cooldown, is recorded as a suppressed receipt and the sender is never called for it; suppression is visible, never silent. Only rows the sender seam accepted (handed off or above) count as delivered for dedupe: an encoded-only, suppressed, or nacked row must not suppress a real retry. A fixture ack never suppresses a later live delivery of the same watch receipt.

## Hash-chained ack, nack, and partial receipts

Planned, attempted, acked, partial, failed (nack), dead-letter, and suppressed receipts form one caller-owned hash chain with sequence, predecessor digest, and a monotonic caller-supplied clock. An attempted receipt is chained before the sender is called, then an acked, partial, failed, or dead-letter receipt after it. A sender-claimed partial ack is its own non-terminal state with bounded retry, never rounded up to acked, and partial proof is never acked proof. Proof levels are ordered encoded, handed_off, received, acked, and never move backward for a delivery; received and acked each require a hashed ack reference and a live mode, and acked proof only ever sits on an acked receipt.

## Bounded retry and dead-letter

A retryable failure records the next retry time from the sealed backoff and the injected clock; the organ reads no wall clock. Retrying early refuses by name, attempts are capped by the spec, and exhaustion or a non-retryable failure lands in dead-letter, terminally. Dead-letter channel names and reasons are named in the result, never hidden inside a generic failure. The retry budget is not silently extended, and a dead-lettered delivery cannot be re-attempted through this seam.

## Fixture is labelled, never live; ack is never fixed

Fixture-mode attempts are stamped fixture true and live false in every receipt, their proof is capped at handed_off, and a fixture ack is dispositioned fixture-acked-never-live. A fixture claiming live in the underlying watch is carried as fixture_as_live, alarmed, and never counted as live delivery. An ack is never a fix: every receipt carries ack_means_fixed false and the underlying watch outcome unchanged, so acking a fixture-as-live or dead-letter alert cannot launder it into a resolved finding.

## Verify re-derives

Verification is a pure read. It recomputes payload digests, dedupe keys, recipient masks, chain linkage, legal state transitions, proof ordering, retry times, and cooldown consistency, and re-derives the payload itself when the watch receipt is supplied, so a rehashed forgery refuses by field name. A supplied delivery receipt is hash-recomputed and shape-checked with no sender consulted and nothing encoded or sent; forged authority (an edited event list, a proof level promoted without an ack reference, a fixture row claiming live) refuses named. Verify never advances state.

## Honesty bounds

Digests are unkeyed sha256: consistency, not authenticity, named in every spec and receipt. Authenticity is not proven without a key or a trusted channel. The clock is caller-supplied and not proven. The sender is caller-injected and its ack and proof claims are recorded as claims. State is caller-owned; nothing is persisted by the organ, no scheduler is claimed, and no external send is claimed by the organ itself: handoff, when it happens, is the injected sender's act, receipted here. The census is never written by this organ (1187, ceiling None, baseline 16/171 unchanged) and no ceiling is ever raised. Recounts in the accompanying documentation are delta-derived and CI-unproven, named as such; the exact-head measurement run is the evidence, and a queued run is not a green run.

## Surfaces

The CLI is plan and verify only; there is no send flag to pass. Planning prints sender_not_injected_named, cli_plan_only_named, surface_plan_only_named, and rung_down_named, then the planned or suppressed receipt. Verify re-derives the chain from the sealed spec and, when supplied, the watch receipt. Attempting a delivery needs an injected sender and strict authorization in caller code, never from this CLI. Exit 0 on a planned or verified receipt, exit 2 on refusal or suppression, with named blockers either way. Census 1187 unchanged, ceiling None, baseline 16/171; no tool registered, nothing persisted or sent by the organ, clock caller-supplied.

## Failure naming

Every refusal is named: spec hash mismatch, watch receipt invalid, watch identity or spec mismatch, outcome not deliverable, channel unknown or not allowlisted, recipient missing, malformed, or not allowlisted, secret-shaped input refused at a named path, mode unknown, clock invalid or regressed, authorization required or not strict boolean, sender not injected or not callable, no planned delivery, delivery terminal, mode mismatch, retry not due, and the chain family (sequence broken, broken linkage, hash mismatch, spec mismatch, clock regression, honesty mismatch, state unknown, transition invalid, proof regression, received without ack, acked without ack reference, fixture claimed live, ack claimed fixed, payload invalid or hash mismatch, dedupe mismatch, retry time mismatch, cooldown violation, attempt invalid). Import refuses duplicate JSON keys by name. Blockers are closed-vocabulary and machine-checkable; a blocker outside the vocabulary is itself a defect.

## What this does not claim

This layer does not claim that any far side received anything beyond the sender's recorded claim, that an acked alert is fixed, that a fixture delivery was live, that a quiet poll means nothing moved (below-threshold movement is named and carried), that a rung-down watch poll is a no-change poll, or that hash consistency is authenticity. It does not persist, schedule, retry on its own, or send on its own. Those bounds are the product: a delivery seam whose receipts can be re-derived by anyone holding the spec, the watch receipt, and the chain, and whose silences are named rather than hidden.
