# Transit delivery audit watch

`transit_reroute_watch_delivery_audit_watch` is the watch
successor stacked on the delivery audit
(`transit_reroute_watch_delivery_audit`, see
`docs/TRANSIT_DELIVERY_AUDIT.md`). The audit answers "are
these delivery receipts internally consistent, and what is
wrong with them?" for one set of receipts. The audit watch
answers the operational next question: "compared with the
last audit I stored, what changed, and does it cross the
thresholds I declared?" It is one poll of the audit surface
compared against caller-owned previous state, in the same
shape as `transit_reroute_watch` compares one reroute poll
against a caller-owned previous snapshot.

The organ stores nothing. There is no scheduler, no
persistence, no sender, and no socket in this action: it is
declared `MEM_READ`, a pure local read over JSON the caller
supplies. State is the hash receipt returned by each poll;
the caller persists it and passes it back as
`previous_audit_watch` on the next poll. Delivery of the
result is `receipt_only_no_external_send`, and every claim
flag (`external_send_claimed`, `live_delivery_claimed`,
`scheduler_claimed`, `persistence_claimed`) is false on the
result and on the receipt. If a caller wants these events
delivered somewhere, that is the delivery seam's job, with
its own strict authorization and proof levels; this action
never sends and never claims a far side received anything.

## Inputs

Current poll, exactly one of:

- `audit_result` — a whole `transit_reroute_watch_delivery_audit`
  result or its bare audit receipt, as an object or JSON
  string. The receipt hash is recomputed from its bound
  fields (`audited_receipt_hashes`, `prior_delivery_hash`,
  `watch_receipt_hash`, `audit_digest`, `valid`, `verdict`)
  before anything in it is trusted. When a whole result is
  supplied, its top-level `finding_codes`/`verdict`/`valid`
  must also agree with the receipt; a result dressed up
  around an honest receipt is a named mismatch, not a poll.
- `delivery_receipts` (plus optional `prior_delivery`,
  `watch_result`, `audit_cooldown_s`, `audit_as_of_epoch`) —
  the current audit is derived by re-running the delivery
  audit over those receipts inside this call, and the
  derived audit is returned as `derived_audit` so the
  caller can store or inspect it. `current_source_named`
  says which route produced the snapshot:
  `audit_result_supplied` or
  `derived_from_delivery_receipts`.

Previous state, optional:

- `previous_audit_watch` — a whole prior audit-watch
  result, a prior audit-watch receipt, a whole prior audit
  result, or a bare prior audit receipt, as an object or
  JSON string. The first two carry the comparable snapshot
  plus the spec that produced it; the last two are treated
  as a baseline snapshot with no prior spec
  (`previous_kind_named` is `audit_watch_receipt` or
  `audit_receipt_baseline`). Absent previous state is the
  `baseline` event, never an error.

Verification, optional:

- `audit_watch_receipt` — a prior audit-watch receipt to
  verify. Verification re-derives: when the call also
  carries a current poll, the whole comparison is recomputed
  and the supplied receipt's spec, previous hash, snapshot,
  event names, and receipt hash must match the re-derived
  receipt exactly (`audit_watch_receipt_rederived_verified`).
  A receipt supplied alone gets hash recomputation only,
  reported as `audit_watch_receipt_hash_verified` with
  `rederive_requires_current_poll_named` true and the
  re-derived verdict null — hash-only is never upgraded to
  a re-derivation claim.

Spec thresholds (all hashed into the receipt spec, so
changing one is a named `spec_changed_named` /
`spec_changed_keys` on the next poll, never a silent
re-baseline):

- `audit_watch_label` — free label, at most 80 chars,
  carried in the spec so parallel watches (per channel,
  per environment, per team) do not collide silently.
- `audit_watch_ack_rate_floor` — float 0..1, default 0.
  Zero disables the floor and is named as such in the spec
  (`ack_rate_floor_disabled_named`). A current ack rate
  strictly below a positive floor fires `ack_rate_drop`
  with trigger `ack_rate_floor`, including on the baseline
  poll, because an absolute floor needs no previous poll
  to be breached.
- `audit_watch_ack_rate_drop` — float 0..1, default 0.2.
  A fall from the previous ack rate of at least this much
  (and more than zero) fires `ack_rate_drop` with trigger
  `ack_rate_drop`. Setting it to 0 means any positive fall
  fires; setting it to 1 means only a total collapse does.
