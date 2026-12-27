# Expansion audit layer

The expansion planner (PR902) originates departments beyond the
existing set, decomposes them into primitives, names provisional
tool-births, sequences waves, registers risks, and receipts scenario
coverage with `silent_skips=0`. That organ answers "what should exist
next, and what is owed?" This layer answers the next honest question:
"is this plan receipt trustworthy, who was told about its findings,
and did anyone acknowledge them — without any of those steps quietly
upgrading a plan into built bytes, a fixture into live proof, or an
acknowledgement into a fix?"

Everything here lives inside the same `expansion_planner` tool and
the same `/v1/devon/expansion-planner` route. No new tool and no new
route are registered, so the registry census (1189 tools, 83
needs-brain) and every lint/unknown ceiling are unchanged by
construction. The audit layer is four new actions on the existing
organ: `audit`, `dispatch_audit`, `ack_audit`, and `verify_packet`.

## Why an audit layer at all

A plan receipt is a claim. It claims departments are new rather than
renamed duplicates, that tool-births are provisional rather than
proven, that coverage gaps are named rather than skipped, and that
nothing in it is built or live. Claims drift: a receipt can be
edited after issuance, quoted against the wrong commit, re-sent to
the same person every hour, or acknowledged in a thread and then
treated as resolved. Each of those failure modes is cheap to create
and expensive to discover later, because downstream waves sequence
real work on top of the plan.

The audit layer therefore treats the receipt as evidence to be
checked, not as truth to be repeated. It recomputes hashes, checks
flag types strictly, names every finding with a severity and a
remediation obligation, seals findings into a packet before any
dispatch, masks recipients everywhere a receipt is written, dedupes
repeat dispatches inside a cooldown window, and records
acknowledgements in a form that cannot be mistaken for remediation.

## Action: audit

`audit` takes one expansion receipt (a plan, coverage, departments,
or any other receipt the planner issued), optionally the existing
department set, an expected SHA, and a strict-boolean `fixture`
flag. It returns a new receipt of kind `expansion_audit` with:

- `audited_receipt_hash`: the hash of the receipt under audit.
- `verdict`: `clean` when there are no critical findings, otherwise
  `findings`. There is no third verdict and no partial pass.
- `findings`: every problem found, each with a stable `code`, a
  `severity` (`critical` or `warning`), a human `detail`,
  `fixed: false`, and `remediation_owed` for criticals.
- `remediation_owed`: the critical codes, in finding order.
- `fixed: false`, `ack_is_fix: false`, `receipt_only: true` on
  every audit receipt, clean or not. Auditing never fixes.

Checks performed, in order:

1. Secret scan. A receipt carrying secret-shaped material (provider
   tokens, private-key blocks, or `api_key=` / `access_token=` /
   `password=` assignments, quoted or unquoted) is refused outright
   and never echoed back in the error. The unquoted-assignment case
   matters: the predecessor scan only matched quoted assignments, so
   a bare `api_key=...` string in a goal field passed through. The
   audit layer closes that hole for the whole organ.
2. Receipt hash. `receipt_hash` must be 64 lowercase hex characters
   and must recompute exactly over the canonical JSON of the receipt
   body (sorted keys, compact separators, `ok`/`action` excluded).
   A mismatch is `receipt_hash_mismatch`, critical: the receipt was
   altered or forged after issuance, and nothing else in it can be
   trusted at face value.
3. SHA consistency. When `expected_sha` is supplied (7–64 hex
   characters), it must prefix the audited `receipt_hash`. This is
   the "are we even auditing the receipt we named?" check — the same
   exact-head discipline the team applies to pull requests, applied
   to plan receipts. A mismatch is `sha_inconsistent`, critical.
4. Strict booleans. `plan_is_bytes`, `built`, and `live` must be
   exactly `false`, of boolean type. `0`, `"false"`, `"no"`, and
   `null` are not false here; they are `*_not_strict_bool`
   criticals, because a flag that is only falsy-by-accident will be
   truthy-by-accident somewhere downstream. A strict `true` on any
   of the three is `*_claimed`, critical: a plan is not bytes, not
   built, and not live, and a receipt saying otherwise is lying
   about its proof level.
