# Ceiling-pin audit watch delivery audit watch delivery audit watch

## Purpose and stack position

This document describes the ceiling-pin audit watch delivery audit watch delivery audit watch, the audit-watch successor stacked on PR #187. PR #187 is the read-only audit of the PR #180 delivery chain: it recomputes spec, receipt, payload, dedupe, delivery-id, and masked-recipient hashes, enforces the recipient-hash allowlist, names ack, nack, partial, retry, and dead-letter completeness, and mints a hash-bound audit receipt. A single audit is evidence after the fact. This organ is the watch over that audit: it notices the poll where a new critical finding appears, a recipient outside the sealed allowlist is delivered to, dead letters grow, the live ack rate falls, a fixture starts claiming live, or the audit itself stops being derivable. It sends nothing. There is no sender parameter, no transport, and no delivery path to misconfigure, because delivery is receipt-only by construction.

## Sealed thresholds

The watch spec is minted through `make_delivery_audit_watch_spec` and sealed under `spec_sha256`. It binds a watch id, an optional delivery-spec digest, four thresholds — `ack_rate_floor`, `ack_rate_drop`, `dead_letter_growth`, and `new_finding_severities` — and the enabled event set into one closed-shape spec. Hand edits refuse as `spec_hash_mismatch`; unknown fields, unknown events, and out-of-range thresholds refuse by name. A zero ack-rate-drop threshold refuses, because a watch that alerts on every poll is broken, not strict. The spec a receipt was issued under is the spec it is verified against, never a silently swapped one, and a previous receipt issued under a different spec refuses the observation rather than being compared across thresholds it never agreed to.

## Caller-owned previous receipt, hash-verified

The watch keeps no state of its own. Each observation takes the caller's previous watch receipt, verifies its closed shape, recomputes its `receipt_sha256`, and re-checks the carried snapshot's internal consistency before trusting a single field: finding severities, severity counts, verdict, ack rate and its denominator, dead letters, fixture flag, ack-claimed-fixed flag, recipient-breach flag, underlying fixture-as-live flag and count, and payload dead-letter count are all re-derived from the finding codes and counts. A tampered receipt, a rehashed-but-inconsistent snapshot, a wrong-spec or wrong-watch receipt, or a regressed caller clock refuses the observation by name and returns the previous state unchanged. The watch never advances on unverified state, and storing the next receipt is the caller's act.

## Nine closed events

Events are derived, never asserted, from a closed vocabulary of nine: `baseline` for the first verified observation, `no_change` when nothing crossed a threshold, `new_finding` for finding codes new since the previous snapshot at a spec-named severity, `finding_resolved`, `dead_letter_growth` at or past the spec threshold, `ack_rate_drop` for a drop at or past the threshold or a live ack rate below the floor, `fixture_as_live` critical and alarmed every poll while present, `recovered` after a rung-down poll, a clean verdict after attention or invalid, or a cleared fixture-as-live, and `rung_down` when the current audit could not be hash-verified or derived. Below-severity new findings are named in the receipt's below-threshold detail, never dropped silently. Events outside the spec's enabled set are still recorded with `alert: false`, so suppression is visible in the receipt rather than silent. A rung-down poll is never reported as `no_change`: comparison is not claimed, and the last comparable snapshot is carried forward so recovery still compares against it.

## Current audit, supplied or derived

An observation takes either a PR #187 audit receipt or result — hash-verified strict, snapshot consistency re-derived — or the delivery spec and chain, with optional watch receipt, as-of instant, and prior audit receipt, and derives the audit by re-running PR #187's read-only audit. A supplied audit whose receipt does not recompute, whose snapshot contradicts itself, or whose delivery spec does not match the watch spec's bound digest is a `rung_down` poll, not a comparison. The receipt records which source produced the snapshot, so a derived poll and a supplied poll are never confused after the fact.

## Recipient breach and underlying fixture, named never laundered

PR #187 added two honesty surfaces this watch trends explicitly. The snapshot carries `recipient_breach_named`, re-derived from the `recipient_not_allowlisted` and `recipient_masked_mismatch` finding codes, so a delivery to a recipient the sealed spec never authorized surfaces as a critical new finding the poll it appears and stays named in every snapshot while it persists. The snapshot also carries `underlying_fixture_as_live_named`, its count, and `payload_dead_letters_named`, re-derived from codes and counts on every snapshot check. The underlying named finding is info severity in the audit — delivering that alert honestly is correct behaviour — and here it is named in below-threshold detail when new, never upgraded to a live-delivery claim and never dropped. Acking an alert therefore cannot launder either condition into silence; both ride in the hash-bound watch receipt where a later reader can trend them. Raw recipient references never appear: only hashes and masked forms exist upstream, and this organ carries neither.

## Ack rate is live-only; ack is not fixed

`ack_rate` is `live_acked / deliveries` from the audit counts. Fixture acks never raise it, suppressed deliveries stay in the denominator, and a zero-delivery audit reports `ack_rate: null` named unknown, never a manufactured zero or one. An ack still does not mean fixed, and no event here claims the underlying watch outcome changed: a clean verdict with a perfect ack rate means the delivery record is consistent, never that the underlying condition is resolved. Fixture is never live, in either direction, on every poll.

## Secret refusal without echo

Secret-shaped strings anywhere in the spec, the current audit, the delivery chain, or the previous receipt refuse the whole observation by path only. The value never appears in an event, digest, receipt, render, or blocker, and state does not advance. A watch tool that echoes a credential into its own receipt has become the leak it was watching for.

## Receipt-only delivery

This organ sends nothing. There is no network, mail, webhook, or chat path in the module, no `--send`, `--plan`, `--apply`, `--write`, or `--out` flag, and every receipt carries `delivery.mode = receipt_only` with `external_send: false` and `delivered_by_organ: false`. Handing the receipt to a human or another system is the caller's act, and the receipt says so.

## Verify re-derives

`verify_delivery_audit_watch_receipt` does not trust the receipt's own claims. It checks shape, honesty, delivery, snapshot consistency, and the self-hash, then re-runs the observation from spec, previous receipt, and current audit or chain at the receipt's claimed `observed_at` and compares every field, so a rehashed forgery — events softened, outcome flipped, snapshot rolled back, recipient breach cleared — refuses as `watch_receipt_mismatch:<field>`. `verify_delivery_audit_watch_chain` checks a stored receipt sequence's linkage, sequence, spec binding, and clock monotonicity. Import refuses duplicate JSON keys, because a stored file carrying two values for one field is a smuggled second state.

## CLI

Watch and verify only; mint the spec through the Python API and store it caller-side. There is no `--make-spec` flag. Exit 0 when the observation outcome is `ok` or verify passes, exit 2 when it alerts, is blocked, or verify refuses, with named events and blockers either way. The next receipt is printed, `--json` for the machine form; storing and delivering it are the caller's acts, never this organ's.

## Honesty bounds

The digests are unkeyed sha256: consistency, not authenticity. Anyone who can recompute a hash can mint a self-consistent spec, audit receipt, or watch receipt, and only comparing digests against copies held through a trusted channel — which this organ deliberately does not invent — detects wholesale replacement. The clock is caller-supplied; the organ reads no wall clock. State is caller-owned; nothing is persisted or delivered by the organ, the census is never written (1187 unchanged), the ceiling stays None, and the schema-delegated baseline stays 16/171. Even a `no_change` poll proves only that two audit receipts are internally consistent and unchanged at threshold — not that anything was received by any far side, and never that the underlying outcome is fixed.