- `audit_watch_dead_letter_growth` — int 1..1000, default
  1. Dead letters growing by at least this many since the
  previous snapshot fires `dead_letter_growth`. Shrinking
  dead letters never fires it; the delta is still named in
  `below_threshold_named` on a `no_change` poll.
- `audit_watch_finding_severities` — csv subset of
  `critical,major,info`, default `critical,major`. New
  finding codes at these severities fire `new_finding`;
  new codes below the declared severities are named in
  `below_threshold_named.new_findings_below_severity_named`
  instead of being silently dropped or silently promoted.

Caps refuse named, never clamp: labels over 80 chars,
thresholds outside their ranges (booleans are not numbers),
empty or out-of-vocabulary severity lists, inputs over the
audit char cap, and finding lists over 200 codes are all
`bad_input` refusals naming the field. Secret-shaped input
anywhere in the supplied JSON is refused by path before any
comparison, event, digest, or receipt is produced; the
secret value is never echoed. Hash fields are exempt, as in
the audit, because digests are the proof mechanism.

## Snapshot

A hash-verified audit receipt is normalised into the
comparable snapshot stored in the watch receipt:

- `audit_receipt_hash`, `audit_digest`,
  `audited_receipt_hashes`, `chain_head_hash`,
  `prior_delivery_hash`, `watch_receipt_hash` — the audit
  identity being compared, so two polls over different
  chains are visibly different snapshots.
- `valid` and `verdict` (`clean|attention|invalid`),
  checked for consistency against the severity counts: a
  receipt claiming `clean` with critical findings present
  is inconsistent and cannot become a snapshot.
- `finding_codes` (sorted, unique, every code inside the
  closed audit finding vocabulary) and
  `finding_severities` derived from the audit's critical /
  info sets, major otherwise. Severity occurrence counts
  must at least cover the unique codes of each severity.
- `counts` — the audit completeness counts, each an int in
  bounds, with proof-level counts never exceeding
  `channel_rows`.
- `ack_rate` — `acked / (acked + received + handed_off)`,
  the fraction of handed-off rows that reached ack proof.
  Encoded/suppressed rows are excluded from the denominator
  because they never reached a sender; including them would
  let quiet suppression dilute a real ack collapse.
  `ack_rate_denominator_named` carries the denominator and
  `ack_rate_of_channel_rows` the secondary rate. When no
  row was handed off the rate is null and
  `ack_rate_unknown_named` is true: unknown is never
  defaulted to 0 or 1, and no ack event fires on an unknown
  rate in either poll.
- `dead_letters`, `fixture_as_live_named` (fixture/external
  claim codes present), `cooldown_s`, `as_of_epoch` as
  audited.

Anything structurally unusable in the *current* audit —
hash mismatch, kind/version mismatch, unknown finding code,
inconsistent verdict/severity/counts, result/receipt
mismatch, or a derivation that fails — is not a refusal and
not a comparison: it is the `rung_down` event with the
named `rung_error_named`. Anything unusable in the
*previous* state is the opposite: previous state is
hash-verified strictly and tampered or inconsistent state
is refused named, because comparing against unverified
state would manufacture change events out of forgery. That
asymmetry mirrors the stack: the delivery seam refuses a
tampered prior receipt, the audit reports tampering as
findings, and the audit watch refuses tampered state while
naming a broken current rung.

## Events

Closed vocabulary, published in `status` as
`delivery_audit_watch_events`, in deterministic order:

- `baseline` — no comparable previous snapshot. This
  receipt is the baseline the caller stores. Baseline can
  still carry `fixture_as_live` and a floor-breach
  `ack_rate_drop`, because those need no previous poll.
- `no_change` — a previous snapshot exists and no event
  fired. The event names whether finding codes are
  unchanged and carries `below_threshold_named` (new
  findings below declared severities, dead-letter delta,
  ack-rate delta), so "nothing crossed a threshold" is
  distinguishable from "nothing moved at all".
- `new_finding` — finding codes present now, absent
  before, at declared severities, with per-code severities.
- `finding_resolved` — codes present before, absent now,
  at any severity: resolution is good news and is not
  severity-gated.
- `dead_letter_growth` — dead-letter delta at or above
  the declared growth threshold, with previous/current/
  delta/threshold all named.
