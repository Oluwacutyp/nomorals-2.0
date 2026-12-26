# Transit watch delivery audit (`transit_reroute_watch_delivery_audit`)

Stacked successor on PR #129 (`anu/transit-watch-delivery` @
`78bf959d94acacaa9e46836a6b3d5c32c4f15f1f`, verified live
before stacking; stack #74 → #92 → #106 → #113 → #121 →
#129 → this). Census unchanged: no new tool is registered
(1188 tools, pinned in `tests/registry_census.py`), because
the audit is a new action on the existing `route_place_chem`
organ. Actions on the organ go 27 → 28. Graph outputs gain
`geo.transit_reroute_watch_delivery_audit`. Unlike the
delivery seam (`NET_OUT`, because a caller-injected sender
may egress), the audit is declared `MEM_READ`: it is a pure
local read over caller-owned receipts, calls no sender,
opens no socket, and persists nothing.

## What this is, and what it is not

PR #121's `transit_reroute_watch` stops at a hash receipt
(`delivery=receipt_only_no_external_send`). PR #129's
`transit_reroute_watch_delivery` builds the seam that
receipt was shaped for: encode hash-verified watch events
per allowlisted channel and, only under strict boolean
authorization, hand envelopes to a caller-injected sender,
hash-chaining ack/nack receipts with dedupe keys, bounded
retry plans, and proof levels
`encoded != handed_off != received != acked`.

This successor is the auditor for that chain. Given the
delivery results/receipts a caller stored, it recomputes
every hash, checks ack/nack/partial/retry/dead-letter
completeness, names dedupe and cooldown violations, and
returns a verdict with a closed finding vocabulary, an
escaped plain-word digest, and its own hash receipt that
can be passed back for verification.

What is **not** claimed, anywhere in the result shape:

- **No send, ever.** No sender is injected, accepted, or
  called by this action; there is no sender parameter.
  `delivery` is `receipt_only_no_external_send` and
  `external_send_claimed`, `live_delivery_claimed`,
  `scheduler_claimed`, and `persistence_claimed` are
  `False` in every result and receipt.
- **A clean verdict is not delivery proof.** It proves the
  receipts are internally consistent — hashes recompute,
  the chain links, dispositions are complete, no dedupe or
  cooldown rule was broken. It does not prove any far side
  received anything; even an `acked` row remains the
  injected sender's report, exactly as PR #129 labels it.
- **No repair.** The audit names breaks; it does not
  re-send, re-chain, prune, or mutate the caller's chain.
  Dead letters and overdue retries are surfaced for the
  operator, not acted on.
- **No persistence.** Chain state stays caller-owned. The
  audit receipt is returned for the caller to store and
  pass back as `delivery_audit_receipt` to verify.

## Inputs

- `delivery_receipts` (required unless verifying an audit
  receipt alone): one delivery result, one bare delivery
  receipt, or a list of either in chain order, as objects
  or a JSON string. Caps refuse named, never truncate:
  1..50 receipts, ≤1,000,000 chars serialised. An audit over
  a truncated chain would certify what it did not see, so
  over-cap input is a refusal, not a partial audit.
- `prior_delivery` (optional): delivery result(s)/receipt(s)
  preceding the audited chain, same shapes. It anchors the
  first audited receipt's `previous_delivery_hash` link and
  contributes its delivered dedupe keys, so a handoff that
  repeats a prior delivery is named
  `dedupe_violation_prior_delivery`. Prior receipts are
  themselves hash-checked leniently: tampering is flagged
  `prior_receipt_hash_mismatch`, not trusted and not
  refused.
- `watch_result` (optional): the watch result/receipt the
  deliveries should bind. Its own hash is recomputed
  (tampering flagged `watch_receipt_hash_mismatch`) and
  every delivery receipt binding a different watch hash is
  flagged `watch_receipt_mismatch` (critical).
