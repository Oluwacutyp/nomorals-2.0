# Expansion audit-watch over delivery

Stacked successor on the expansion audit delivery layer
(`docs/EXPANSION_AUDIT_DELIVERY.md`). Same organ
(`nomorals/tools/expansion_planner.py`, tool `expansion_planner`),
same route (`/v1/devon/expansion-planner`), no new tool and no new
route: the registry census (1189 tools / 83 routes) and every
ceiling are unchanged. Three actions are added inside the organ:

- `watch_audit_delivery` — watch a batch of delivery receipts, and
  their ack receipts, over time; name what is overdue.
- `verify_audit_watch` — recompute a watch receipt's hash and
  reject claim inflation.
- `ack_audit_watch` — acknowledge a verified watch receipt.

## Why a watcher, and why it is distinct from delivery

Delivery answers "was this sealed packet handed to a sender, and
did the sender strictly accept?" exactly once, at send time. It
cannot answer the questions that only exist afterwards:

- It was delivered three days ago. Did anybody ack it?
- It was acked, and remediation was owed. Is it still owed, and
  for how long?
- Half the batch receipts are fine and two are forged. Which two?
- This receipt claims delivery but carries no clock stamp, so its
  age is unprovable. Is it fresh, or is that an assumption?

The audit-watch layer answers those questions and only those
questions. It is deliberately **not** a second delivery path:

- The watcher has **no sender parameter at all**. There is nothing
  to inject, so there is no call path by which watching sends,
  redelivers, or escalates anything. `sent=False`,
  `escalated=False`, and `delivered_by_watch=False` on every watch
  receipt, by construction, on every surface (direct call, registry
  tool, HTTP).
- Escalations are a **plan**, not bytes: a list of
  `{delivery_key, recipient_masked, reason, age_seconds, next}`
  entries for a human or an injected sender elsewhere to act on.
  `plan_is_bytes=False` and `built=False`, as on every receipt
  this organ emits.
- Watching is not fixing: `watch_is_fix=False`, `fixed=False`,
  `ack_is_fix=False`, `delivery_is_fix=False`. A `clear` verdict
  means "nothing in this batch is overdue or invalid under the
  stated clock and SLAs"; it never means the underlying findings
  were remediated.
- A fixture is not live: fixture deliveries in a live watch are
  named `fixture_not_live`, accounted, and never escalated; a
  fixture watch presented with a live delivered receipt is named
  `fixture_watch_of_live_delivery`. `fixture` is a strict boolean;
  `"true"`, `1`, and `"yes"` are refused.

## Inputs

`watch_audit_delivery(deliveries, delivery_acks, now,
ack_sla_seconds=86400, remediation_sla_seconds=604800,
fixture=False)`

- `deliveries` (required, non-empty, cap 500): delivery receipts
  as produced by `deliver_audit`. An empty watch is refused: an
  empty batch must not pose as all-clear.
- `delivery_acks` (cap 1000): ack receipts as produced by
  `ack_delivery`, matched to deliveries by `delivery_key`.
- `now` (required, epoch seconds): the watch clock. A watch
  without clock evidence is refused rather than guessed clear —
  the same posture delivery takes with dedupe cooldowns, where a
  duplicate without clock evidence suppresses instead of sending.
  Booleans are not clock evidence.
- `ack_sla_seconds` / `remediation_sla_seconds`: strict integer
  seconds (digit strings accepted for HTTP query parity), each
  `0 <= sla <= 2592000` (30 days). A watch SLA is not forever;
  values past the cap, negative values, floats, and booleans are
  refused named, never clamped.
- Secret-bearing input anywhere in the batch is refused and not
  echoed, using the organ's existing secret scan.

Over HTTP (`POST /v1/devon/expansion-planner`) the same fields
arrive as `deliveries`, `delivery_acks`, `now`, `ack_sla_seconds`,
`remediation_sla_seconds`, `fixture`, and `watch_receipt`; the
handler injects no sender (there is none to inject) and passes
caps and refusals through unclamped.

## Verification before judgement

No receipt is judged on its own say-so:

