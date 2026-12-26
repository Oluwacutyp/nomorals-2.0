# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Successor slice stacked on PR #288 (base branch
`anu/world-gallery-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch`
at `e3c0eedf07b74438ddfe51f2c65b560dad724f56`, verified live exact before
stacking; no duplicate successor was stacked on it). This slice adds the
delivery seam over the PR #288 audit-watch receipt on the existing
`world_render` tool. No new tool is registered, so the tool census is
unchanged at 1188 tools / 83 needs-brain, delta-derived and CI-unproven
until the exact-head Registry measurement lands.

## Actions

- Deliver (POST-only):
  `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`
- Verify (GET pure-read):
  `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`

Plain words name the same actions: "deliver gallery delivery audit watch
delivery audit watch delivery audit watch delivery audit watch" and the
matching "verify gallery delivery audit watch delivery audit watch
delivery audit watch delivery audit watch delivery" phrase. The longest
phrase is matched before every shorter predecessor phrase, so predecessor
plain-word routing is unchanged. Plain words never inject a sender and
never carry receipts; payloads ride POST-only.

## What is delivered

The input is one PR #288 audit-watch receipt
(`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1`),
supplied through the
`audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`
parameter, bare or in its wrapper form. Before anything is trusted, the
receipt is hash-verified and re-derived through the PR #288 verify seam:
spec seal, snapshot re-derivation, closed event vocabulary
(baseline / no_change / new_finding / finding_resolved /
dead_letter_growth / ack_rate_drop / fixture_as_live / recovered /
rung_down) under fixed primary precedence, alert and severity
re-derivation, and the deployed/published/live false claims. A tampered,
missing, or otherwise unverifiable watch receipt is `rung_down` with
reason `watch_receipt_unverifiable`: delivery is not claimed, the sender
is not called, and the caller-owned prior delivery state is carried
forward by hash in the receipt.

The verified watch is classified into closed events, primary event,
alert flag, re-derived severity (the standing `fixture_as_live` forged
claim is critical; `new_finding` carries its gated finding severity),
snapshot verdict, findings total, dead-letter count, ack rate, and
digest. That classification, not caller free text, is what the delivery
envelope carries.

## Sealed spec and channels

Delivery targets come from the sealed delivery spec shared with the
earlier delivery seams: label, `min_severity`, `max_attempts`,
`cooldown_seconds`, and the `fixture` flag, sealed by `spec_hash` so
changing any threshold after the fact breaks the seal and is named by
verify. Channels are allowlisted to webhook / email / chat / log /
pager; anything else refuses named. Raw target references are masked:
only their sha256 `target_hash` rides a receipt, and the raw reference
never appears in planned, attempted, or verified output. A spec change
relative to the caller-owned prior delivery is named
(`spec_changed`), never silent.

## Authorization and the injected sender

`delivery_authorize` must be a strict boolean. Truthy non-booleans
("yes", 1, []) refuse named and are never coerced. With authorize not
exactly `True`, the result is `planned` / `not_authorized`: planned is
not attempted is not acked. Attempted delivery happens only through a
caller-injected sender callable. There is no built-in send in the organ,
so the tool surface and the HTTP endpoint plan only: authorized with no
sender injected is `rung_down` / `no_sender_injected`, named, with prior
state carried and no delivery claimed. A non-callable sender refuses
named.

## Dedupe, cooldown, and the forged claim

Dedupe and cooldown are caller-owned through `prior_delivery`, which is
itself hash-verified before it is trusted; a forged prior refuses named
instead of suppressing a real alarm. The dedupe key binds the watch hash
and the sealed spec hash. A repeat of an acked / partial / planned /
attempted delivery inside the sealed cooldown is `suppressed` /
`dedupe_cooldown` and the sender is not called; after the cooldown the
same watch may be delivered again. The one exemption is the standing
`fixture_as_live` forged claim: it alarms every poll, is exempt from
dedupe suppression, and is named `forged_dedupe_exempt` in the receipt.
Suppressing a forged claim would hide exactly the alarm that must keep
firing, so the exemption is structural, not a caller option. Severity
gating is separate: a watch below the sealed `min_severity` is
`suppressed` / `below_min_severity`, sender not called.

## Attempt receipts: ack, nack, partial, dead letter