5. Fixture honesty. The receipt's own `fixture` flag must be a
   strict boolean. Auditing with `fixture: true` a receipt that
   claims `live: true` is `fixture_claimed_live`, critical. Fixture
   evidence exercises the machinery; it never certifies a live
   system, and the audit receipt itself carries `live: false`
   always.
6. Silent skips. `silent_skips` must be exactly `0`. Anything else,
   including a missing field, is `silent_skips_nonzero`, critical.
   The planner's core promise is that every domain, department,
   primitive, and scenario is accounted for; a nonzero skip count
   breaks the promise in the one place it cannot be seen.
7. Beyond-existing. When the existing department set is supplied,
   every proposed department is checked against it. A proposal that
   already exists is `department_not_beyond_existing`, critical —
   origination credit for a rename is exactly the kind of quiet
   inflation this layer exists to catch. Each proposal must also
   carry `built: false` strictly.
8. Duplicates. Every entry in `duplicates_named` must carry
   `counted_as_new: false` strictly. A duplicate without that flag
   is `duplicate_counted_as_new`, critical.
9. Tool-births. Every named tool-birth, whether listed at plan level
   or nested under a department (deduplicated by tool name so the
   same birth is never double-counted), must carry
   `provisional: true` and `fixture_counts_as_live: false`,
   strictly. A birth claiming `proven_on_live_task: true` must name
   a `live_proof_receipt`; without one it is
   `birth_proven_without_live_receipt`, critical. Provisional is
   the default state of every birth until a live task proves it,
   and fixture runs never discharge that obligation.
10. Wave order. Wave numbers, when present, must be `0..n-1` in
    order; otherwise `waves_not_sequential`, a warning, because
    sequencing is recoverable in a way hash forgery is not.

Findings are capped at 500 per audit so a pathological receipt
cannot produce an unbounded response; the cap is on reporting, and
the verdict is already `findings` long before it binds.

## Action: dispatch_audit

`dispatch_audit` audits a receipt, seals the result into a packet,
and — only when a sender is injected by the host process — offers
the packet to that sender. It is receipt-only by design:

- Injected sender. The organ has no built-in transport. It cannot
  email, message, or post anywhere on its own. The host injects a
  callable `sender(packet)`; over HTTP and over the registry tool
  surface no sender exists, so dispatch there always returns
  `sealed_not_sent_no_sender` with `sent: false`. A sealed packet
  is evidence prepared for delivery, not delivery.
- Strict acceptance. `sent: true` requires the sender to return
  exactly `True`, or a dict whose `accepted` is exactly `True`.
  Truthy values (`1`, `"yes"`, `{"accepted": "yes"}`) are not
  acceptance; they return `sender_did_not_accept`, `sent: false`.
  A sender that raises is named by exception type in
  `sender_error` and likewise `sent: false`. Delivery claims are
  earned by the transport, never assumed by the organ.
- Masked recipient. The raw recipient never enters the packet or
  the receipt. Email-shaped recipients mask to `s***@example.com`
  form (first local character plus domain); other labels mask to
  their first two characters plus `***`. The injected sender owns
  routing — it knows whom the masked label refers to — so the
  organ cannot leak an address into logs, receipts, or packets
  even when a caller supplies one. Secret-shaped recipients are
  refused, not masked and forwarded.
- Sealed packet. The packet carries the masked recipient, the
  dedupe key, the audit summary (audited hash, verdict, findings,
  critical count, remediation owed, audit receipt hash), and the
  honesty flags `live: false`, `built: false`, `fixed: false`,
  `ack_is_fix: false`, `receipt_only: true`, `silent_skips: 0`,
  plus `sealed: true` and a `packet_hash` computed over the whole
  packet. Any later edit — flipping `fixed`, softening the
  verdict, dropping a finding — breaks the seal.
- Hash/SHA gate. Dispatch is refused outright when the audit finds
  `receipt_hash_mismatch`, `sha_inconsistent`, or a missing or
  malformed receipt hash. Findings about content may be dispatched
  (that is the point of telling someone), but a receipt whose
  identity does not verify is never forwarded as if it were the
  named plan.