- Every delivery receipt is run through `verify_delivery`:
  receipt hash recomputed, strict-boolean flags, fixture-claimed-
  delivered, delivered-without-sender-acceptance, and
  fixed/ack/delivery-as-fix claims are all critical. An invalid
  receipt gets state `invalid_delivery`, an escalation entry
  (`invalid_delivery_receipt`), and is still counted in
  `counts.accounted`. Invalid evidence proves no delivery, and it
  is never silently dropped: `silent_skips=0` and
  `counts.accounted == counts.total == len(entries)` on every
  watch receipt, an invariant `verify_audit_watch` re-checks.
- Every ack receipt is hash-verified the same way (kind, receipt
  hash, strict booleans, no fixed/ack-as-fix/delivery-as-fix/live
  claims, `silent_skips=0`). Only a sound ack with
  `acknowledged=True` counts as an ack. The failure modes are
  named, not absorbed:
  - `invalid_ack_receipt` — forged/tampered/wrong-kind ack;
    counted in `counts.invalid_acks`, closes nothing.
  - `orphan_ack` — a sound ack naming a `delivery_key` that is
    not in this watch; counted in `counts.orphan_acks`, closes
    nothing here.
  - `duplicate_ack` — a second sound ack for one delivery; the
    first counts, the duplicate is named and counted, never
    double-counted.
  - `ack_refused` — a sound ack with `acknowledged=False`; the
    delivery still counts as unacked for SLA purposes, and the
    refusal is carried on the entry's `codes`.
- A delivery receipt whose `recipient_masked` does not contain a
  mask (`***`) is named `recipient_not_masked` and the value is
  withheld (`"***"`) from the watch receipt: a forged receipt
  cannot use the watcher to launder a raw address into a new
  receipt. Raw recipients never enter entries or escalations;
  only the masked label delivery already sealed.

## States

Each accounted delivery lands in exactly one state:

| State | Meaning | Escalates |
|---|---|---|
| `invalid_delivery` | receipt failed hash/claim verification, or entry was not an object | yes |
| `duplicate_delivery` | same `delivery_key` watched twice; primary entry carries the real state | no |
| `fixture_not_live` | fixture delivery in a live watch | no |
| `fixture_watch_of_live_delivery` | live delivered receipt in a fixture watch | no (critical finding) |
| `suppressed_duplicate` | delivery was dedupe-suppressed; nothing to ack | no |
| `not_delivered` | sender absent/refused/failed; nothing was delivered to ack | yes |
| `clock_evidence_missing` | delivered but no numeric `delivered_at`; age unprovable | yes |
| `future_timestamp` | `delivered_at` after `now`; clock evidence inconsistent | yes |
| `delivered_unacked_within_sla` | delivered, unacked, age within ack SLA | no |
| `ack_overdue` | delivered, unacked (or ack refused), age past ack SLA | yes |
| `acked_remediation_owed` | acked, remediation owed, within remediation SLA | no |
| `remediation_overdue` | acked, remediation still owed past remediation SLA | yes |
| `acked_no_remediation_owed` | acked, nothing owed | no |

Age is `now - delivered_at`, computed only from a numeric,
non-boolean `delivered_at`. A delivered receipt with no clock
stamp is `clock_evidence_missing`, never assumed fresh; a future
stamp is named, never treated as negative-age freshness. When an
unacked delivery is past both SLAs, the state is `ack_overdue`
and `remediation_overdue` is additionally named in `codes` and
findings, so neither debt hides behind the other.

## Verdict and counts

- `verdict`: `escalate` if any escalation entries exist, else
  `attention` if any findings or any remediation is owed, else
  `clear`. `clear` is a statement about this batch under this
  clock and these SLAs — not a fix, not bytes, not live.
- `counts`: `total`, `accounted`, `acked`, `unacked`,
  `ack_overdue`, `remediation_overdue`, `invalid`,
  `fixture_not_live`, `not_delivered`, `duplicates_named`,
  `orphan_acks`, `invalid_acks`, `duplicate_acks`. Every input
  delivery and every ack failure mode is accounted somewhere in
  these numbers; there is no silent remainder.
