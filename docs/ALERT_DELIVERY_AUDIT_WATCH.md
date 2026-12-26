# Proof alert delivery audit watch

`alert_delivery_audit_watch` compares one audit poll against caller-owned previous state. `alert_delivery_audit_watch_verify` re-derives the receipt. Receipt-only: no scheduler, no persistence, no external send, no publish/deploy. The caller owns the receipt and passes it back as previous state on the next poll; this organ stores nothing between calls.

## Honesty contract

- Fixture is never live; an acknowledgement is never a fix; a clean audit over supplied evidence is not proof anything was delivered, deployed or published.
- The receipt hash is unkeyed: recomputation proves internal consistency and tamper-evidence against an anchored hash, never authenticity, signature or authority. Forged authority claims are refused by name.
- Previous state is hash-verified strict before any comparison. Tampered or inconsistent previous state is refused named and never compared unverified, never silently re-baselined.
- Thresholds are sealed into a hashed spec. Changing a threshold changes the spec hash and is named `spec_changed` on the next poll; it never silently re-baselines history.
- A current audit that cannot be derived or does not recompute is a named `rung_down` event: comparison is not claimed, and the last comparable snapshot is carried forward so recovery still compares against real state.
- Secret-shaped or path-shaped input is refused by field path without echoing the value, before any comparison runs.
- Caps refuse named, never clamp. Booleans are not numbers. Unknown severities/formats refuse named.

## Inputs

- Current audit: a hash-verified `delivery_audit` report, or re-derived by re-running `alert_delivery_audit` over `delivery_digest` + `delivery_policy` + `delivery_receipts` (+ acknowledgements/suppressions/first-seen/cooldown/dead-letter-after).
- Previous state: `previous_audit_watch` accepts a prior watch result/receipt or a bare prior audit report as the baseline snapshot.
- Dead-letter count is derived from supplied `delivery_receipts` statuses; ack rate is unique acknowledged dedupe keys over expected envelopes from supplied `acknowledgements`. When either input is absent the value is unknown and named as such in `no_change`; unknown is never treated as zero or as a drop.
- Thresholds: `audit_watch_label` (<=80 chars), `audit_watch_ack_rate_floor` 0..1 (0 disables the floor, named), `audit_watch_ack_rate_drop` 0..1 (default 0.2), `audit_watch_dead_letter_growth` 1..1000 (default 1), `audit_watch_finding_severities` csv subset of critical,high,medium,low (default critical,high).

## Endpoint

`GET /v1/devon/verify-fabric?action=alert_delivery_audit_watch` is a pure read: evidence rides JSON-encoded in the query under the same cap and strict parsing as the audit, or in a POST body. `alert_delivery_audit_watch_verify` likewise. Execution and sending stay POST-only exactly as before; the watch adds no executing surface.

## Events (closed vocabulary)

- `baseline` — first comparable poll; store the receipt as previous state
- `no_change` — no gated change at/above sealed thresholds; below-threshold and unknown deltas named
- `new_finding` — finding code count rose at a gated severity; below-severity rises named alongside
- `finding_resolved` — finding code count fell; ack alone never resolves a finding
- `dead_letter_growth` — dead-letter receipt count grew by at least the sealed threshold
- `ack_rate_drop` — ack rate fell by the sealed drop and/or below the sealed floor; triggers named separately
- `fixture_as_live` — fixture delivery claimed live; alarms every poll including baseline
- `recovered` — previous poll rung-down, audit clean again and fixture claim cleared
- `rung_down` — current audit underivable or hash-inconsistent; comparison not claimed, snapshot carried

## Receipt and verify

The receipt binds the sealed spec, the previous receipt hash, the previous snapshot, the current (or carried) snapshot, the rung-down flag/reason, the spec-changed flag and the full event list. `alert_delivery_audit_watch_verify` recomputes the receipt hash, re-checks the spec seal, re-validates both snapshots against the closed finding vocabulary and severity table, and re-derives the event list from the bound snapshots and sealed spec; any disagreement refuses by name. Verify mints no authority.

## Surfaces

- Plain words name the action; payloads ride the structured surface, plain words never send, publish or schedule.
- Endpoint parity is described in the route table; payload rules (pure-read GET with JSON-encoded evidence, or POST-only packet) are preserved exactly as the underlying audit established them.
- No new tool is registered: actions are added to the existing organ, census unchanged, action capabilities are read-only.

## Operating the watch

