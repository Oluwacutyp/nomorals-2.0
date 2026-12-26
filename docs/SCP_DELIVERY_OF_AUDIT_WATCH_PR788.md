# Schema ceiling-pin delivery-of-audit-watch over PR #788

Stacked on PR #788 (head `5db7c841e0225281ddc8158682c0a1d5778ebc9d`,
verified live open at exact head pre-push; no duplicate successor
open stacked on it). Single commit, unmerged. No merges, deletes,
closes or cancels.

PR #788 is the read-only delivery audit + audit-watch + verify over
PR #770 delivery receipts. It deliberately deferred delivery of its
own audit-watch; this successor is that delivery layer, and audit
of this delivery is owed next. Ack, watch, audit and delivery are
never a fix.

Module: `nomorals/tools/scp_delivery_of_audit_watch_pr788.py`.
Tests: `tests/test_scp_delivery_of_audit_watch_pr788.py`.
No tool is registered by this module: census 1187 unchanged,
delegated ceiling None (exact pin owed from a CI artifact, never
blind-pinned or raised), baseline 16/171 unchanged, ceilings
never raised.

## Honesty contract

`external_send_claimed=false`, `fixed_claimed=false` and
`gating_authorized=false` always: in the sealed spec, every
receipt, every result dict, the render and the CLI JSON. There is
no built-in sender, socket or external send in this organ. A
sent/acked status means only that an injected sender reported
that outcome for this payload hash. Fixture mode is never live:
a fixture attempt never calls the sender and never mints live
proof, and a rehashed fixture receipt claiming acked refuses
verification. Partial is never acked. A recipient breach named
in the watch payload is never cleared by an ack. A dirty or
rung-down watch is delivered as a named alarm, never gated and
never rounded quiet. Unkeyed sha256 is consistency, not
authenticity.

## Payload

The payload is a summary-only derivation from one hash-verified
PR #788 watch receipt: watch receipt hash, watch id, sequence,
outcome, rung-down flag, closed events, snapshot verdict/valid,
finding codes, counts, totals and below-threshold deltas. The
inline watch receipt and its snapshots are never carried into a
delivery receipt, and the sender receives the summary payload
plus its hash only; the sender result is hashed, never inlined.

Totals stay present-or-null, never zero-filled: a rung-down
watch carries null totals, and no partial sum is presented as a
total. Below-threshold deltas stay int-or-null (or bool-or-null
for the named transition flags), never zero-filled beside a
null snapshot. Watch field set, receipt hash, honesty and
closed event vocabulary are re-derived before digesting; a
tampered watch, or a rehashed watch with forged honesty,
refuses named and nothing is planned or sent.

## Spec, plan, attempt

The delivery spec is sealed by hash: delivery id, mode
(live/fixture), channel allowlist, recipient allowlist as
sha256 refs (raw recipients never echoed; receipts carry the
ref and an 8-char mask), max attempts and cooldown. Caps
refuse named, never clamp: max attempts above the cap,
cooldown above the cap, unknown channels, malformed recipient
refs and unknown modes are named blockers.

`plan_delivery` is plan-only: no sender is called, nothing is
sent, and `sender_not_injected_named` is named in blockers,
the result dict and CLI JSON. Planning the same delivery key
again while a planned/attempted/acked receipt for it is in
the chain mints a suppressed receipt naming the duplicate;
planning inside the cooldown of the last attempt for the key
mints a suppressed receipt naming the cooldown. Delivery and
dedupe keys re-derive from spec hash, payload hash, channel
and recipient ref; a carried key that disagrees refuses
verification even when rehashed.

`attempt_delivery` attempts only through an injected sender
with strict-bool authorization exactly `True`: no sender, a
non-callable sender, a truthy-but-not-True authorize value, or
fixture mode is plan-only named and the sender is never
called. Sender outcomes map to closed states with distinct
proof levels (encoded < handed_off < received < acked):
acked requires an ack ref and ack proof; delivered/received
is attempted with received proof; partial stays partial with
received proof and a retry time; nacked/failed is nack_failed
until max attempts, then dead_letter. A sender exception or
an invalid/secret-shaped sender result is a named rung-down
(nack_failed or dead_letter), never a claimed send, and the
secret is never echoed.

## Verify

`verify_delivery_chain` re-derives everything: spec hash,
receipt hashes, chain sequence and linkage, payload hash and
field set, delivery/dedupe keys, channel/recipient
allowlists, closed state transitions per delivery key, proof
ordering, duplicate acked deliveries, fixture receipts
claiming live states, and forged honesty claims. A rehashed
non-ok forgery (planned receipt resealed as acked with
`fixed_claimed=true`) refuses; verification is exact
re-derivation, not hash-shape acceptance. Counts recount
sent vs plan-only receipts from state and proof: planned and
suppressed are plan-only and must carry encoded proof with no
sender-result hash.

