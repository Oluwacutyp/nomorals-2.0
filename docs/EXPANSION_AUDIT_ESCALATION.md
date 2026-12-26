# Expansion audit-escalation over watch

Stacked successor layer on the expansion audit-watch (PR #940 head
`e63c2883b3717698a5b89080e5d9b2313055f30c`, branch
`anu/expansion-audit-watch`). Same organ (`expansion_planner`), same
route (`/v1/devon/expansion-planner`), no new tool and no new route:
the registry census (1189 tools / 83 departments, as recorded on the
base chain) and every ceiling are unchanged by this layer. That
census statement is a counts-delta statement about this diff — three
actions added inside an existing organ, zero tools, zero routes,
zero departments — and it is CI-unproven until the dispatched
measurement run on the exact head completes; a queued run is not a
green run, and this document does not claim otherwise.

## Where this layer sits

The chain so far, each layer distinct and none of them a fix:

1. **Plan** — originate departments beyond the existing set. A plan
   is not bytes: `plan_is_bytes=False`, `built=False` on every
   receipt.
2. **Audit** — hash-verify a plan receipt, name findings, fix
   nothing.
3. **Dispatch** — seal an audit packet for a masked recipient; send
   only through an injected sender.
4. **Delivery** — deliver a sealed packet through an injected
   sender; delivery is transport evidence, never repair.
5. **Watch** — verify a batch of delivery and ack receipts against
   a required clock and ack/remediation SLAs, name what is overdue,
   and emit an escalation *plan*. The watcher has no sender, sends
   nothing, escalates nothing, fixes nothing. `escalated=False`,
   `sent=False`, `delivered_by_watch=False`, `watch_is_fix=False`.
6. **Escalation (this layer)** — turn a verified watch plan into
   bytes, but only through an injected sender owned by the caller.
   Escalation is transport, not repair: `escalation_is_fix=False`,
   `ack_is_fix=False`, `watch_is_fix=False`,
   `delivery_is_fix=False`, `fixed=False` on every receipt this
   layer emits, including a successful one.

The honest gap this layer closes is narrow and real: before it, a
watch receipt could name an overdue ack and plan an escalation, but
nothing in the organ could carry that plan to a recipient with the
same discipline (masked recipient, dedupe/cooldown, strict sender
acceptance, hash-verified receipt, ack that is not a fix) that
dispatch and delivery already had. The alternative — letting the
watcher grow a sender — would blur the exact boundary the watch
layer was built to hold. So the sender lives here, in a separate
action, and the watcher stays senderless.

## Actions

### `escalate_audit_watch`

Inputs: `watch_receipt` (required), `recipient` (required, masked
before it touches anything), `sender` (injected callable or
`None`), `prior_escalations` (dedupe evidence),
`cooldown_seconds` (default 3600, cap 86400, never clamped),
`now` (epoch seconds, for cooldown arithmetic and
`escalated_at`), `fixture` (strict bool), and optionally
`watch_ack_receipt`.

Order of judgement, each step named when it refuses:

- `fixture` must be a strict boolean. `1`, `"true"` and `"yes"` are
  refused, not coerced.
- The watch receipt is hash-verified first
  (`verify_audit_watch`). A tampered watch, a watch claiming it
  sent/escalated/fixed something, a watch with nonzero
  `silent_skips`, or a watch whose accounting is inconsistent is
  refused with the critical codes named. Nothing is sent on an
  unverifiable plan.
- A fixture watch presented for live escalation is refused:
  fixture is not live, and a rehearsal plan must never page a real
  recipient. Conversely a live watch escalated with
  `fixture=True` exercises sealing and dedupe only — the sender is
  not called, so fixture can never pose as a live escalation.
- The recipient is masked (`o***@example.com` shape) before it
  enters the envelope or receipt. The raw recipient never appears
  in either; the injected sender sees only the masked label and
  owns routing, so this organ cannot leak an address it was handed.
  A secret-bearing recipient is refused and not echoed.