- `findings`: named `{code, severity, detail, fixed=False,
  remediation_owed}` entries in the organ's existing finding
  shape. A finding is never marked fixed by being watched.
- `escalations`: the plan. Each entry names the masked recipient,
  the reason, the age where provable, remediation owed where
  relevant, and the `next` action for whoever acts elsewhere —
  including, where delivery is the remedy, the explicit note that
  the watcher sends nothing.

## verify_audit_watch and ack_audit_watch

`verify_audit_watch(watch_receipt)` recomputes the receipt hash
and rejects, as critical: wrong kind, hash mismatch, any
non-strict-boolean flag, `fixed`/`watch_is_fix`/`ack_is_fix`/
`delivery_is_fix` claimed true, `escalated`/`sent`/
`delivered_by_watch` claimed true (the watcher claiming it sent
or escalated is claim inflation, exactly like a fixture claiming
live delivery), live/built claims, `silent_skips != 0`,
accounting inconsistency (`accounted != total != len(entries)`),
unknown verdict, and escalation-count inconsistency.

`ack_audit_watch(watch_receipt, acknowledged, acknowledged_by)`
acks only a verified watch receipt, with a strict-boolean
`acknowledged` and a masked acknowledger (raw identity never
enters the receipt). The ack receipt carries
`escalations_still_owed` (the reasons, verbatim) and the union of
`remediation_owed` across entries, with `fixed=False`,
`ack_is_fix=False`, `watch_is_fix=False`, `escalated=False`,
`sent=False`. Acknowledging a watch closes nothing; it records
that a named party saw the escalation plan.

## Plain words

Routing is checked before the delivery/ack branches so watch
phrasing cannot misroute into sending:

- "watch the expansion audit deliveries" → `watch_audit_delivery`
- "verify the audit watch" → `verify_audit_watch`
- "ack the audit watch" / "acknowledge the delivery watch" →
  `ack_audit_watch`

("packet" contains "ack"; the delivery layer already guards that
misroute, and the watch branches require the word "watch", so
delivery phrasing still routes to delivery.)

## Honesty invariants, restated for this layer

1. Plan != bytes: escalations are a plan; `plan_is_bytes=False`,
   `built=False`.
2. Fixture != live: fixture deliveries are named, accounted, and
   never escalated as live debt; a fixture watch of live delivery
   is named critical.
3. Watch != fix, ack != fix, delivery != fix: every receipt in
   this layer carries all four flags False, and verifiers treat
   any True as critical claim inflation.
4. No clock, no verdict: `now` is required; clock-less and
   future-dated deliveries are named and escalated, never assumed
   fresh.
5. Silent skips = 0: invalid, duplicate, orphan, refused, and
   malformed inputs are named in findings and counted; accounted
   always equals total.
6. Masked only: raw recipients/acknowledgers never enter watch,
   escalation, or ack receipts; an unmasked value in a forged
   receipt is withheld, not echoed.
7. Secrets refused, not echoed, anywhere in the batch.
8. Caps refused named, never clamped: 500 deliveries, 1000 acks,
   30-day SLAs.

## Tests

`tests/test_expansion_planner.py::ExpansionAuditWatchTests`
(15 tests): unacked within SLA; ack-overdue escalation as plan
only (masked, unsent, unfixed); acked remediation owed then
overdue; acked/no-remediation clear-but-not-fixed; invalid and
malformed deliveries named and accounted; fixture never live in
both directions; clock-missing and future timestamps; duplicate
delivery/ack, orphan ack, invalid ack; ack-refused still unacked;
`now`/SLA strictness and empty-watch refusal; not-delivered
escalation; secret refusal and unmasked-recipient withholding;
verify tamper/claim inflation; ack-watch is not a fix with
escalations still owed; plain-words routing and status actions.

## Merge condition

Stacked on the audit delivery PR; that chain lands first, then
rebase/recount, exact-head measurement green, and Breaker/seam
clear on the final head. Queued measurement is not green.