- Dedupe and cooldown. The dedupe key hashes the audited receipt
  hash, the masked recipient, and the packet kind, so the same
  findings to the same person dedupe while different findings or a
  different recipient do not. Callers pass `prior_dispatches`
  (previous dispatch receipts or `{dedupe_key, dispatched_at}`
  entries); a matching key inside `cooldown_seconds` (default
  3600, capped at 86400) suppresses the dispatch with status
  `suppressed_duplicate` and the sender is not called. A matching
  key with no usable clock evidence also suppresses
  (`duplicate_without_clock_evidence`): when in doubt, do not
  re-send. After the cooldown the same packet may dispatch again,
  because a reminder after an hour is coordination, while the same
  packet every minute is spam.
- Fixture dispatch. With `fixture: true` the packet is sealed and
  dedupe is exercised, but the sender is never called and the
  status is `fixture_sealed_not_sent`. A fixture run therefore
  cannot pose as a live delivery in any log or receipt, which is
  the dispatch-side half of fixture≠live.

The dispatch receipt records `status`, `sent`, `sender_error`,
`suppressed_reason`, `recipient_masked`, `dedupe_key`,
`dispatched_at` (only when actually sent), `cooldown_seconds`, and
the sealed `packet` itself, so a later ack or verification needs
nothing beyond the receipt.

## Action: ack_audit

`ack_audit` records that a named party acknowledged a sealed
packet. It verifies the packet seal first and refuses to ack a
tampered packet. `acknowledged` must be a strict boolean; the
acknowledger is masked exactly like a recipient.

The ack receipt is deliberately unglamorous: `acknowledged` as
given, `fixed: false`, `ack_is_fix: false`, the packet's
`remediation_owed` carried forward verbatim, and
`remediation_still_owed` true whenever that list is non-empty. The
`next` field says the quiet part out loud: remediation receipts are
owed and this ack closes nothing. An acknowledgement proves a human
or agent saw the findings; it is evidence about attention, not
about the state of the system. Closing a finding requires a new
plan or remediation receipt that audits clean, not a reply in a
thread.

## Action: verify_packet

`verify_packet` recomputes a packet's seal and checks its honesty
flags: `sealed` strictly true, `fixed` strictly false,
`ack_is_fix` strictly false, no `live` or `built` claim, and no
fixture packet claiming `sent`. It returns `valid` plus the list of
critical codes, mirroring the planner's existing `verify` action
for plan receipts. Verification is pure and local; it trusts
nothing in the packet except what the hash covers.

## Surfaces

- Python: `expansion_planner(action="audit" | "dispatch_audit" |
  "ack_audit" | "verify_packet", ...)`, plus the direct functions
  `audit_plan`, `dispatch_audit`, `ack_audit`, and
  `verify_audit_packet`. Only the Python surface can inject a
  sender, because a callable is not serializable and should not be.
- Registry tool: the existing `expansion_planner` tool gains the
  four actions and the `receipt`, `recipient`, `expected_sha`,
  `packet`, `acknowledged`, and `acknowledged_by` parameters. No
  sender parameter exists there, so registry dispatch is
  receipt-only by construction.
- HTTP: `GET`/`POST /v1/devon/expansion-planner` passes the same
  parameters through. Caps, secret refusals, and strict-boolean
  checks live in the organ, never clamped or coerced in the
  handler. A string `"true"` arriving over JSON for `fixture` or
  `acknowledged` is refused by the organ, which is the correct
  outcome: transports that cannot carry booleans faithfully should
  fail loudly rather than guess.
- Plain words: queries containing "audit" route to `audit`,
  "audit … dispatch/send" to `dispatch_audit`, and "audit … ack"
  to `ack_audit`, ahead of the older coverage routing so "audit
  the expansion plan" cannot be misread as a coverage request.

## What this layer does not do

It does not build departments, birth tools, run live tasks, send
messages on its own, store dispatch history (callers own
`prior_dispatches`, the same way they own prior receipts), or mark
anything fixed. It does not raise the census, add routes, or touch
lint ceilings. Its entire output is receipts about receipts — which
is exactly the layer a planner that originates new departments
needs before its plans start sequencing real work: proof that the
plan being followed is the plan that was issued, that its claims
are stated at their true proof level, that the people who needed
to see its findings were told once, masked, and that their
acknowledgement was recorded as attention rather than repair.