- An optional watch-ack receipt is hash-verified and must name
  this exact watch (`watch_receipt_hash` match), carry strict
  booleans, and claim no fix and no escalation of its own. It is
  then *recorded* (`watch_acknowledged`) and never obeyed as a
  cancellation: an ack is not a fix, so an acknowledged overdue
  item still escalates. A watch ack naming a different watch is
  refused named (`watch_ack_names_a_different_watch`).
- Every entry in the watch's escalation plan is accounted into the
  envelope: `counts.total` is the plan length, `counts.accounted`
  is what the envelope carries, and they are equal by construction
  with `silent_skips=0`. `counts.reasons` tallies the plan by
  reason (`ack_overdue`, `remediation_overdue`, `not_delivered`,
  `clock_evidence_missing`, `future_delivered_at`,
  `invalid_delivery_receipt`, …) so a reader can see the shape of
  the escalation without re-walking the watch. A malformed plan
  entry is named (`escalation_plan_entry_malformed`) and still
  accounted, never silently dropped. A plan entry whose
  `recipient_masked` is not actually masked — a forged raw address
  smuggled into a re-hashed watch — is withheld as `***`, never
  echoed into the envelope or receipt.
- Dedupe: `escalation_key` hashes the watch receipt hash, the
  masked recipient, and the sorted reason set. A prior escalation
  with the same key, `escalated=True` as a strict boolean, inside
  the cooldown window suppresses this one
  (`duplicate_within_cooldown`); the same prior with no clock
  evidence on either side suppresses it as
  `duplicate_without_clock_evidence`, because unprovable freshness
  is not freshness. A prior whose `escalated` flag is not a strict
  boolean makes the dedupe evidence unusable and is refused rather
  than guessed at. A prior that did not escalate suppresses
  nothing. Outside the cooldown, re-escalation proceeds — overdue
  that stays overdue is allowed to page again, on the record.

Statuses, exactly one per receipt, and the sender is called in
exactly one of them:

- `no_escalation_owed` — the watch plan is empty (clear, or
  attention with nothing to escalate). The sender is **not**
  called: calling it would invent bytes the watch never owed.
  `escalated=False`.
- `suppressed_duplicate` — dedupe/cooldown held. Sender not
  called. `escalated=False`, `suppressed_reason` named.
- `sealed_not_escalated_no_sender` — no sender injected (always
  the case over HTTP and on the registry surface). The envelope
  is sealed and receipted; `escalated=False`. A sealed envelope
  is a plan, and a plan is not bytes.
- `fixture_sealed_not_escalated` — fixture mode. Sender not
  called even if one was injected. `escalated=False`.
- `sender_did_not_accept` — the sender was called and did not
  strictly accept, or raised. A raised sender is named by
  exception type only (`sender_error`), never by message, so a
  sender cannot leak a secret through its error text into the
  receipt. `escalated=False`.
- `escalated_sender_accepted` — the sender strictly accepted:
  returned `True`, `{"accepted": True}`, `{"escalated": True}` or
  `{"delivered": True}`. Truthy strings, `1`, and
  `{"accepted": "true"}` are not acceptance and not bytes.
  `escalated=True`, `sent=True`, `delivered=True` (the three
  always agree; disagreement is a verify-time critical),
  `escalated_at` is the caller's `now` or `None` — the organ
  does not invent a clock.

The receipt also carries the sealed `envelope` (kind
`expansion_audit_escalation_envelope`, with `envelope_hash` over
its contents), the watch verdict, the remediation codes still
owed across the watch entries (`remediation_owed`,
`remediation_still_owed`), and a `next` line that says the quiet
part out loud: remediation receipts are still owed, escalation
is transport, not repair.

### `verify_escalation`

Recomputes the receipt hash and refuses claim inflation, the same
posture as `verify_delivery` and `verify_audit_watch`:

- wrong kind, hash mismatch, any non-strict boolean among
  `escalated/sent/delivered/fixture/fixed/ack_is_fix/
  watch_is_fix/delivery_is_fix/escalation_is_fix/live/built/
  plan_is_bytes`;
- `fixed=True`, or any of escalation/ack/watch/delivery claimed
  as a fix, or live/built claimed;
