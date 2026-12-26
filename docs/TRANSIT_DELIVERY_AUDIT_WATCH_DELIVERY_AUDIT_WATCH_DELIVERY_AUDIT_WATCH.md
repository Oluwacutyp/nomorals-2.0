# Transit audit-watch delivery audit-watch delivery audit watch

## Purpose and stack position

This document describes the transit audit-watch delivery audit-watch delivery audit watch, the audit-watch successor stacked on PR #189, exposed as the `transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` action on `route_place_chem` (actions 34 to 35, MEM_READ). PR #189 is the read-only audit of the PR #181 delivery seam: it recomputes delivery, channel, and dedupe hashes, names ack, nack, partial, retry, and dead-letter completeness, and mints a hash-bound audit receipt. A single audit is evidence after the fact. This action watches that audit across polls: it notices the poll where a new critical finding appears, dead letters grow, the live ack rate falls through a floor, a fixture sender starts claiming live, an ack starts claiming fixed, or the audit itself stops being derivable. It sends nothing, opens no socket, runs no scheduler, and persists nothing; the endpoint GET is a pure read by construction.

## Sealed hashed thresholds

Each poll carries a hashed watch spec built from the caller's label and thresholds: `audit_watch_ack_rate_floor`, `audit_watch_ack_rate_drop`, `audit_watch_dead_letter_growth`, and `audit_watch_finding_severities`. The spec rides in the receipt and binds it by hash, so a receipt issued under one set of thresholds cannot be quietly re-presented under another. When the previous receipt's spec differs from this poll's spec, the changed keys are named in the result (`spec_changed_named`, `spec_changed_keys`) rather than silently absorbed. Out-of-range thresholds refuse named; caps refuse, never clamp.

## Caller-owned previous receipt, hash-verified strict

The watch keeps no state of its own. `previous_audit_watch` accepts a whole previous watch result or receipt, or a whole PR #189 audit result or bare audit receipt as a baseline snapshot, as a dict or a JSON string. Hash verification is strict: the previous receipt's hash must recompute over its spec, previous hash, snapshot, and event names, and the carried snapshot's internal consistency is re-derived before any field is trusted — finding severities against the closed PR #189 vocabulary, dead letters against counts, ack rate against its denominator, the fixture-as-live flag against the finding codes, and the ack-claimed-fixed flag against the `ack_claimed_fixed` code. Tampered caller state is refused named, never compared unverified. Storing the next receipt and passing it back is the caller's act; the receipt says the watch state owner is the caller.

## Nine closed events

Events are derived, never asserted, from a closed vocabulary of nine: `baseline` for the first verified observation, `no_change` when nothing crossed a threshold, `new_finding` for finding codes new since the previous snapshot at a spec-named severity, `finding_resolved`, `dead_letter_growth` at or past the spec threshold, `ack_rate_drop` for a drop at or past the threshold or a live ack rate below the floor, `fixture_as_live` alarmed every poll while present, `recovered` after a rung-down poll, a clean verdict after attention or invalid, or a cleared fixture-as-live, and `rung_down` when the current audit could not be hash-verified or derived. Below-severity new findings are named in the below-threshold detail, never dropped silently, and dead-letter and ack-rate deltas are named even when they do not fire. A rung-down poll is never reported as `no_change`: comparison is not claimed, and the last comparable snapshot is carried forward so recovery still compares against it.

## Current audit, supplied or derived

A poll takes either `audit_result` — a PR #189 audit result or receipt, hash-verified strict, snapshot consistency re-derived, and cross-checked against the result's own finding codes, verdict, and validity so a result cannot wear a receipt belonging to a different audit — or `delivery_receipts` with optional `prior_delivery`, `audit_watch_result`, cooldown, and as-of epoch, and derives the current audit by re-running the PR #189 read-only audit. A derivation that fails is the named `rung_down` event, not a refusal and never `no_change`. No current input at all is bad input unless the call is verify-only. The receipt records which source produced the snapshot.

## Ack rate is live-only; ack is not fixed

The ack rate is acked rows over handed-off rows (acked plus received plus handed-off) from the audit counts, with the denominator and the channel-row rate named alongside; a zero denominator reports `ack_rate: null` named unknown, never a manufactured zero or one. Fixture receipts are counted separately and never raise the live rate. An ack still does not mean fixed: the snapshot carries `ack_claimed_fixed_named`, re-derived from the finding codes on every snapshot check, so a delivery chain that starts claiming its acks fixed the underlying findings surfaces as a critical new finding and stays named in every snapshot while it persists. Acking an alert can never launder that claim, or a fixture-as-live claim, into silence.

## Fixture is never live