- `delivery_audit_receipt` (optional): a prior audit
  receipt to verify. Its hash must recompute; when receipts
  are also supplied, its audited-hash list and digest must
  match this audit's, else
  `audit_receipt_binding_mismatch` (critical). Supplied
  alone, it verifies hash-only (`audit_receipt_verified`).
- `audit_cooldown_s` (default 0): per channel+target
  handoff cooldown, 0..86400 seconds. Zero disables the
  check and is named as disabled by the receipt binding
  the value; it is never silently defaulted to a guess.
- `audit_as_of_epoch` (default: the call's `now`): the
  as-of instant for retry-overdue and issued-in-future
  checks, so audits are reproducible over stored chains.

Plain words: "audit watch delivery receipts" (also "verify
delivery chain", "audit transit watch delivery receipts");
the receipts and audit parameters travel alongside `ask`
as explicit parameters, exactly like delivery's
watch/authorize/targets. Endpoint parity is a pure read:
`GET|POST /v1/devon/route-place-chem?action=transit_reroute_watch_delivery_audit&delivery_receipts=DELIVERY_JSON&prior_delivery=PRIOR_JSON&watch_result=WATCH_JSON&delivery_audit_receipt=AUDIT_JSON&audit_cooldown_s=3600&audit_as_of_epoch=1800000000`,
with a catalog example on both verbs. GET is safe by
construction: the action has no sender, no socket, and no
state to mutate.

## Lenient where delivery is strict, strict where it counts

The delivery seam refuses a tampered prior or watch
receipt named, because it must never encode or send from
unverified state. The audit inverts that: tampering is
exactly what it exists to report, so a broken chain is
inspected whole and every break is a finding, instead of
refusing at the first one. Non-object entries, missing
hashes, unknown channels, and out-of-vocabulary proof
levels are findings, not crashes.

Two refusals are kept, both named and value-free:

- **Secret-shaped input** anywhere in receipts, prior,
  watch, or audit receipt — secret-named fields,
  bearer/`sk-`/GitHub/AWS/Slack/private-key/telegram-bot
  token shapes, credential URLs, the same scanner the
  delivery seam uses — is refused by path, never by value,
  before any finding is computed. An audit must never echo
  a credential into a finding, a digest, or a receipt.
  Hash fields are exempt: a sha256 digest is the proof
  mechanism, not a credential.
- **Structurally unusable input**: missing receipts (and
  no audit receipt to verify), invalid JSON, over-cap
  counts/chars, out-of-range cooldown/as-of. These refuse
  named with the bound, never clamp.

## Chain recomputation

For each receipt, in order:

- The delivery receipt hash recomputes from
  `watch_receipt_hash + event_names +
  channel_receipt_hashes + suppressed_event_names +
  authorized`, the identical canonical construction PR
  #129 issues. Mismatch is critical
  (`delivery_receipt_hash_mismatch`); a missing hash,
  wrong `kind`, or unsupported `receipt_version` is named.
- The chain link: each receipt's
  `previous_delivery_hash` must name the preceding
  receipt's hash, and the first audited receipt must name
  the `prior_delivery` head when one is supplied
  (`chain_link_mismatch`, critical). A first link with no
  anchor supplied is `chain_head_unanchored` at info
  severity — mid-chain audits are legitimate and do not
  invalidate the verdict.
- Duplicate receipt hashes in one chain are named;
  `issued_at_epoch` must be present, non-regressing along
  the chain, and not more than 300s ahead of as-of.
- Per channel row, the channel receipt hash recomputes
  from chain link + dedupe key + channel + target hash +
  payload hash + proof level + status + attempt, and the
  receipt's `channel_receipt_hashes` list must match the
  rows in count and value. The dedupe key itself
  recomputes from watch hash + deliverable event names +
  channel + target hash (`dedupe_key_mismatch`, critical),
  so a row cannot be re-pointed at another event set or
  target without breaking two hashes.
- Payload integrity: `payload_hash` and `payload_chars`
  recompute from the carried payload; payloads over the
  per-channel cap (telegram/whatsapp 4096, http/file
  65536) are named unless the row honestly carries
  `payload_too_large_named`. Suppressed rows
  (duplicate/quiet) must carry no payload. A raw `target`
  key in a row is critical (`raw_target_present`): rows
  carry masked target plus hash only, and the audit never
  echoes the raw value into findings or digest.
- Bare receipts (no channel rows) audit at receipt level
  only: `channel_rows_absent_named` at info severity, and
  the completeness counts name them under `bare_receipts`
  so ack/nack/retry unverifiability is explicit, never
  silently assumed clean.

## Ack/nack/partial/retry/dead-letter completeness

- Proof vocabulary is closed
  (`encoded|handed_off|received|acked`) with rank
  recomputed. Row status and sender status must agree
  with the proof level: `handed_to_sender_<proof>`,
  encoded-family statuses at `encoded`, sender
  `ack/received/accepted` mapping to
  `acked/received/handed_off`, nack-family statuses at
  `encoded`. A handed-or-above row with no sender status
  is `ack_without_sender_status`; with no injected-sender
  label, `sender_kind_missing_on_handoff`; handed without
  strict boolean authorization in the receipt is
  `handoff_without_authorization` (critical), and a
  non-boolean `authorized` is named on its own.
- `delivered_dedupe_keys` must equal exactly the handed
  rows' dedupe keys; `delivery_state` and
  `partial_delivery_named` must recompute from the rows
  (suppressed / partial / handed / encoded variants). A
  partial receipt claiming full handoff, or a full
  receipt claiming partial, is named — partial is never
  rounded up, in either direction.
- Every nack must carry a named error and exactly one
  disposition: a bounded retry plan, retries exhausted,
  or `retryable_named=False`. None of the three is
  `retry_disposition_missing`; plan plus exhausted is a
  contradiction named. Retry plans are checked whole:
  `next_attempt == attempt + 1`, delay 1..86400s, attempt
  below `max_attempts`, `not_before_epoch ==
  issued_at_epoch + delay` (1s tolerance), and a plan
  claiming a scheduler is an external-claim violation.
- Retries exhausted is the dead letter:
  `dead_letter_named_unresolved` (major) with the row
  surfaced in `dead_letters` as
  operator-action-required. A dead letter is a fact the
  operator must disposition, so it holds the verdict at
  attention until a later chain state resolves it; it is
  never counted as delivered.
- A retry plan whose `not_before_epoch` has passed at
  as-of with no later sender attempt for the same dedupe
  key is `retry_overdue_unattempted` (major): the plan was
  receipted but nobody re-invoked, and the audit names it
  instead of letting it age silently.
- Attempt sequences per dedupe key across the chain count
  sender attempts only (handed/nack rows): an encoded or
  duplicate-suppressed row reusing attempt 1 never reached
  the sender and is not a replay. Replayed attempt numbers
  (`attempt_replay`) and gaps or regressions
  (`attempt_sequence_gap`) break retry completeness even
  when every receipt hashes. Rows within one receipt must
  share one attempt number.

## Dedupe and cooldown violations

- The same dedupe key handed off twice in the audited
  chain is `duplicate_handoff_dedupe_key` (critical); handed
  again after appearing in `prior_delivery`'s delivered
  keys is `dedupe_violation_prior_delivery` (critical).
  This is the audit catching exactly what the seam's
  dedupe exists to prevent, including across caller
  restarts where the seam was handed stale state.
- A `duplicate_suppressed_named` row whose dedupe key was
  never handed in prior or earlier audited receipts is
  `duplicate_suppressed_without_prior`: suppression
  without a prior handoff means an alert was swallowed
  with nothing delivered in its place.
- With `audit_cooldown_s > 0`, two handoffs to the same
  channel+target-hash closer than the cooldown (by
  `issued_at_epoch`) are `cooldown_violation`, even for
  distinct event sets — dedupe stops identical repeats,
  cooldown stops alert storms to one target.

## Fixture-as-live and claim flags

This organ never claims external or live delivery, a
scheduler, or persistence. Any result or receipt carrying
`external_send_claimed`, `live_delivery_claimed`,
`scheduler_claimed`, `persistence_claimed`, or
`external_delivery_claimed` as true is
`external_claim_flag_true` (critical). When the sender
kind behind such a claim is a fixture
(`sender_kind_named` containing "fixture"), it is
additionally `fixture_sender_claimed_live` (critical) —
the specific forgery of dressing a labelled fixture ack
up as live delivery. An honestly labelled fixture ack
with all claim flags false audits clean: fixtures are how
the seam is tested, and the audit punishes the claim, not
the fixture.

## Findings, verdict, digest, receipt

Findings are a closed vocabulary
(`DELIVERY_AUDIT_FINDINGS`, 63 codes, published in
`status` as `delivery_audit_findings` and in every result
as `finding_vocabulary`); the audit asserts internally
that it only ever emits declared codes. Each finding
carries `code`, `severity` (`critical|major|info`),
`receipt_index`, `channel`, and an escaped
`detail_named`. `valid` means no critical and no major
findings (info findings — unanchored head, bare receipts —
are named without invalidating). `verdict` is `invalid`
(any critical), `attention` (major only), or `clean`.

The `digest` is one plain-word line: verdict, receipt/row
counts, proof and disposition counts, severity counts,
finding codes, short chain head and audit digest, and the
receipt-only label. It is entity-escaped with control
characters stripped, and it never contains payloads, raw
targets, sender errors, or provider ids — hostile text in
a receipt cannot break out of the digest or forge a line,
and finding details are escaped the same way.

The audit receipt binds audited receipt hashes, prior
head, watch hash, audit digest, validity, and verdict
under `receipt_hash`, and carries severity/finding/count
summaries plus the receipt-only claim flags. Passing it
back as `delivery_audit_receipt` verifies it (above);
verification is read-only and a mismatch is critical,
never a silent pass.

## Tests

Injected fixtures only; no test touches the network and
no test claims external delivery. `tests/
test_route_place_chem.py` gains 8 audit tests (54 → 62):
clean chained audit + receipt verify/tamper/verify-only;
chain-link, receipt-hash, and channel-hash tamper, bare
receipt, unanchored head; partial/nack/retry-plan/
overdue/dead-letter completeness and stripped-disposition
findings; dedupe duplicate/prior/suppressed-without-prior,
cooldown inside/outside, attempt replay; fixture-as-live
and claim-flag criticals, handoff without authorization;
secret-echo refusal and escaped digest/raw-target
non-echo; caps and malformed refusals, closed vocabulary;
plain words, status/sources, endpoint/graph/MEM_READ
parity, and this document. Existing action-count
assertions move 27 → 28. The measurement workflow already
gate-wires `tests/test_route_place_chem.py` and
`nomorals/**/*.py` in both `measurement.yml` paths and the
shared measurement job, so no workflow edit is needed; the
exact-head measurement dispatch is the proof, not this
document.

## Recount (delta-derived, CI-unproven until measurement)

- Tools: 1188 -> 1188 (no new tool; census unchanged).
- Actions on `route_place_chem`: 27 -> 28
  (`transit_reroute_watch_delivery_audit`, `MEM_READ`).
- Graph outputs: + `geo.transit_reroute_watch_delivery_audit`.
- Tests in `tests/test_route_place_chem.py`: 54 -> 62.
- Routes: unchanged (`GET|POST /v1/devon/route-place-chem`
  already exists; audit parameters join its handler and
  catalog examples).

## Owed

Exact-head registry measurement on this successor's head;
Striker Breaker + Merlin seam review on the exact head;
rebase and recount if PR #129 or anything below it in the
stack moves. **No merge** — stacked successor only. A real
transport, scheduler, and persistence remain separate
successors; this audit proves receipt-chain integrity and
completeness, never far-side delivery.