Each attempt through the injected sender produces a hash-chained attempt
receipt: target index, channel, sealed target hash, attempt number,
outcome, retryable flag, hashed ack reference (the raw ack reference
never rides the receipt), fixture flag, previous attempt hash, and its
own attempt hash. The chain starts from the dedupe key and prior
delivery hash, so attempts cannot be reordered, dropped, or spliced
across deliveries without breaking re-derivation. Sender replies map to
a closed outcome vocabulary: ack/acked, partial, nack/nacked with an
explicit retryable flag, fail/failed; unknown replies and sender
exceptions are failed attempts, never rounded up. Retry is bounded by
the sealed `max_attempts` with no sleeping inside the organ; retry
delays are the caller's schedule between calls. A target whose bounded
retry is exhausted, or which takes a permanent nack, is `dead_letter`,
named. The overall status algebra is closed: all targets acked is
`acked`; any acked/partial mix is `partial`; all dead-letter is
`dead_letter`; anything else is `failed`. Planned, suppressed, and
rung_down receipts carry no attempts, and verify enforces that.

Ack is the sender's claim, nothing more: ack is not fixed, not
remediated, and not proof of live delivery. A fixture sender ack is
named `fixture_sender_ack_not_live`; fixture is never live, and `live`
is always false in every receipt this seam issues.

## Verify re-derives

The verify action is pure-read (GET on the endpoint; a missing receipt
is a named `rung_down`, never a claim). It re-derives the delivery
receipt from first principles: receipt hash, spec seal, channel
allowlist and target-hash shape, severity/cooldown/attempt bounds,
strict-boolean authorize, status/reason consistency against the closed
reason vocabulary, classification event vocabulary, precedence, primary
event, alert flag, forged-claim and forged-exempt flags, severity
re-derivation (including the gated `new_finding` severity rule),
dedupe-key binding, the full attempt hash chain and per-target attempt
sequences, target statuses and overall status algebra, and the
deployed/published/publish_status/live false claims. Forged authority
claims (signed, authenticated, signature, live_delivery_proven,
authority_granted, external_send_claimed, fixed, ack_fixed, remediated)
and unknown fields are findings. When the PR #288 watch receipt rides
along, it is hash-verified and cross-bound: watch hash equality and
classification re-derivation must both hold. A rehashed forgery is
caught wherever re-derivation disagrees with the forged field.

## Honesty bounds

Unkeyed sha256 hashes prove consistency, never authenticity: no hash in
this seam is a signature, and verify says so in its proof string.
`deployed` and `published` are always false and `publish_status` is
always `not_published`; deployment would require a host receipt this
organ cannot issue. Secret or filesystem-path input in the watch
receipt, prior delivery, spec targets, or labels refuses named with no
echo of the offending value. Inapplicable parameters refuse named
instead of being silently ignored, on both the tool surface and the
endpoint. The endpoint keeps delivery POST-only (receipts, spec, and
authorize never ride a query string) and verify GET pure-read; the
endpoint plans only because no sender can be injected over HTTP.

## Counts and gates

Tests: `tests/test_world_render.py` 175/175 local (169 + 6 new:
planned/acked/verify cross-bound, tampered watch rung_down with prior
carried, strict authorize + spec allowlist + secret/path refusal,
severity gate + dedupe/cooldown + forged exempt, retry/partial/
dead-letter/fixture/no-sender, verify forgery + plain words + describe
+ register + endpoint POST-only/GET pure-read). Counts are
delta-derived (+6 tests, +957 non-blank non-comment Python lines in
`nomorals/`, 61,332 test functions), CI-unproven. Ceilings never raise.
Exact-head Registry measurement is dispatched on the stacked head;
queued is not green. Striker Breaker and Merlin seam review are owed on
the exact head. No merge, delete, close, or cancel is performed by this
slice, and the duplicate gallery chains PR #159 / PR #162 are untouched.

## Receipt shape

The delivery receipt kind is
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`,
returned under
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt`
with its hash under the matching `_hash` key. Closed fields only: kind,
sealed spec, spec_changed, prior_delivery_hash, authorized, fixture,
live, deployed, published, publish_status, delivery_now, status,
reason, watch_hash, classification, dedupe_key,
carried_prior_delivery_hash, forged_dedupe_exempt, attempts,
attempt_chain_hash, target_statuses, proof, and the receipt hash. The
envelope handed to the injected sender binds channel, masked target
reference, label, fixture flag, watch hash, primary event, events,
severity, alert, fixture_as_live, verdict, dead-letter count, ack rate,
digest, attempt number, dedupe key, deployed/published false, and
`ack_is_not_fixed: true`, so a sender cannot mistake an ack for a fix
or a fixture for a live delivery. Caller-owned state is the whole
persistence story: prior delivery, delivery_now clock, and the sender
itself all belong to the caller; the organ keeps no server state, runs
no scheduler, and opens no socket.