Import is strict: duplicate JSON keys refuse named, non-object
specs and non-list chains refuse named, and export refuses
secret-shaped chains. Secret-shaped input anywhere refuses
named, never echoed, in results, renders or CLI output.

## CLI

Plan/verify only: `--spec-json --watch-json --channel
--recipient-ref [--chain-json] [--now]`, or `--spec-json
--verify-chain-json`. There is no `--send`, `--apply` or
`--write` flag; the sender is never injected by the CLI and
JSON output always names `sender_not_injected_named=true`,
`sender_called=false`, `external_send_claimed=false`,
`fixed_claimed=false` and `gating_authorized=false`.

## Carry-forward honesty

PR #728's +26 tests stand at 24/26. The two failures,
`test_verify_rehashed_forgery_refuses` and
`test_cli_plan_verify_only_no_send`, are carried named and are
not claimed fixed by this layer, which touches no PR #728
file. This layer's own forgery test reseals a non-ok outcome
(a planned receipt forged to acked with a fixed claim) and
asserts refusal, and its own CLI test asserts
`sender_not_injected_named=true` in JSON mode; neither asserts
anything about PR #728's shapes.

## Owed

Exact-head measurement green (dispatched; queued is not
green), exact delegated ceiling pin from the CI artifact,
Striker Breaker and Merlin seam exact-head clear, audit of
this delivery as the next successor, and rebase/recount after
the stack below lands. Recount numbers in README and
SUITE_RUNTIME are delta-derived and CI-unproven until the
exact-head measurement artifact lands; ceilings are never
raised and never blindly re-recorded.

## Operator note: Dedupe semantics

The dedupe key is the delivery key: one spec, one payload, one channel, one recipient. A second plan for the same key while the first is planned, attempted or acked is not an error and not a second delivery; it is a suppressed receipt that names the duplicate, so the chain itself proves the suppression happened. After a nack_failed or dead_letter receipt the same key may be planned again, subject to cooldown, because a failed delivery is not a delivered one.

## Operator note: Cooldown semantics

Cooldown is measured from the last receipt for the same delivery key in the caller-kept chain. Inside the window a plan is suppressed named; outside it a fresh plan or attempt proceeds. The organ keeps no state of its own: the caller keeps every chain, and verification re-derives the chain the caller presents. Persistence is never claimed.

## Operator note: Proof ordering

Proof levels are distinct and ordered: encoded means the payload was derived and sealed into a receipt; handed_off means an injected sender was called and reported a handed-off or failed-class outcome; received means the sender reported delivered/received/partial; acked means the sender reported acked with an ack ref. A plan-only receipt carrying proof beyond encoded, or a sender-result hash, is a forged claim and refuses verification.

## Operator note: Recipient handling

Recipients are allowlisted by sha256 ref in the sealed spec. Raw recipient addresses never enter the organ, are never echoed, and cannot be recovered from a receipt beyond the 8-character mask of the ref. A recipient breach named by the audit-watch payload rides in the payload as a named flag; an ack for that delivery does not clear it, and the next audit layer is expected to recount it.

## Operator note: Fixture discipline

Fixture mode exists so the whole plan/attempt/verify surface can be exercised without any sender being called. A fixture spec seals its mode into every receipt, verification refuses fixture receipts in live states, and fixture proof never rises above encoded. Fixture is never live, in either direction: live receipts cannot be minted from a fixture spec, and fixture receipts cannot be laundered into live proof by resealing.

## Operator note: Rung-down delivery

When the audit-watch itself rung down, its snapshot is null and its totals are null. Delivery does not invent a snapshot, zero-fill the totals, or suppress the alarm: the rung-down flag and the audit_rung_down event ride in the payload, the verdict and totals stay null, and the delivery receipt proves the alarm was handed to the injected sender (or planned) exactly as named.

## Operator note: What this layer does not do

It does not audit its own delivery (owed next), does not schedule retries (next_retry_at is a named time, not a scheduler claim), does not persist chains, does not gate anything on a dirty watch, and does not claim external delivery, authenticity, or a fix. Each of those absences is sealed into the honesty block so a resealed receipt claiming otherwise refuses verification.

## Measurement and census discipline

The measurement workflows gain this layer's test file, and the
registry measurement knowns gain a delegated entry whose ceiling
stays None until an exact-head CI artifact supplies the pin.
That is deliberate: a ceiling is a measured bound, not a guess,
and blind-pinning a number the artifact has not produced would
either fail spuriously or, worse, silently raise a ceiling.
Ceilings move down only, on evidence. The census comment in
`tests/registry_census.py` records this layer without writing
the census: 1187 tools, baseline 16/171, unchanged. If the
exact-head measurement disagrees with the delta-derived recount
in README and SUITE_RUNTIME, the artifact wins and the recount
is corrected in the open, never by raising a ceiling to fit.
