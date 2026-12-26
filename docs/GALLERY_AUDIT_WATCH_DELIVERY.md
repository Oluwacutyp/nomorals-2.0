# Gallery audit watch delivery seam

Stacked successor on PR #162 (`anu/world-gallery-audit-watch`,
gallery audit watch over PR #150's publish audit). The watch
organ is caller-owned and receipt-only: it diffs a fresh
`gallery_audit` against the caller's previous receipt and
issues a hash-bound `world-gallery-audit-watch/1` receipt.
This seam is the delivery layer that receipt deferred:
encoding one hash-verified watch receipt for allowlisted
channels and attempting it only through a caller-injected
sender. There is no built-in send anywhere in the organ.

## Reconciliation provenance

Two duplicate watch implementations existed: PR #159
(`db4625e`, sealed spec thresholds, `rung_down`,
`provision_regression`, `forged_claim` every poll, dedicated
doc) and PR #162 (`e42ba1d`, primary precedence + `alert`,
embedded current audit receipt, verify re-runs the watch).
The reconciliation packet on both PRs recommends #162 as
canonical and folds #159's unique semantics forward here,
named rather than silently dropped:

- **`rung_down`** — an unverifiable watch receipt, or an
  authorized delivery with no sender injected, is a named
  rung-down state: delivery is not claimed and the prior
  delivery state is carried forward in the receipt.
- **`provision_regression` directionality** — PR #162's
  `provision_drift` is direction-blind. Delivery
  classification names the direction from the embedded
  audit receipts: exported formats that vanished are
  `provision_regression` (high severity, regressed formats
  named); formats that appeared are `provision_appeared`.
- **`forged_claim` every poll** — a standing forged claim
  alarms on every poll and is exempt from dedupe/cooldown
  suppression. The forged code set is PR #159's broader
  one: `deployed_claim_forged`, `published_claim_forged`,
  `publish_status_claim_forged`,
  `provision_claimed_encoded`,
  `unavailable_payload_present`.
- **Sealed spec thresholds** — the delivery spec is
  hash-sealed like PR #159's watch spec: label at most 80
  chars with secret/path refusal, a `min_severity` gate,
  bounded retry and cooldown. A spec change against the
  prior delivery receipt is named (`spec_changed`), never
  a silent re-baseline.
- **Dedicated doc** — this file, following PR #159's
  `docs/GALLERY_AUDIT_WATCH.md` pattern.

Closing the duplicate PR remains a team decision (Striker
Breaker + Merlin seam + explicit team call); nothing in
this successor closes or merges either watch PR.

## Actions

Same `world_render` tool, no new tool, census 1188/83
unchanged. Both actions are `MEM_READ`: the organ itself
sends nothing, so there is no write capability to gate.

- `action=gallery_audit_watch_deliver` — plan or attempt
  delivery of one watch receipt.
- `action=gallery_audit_watch_delivery_verify` — re-derive
  a delivery receipt, pure-read.

Plain words: "deliver gallery audit watch" names the
delivery action; "verify deliver gallery audit watch" names
verify. Plain words inject no sender and publish nothing.

## Delivery contract

Input is a `world-gallery-audit-watch/1` receipt, hash-
verified through `gallery_audit_watch_verify` before any
delivery trusts it. A tampered or re-hashed-inconsistent
watch receipt yields a `rung_down` delivery receipt naming
`watch_receipt_unverifiable`; the sender is never called.

The sealed delivery spec:

- `targets`: 1..8 rows of `{channel, target_ref}`, or the
  single-target shorthand `channel` + `target_ref` (not
  both). Channels are a closed allowlist: `webhook`,
  `email`, `chat`, `log`, `pager`. Anything else refuses
  named. The sealed spec binds channel plus a hash of the
  target ref; the raw target ref rides only in the
  envelope handed to the injected sender and is never
  echoed in receipts or refusals.
- `label`: at most 80 chars; secret/path-shaped labels
  refuse without echo.
- `min_severity`: one of critical/high/medium/low/info,
  default `low`. Classification severity is the maximum of
  the primary event severity, `provision_regression`
  (high), standing forged codes (critical), and new
  finding severities. Below the gate the delivery is
  `suppressed` with reason `below_min_severity`; the
  sender is not called. A `no_change` watch (info) is
  therefore suppressed under the default gate.
- `max_attempts`: integer 1..5, default 3. Bounded retry
  per target; refused named outside the bound, never
  clamped. The sealed retry delay plan is
  0/30/120/600/1800 seconds truncated to `max_attempts`;
  the organ does not sleep — delays are the caller's
  schedule between calls.
- `cooldown_seconds`: integer 0..86400, default 3600.
- `fixture`: strict boolean, default false. A fixture
  delivery that acks is named
  `fixture_sender_ack_not_live`; fixture is never live.

Unknown spec fields refuse named. Secret- or path-shaped
input anywhere in the spec (including `token=...` target
refs) refuses without echoing the value.

### Authorization and the injected sender

`delivery_authorize` must be a strict boolean; truthy
values (`"yes"`, `1`, lists) refuse named and are never
coerced, on the kernel, tool and endpoint surfaces alike.
Not authorized means `planned` (`not_authorized`): the
sender is not called, and planned is not attempted is not
acked.

