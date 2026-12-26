# Gallery delivery audit-watch delivery

Successor slice stacked on the gallery delivery audit watch
(PR #186). Same `world_render` tool, no new tool, census
1188/83 unchanged.

The delivery audit watch
(`gallery_audit_watch_delivery_audit_watch`) diffs successive
delivery audits against caller-owned previous state under
sealed thresholds into closed events — baseline, no_change,
new_finding, finding_resolved, dead_letter_growth,
ack_rate_drop, fixture_as_live, recovered, rung_down — and
issues a hash-bound watch receipt. This slice is the delivery
seam over that watch receipt: it encodes one hash-verified
audit-watch receipt for allowlisted channels and attempts it
only through a caller-injected sender, issuing a hash-bound
delivery receipt the verify action re-derives pure-read. It is
the delivery-audit-watch analogue of
`gallery_audit_watch_deliver` (publish-audit watch delivery).

Receipt-only by construction. There is no built-in send, no
scheduler, no persistence, and no server state: the caller
holds the watch receipt, the delivery spec, and the prior
delivery receipt, and presents them on each call. The
tool/endpoint surface injects no sender, so it can only plan
(named `planned`/`rung_down`, never a send claim). Delivering
an audit-watch receipt fixes nothing, deploys nothing, and
publishes nothing. `deployed` and `published` are always
`False`, `publish_status` is always `not_published`, and
`live` is always `False` on every result and receipt this
slice issues. An ack is the sender's claim that a message
landed, never a fix; a fixture sender is never live; a
fixture claimed live in the audited deliveries is the
standing forged claim that alarms every poll.

## Actions

Two new actions on the existing `world_render` tool:

- `gallery_audit_watch_delivery_audit_watch_deliver` — plan
  or attempt delivery of one hash-verified delivery-audit-
  watch receipt.
- `gallery_audit_watch_delivery_audit_watch_delivery_verify`
  — re-derive an audit-watch delivery receipt pure-read; when
  the audit-watch receipt rides along it is hash-verified and
  cross-bound (watch hash plus classification re-derived).

Plain words: "deliver gallery delivery audit watch" names the
delivery action and "verify gallery delivery audit watch
delivery" names verify. Existing phrases keep their actions:
"deliver gallery audit watch" still delivers the publish-audit
watch, and "watch gallery delivery audit" still watches.
Plain words inject no sender, so they plan only.

## Inputs

Delivery is POST-only; payloads never ride a query string.
Verify is GET pure-read (a missing receipt is a named
`rung_down`, never a claim), and its payloads are likewise
POST-only when supplied.

- `delivery_audit_watch_receipt` — the
  `world-gallery-audit-watch-delivery-audit-watch/1` receipt
  to deliver, bare, wrapped
  (`delivery_audit_watch_receipt` key), or as JSON text. It
  is hash-verified (the audit-watch verify re-derivation:
  hash, spec seal, snapshot consistency, embedded current
  audit, event list recomputed from bound snapshots and
  sealed thresholds) before anything in it is trusted.
- `delivery_spec` — the sealed delivery spec (below), bare
  or JSON text.
- `delivery_authorize` — strict boolean. Exactly `True`
  authorizes an attempt; `False` plans; truthy non-booleans
  (`"yes"`, `1`, `[]`) refuse named, never coerced, at both
  the kernel and the endpoint.
- `prior_delivery` — the caller-owned prior delivery receipt
  for this slice
  (`world-gallery-audit-watch-delivery-audit-watch-delivery/1`),
  bare, wrapped, or JSON text, hash-verified before dedupe
  trusts it. A tampered prior refuses named.
- `delivery_now` — caller-owned non-negative integer epoch
  for cooldown arithmetic. The organ reads no clock of its
  own for this seam.
- `delivery_sender` — a callable injected by the caller in
  process. It is never accepted over HTTP or the tool
  surface, which is exactly why those surfaces plan only.

Inapplicable parameters refuse named on every other action —
nothing is silently ignored. `delivery_spec`,
`delivery_authorize`, `delivery_now`, and `delivery_sender`
apply to the two deliver actions only;
`delivery_audit_watch_delivery_receipt` applies to the new
verify only; `delivery_audit_watch_receipt` applies to the
audit-watch verify, the new deliver, and the new verify
(cross-binding).

## Sealed delivery spec

The spec is validated and sealed into a hashed object bound
into every receipt; changing any field after the fact breaks
the seal, and a spec change against the prior delivery is
named (`spec_changed`), never silent.

- Channels are an allowlist: `webhook`, `email`, `chat`,
  `log`, `pager`. Anything else refuses named.
- Targets: either `targets` (1..8 rows of
  `{channel, target_ref}`) or the single-target shorthand
  `channel`/`target_ref`, never both. A `target_ref` is a
  non-empty string of at most 200 chars without whitespace.
  Raw target refs ride solely in the envelope handed to the
  injected sender; receipts bind only `channel` plus the
  target hash, so a receipt never echoes where a message was
  addressed.
- `label` — at most 80 chars, secret/path screened.
- `min_severity` — one of critical/high/medium/low/info
  (default low). A watch classification below the gate is
  `suppressed`/`below_min_severity` and the sender is not
  called.
- `max_attempts` — integer 1..5 (default 3), bounded retry,
  refused never clamped. The sealed retry-delay plan
  (0/30/120/600/1800s prefix) is the schedule the caller
  applies between calls; attempts inside one call are
  immediate and bounded, and nothing sleeps.
- `cooldown_seconds` — integer 0..86400 (default 3600).
- `fixture` — strict boolean (default false). A fixture
  sender's ack is named `fixture_sender_ack_not_live`;
  fixture is never live.

Unknown spec fields refuse named. Secret- or path-bearing
input anywhere (spec, watch receipt, prior delivery, label,
target ref) refuses with no echo of the offending value.

## Classification

Delivery classifies the verified watch receipt, never the
caller's summary of it:

- `events` — the closed event names in fixed primary
  precedence (fixture_as_live, dead_letter_growth,
  new_finding, ack_rate_drop, rung_down, recovered,
  finding_resolved, baseline, no_change).
- `primary_event`, `alert` — as bound in the watch receipt.
- `severity` — re-derived from the event severities
  (fixture_as_live critical; dead_letter_growth and rung_down
  high; ack_rate_drop medium; baseline, finding_resolved,
  and recovered low; no_change info; new_finding carries its
  gated finding severity).
- `fixture_as_live` / `forged_claim` — the standing forged
  claim: an audited fixture delivery claimed live. It is
  critical and dedupe-exempt (below).
- `rung_down`, `verdict`, `findings_total`,
  `dead_letter_count`, `ack_rate`, `digest` — the watch
  snapshot summary, carried into the envelope so a receiver
  sees what changed without the receipt body.

The dedupe key binds the watch hash and the spec hash, so
the same watch under a changed spec is a different delivery,
named as such.

## Outcomes

Every call issues a hash-bound receipt
(`delivery_audit_watch_delivery_hash` over the receipt core)
with a closed status vocabulary — planned, suppressed,
attempted, acked, nacked, partial, failed, dead_letter,
rung_down — and a closed reason vocabulary whose status
mapping verify re-checks:

- `rung_down` / `watch_receipt_unverifiable` — the watch
  receipt is missing, tampered, or hash-inconsistent.
  Delivery is not claimed, classification and dedupe key are
  null, and the prior delivery hash is carried forward
  (`carried_prior_delivery_hash`) so the caller's chain does
  not break.
- `suppressed` / `below_min_severity` — under the sealed
  severity gate; sender not called.
- `suppressed` / `dedupe_cooldown` — the caller-owned prior
  delivery has the same dedupe key, a delivered/planned
  status, and is inside the sealed cooldown (or either clock
  is absent, which is treated as inside — unknown time never
  re-alarms a deduped watch). Sender not called.
- `planned` / `not_authorized` — authorize is not exactly
  `True`. Planned is not attempted is not acked.
- `rung_down` / `no_sender_injected` — authorized, but no
  sender was injected and there is no built-in send. This is
  the tool/endpoint outcome for an authorized call: named,
  prior state carried, nothing claimed sent.
- `acked` / `partial` / `dead_letter` / `failed` with reason
  `attempted_via_injected_sender`, or
  `fixture_sender_ack_not_live` for a fixture ack/partial.

The forged exemption: a standing `fixture_as_live` claim
alarms every poll, so it is exempt from dedupe/cooldown
suppression — suppressing it would silence exactly the claim
that must stay loud. The exemption is bound into the receipt
(`forged_dedupe_exempt`) and verify re-checks it against the
classification. The severity gate still applies first: a
critical fixture claim passes any gate except a spec that
deliberately sets `min_severity` above critical, which the
closed severity vocabulary makes impossible.

## Attempts

With authorize exactly `True` and a sender injected, each
target is attempted up to `max_attempts` times. The envelope
handed to the sender binds the channel, raw target ref,
label, fixture flag, watch hash, primary event, events,
severity, alert, fixture-as-live flag, verdict,
dead-letter count, ack rate, digest, attempt number, dedupe
key, `deployed`/`published` false, and
`ack_is_not_fixed: true`.

Sender replies are a closed vocabulary: `ack`/`acked`,
`partial`, `nack`/`nacked` (retryable only when the reply
says exactly `retryable: true`), `fail`/`failed` (retryable
unless exactly `retryable: false`). Anything else — a
non-dict reply, an unknown status, a sender exception — is a
failed attempt, never rounded up. An `ack_ref` string is
hashed into the attempt row, never echoed.

Each attempt is a hash-chained row: target index, channel,
target hash, attempt number, outcome, retryable, ack-ref
hash, fixture flag, previous attempt hash, attempt hash. The
chain seeds from the dedupe key and prior delivery hash, so
attempts cannot be reordered, dropped, or spliced across
deliveries without breaking verify. A target whose final
outcome is failed or nacked — retry exhausted or permanent —
is `dead_letter`, named per target in `target_statuses`.
Overall status is the honest algebra over targets: all acked
is `acked`; any acked/partial among others is `partial`; all
dead-letter is `dead_letter`; anything else is `failed`.

## Verify

`gallery_audit_watch_delivery_audit_watch_delivery_verify`
re-derives the receipt pure-read: receipt hash, spec seal,
channel allowlist and target-hash shape, spec bounds,
fixture/authorized/spec-changed flag types, status and
reason vocabularies and their mapping, classification event
vocabulary/precedence/primary/alert/severity/forged-exempt
consistency, dedupe key recomputation, attempt hash chain,
per-target attempt sequence and bounds, target statuses and
overall status re-derived from attempts, and forged
deployed/published/live/publish-status/authority claims as
findings. Unknown receipt fields are a finding, never
ignored. When the audit-watch receipt rides along, it is
hash-verified and cross-bound: watch hash must match and the
classification must re-derive exactly. A missing receipt is
`rung_down` named. Verify sends nothing, fixes nothing, and
publishes nothing; a valid receipt proves the delivery
record re-derives, not that any live target received
anything — that still requires a host receipt this organ
cannot issue.

## Surfaces

- Kernel: `world_render` actions above; `describe` names the
  actions, contract, channels, and statuses.
- Tool registry: both actions `MEM_READ` (the seam plans on
  this surface; no sender exists there), parameters and
  graph output declared, plain-word example registered. The
  tool function passes `delivery_authorize` only for the two
  deliver actions.
- HTTP: `POST /v1/devon/world-render` carries the payloads;
  `GET` verify is pure-read `rung_down`, GET deliver and any
  payload on GET refuse 400 POST-only, and a truthy
  non-boolean `delivery_authorize` refuses 400 strict.

## Counts

No new tool: two actions on `world_render`, census 1188
tools / 83 needs-brain unchanged. Test and line counts are
recounted delta-derived in the packet and in
`docs/SUITE_RUNTIME.md` / `README.md`; exact-head measurement
is dispatched on the stacked head and remains the proof, not
this document. Measurement queued is not green: Striker
Breaker and Merlin seam review are owed on the exact head
before any merge, and this slice merges nothing.
