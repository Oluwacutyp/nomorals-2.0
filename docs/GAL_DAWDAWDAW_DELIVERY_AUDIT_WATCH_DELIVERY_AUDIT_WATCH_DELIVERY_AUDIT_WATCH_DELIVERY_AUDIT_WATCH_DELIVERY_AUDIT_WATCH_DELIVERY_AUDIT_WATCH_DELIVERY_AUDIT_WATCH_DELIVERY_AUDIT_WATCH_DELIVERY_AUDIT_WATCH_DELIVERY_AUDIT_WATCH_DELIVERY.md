# Gallery delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery

Successor slice stacked on PR #712. This slice adds the delivery seam
over the PR #712 sealed-threshold audit-watch receipts on the existing
`world_render` tool. No new tool is registered and the tool census is
unchanged at 1188/83.

## Actions

- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` — plan or attempt delivery of one hash-verified PR #712
  audit-watch receipt. POST-only at the HTTP endpoint; payloads never
  ride a query string.
- `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` — pure-read re-derivation of a delivery receipt from this
  slice. GET at the HTTP endpoint carries no payload and returns a
  named `rung_down` when no receipt rides along; POST may carry the
  receipt (and optionally the watch receipt for cross-binding).

The watch receipt rides in `audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt`. The delivery receipt is
returned and re-supplied under `delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt`, with its hash under
`delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash`. The receipt kind is
`world-gallery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1`.

## Watch verification first

Delivery never trusts a watch receipt it has not verified. The supplied
PR #712 watch receipt is unwrapped (bare receipt or the watch action's
output envelope), then hash-verified and re-derived through the PR #712
verify path before any classification is read from it. A missing,
malformed, tampered, or otherwise unverifiable watch receipt produces a
`rung_down` delivery receipt with reason `watch_receipt_unverifiable`:
the injected sender is not called, no delivery is claimed, and any
caller-owned prior delivery state is carried forward by hash
(`carried_prior_delivery_hash`) so the chain is not silently reset.
Classification — closed events, primary event under the fixed
precedence, severity re-derived from event severities, alert flag,
snapshot verdict/findings/dead-letter/ack-rate summary, and the
standing `fixture_as_live` forged claim — is taken only from the
verified watch receipt.

## Sealed delivery spec

The caller supplies `delivery_spec`, sealed into the receipt:

- `channel`/`target_ref` for a single target, or `targets` for a
  bounded list of targets. Channels are an allowlist:
  `webhook`, `email`, `chat`, `log`, `pager`. Anything else refuses
  named; there is no free-form channel.
- Targets are masked in receipts and bound by hash
  (`target_hash`); raw target references never ride a receipt, so a
  receipt can be shared for audit without leaking where alerts go.
- `label`, `min_severity`, `max_attempts`, `cooldown_seconds`, and
  `fixture` complete the sealed spec. Out-of-bounds values refuse
  named and are never clamped. A spec change against the prior
  delivery is marked (`spec_changed`), never silently absorbed.
- Secret-shaped or filesystem-path input anywhere in the spec refuses
  with no echo: the refusal never repeats the offending value.

## Authorization and the injected sender

`delivery_authorize` must be exactly the boolean `True` to attempt
delivery; `"yes"`, `1`, lists, and every other truthy impostor refuse
named. Without authorization the slice plans only: status `planned`,
reason `not_authorized`, sender not called.

Attempted delivery goes only through a caller-injected sender callable
(`delivery_sender` in-process). There is no built-in send: the tool
surface and the HTTP endpoint inject no sender, so on those surfaces an
authorized attempt is `rung_down` with reason `no_sender_injected`,
named honestly rather than claiming a send that never happened. This
organ opens no socket, schedules nothing, persists nothing, and makes
no external-send claim of its own.

## Severity gate, dedupe, and cooldown

If the verified watch classification's severity is below the sealed
`min_severity`, delivery is `suppressed` with reason
`below_min_severity` and the sender is not called.

Dedupe/cooldown state is caller-owned: the caller passes the prior
delivery receipt from this slice as `prior_delivery`. The prior is
hash-verified before it is trusted — a forged or tampered prior refuses
named and delivery does not dedupe against an unverified receipt. When
the dedupe key (bound to the watch hash, classification, and sealed
spec) matches the prior and the caller-owned clock (`delivery_now`)
is inside the sealed cooldown, delivery is `suppressed` with reason
`dedupe_cooldown`. After the cooldown it may attempt again.

One exemption is absolute: a watch classification carrying the standing
`fixture_as_live` forged claim is dedupe-exempt
(`forged_dedupe_exempt`). A forged live claim alarms on every poll;
suppressing a repeat of it would hide exactly the signal the watch
exists to surface, so it is never deduped away.

## Attempts and status algebra

Each target is attempted through the injected sender with bounded
retry (`max_attempts` from the sealed spec). Attempt receipts are
hash-chained: every attempt row binds target index, channel, target
hash, attempt number, outcome, retryable flag, ack-reference hash, the
fixture flag, and the previous attempt hash, and the receipt carries
the final `attempt_chain_hash`. Retry delays are the sealed plan the
caller schedules between calls; the organ does not sleep.

Sender replies map onto a closed outcome vocabulary: `ack`/`acked`,
`partial`, `nack`/`nacked`, `fail`/`failed`. Exceptions and malformed
replies are failed attempts, never successes. Per-target terminal
statuses combine into the receipt status: all acked is `acked`, any
ack/partial mix is `partial`, exhausted non-retryable failure is
`dead_letter`, and the remaining failure shape is `failed`. Reasons are
a closed vocabulary bound to status: `watch_receipt_unverifiable`,
`below_min_severity`, `dedupe_cooldown`, `not_authorized`,
`no_sender_injected`, `fixture_sender_ack_not_live`, and
`attempted_via_injected_sender`.

## Fixture, ack, and honesty bounds

- A fixture sender's ack is never live: fixture deliveries that ack
  carry reason `fixture_sender_ack_not_live`, `fixture` is true, and
  `live` is always false on every receipt and envelope.
- Ack is not fixed. Envelopes carry `ack_is_not_fixed`, receipts never
  claim a finding was fixed, and verify refuses a forged `fixed`
  claim. An ack means a sender claimed receipt, nothing more.
- `deployed` and `published` are always false and `publish_status` is
  `not_published` on every output. Delivery of a watch receipt is not
  deployment and not publication, and no host receipt is issued here.
- Unkeyed sha256 hashes prove consistency, never authenticity. A
  rehashed forgery is caught only where re-derivation disagrees; no
  hash in this slice is a signature.

## Verify

`gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` re-derives the delivery receipt pure-read: receipt hash,
sealed spec, attempt hash chain, status/reason consistency,
classification vocabulary/precedence/severity, forged-exemption
consistency, dedupe/cooldown consistency against the bound prior hash,
and `deployed`/`published`/`live` false. Forged authority claims —
deployed, published, live, fixed, external-send, or live-delivery
claims, however rehashed — fail verification. When the watch receipt
rides along it is hash-verified and cross-bound: the watch hash and
the classification re-derived from it must match the delivery receipt,
so a delivery receipt cannot be re-pointed at a different watch after
the fact. A missing receipt is a named `rung_down`, never a clean
verdict. Verify calls no sender and changes nothing.

## Plain words, endpoint, and registry surface

Plain words name the actions without injecting a sender, so they plan
only and publish nothing: "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch" routes to `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`, and the same
phrase with "verify" and a trailing "delivery" routes to `gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`.
The longest phrase wins; shorter predecessor phrases still route to
their own predecessor actions.

At the HTTP endpoint, delivery is POST-only (watch receipt, spec,
authorization, prior, and clock never ride a query string) and verify
is GET pure-read with no payload, or POST with the receipt for
re-derivation. Unknown fields and inapplicable parameters refuse named
at both the kernel and endpoint layers; nothing is silently ignored.

The registry surface registers both actions on the existing
`world_render` tool at MEM_READ capability (the surface plans only; it
cannot send), documents the receipt parameter, and lists the delivery
receipt in the graph outputs. Describe advertises the contract and the
channel/status vocabularies in caps. Census is unchanged: no new tool,
1188/83.

## Counts and gates

Tests: `tests/test_world_render.py` gains 6 tests (351 total in file;
345 + 6). Repository counts are delta-derived and CI-unproven:
61,508 test functions (+6; +354 over main), +1,048 non-blank
non-comment Python lines in `nomorals/` for this slice. Exact-head
Registry measurement, Striker Breaker, and Merlin seam review are owed
on the exact head before any merge decision; queued measurement is not
green. As the stack lands, this slice owes rebase onto the new base,
recount, and fresh exact-head measurement. No merge, delete, close, or
CI cancel is performed by this slice, and PR #159/#162 are untouched.