The sender is injected only through the Python API
(`delivery_sender=` callable on `world_render(...)`). The
registered tool surface and the HTTP endpoint inject no
sender, so an authorized delivery there is `rung_down`
with reason `no_sender_injected` — an honest plan, never a
send claim. There is no `--send` flag and no built-in
transport of any kind.

The sender receives one envelope per attempt:
`world-gallery-audit-watch-delivery-envelope/1` carrying
channel, target ref, label, fixture flag, watch hash,
primary event, events, provision classification, forged
codes, severity, alert, the watch digest (title already
escaped by the watch), attempt number, dedupe key,
`deployed`/`published` false, and `ack_is_not_fixed: true`.
It returns a dict: `status` one of `ack`/`acked`,
`partial`, `nack`/`nacked`, `fail`/`failed`, optional
`retryable` boolean, optional `ack_ref` string (only its
hash is bound in the receipt). A sender that raises is a
failed attempt; the exception text never leaks into the
receipt. An unrecognized reply status is a non-retryable
failure, never rounded up to an ack.

### Dedupe and cooldown

Caller-owned, like the watch itself: the organ stores no
delivery state. The caller presents `prior_delivery` (a
previous delivery receipt, hash-verified before it is
trusted; an unverified prior refuses named) and
`delivery_now` (caller-owned epoch seconds). The dedupe
key binds watch hash plus sealed spec hash. A prior
acked/partial/planned/attempted delivery with the same
dedupe key inside the cooldown window suppresses the new
delivery (`suppressed` / `dedupe_cooldown`, sender not
called). After the cooldown it delivers again. Forged
claims are exempt from suppression entirely and the
receipt names `forged_dedupe_exempt`.

### Receipts and statuses

Every outcome is a hash-bound
`world-gallery-audit-watch-delivery/1` receipt binding the
sealed spec, spec-changed flag, prior delivery hash,
watch hash, classification, dedupe key, authorization,
fixture flag, caller clock, and — for attempted
deliveries — hash-chained per-attempt rows (target index,
channel, target hash, attempt number, outcome, retryable,
ack-ref hash, previous attempt hash). Statuses are a
closed vocabulary: `planned`, `suppressed`, `attempted`,
`acked`, `nacked`, `partial`, `failed`, `dead_letter`,
`rung_down`. Final status derivation: all targets acked
is `acked`; any acked/partial among others is `partial`
(per-target statuses named); all targets dead-lettered
is `dead_letter`; otherwise `failed`. Bounded retry
exhaustion and permanent nacks are `dead_letter`, named,
never rounded up.

Proof levels stay distinct in every receipt: planned is
not attempted is not acked; an ack is the injected
sender's claim and ack is not fixed — the underlying
finding may still stand; a fixture ack is never live;
`live` is always false because this organ cannot verify
live delivery; `deployed` and `published` are always
false and `publish_status` is `not_published`. The
unkeyed hashes prove internal consistency only, not
authenticity, delivery, deployment or publication. No
scheduler, persistence, publish or external-send claim is
made by the organ itself.

### Verify

`gallery_audit_watch_delivery_verify` re-derives the
delivery hash, spec seal, channel allowlist, status
vocabulary, attempt hash chain, attempted/unattempted
status consistency, provision and forged-code vocabulary,
and that deployed/published/live are all false (a forged
`live: true` is a `live_claim_forged` finding). It is a
pure read: verify with no receipt returns a named
`rung_down` (`delivery_receipt_missing`), valid false,
claiming and publishing nothing.

## Surfaces

- Kernel: `world_render(action="gallery_audit_watch_deliver",
  watch_receipt=..., delivery_spec=...,
  delivery_authorize=True, prior_delivery=...,
  delivery_now=..., delivery_sender=callable)` and
  `action="gallery_audit_watch_delivery_verify"` with
  `delivery_receipt=...`. Inapplicable delivery params on
  other actions refuse named; `watch_receipt` now applies
  to watch-verify and deliver only.
- Tool surface: same params as JSON strings / strict bool;
  no sender parameter exists, so delivery plans only.
  Graph output `render.gallery_audit_watch_delivery_receipt`.
- Endpoint: `POST /v1/devon/world-render` carries the
  delivery payloads; delivery is POST-only (a bare GET
  deliver refuses named), delivery payloads never ride a
  query string, `delivery_authorize` must be a JSON
  boolean, and `GET ?action=gallery_audit_watch_delivery_verify`
  is the pure-read rung-down verify. The endpoint injects
  no sender, so POST deliver plans/rung-downs honestly.

## Tests

7 new gate tests (`TestGalleryAuditWatchDelivery`):
planned/rung-down/strict-authorize; acked via injected
sender with hash chain, target/ack-ref never echoed,
fixture never live, tampered-live verify finding;
dedupe/cooldown suppression, post-cooldown redelivery,
forged exemption; bounded retry to ack, dead-letter on
exhaustion/permanent nack/sender exception, partial
multi-target; rung-down unverifiable watch, severity-gate
suppression, provision-regression classification; spec
refusals (allowlist, caps, unknown fields, secret/path
no-echo, inapplicable params); plain words, describe,
register and endpoint parity (POST deliver plans, POST
verify, GET verify pure-read, GET deliver/payloads
POST-only refused, truthy authorize refused).