- `ack_rate_drop` — drop and/or floor triggers named
  separately, with previous/current rates, delta, both
  thresholds, and the denominator.
- `fixture_as_live` — `fixture_sender_claimed_live` or
  `external_claim_flag_true` present in the current audit.
  This alarms on every poll while present, including
  baseline, with `previously_present_named` distinguishing
  a fresh forgery claim from a persisting one. A fixture
  behind a live claim must never go quiet just because it
  was already there last poll, and it is never treated as
  live delivery.
- `recovered` — the previous poll was `rung_down` and this
  poll derived a hash-verified snapshot; or the verdict
  returned to `clean` from `attention`/`invalid`; or a
  fixture-as-live claim cleared. Reasons are named
  (`previous_rung_down`, `verdict_clean_after_attention`,
  `verdict_clean_after_invalid`,
  `fixture_as_live_cleared`) and recovery composes with
  the other events of the same poll rather than replacing
  them.
- `rung_down` — the current audit could not be derived or
  hash-verified. No comparison is claimed
  (`comparison_claimed_named` false), `no_change` is never
  emitted here, and the receipt snapshot carries the last
  comparable snapshot forward (`carried_snapshot`) so the
  recovery poll still compares against the pre-outage
  state instead of re-baselining blind. Repeated rung-down
  polls keep carrying the same snapshot.

`change_detected` is true for every event set except a
lone `baseline`, a lone `no_change`, and the verify-only
empty set. The one-line `digest` is escaped and carries
only event names, verdict, finding count, dead letters,
ack rate, and the receipt-only claim — no payloads, raw
targets, sender errors, or provider ids ever reach it.

## Receipt and state ownership

The receipt binds `spec`, `previous_hash`, `snapshot`, and
`event_names` under `receipt_hash`, exactly the binding the
reroute watch uses, so the chain of polls is itself
hash-linked: each receipt names the hash of the exact
previous object the caller supplied. `previous_kind_named`,
`current_source_named`, `rung_down_named`,
`issued_at_epoch`, `watch_state_owner: caller`, and the
false claim flags ride on the receipt outside the hash.
The caller owns persistence: store the receipt (or the
whole result), pass it back next poll, and the comparison
continues. Losing it costs a re-baseline, which is named
`baseline`, never disguised as `no_change`. Two callers
watching the same audit stream with different labels or
thresholds hold independent receipts; the spec hash makes
their divergence visible instead of merging them.

## Surfaces

Plain words: "watch delivery audit", "monitor transit
watch delivery audit", "watch delivery audit findings"
parse to this action; the audit JSON, previous state, and
thresholds travel alongside `ask` as explicit parameters,
as with the audit and delivery actions. Endpoint parity:
`GET|POST /v1/devon/route-place-chem` with
`action=transit_reroute_watch_delivery_audit_watch` and
`audit_result`, `previous_audit_watch`,
`audit_watch_receipt`, `audit_watch_label`,
`audit_watch_ack_rate_floor`, `audit_watch_ack_rate_drop`,
`audit_watch_dead_letter_growth`,
`audit_watch_finding_severities` (plus the derivation
parameters `delivery_receipts`, `prior_delivery`,
`watch_result`, `audit_cooldown_s`, `audit_as_of_epoch`).
GET is pure-read by construction: the action calls no
sender, opens no socket, and writes nothing, so a GET poll
is exactly as safe as the audit GET. Graph output:
`geo.transit_reroute_watch_delivery_audit_watch`. Census:
no new tool; actions on `route_place_chem` go 28 to 29.

## Honesty limits

A `no_change` or `clean` poll proves only that the
supplied audit receipts are internally consistent and
unchanged at the declared thresholds. It does not prove
any message reached any far side, that the audit inputs
were complete (a caller who withholds receipts withholds
findings), or that the thresholds are the right ones for
the caller's operation — thresholds are declared in the
spec precisely so that judgement stays visible and
reviewable. Ack rate is over handed-off rows in the
audited receipts, not over wall-clock delivery attempts;
dead-letter growth is over audited counts, not over a
queue this organ can see. The watch compares snapshots the
caller supplies; it does not poll anything itself, and
calling it a watch describes the comparison shape, not a
background process. No scheduler, persistence, external
send, or live delivery is claimed anywhere in this action.