- fixture claimed escalated live;
- `escalated=True` under any status other than
  `escalated_sender_accepted` — escalated without sender
  acceptance is a forgery shape;
- `no_escalation_owed` carrying plan entries;
- `escalated`, `sent`, `delivered` disagreeing;
- nonzero `silent_skips`;
- accounting inconsistency across `counts`, `escalation_count`
  and the envelope's escalation list;
- a missing or malformed `watch_receipt_hash`.

A secret-bearing receipt is refused and not echoed. Verification
is read-only and sends nothing.

### `ack_escalation`

Records acknowledgement of a verified escalation receipt.
`acknowledged` must be a strict boolean; a tampered or
claim-inflated escalation receipt is refused with the verify
codes named. The acknowledger is masked. The ack receipt lists
the escalation reasons still owed and the remediation codes still
owed, and carries `fixed=False`, `ack_is_fix=False`,
`escalation_is_fix=False`: acknowledging an escalation closes
nothing, exactly as acknowledging a delivery or a watch closes
nothing. An ack of a `no_escalation_owed` or
`sealed_not_escalated_no_sender` receipt is recorded honestly —
`escalated` on the ack receipt mirrors the escalation receipt,
so an ack can never upgrade a non-escalation into one.

## Plain words and surfaces

Plain-words routing puts escalation before the watch branches, so
"escalate the expansion audit watch" reaches
`escalate_audit_watch`, "verify the escalation" reaches
`verify_escalation`, and "acknowledge the escalation" reaches
`ack_escalation`, without stealing "watch the expansion audit
deliveries" or "acknowledge the watch" from their layers. The
status action lists all three new actions.

Over HTTP (`POST /v1/devon/expansion-planner`) and on the
registry tool surface there is no injected sender, by
construction: escalation there seals and receipts with
`escalated=False`. Only a caller who injects a sender in-process
can turn a watch plan into bytes, and that caller owns routing,
credentials and the actual transport. This organ holds no
credentials, opens no sockets, and reads no clock of its own.

## Honesty ledger

- **Plan ≠ bytes.** A watch plan, a sealed envelope, and a
  no-sender receipt are all plans. Bytes exist only when an
  injected sender strictly accepts, and the receipt says which.
- **Fixture ≠ live.** Fixture watches cannot escalate live;
  fixture escalation never calls the sender; a fixture receipt
  claiming live escalation fails verification.
- **Ack ≠ fixed.** A watch ack does not cancel an escalation; an
  escalation ack does not close remediation. Both are recorded,
  neither is obeyed as repair.
- **Escalation ≠ fix, watch ≠ fix, delivery ≠ fix.** Transport
  and observation layers never claim repair. Remediation is owed
  until remediation receipts say otherwise, and no layer in this
  chain mints those.
- **Silent skips = 0.** Every plan entry is accounted into the
  envelope, malformed entries named, counts tallied by reason,
  `accounted == total` checked again at verify time.
- **Secrets refused, not echoed.** Secret-bearing watch receipts,
  watch acks, recipients and escalation receipts are refused
  without echo; sender exceptions surface as a type name only;
  unmasked forged recipients are withheld as `***`.
- **Counts delta, CI-unproven.** This diff adds three actions to
  an existing organ and one route-parameter set to an existing
  route. Tools +0, routes +0, departments +0 against the base
  chain's recorded census of 1189/83. Local proof is the unit
  suite (82 tests, 15 new for this layer) run in an isolated
  copy; the full registry measurement is dispatched on the exact
  head and is owed, not claimed. Queued is not green.

## What this layer deliberately does not do

It does not retry on a schedule, choose recipients, render
message bodies, hold transport credentials, or decide that an
escalation was *read* — read evidence would be another receipt
layer, and an ack is the closest honest signal available here.
It does not re-watch: if the underlying deliveries change, the
caller runs a fresh watch and escalates that receipt; an old
escalation receipt never mutates to match new facts. And it does
not close the loop on remediation: when remediation receipts
exist, a future layer can watch for them the way this chain
watched for acks, with the same rule that observation and
transport are never the repair itself.