A fixture sender claimed live, an external claim flag, or a fixture-as-live condition the chain failed to name are the fixture codes this watch alarms on every poll while present, with previously-present named so a continuing condition is distinguishable from a new one. Fixture acks are labelled fixture in the counts and are never counted as live delivery, in either direction, on any poll.

## Secret refusal without echo

Secret-shaped input anywhere in the current audit, previous receipt, verify receipt, delivery receipts, prior delivery, or audit-watch result is refused by path before any comparison, event, digest, or receipt can carry a credential. The value is never echoed. A watch tool that echoes a credential into its own receipt has become the leak it was watching for.

## Verify re-derives

A supplied `audit_watch_receipt` is verified two ways, reported separately and never upgraded: its hash must recompute over spec, previous hash, snapshot, and event names, and when the call carries a current poll, the re-derived spec, previous hash, snapshot, events, and receipt hash must match it exactly. Hash-only verification is named as such, with rederive-requires-current-poll named when no poll rides along. A rehashed forgery — events softened, snapshot rolled back, ack-claimed-fixed cleared — refuses by mismatch, because verify re-derives rather than trusting the receipt's own claims.

## Plain words and endpoint parity

Plain words reach the same action: "watch audit watch delivery audit watch delivery audit" and "monitor audit-watch delivery audit-watch delivery audit" parse to this action, and the ask path carries the audit result, previous receipt, thresholds, and verify receipt alongside as explicit parameters, so plain-word and direct calls are the same pure read. The Devon endpoint catalog names the action with its GET example; the endpoint injects no sender, so a GET cannot send, schedule, or persist anything. Status names the action, the nine events, and the MEM_READ receipt-only seam; sources names the local comparison provenance.

## Honesty bounds

The digests are unkeyed sha256: consistency, not authenticity. Anyone who can recompute a hash can mint a self-consistent audit or watch receipt, and only comparing digests against copies held through a trusted channel — which this organ deliberately does not invent — detects wholesale replacement. The clock is caller-supplied or the injected `now`; state is caller-owned; nothing is persisted or delivered by the organ. The census is unchanged at 1188 (no new tool; one new action on the existing organ), and the recount in the pull request is delta-derived and CI-unproven until exact-head measurement runs. Even a `no_change` poll proves only that two audit receipts are internally consistent under unkeyed sha256 and unchanged at threshold — not authenticity, not that any far side received anything, and never that the underlying audit findings are fixed. Fixture is never live; ack is never fixed.

## Reading a poll result

A poll result carries the events with per-event provenance, the event names in canonical order, the hashed spec and any spec keys that changed since the previous receipt, whether a previous receipt was present and what kind it was, the previous and current snapshots, the current source named as supplied, derived, or verify-only, the below-threshold detail, the rung-down flag and error when present, the verification block when a verify receipt rode along, and the hash-bound receipt the caller stores. The digest is a single escaped line naming the events, verdict, finding count, dead letters, and ack rate, and it repeats the two honesty bounds on every render: ack is not fixed, fixture is never live, receipt-only, no external send claimed. A reader who only ever sees the digest still cannot mistake a clean poll for a fixed underlying condition, because the digest refuses to say so.

## What a clean poll does and does not prove

A baseline or no-change poll over a clean audit proves a narrow, useful thing: the supplied or derived audit receipt recomputes under unkeyed sha256, its snapshot is internally consistent with the closed finding vocabulary and counts, it matches the previous comparable snapshot at the spec thresholds, and the previous state itself hash-verified before it was trusted. It does not prove the delivery chain was ever sent anywhere, that any far side received anything, that a fixture ack was live, that an ack fixed the underlying audit findings, or that the receipts were minted by anyone in particular. Those are different claims requiring different evidence — a trusted channel for authenticity, far-side proof for receipt, an operator action for a fix — and this organ names the absence of each rather than manufacturing it. That narrowness is the design: a watch that overclaims is worse than no watch, because it converts an unexamined chain into a confident record.

## Failure shapes, named

Every failure shape has a name and a place it surfaces. A malformed threshold or label refuses as bad input before any comparison. Secret-shaped input refuses by path, un-echoed. A tampered previous receipt refuses as a hash mismatch; a rehashed previous receipt whose snapshot contradicts its own codes or counts refuses as snapshot inconsistency; a previous receipt of the wrong kind refuses rather than being reinterpreted. A current audit that does not hash-verify, contradicts itself, wears a receipt belonging to a different result, or cannot be derived from the supplied delivery receipts is a rung-down poll with the error named and the previous snapshot carried. A verify receipt that does not recompute, or does not match the re-derived poll, reports hash-verified and rederived-verified separately so a partial pass is never upgraded. None of these paths sends, persists, schedules, or advances caller state silently; the caller decides what to store, and the receipt records what was compared.