1. Poll once with no previous state: expect `baseline` (plus any always-alarm event). Store the receipt caller-side.
2. Poll again with the stored receipt as previous state and the same thresholds: expect `no_change` or the named delta events.
3. On `rung_down`, keep the carried receipt; do not discard it. The next clean poll reports `recovered` against the carried snapshot.
4. On a threshold change, expect `spec_changed` to be named; decide deliberately whether the new spec is the operating spec before storing the new receipt.
5. Verify any receipt before trusting it as previous state in a new process: verify re-derives, it does not authenticate the sender.

## What this does not claim

- No scheduler: nothing polls on a timer from this organ.
- No persistence: state lives only in the caller-owned receipt.
- No external send, publish or deploy: delivery is `receipt_only_no_external_send` and every claim flag is false.
- No authenticity: anyone can recompute an unkeyed hash; anchor the receipt hash somewhere trusted if tamper-evidence matters.
- No live proof: fixture evidence stays fixture, acknowledgement stays acknowledgement.


## Threshold semantics in detail

- `audit_watch_ack_rate_floor`: an absolute floor in 0..1. The default 0 disables the floor trigger and that disabling is visible in the sealed spec; a non-zero floor alarms on any poll whose known ack rate is below it, even if the rate did not move since the previous poll. Ack rate is acknowledged alerts over expected envelopes, capped at the expected count, rounded to six decimals in the snapshot so re-derivation is exact.
- `audit_watch_ack_rate_drop`: a relative fall in 0..1, default 0.2. The drop trigger requires both rates known and a strictly positive fall at or above the threshold. Drop and floor are named as separate triggers inside one `ack_rate_drop` event so an operator can tell a sudden fall from a chronic low rate.
- `audit_watch_dead_letter_growth`: an integer 1..1000, default 1. Growth is current dead-letter receipts minus previous dead-letter receipts; shrinking dead-letter counts never alarm, and unknown counts (receipts not supplied on either poll) never alarm and are named unknown.
- `audit_watch_finding_severities`: gates which severity rises raise `new_finding`. Below-severity rises are still named inside the event or inside `no_change`, so gating hides nothing; it only decides what alarms. Resolved findings are reported at every severity because a falling count is evidence the operator asked to see.
- `audit_watch_label`: a caller label sealed into the spec, at most 80 chars, secret-shaped labels refused. The label distinguishes watches (for example per environment) inside the hash; two watches with different labels have different spec hashes and a label change is a named spec change.

## Snapshot fields

The snapshot binds the audit receipt hash, chain head, verdict, findings total, findings by severity, findings by code, receipts audited, expected envelopes, dead-letter count (or null when unknown), acked alerts and ack rate (or null when unknown), and the fixture-as-live flag derived from the finding codes. Snapshot validation re-derives severity counts from the closed finding vocabulary, checks the verdict against the counts, bounds every count, and checks the fixture flag against the codes; an inconsistent snapshot in previous state refuses the poll, and an inconsistent current snapshot rung-downs it.

## Failure modes

- Tampered previous receipt: hash mismatch, refused named, no comparison, no new receipt minted over unverified state.
- Previous receipt from a different format: refused named; only watch receipts and bare audit reports are previous state.
- Current audit report tampered: `rung_down` with reason `current_audit_hash_inconsistent`, previous snapshot carried.
- Current audit underivable from digest/policy/receipts: `rung_down` with reason `current_audit_underivable`.
- No current audit supplied at all: `rung_down` with reason `no_current_audit_supplied`; a bare poll is never a clean pass.
- Secret-shaped evidence anywhere in the inputs: refused by name without echo, before comparison; this is a refusal, not a rung-down, because the input itself is unsafe to process.
- Thresholds out of bounds, boolean rates, duplicate or unknown severities: refused named, never clamped into range.

## Composition with the audit chain

The watch sits above `alert_delivery_audit` and below any operator alerting the caller chooses to build: delivery plan, deliver, audit, watch. It consumes audit receipts; it does not re-plan delivery, re-send envelopes, acknowledge alerts or suppress anything. A `new_finding` event is a signal to inspect the underlying audit findings, not a verdict that delivery failed in the world: the audit itself is over supplied evidence. Escalation policy, paging and ticketing remain caller-owned; this organ's whole output is the receipt and the plain summary.

## Determinism

Given the same spec, previous receipt and current audit evidence, the watch receipt is byte-identical: events are emitted in closed-vocabulary order with sorted finding codes, rates are rounded before sealing, and no wall-clock timestamp is bound into the receipt. That determinism is what lets verify re-derive events exactly instead of approximately.
