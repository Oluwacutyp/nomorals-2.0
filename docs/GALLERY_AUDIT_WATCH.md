# World gallery audit watch

`gallery_audit_watch` compares one audit poll against caller-owned previous state. `gallery_audit_watch_verify` re-derives the receipt. Receipt-only: no scheduler, no persistence, no external send, no publish/deploy. The caller owns the receipt and passes it back as previous state on the next poll; this organ stores nothing between calls.

## Honesty contract

- Fixture is never live; an acknowledgement is never a fix; a clean audit over supplied evidence is not proof anything was delivered, deployed or published.
- The receipt hash is unkeyed: recomputation proves internal consistency and tamper-evidence against an anchored hash, never authenticity, signature or authority. Forged authority claims are refused by name.
- Previous state is hash-verified strict before any comparison. Tampered or inconsistent previous state is refused named and never compared unverified, never silently re-baselined.
- Thresholds are sealed into a hashed spec. Changing a threshold changes the spec hash and is named `spec_changed` on the next poll; it never silently re-baselines history.
- A current audit that cannot be derived or does not recompute is a named `rung_down` event: comparison is not claimed, and the last comparable snapshot is carried forward so recovery still compares against real state.
- Secret-shaped or path-shaped input is refused by field path without echoing the value, before any comparison runs.
- Caps refuse named, never clamp. Booleans are not numbers. Unknown severities/formats refuse named.

## Inputs

- Current audit: re-derived by re-running `gallery_audit` over `publish_packet` + `gallery_manifest`, or a supplied `audit_receipt` recomputed (and re-audited when packet+manifest ride along).
- Previous state: `previous_gallery_watch` accepts a prior watch result/receipt or a bare prior `world-gallery-audit/1` receipt as the baseline snapshot.
- Thresholds: `gallery_watch_label` (<=80 chars), `gallery_watch_finding_severities` csv subset of critical,high,medium,low,info (default critical,high), `gallery_watch_require_formats` csv subset of gif,webm,mp4,avi,png_sequence,wav (png aliases png_sequence) that must stay exported.
- Info findings (`provision_required_honest`, `unavailable_format_named`) describe honest state; they do not raise or resolve alarms. Provision honesty itself is watched through exported/unavailable format movement.

## Endpoint

Packet, manifest, audit receipt, previous watch receipt and watch receipt payloads are POST-only and never ride a query string, exactly as `gallery_audit` established. `GET ?action=gallery_audit_watch` without payloads is a pure-read named `rung_down` receipt (no packet supplied), publishes nothing and mutates nothing; POST carries the payloads. Plain words: "watch gallery audit" names the action, payloads still ride POST.

## Events (closed vocabulary)

- `baseline` — first comparable poll; missing required formats named
- `no_change` — no gated change; unavailable formats stay named, deployed/published false
- `new_finding` — finding code count rose at a gated severity (info honesty rows are state, not alarms)
- `finding_resolved` — finding code count fell
- `provision_regression` — a format that exported before is now unavailable/absent, or a sealed required format is not exported
- `forged_claim` — deployed/published/publish-status/provision claim forged; alarms every poll, never echoed as fact
- `recovered` — previous poll rung-down, audit clean, forged claim cleared, required formats present
- `rung_down` — current audit underivable or hash-inconsistent (including no packet supplied); comparison not claimed, snapshot carried

## Receipt and verify

The receipt binds the sealed spec, the previous receipt hash, the previous snapshot, the current (or carried) snapshot, the rung-down flag/reason, the spec-changed flag and the full event list. `gallery_audit_watch_verify` recomputes the receipt hash, re-checks the spec seal, re-validates both snapshots against the closed finding vocabulary and severity table, and re-derives the event list from the bound snapshots and sealed spec; any disagreement refuses by name. Verify mints no authority.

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

- `gallery_watch_finding_severities`: gates which severity rises raise `new_finding`. The default critical,high matches the audit's own valid/invalid line; adding medium or low makes warnings alarm, and info can be gated in explicitly, although info honesty rows are treated as state and never raise or resolve alarms regardless of gating. Below-severity rises are named inside the event or inside `no_change`, so gating hides nothing.
- `gallery_watch_require_formats`: formats that must stay exported at the sealed spec. A required format missing on the baseline poll is named in the baseline event; missing on a later poll raises `provision_regression` even if it never exported, because the sealed spec said it must. The png alias normalizes to png_sequence before sealing, duplicates and unknown formats refuse named.
- `gallery_watch_label`: a caller label sealed into the spec, at most 80 chars, secret/path-shaped labels refused without echo. Different labels are different watches inside the hash; a label change is a named spec change.
- Provision regression is format movement, not finding movement: exported before and unavailable or absent now. A gallery that honestly reports webm/mp4 as provision_required on every poll does not regress; a gallery that exported webm yesterday and cannot today does, and the event names the format rather than rounding the gallery up to exported.

## Snapshot fields

The snapshot binds the audit hash, packet hash, manifest hash, chain hash, verdict, valid flag, severity counts, findings by code, exported and unavailable format lists, entries checked, payloads rehashed, total export bytes, the forged-claim flag derived from the critical claim codes, and deployed/published pinned false. Validation re-derives severity counts and verdict from the closed vocabulary, checks exported/unavailable disjointness and format membership, checks the forged flag against the codes, and refuses any snapshot claiming deployed or published.

## Failure modes

- Tampered previous receipt: hash mismatch, refused named, no comparison over unverified state.
- Previous audit receipt that does not recompute: refused named with the verify findings listed.
- Current packet/manifest that cannot be audited: `rung_down` with reason `current_audit_underivable`, previous snapshot carried.
- Current audit receipt tampered or re-audit mismatch: `rung_down` with reason `current_audit_hash_inconsistent`.
- No packet or audit receipt supplied (including a bare GET): `rung_down` with reason `no_current_audit_supplied_post_only_packet`; never a clean pass, never a publish.
- Secret or filesystem path in caller free text: refused by field path without echo, before comparison.
- Inapplicable parameters (watch fields on other actions, frame_count on watch, watch receipt on audit): refused named, never silently ignored.

## Composition with the publish chain

The watch sits above `gallery_audit`: gallery export, publish packet, audit, watch. It consumes audit receipts; it does not export, re-encode, upload, deploy or publish anything, and a clean watch is not a deployment receipt. A host that actually serves the packet issues its own receipt outside this organ; the watch can only say the packet still audits the same as last poll, that a format regressed, or that a claim was forged. Release automation remains caller-owned; this organ's whole output is the receipt and the digest line.

## Determinism

Given the same spec, previous receipt and current packet/manifest or audit receipt, the watch receipt is byte-identical: events follow closed-vocabulary order, finding codes are sorted, format lists keep gallery order, and no wall-clock timestamp is bound into the receipt. Verify therefore re-derives events exactly.

## Reading a watch receipt

Read `event_names` first for the poll outcome, then the per-event detail: new and resolved finding rows carry code, severity, was and now counts; provision regression names regressed and missing-required formats separately so a format that vanished is distinguishable from one that was always required and never present; forged claim lists the exact claim codes present. `spec_changed` tells whether the thresholds moved since the previous receipt, and `previous_hash` chains this receipt to the exact state it compared against, so a caller holding the chain can audit the whole watch history poll by poll without trusting any single receipt in isolation.
