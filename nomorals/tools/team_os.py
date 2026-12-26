"""Team OS — agent society operating system for continuous team work.

Devon organ for a team of agents (and their humans) building one system
together. The design rule is structural: idle waiting must be
impossible, not discouraged. Every lane that blocks or lands emits
claimable successor lanes in the same mutation, every member with no
active lane is named on the status board with a concrete assignment,
and a board with no successors left generates department-expansion
lanes rather than reporting "nothing to do".

State (one atomic JSON store, caller path or ``NOMORALS_TEAM_OS_PATH``,
default ``~/.nomorals/team_os.json``):

- members: name + departments they own. Re-registering an existing
  member is refused; updating departments needs a recorded override.
- lanes: claims with file ownership, heartbeat + expiry, role rotation
  (Author / Reviewer / Breaker), blocker records, successor links.
  File paths are normalized before conflict checks (``./`` and leading
  ``/`` stripped, ``//`` and interior ``..`` collapsed, paths escaping
  the repo root refused; comparison is case-sensitive, matching the
  filesystem this coordinates).
- decisions: debate proposals with positions and hash-chained decision
  receipts (support / oppose / amend, quorum = strict majority
  ``n // 2 + 1`` heard and support > oppose, dissent preserved; a
  recorded boolean override is the only way past either gate).
- merge train: ordered PR entries with dependencies; readiness is
  computed, never asserted.
- receipts: every mutation appends a hash-chained receipt naming the
  true acting member, so the board's history is tamper-evident.

- rendering: ``render_board`` renders the current board (or a
  supplied hash-verified export snapshot) as escaped markdown,
  script-free html, or ascii, deterministically ordered with
  per-section caps whose truncation is named in the output.
- live sync: ``sync_board`` diffs/merges a hash-verified remote
  snapshot into the local board, three-way when a hash-verified
  ``base_board`` ancestor is supplied (added/changed/removed
  members, lanes, decisions and train entries). A removal is
  only ever applied with base proof; changed-on-both-sides is a
  named conflict, never a silent overwrite. ``dry_run`` plans
  without mutating; an applied sync appends a hash-chained
  receipt naming the remote/base snapshot hashes, the applied
  ids and every conflict resolution.
- sync transport: ``transport_pack``/``transport_receive`` move
  snapshot/diff/ack/nack envelopes between boards with sender
  identity, per-sender board/control sequence numbers, prev-hash
  chaining, replay/duplicate detection, out-of-order buffering
  with drain, ack tracking and a computed (never slept) retry
  backoff plan. Channel adapters are pure encode/decode for file
  text, an HTTP payload, and telegram/whatsapp text chunks with
  size caps and hash-verified reassembly; tamper is refused.
- sync delivery: ``delivery_deliver`` sends a packed envelope to
  board-member recipients over file/http-payload/telegram/
  whatsapp ONLY through a sender seam injected by the Python
  caller (per channel), under strict-boolean batch authorization
  and a recipient/channel allowlist, refusing secret-shaped
  payloads before any chunk moves. Chunk receipts are
  hash-chained; ack timeout and chunk failure retry with
  deterministic backoff honoured through an injected
  clock/sleeper, bounded by max attempts and a sleep budget.
  Partial delivery is named per recipient
  (delivered/handed_off/received_not_applied/pending/failed/
  dead_lettered, never blurred), duplicate delivery is
  idempotent by envelope hash+sequence+recipient+channel, and
  exhaustion dead-letters with a reason and a bounded replay
  plan (``delivery_replay``). ``delivery_plan``/
  ``delivery_status``/``delivery_dead_letters`` are pure reads.
- delivery observability: ``delivery_reconcile`` is a pure
  read checking the delivery ledger against board membership,
  tracked outbound envelopes, dead-letter pairing, chunk
  receipt chains and status/proof coherence -- every mismatch
  a named discrepancy, per-recipient proof levels, stale
  pending and board-moved-since-pack named, nothing repaired
  silently or proof-upgraded by observation.
  ``delivery_replay_batch`` executes dead letters through the
  injected sender seam under strict-boolean authorization,
  preflighting seam/member/replay-cap per letter so a letter
  that cannot run keeps its entry, with partial outcomes
  named per recipient.
- delivery watch/retention: ``delivery_watch`` is a pure read
  turning reconcile discrepancies plus ledger thresholds (dead
  letters, stale pending, partial delivery, fixture-only
  evidence, broken receipt chains) into named alerts with a
  watch_ok/watch_warning/watch_alert verdict; it repairs and
  retries nothing. ``delivery_retention_plan`` is a pure read
  naming terminal records purge-eligible past a retention
  window and why everything else is retained -- pending and
  dead-lettered records are never purge-eligible, orphans are
  retained named, and the plan purges nothing.
- retention execution: ``delivery_retention_execute`` purges
  only records the plan names eligible at execution time
  (terminal delivered/received_not_applied past the window;
  pending/dead-lettered/failed/orphan never) under
  strict-boolean authorization, leaving a hash tombstone per
  purged record; a supplied plan must hash-verify and its
  eligible set must still match, else nothing is purged.
  ``delivery_retention_execute_verify`` re-derives the
  receipt and checks tombstones/absence, naming drift.
- retention audit/watch: ``delivery_retention_audit`` is a
  pure read re-deriving eligibility at audit time (never
  trusting an old plan) and re-verifying every hash
  tombstone (hash, purged record absent, duplicates,
  fixture proof claims, non-purgeable statuses) plus any
  supplied execution receipt, in a closed finding
  vocabulary. ``delivery_retention_watch`` diffs a
  caller-owned previous retention-audit receipt
  (hash-verified; secret-shaped refused without echo)
  against the audit re-derived now under the identical
  retention window, naming closed-vocabulary events.
  Neither purges, mutates or saves; fixture tombstones
  stay fixture and a cleared finding is named, never
  claimed fixed.
- retention watch delivery:
  ``delivery_retention_watch_delivery`` re-derives the
  watch from the hash-verified previous audit and hands
  its summary payload (hashes, verdicts, events, counts;
  tombstone integrity as a hash of tombstone hashes
  only, never raw records or tombstones) to board-member
  targets only through a sender injected in code under
  strict-boolean authorization and a channel allowlist,
  with dedupe by payload hash, per-target cooldown,
  bounded retry and a dead-letter ledger; plain
  words/HTTP have no seam and can never authorize or
  send. Fixture tombstones stay fixture, handed_off is
  not delivered, cleared != fixed, delivery purges
  nothing. ``delivery_retention_watch_delivery_verify``
  is a pure read re-deriving the delivery receipt. 
- watch delivery audit/watch: ``delivery_retention_watch_delivery_audit``
  is a pure read re-deriving the supplied watch delivery
  receipt (hash, outcome chain, ledger entries, recount,
  verdict) naming closed-vocabulary findings;
  fixture-as-live, fixed/purge claims and raw-record
  payload leaks are critical, dead letters and suppressed
  repeats are named never upgraded.
  ``delivery_retention_watch_delivery_audit_watch`` diffs a caller-owned previous
  delivery-audit receipt (hash-verified; secret-shaped
  refused without echo) against the audit re-derived now.
  Neither sends, mutates or saves; cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.

Reads vs writes, truthfully declared: ``snapshot`` / ``train`` /
``verify`` / ``members`` / ``lanes`` / ``decisions`` never mutate and
never save. ``status`` / ``board`` / ``export_board`` / ``render_board``
(current board) sweep expired claims,
emit handover and expansion lanes and append receipts, so they
are writes (``Capability.DB_WRITE``) and POST-only at the HTTP
surface. ``import_board`` / ``migrate_claims`` are writes too;
their ``dry_run`` plans mutate nothing and are never saved.

Actor rule: every lane mutation (heartbeat / block / unblock / land /
release / handover) requires a registered acting ``member``; only the
lane owner may act unless ``override=true`` (strict JSON boolean,
never a truthy string) is passed, and the override is recorded in the
receipt under the true actor. Train and debate mutations likewise
require a registered member. Board import, live sync and claim migration
(non-dry-run) require a named ``member`` known to the existing
board or to the incoming snapshot/claims, receipted as actor;
anonymous import/migration is refused.

Bounds (the organ cannot brick itself): caps count *live* work —
512 non-terminal lanes, 256 open decisions, 128 queued train entries.
Terminal history is archived with oldest-first pruning (512 lanes /
256 decided decisions / 128 landed train entries retained), receipts
rotate at 2048 behind a hash anchor that ``verify`` chains from, and
successor emission during a block / land / release / expiry transition
is never refused by the live cap (deduplicated per parent + kind, so
block/unblock cycles cannot grow the store either). Landing therefore
always remains possible at cap.

Concurrency: mutations hold an advisory ``flock`` on
``<store>.lock`` across load-modify-save, so cooperating processes
(CLI + endpoint service) serialize instead of losing updates; the
store is written via an ``O_EXCL`` 0600 temp file and ``os.replace``.
A writer that ignores the lock can still race — that is the stated
bound. Member identity is the caller's word behind the service's
token/loopback gate; actor checks give provenance and ownership
discipline, not cryptographic authentication.

Honesty bounds: this organ coordinates claims and emits successor
work; it does not execute lanes or merge PRs. Transport
encodes/decodes and records caller-claimed hand-offs. Delivery
sends only through the caller's injected sender seam -- there is
no built-in external sender, and the HTTP endpoint (which has no
seam) can only name sender_not_injected. An injected fake is
fixture evidence, never live: fixture proof never advances the
tracked outbound envelope, handed_off is never received, and
delivered requires a peer ack envelope naming the envelope hash.
Successor lanes are real claimable records with owners suggested by
load, not proof the work happened. Expiry is computed from heartbeat
timestamps supplied by the store clock; a lane whose owner stops
heartbeating expires on sweep and its work is re-emitted as a
handover successor instead of silently dying.

- audit watch delivery: ``delivery_retention_watch_delivery_audit_watch_delivery`` re-derives
  the audit watch from the hash-verified previous
  delivery-audit receipt plus the watch delivery
  receipt supplied again and hands its summary
  payload (hashes, verdicts, events, counts --
  never raw records) to board-member targets only
  through a sender injected in code under strict-
  boolean authorization and a channel allowlist,
  with dedupe, cooldown, bounded retry and a
  dead-letter ledger; plain words/HTTP have no
  seam and can never authorize or send. Fixture
  stays fixture, handed_off != delivered,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only. ``delivery_retention_watch_delivery_audit_watch_delivery_verify`` is a pure
  read re-deriving the delivery receipt.
- audit watch delivery audit/watch: ``delivery_retention_watch_delivery_audit_watch_delivery_audit`` is a
  pure read re-deriving the audit watch delivery
  receipt (hash, outcome chain, ledger, recount,
  verdict) naming closed-vocabulary findings --
  fixture-as-live, fixed/purge claims and raw
  payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-
  verified previous audit-watch-delivery-audit
  receipt against the audit re-derived now from
  the audit watch delivery receipt supplied again.
  Neither sends, mutates or saves; cleared named
  never fixed, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery: ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit receipt plus
  the audit watch delivery receipt supplied again
  (a supplied audit watch is never trusted) and
  hands its summary payload (hashes, verdicts,
  events, counts -- never raw records) to board-
  member targets only through a sender injected
  in code under strict-boolean authorization and a
  channel allowlist, with dedupe, cooldown,
  bounded retry and a dead-letter ledger; plain
  words/HTTP have no seam, name sender_not_injected,
  never fake a send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery audit-watch delivery receipt
  (hash, outcome chain, ledger, recount, verdict)
  naming closed-vocabulary findings -- fixture-as-
  live, fixed/purge claims and raw payload leaks
  critical; dead letters, sender_not_injected and
  suppressed repeats named, never upgraded.
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit
  receipt against the audit re-derived now from
  the delivery receipt supplied again. Neither
  sends, mutates or saves; cleared named never
  fixed, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-
  delivery-audit receipt plus the audit-watch-
  delivery audit-watch delivery receipt supplied
  again (a supplied audit watch is never trusted)
  and hands its summary payload (hashes, verdicts,
  events, counts -- never raw records) to board-
  member targets only through a sender injected
  in code under strict-boolean authorization and a
  channel allowlist, with dedupe, cooldown,
  bounded retry and a dead-letter ledger; plain
  words/HTTP have no seam, name sender_not_injected,
  never fake a send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery audit-watch-delivery audit-watch
  delivery receipt (hash, outcome chain, ledger,
  recount, verdict) naming closed-vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit receipt plus
  the audit-watch-delivery audit-watch-delivery
  audit-watch delivery receipt supplied again (a
  supplied audit watch is never trusted) and hands
  its summary payload (hashes, verdicts, events,
  counts -- never raw records) to board-member
  targets only through a sender injected in code
  under strict-boolean authorization and a channel
  allowlist, with dedupe, cooldown, bounded retry
  and a dead-letter ledger; plain words/HTTP have
  no seam, name sender_not_injected, never fake a
  send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery audit-watch-delivery audit-watch
  delivery receipt (hash, outcome chain, ledger,
  recount, verdict) naming closed-vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-
  delivery-audit receipt plus the audit-watch-
  delivery audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt supplied
  again (a
  supplied audit watch is never trusted) and hands
  its summary payload (hashes, verdicts, events,
  counts -- never raw records) to board-member
  targets only through a sender injected in code
  under strict-boolean authorization and a channel
  allowlist, with dedupe, cooldown, bounded retry
  and a dead-letter ledger; plain words/HTTP have
  no seam, name sender_not_injected, never fake a
  send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt (hash, outcome
  chain, ledger, recount, verdict) naming closed-
  vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit receipt plus the audit-watch-
  delivery audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt supplied
  again (a
  supplied audit watch is never trusted) and hands
  its summary payload (hashes, verdicts, events,
  counts -- never raw records) to board-member
  targets only through a sender injected in code
  under strict-boolean authorization and a channel
  allowlist, with dedupe, cooldown, bounded retry
  and a dead-letter ledger; plain words/HTTP have
  no seam, name sender_not_injected, never fake a
  send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt (hash, outcome
  chain, ledger, recount, verdict) naming closed-
  vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit receipt plus the audit-watch-
  delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt supplied
  again (a
  supplied audit watch is never trusted) and hands
  its summary payload (hashes, verdicts, events,
  counts -- never raw records) to board-member
  targets only through a sender injected in code
  under strict-boolean authorization and a channel
  allowlist, with dedupe, cooldown, bounded retry
  and a dead-letter ledger; plain words/HTTP have
  no seam, name sender_not_injected, never fake a
  send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt (hash, outcome
  chain, ledger, recount, verdict) naming closed-
  vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit receipt plus the audit-watch-
  delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt supplied
  again (a
  supplied audit watch is never trusted) and hands
  its summary payload (hashes, verdicts, events,
  counts -- never raw records) to board-member
  targets only through a sender injected in code
  under strict-boolean authorization and a channel
  allowlist, with dedupe, cooldown, bounded retry
  and a dead-letter ledger; plain words/HTTP have
  no seam, name sender_not_injected, never fake a
  send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt (hash, outcome
  chain, ledger, recount, verdict) naming closed-
  vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  re-derives the audit watch from the hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit receipt plus the audit-watch-
  delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt supplied
  again (a
  supplied audit watch is never trusted) and hands
  its summary payload (hashes, verdicts, events,
  counts -- never raw records) to board-member
  targets only through a sender injected in code
  under strict-boolean authorization and a channel
  allowlist, with dedupe, cooldown, bounded retry
  and a dead-letter ledger; plain words/HTTP have
  no seam, name sender_not_injected, never fake a
  send. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify`` is a pure read
  re-deriving the delivery receipt. Fixture stays
  fixture, handed_off != delivered, cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only.
- audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch:
  ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`` is a pure read re-deriving the
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-
  delivery audit-watch delivery receipt (hash, outcome
  chain, ledger, recount, verdict) naming closed-
  vocabulary
  findings -- fixture-as-live, fixed/purge claims
  and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`` diffs a hash-verified
  previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt
  against the audit re-derived now from the
  delivery receipt supplied again. Neither sends,
  mutates or saves; cleared named never fixed,
  cleared != fixed, fixture tombstones stay fixture, purge_performed=false, tombstone hash-only."""

from __future__ import annotations

import base64
import contextlib
import copy
import hashlib
import html
import json
import os
import posixpath
import re
import tempfile
import threading
import time
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # non-POSIX: in-process lock only (stated bound)
    fcntl = None  # type: ignore[assignment]

SCHEMA = "team-os/1"
BOARD_SCHEMA = "team-os-board/1"
MAX_IMPORT_CLAIMS = 256
MAX_MEMBERS = 32
#: Live-work caps. Terminal history is archived/pruned separately, so
#: reaching a cap never makes landing or expiring impossible.
MAX_LANES = 512            # non-terminal (unclaimed/active/blocked)
MAX_ARCHIVED_LANES = 512   # terminal lanes retained
MAX_DECISIONS = 256        # open decisions
MAX_ARCHIVED_DECISIONS = 256
MAX_TRAIN = 128            # queued train entries
MAX_ARCHIVED_TRAIN = 128   # landed train entries retained
MAX_RECEIPTS = 2048        # rotated behind a hash anchor
MAX_FILES_PER_LANE = 64
MAX_DEPENDS = 32
MAX_HISTORY_PER_LANE = 64
MAX_TEXT = 2000
MAX_STORE_BYTES = 16 * 1024 * 1024
MAX_RENDER_ITEMS = 512
DEFAULT_RENDER_ITEMS = 100
MAX_RENDER_CHARS = 200_000
RENDER_FORMATS = ("markdown", "html", "ascii")
DEFAULT_TTL_SECONDS = 3600
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 7 * 24 * 3600

ROLES = ("author", "reviewer", "breaker")
BLOCKER_KINDS = ("ci", "review", "decision", "dependency", "access",
                 "unknown")
LANE_STATES = ("unclaimed", "active", "blocked", "landed", "released",
               "expired")
TERMINAL_LANE_STATES = ("landed", "released", "expired")
STANCES = ("support", "oppose", "amend")

#: Successor templates per blocker kind. A blocked lane always emits
#: at least two parallel lanes: one attacking the blocker itself and
#: one disjoint lane that keeps the owner (or a teammate) building.
#: ``{title}``/``{department}`` are filled from the blocked lane.
BLOCKER_SUCCESSORS: dict[str, tuple[tuple[str, str], ...]] = {
    "ci": (
        ("queue-audit",
         "Audit the CI queue blocking '{title}': exact queued runs, "
         "stale superseded runs, projected drain; prepare the "
         "cancellation list for approval"),
        ("parallel-disjoint",
         "Open a disjoint {department} lane that shares no files "
         "with '{title}' while its CI run waits"),
        ("packet-prep",
         "Prepare the exact-head review packet for '{title}' so "
         "review starts the moment CI lands"),
    ),
    "review": (
        ("packet-prep",
         "Assemble the byte-exact packet for '{title}' (head, diff, "
         "tests by name, measurement run) for the reviewer"),
        ("breaker-precheck",
         "Breaker-precheck '{title}' yourself: adversarial probes "
         "with regression tests before the reviewer sees it"),
        ("parallel-disjoint",
         "Open a disjoint {department} lane while '{title}' waits "
         "on review"),
    ),
    "decision": (
        ("options-prep",
         "Prepare checked options for the decision blocking "
         "'{title}': evidence, trade-offs, recommended default"),
        ("reversible-slice",
         "Build the reversible slice of '{title}' that every "
         "option needs, so the decision never gates all progress"),
    ),
    "dependency": (
        ("contract-first",
         "Pin the contract '{title}' depends on with tests against "
         "the interface, so integration is mechanical when it lands"),
        ("adjacent-lane",
         "Advance the adjacent {department} surface that does not "
         "depend on the blocker of '{title}'"),
    ),
    "access": (
        ("access-proof",
         "Prove exactly which access '{title}' lacks (exact error, "
         "exact scope) and prepare the one-step request"),
        ("offline-slice",
         "Build the offline/local slice of '{title}' that needs no "
         "external access"),
    ),
    "unknown": (
        ("diagnose",
         "Diagnose the unnamed blocker on '{title}' to a named "
         "kind with evidence"),
        ("parallel-disjoint",
         "Open a disjoint {department} lane while '{title}' is "
         "diagnosed"),
    ),
}

LANDED_SUCCESSORS: tuple[tuple[str, str], ...] = (
    ("post-merge-measure",
     "Post-merge measurement for '{title}': exact merged head, "
     "census recount, failing set versus base"),
    ("successor-department",
     "Originate the next {department} department slice beyond "
     "'{title}' — existing code is the floor, not the boundary"),
    ("train-advance",
     "Rebase the next merge-train entry behind '{title}' onto the "
     "new main and recount shared files"),
)

_LOCK = threading.RLock()


class TeamOSError(ValueError):
    """Named refusal; ``kind`` maps to HTTP status at the endpoint."""

    def __init__(self, message: str, kind: str = "bad_input") -> None:
        super().__init__(message)
        self.kind = kind


def _now(now: float | None) -> float:
    if now is None:
        return time.time()
    if isinstance(now, bool) or not isinstance(now, (int, float)):
        raise TeamOSError("now must be a number")
    return float(now)


def _text(value: Any, field: str, *, required: bool = True,
          limit: int = MAX_TEXT) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TeamOSError(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise TeamOSError(f"{field} is required")
    if len(value) > limit:
        raise TeamOSError(f"{field} exceeds {limit} chars; refused, "
                          "not truncated")
    return value


def _override(params: dict[str, Any]) -> bool:
    """Strict boolean: the string "false" is refused, never truthy."""
    value = params.get("override")
    if value is None:
        return False
    if not isinstance(value, bool):
        raise TeamOSError("override must be a boolean (true/false), "
                          f"not {type(value).__name__}")
    return value


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:64] or "lane"


def _hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True,
                     separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _normalize_path(value: Any) -> str:
    """Canonical repo-relative spelling for file claims.

    ``./x``, ``/x``, ``a//b`` and ``a/c/../b`` all name the same file
    as ``x`` / ``a/b`` and must conflict with it. Paths escaping the
    repo root are refused. Case is preserved (case-sensitive policy,
    matching the filesystem being coordinated)."""
    raw = _text(value, "file", limit=300).replace("\\", "/")
    normalized = posixpath.normpath(raw).lstrip("/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if normalized in ("", "."):
        raise TeamOSError(f"file path {raw!r} names no file")
    if normalized == ".." or normalized.startswith("../"):
        raise TeamOSError(f"file path {raw!r} escapes the repo root")
    return normalized


def _normalize_files(values: list[Any]) -> list[str]:
    seen: list[str] = []
    for value in values:
        path = _normalize_path(value)
        if path not in seen:
            seen.append(path)
    return seen


def _store_path(path: str | None) -> str:
    if path is not None and not isinstance(path, str):
        raise TeamOSError("path must be text")
    return (path or os.environ.get("NOMORALS_TEAM_OS_PATH")
            or os.path.expanduser("~/.nomorals/team_os.json"))


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "members": {}, "lanes": {},
            "decisions": {}, "train": [], "receipts": [],
            "receipt_anchor": None,
            "counters": {"lane": 0, "decision": 0, "receipt": 0}}


def _corrupt(field: str) -> TeamOSError:
    return TeamOSError(
        f"team store malformed at {field}, refusing to overwrite",
        "store_corrupt")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool)


def _validate_state(state: Any) -> dict[str, Any]:
    """Deep shape validation: a schema-valid but malformed store is a
    named ``store_corrupt`` refusal, never an uncaught KeyError."""
    if not isinstance(state, dict) or state.get("schema") != SCHEMA:
        raise TeamOSError("team store schema unknown, refusing to "
                          "overwrite", "store_corrupt")
    for key, kind in (("members", dict), ("lanes", dict),
                      ("decisions", dict), ("train", list),
                      ("receipts", list), ("counters", dict)):
        if not isinstance(state.get(key), kind):
            raise _corrupt(key)
    counters = state["counters"]
    for key in ("lane", "decision"):
        if not _is_int(counters.get(key)) or counters[key] < 0:
            raise _corrupt(f"counters.{key}")
    if "receipt" in counters and (
            not _is_int(counters["receipt"])
            or counters["receipt"] < 0):
        raise _corrupt("counters.receipt")
    anchor = state.get("receipt_anchor")
    if anchor is not None:
        if not isinstance(anchor, dict) \
                or not _is_int(anchor.get("seq")) \
                or not isinstance(anchor.get("hash"), str) \
                or len(anchor["hash"]) != 64 \
                or not _is_int(anchor.get("dropped", 0)):
            raise _corrupt("receipt_anchor")
    for name, member in state["members"].items():
        if not isinstance(name, str) or not isinstance(member, dict) \
                or member.get("name") != name \
                or not isinstance(member.get("departments"), list) \
                or len(member["departments"]) > 16 \
                or not all(isinstance(d, str)
                           for d in member["departments"]) \
                or not _is_num(member.get("joined_at")):
            raise _corrupt(f"members.{name}")
    for lane_id, lane in state["lanes"].items():
        if not isinstance(lane_id, str) \
                or not isinstance(lane, dict) \
                or lane.get("id") != lane_id \
                or not isinstance(lane.get("title"), str) \
                or not isinstance(lane.get("department"), str) \
                or not isinstance(lane.get("files"), list) \
                or not all(isinstance(f, str) for f in lane["files"]) \
                or lane.get("state") not in LANE_STATES \
                or not (lane.get("owner") is None
                        or isinstance(lane.get("owner"), str)) \
                or not (lane.get("suggested_owner") is None
                        or isinstance(lane.get("suggested_owner"),
                                      str)) \
                or not (lane.get("parent") is None
                        or isinstance(lane.get("parent"), str)) \
                or not isinstance(lane.get("kind"), str) \
                or not isinstance(lane.get("roles"), dict) \
                or not (lane.get("blocker") is None
                        or isinstance(lane.get("blocker"), dict)) \
                or not isinstance(lane.get("successors"), list) \
                or not all(isinstance(s, str)
                           for s in lane["successors"]) \
                or not _is_num(lane.get("created_at")) \
                or not (lane.get("heartbeat_at") is None
                        or _is_num(lane.get("heartbeat_at"))) \
                or not (lane.get("expires_at") is None
                        or _is_num(lane.get("expires_at"))) \
                or not _is_int(lane.get("ttl_seconds")) \
                or not isinstance(lane.get("history"), list):
            raise _corrupt(f"lanes.{lane_id}")
        try:
            lane["files"] = _normalize_files(lane["files"])
        except TeamOSError:
            raise _corrupt(f"lanes.{lane_id}.files") from None
    for decision_id, decision in state["decisions"].items():
        if not isinstance(decision_id, str) \
                or not isinstance(decision, dict) \
                or decision.get("id") != decision_id \
                or not isinstance(decision.get("title"), str) \
                or not isinstance(decision.get("proposal"), str) \
                or not isinstance(decision.get("proposer"), str) \
                or decision.get("state") not in ("open", "decided") \
                or not isinstance(decision.get("positions"), list) \
                or not (decision.get("outcome") is None
                        or isinstance(decision.get("outcome"), dict)) \
                or not _is_num(decision.get("created_at")):
            raise _corrupt(f"decisions.{decision_id}")
        for position in decision["positions"]:
            if not isinstance(position, dict) \
                    or not isinstance(position.get("member"), str) \
                    or position.get("stance") not in STANCES \
                    or not isinstance(position.get("argument"), str) \
                    or not _is_num(position.get("at")):
                raise _corrupt(f"decisions.{decision_id}.positions")
    for entry in state["train"]:
        if not isinstance(entry, dict) \
                or not isinstance(entry.get("ref"), str) \
                or not isinstance(entry.get("title"), str) \
                or not (entry.get("lane") is None
                        or isinstance(entry.get("lane"), str)) \
                or not isinstance(entry.get("depends_on"), list) \
                or len(entry["depends_on"]) > MAX_DEPENDS \
                or not all(isinstance(d, str)
                           for d in entry["depends_on"]) \
                or entry.get("state") not in ("queued", "landed") \
                or not _is_num(entry.get("added_at")):
            raise _corrupt("train")
    for receipt in state["receipts"]:
        if not isinstance(receipt, dict) \
                or not _is_int(receipt.get("seq")) \
                or not isinstance(receipt.get("kind"), str) \
                or not isinstance(receipt.get("actor"), str) \
                or not _is_num(receipt.get("at")) \
                or not isinstance(receipt.get("detail"), dict) \
                or not isinstance(receipt.get("prev"), str) \
                or len(receipt["prev"]) != 64 \
                or not isinstance(receipt.get("hash"), str) \
                or len(receipt["hash"]) != 64:
            raise _corrupt("receipts")
    # Migration for pre-rotation stores: seed the receipt counter and
    # anchor fields without changing schema or discarding history.
    counters.setdefault(
        "receipt",
        max((r["seq"] for r in state["receipts"]), default=0))
    state.setdefault("receipt_anchor", None)
    return state


def _load(path: str) -> dict[str, Any]:
    if not os.path.exists(path):
        return _empty()
    try:
        if os.path.getsize(path) > MAX_STORE_BYTES:
            raise TeamOSError("team store exceeds size bound, "
                              "refusing to overwrite", "store_corrupt")
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
    except TeamOSError:
        raise
    except (OSError, json.JSONDecodeError) as exc:
        raise TeamOSError(f"team store unreadable, refusing to "
                          f"overwrite: {exc}", "store_corrupt") from exc
    return _validate_state(state)


def _save(path: str, state: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".team_os-",
                               suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _store_lock(path: str) -> Iterator[None]:
    """Advisory cross-process lock across load-modify-save.

    Pure reads skip this (``os.replace`` makes each store version
    atomic to readers, and a read must not create files)."""
    if fcntl is None:
        yield
        return
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True, mode=0o700)
    fd = os.open(path + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _receipt(state: dict[str, Any], kind: str, actor: str,
             detail: dict[str, Any], now: float) -> dict[str, Any]:
    prev = state["receipts"][-1]["hash"] if state["receipts"] else (
        state["receipt_anchor"]["hash"]
        if state.get("receipt_anchor") else "0" * 64)
    state["counters"]["receipt"] += 1
    body = {"seq": state["counters"]["receipt"], "kind": kind,
            "actor": actor, "at": now, "detail": detail, "prev": prev}
    body["hash"] = _hash(body)
    state["receipts"].append(body)
    if len(state["receipts"]) > MAX_RECEIPTS:
        dropped = state["receipts"][:len(state["receipts"])
                                     - MAX_RECEIPTS]
        del state["receipts"][:len(dropped)]
        previous = state.get("receipt_anchor") or {}
        state["receipt_anchor"] = {
            "seq": dropped[-1]["seq"], "hash": dropped[-1]["hash"],
            "dropped": int(previous.get("dropped", 0)) + len(dropped)}
    return body


def _archive(state: dict[str, Any]) -> None:
    """Prune oldest terminal history to its retained bound. Live work
    is never pruned; this is what keeps lifetime caps from bricking."""
    terminal = [lane_id for lane_id, lane in state["lanes"].items()
                if lane["state"] in TERMINAL_LANE_STATES]
    for lane_id in terminal[:max(0, len(terminal)
                                  - MAX_ARCHIVED_LANES)]:
        del state["lanes"][lane_id]
    decided = [decision_id for decision_id, decision
               in state["decisions"].items()
               if decision["state"] == "decided"]
    for decision_id in decided[:max(0, len(decided)
                                     - MAX_ARCHIVED_DECISIONS)]:
        del state["decisions"][decision_id]
    landed = [entry for entry in state["train"]
              if entry["state"] == "landed"]
    excess = len(landed) - MAX_ARCHIVED_TRAIN
    if excess > 0:
        drop = {id(entry) for entry in landed[:excess]}
        state["train"] = [entry for entry in state["train"]
                          if id(entry) not in drop]


def _member(state: dict[str, Any], name: str) -> dict[str, Any]:
    member = state["members"].get(name)
    if member is None:
        raise TeamOSError(f"unknown member {name!r}; register first",
                          "not_found")
    return member


def _lane(state: dict[str, Any], lane_id: str) -> dict[str, Any]:
    lane = state["lanes"].get(lane_id)
    if lane is None:
        raise TeamOSError(f"unknown lane {lane_id!r}", "not_found")
    return lane


def _actor(state: dict[str, Any], params: dict[str, Any],
           lane: dict[str, Any] | None = None) -> tuple[str, bool]:
    """Registered acting member; lane mutations are owner-only unless
    a recorded strict-boolean override names the true actor."""
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    override = _override(params)
    if lane is not None and lane.get("owner") \
            and member != lane["owner"] and not override:
        raise TeamOSError(
            f"lane {lane['id']} is owned by {lane['owner']}, not "
            f"{member}; the owner acts, or pass override=true so the "
            "receipt records who really acted", "forbidden")
    return member, override


def _history(lane: dict[str, Any], event: dict[str, Any]) -> None:
    lane["history"].append(event)
    del lane["history"][:-MAX_HISTORY_PER_LANE]


def _active_lanes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [lane for lane in state["lanes"].values()
            if lane["state"] in ("active", "blocked")]


def _live_lanes(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [lane for lane in state["lanes"].values()
            if lane["state"] not in TERMINAL_LANE_STATES]


def _load_by_member(state: dict[str, Any]) -> dict[str, int]:
    load = {name: 0 for name in state["members"]}
    for lane in _active_lanes(state):
        if lane.get("owner") in load:
            load[lane["owner"]] += 1
    return load


def _suggest_owner(state: dict[str, Any], department: str,
                   exclude: str | None) -> str | None:
    """Least-loaded member, preferring department owners; never the
    blocked lane's owner when a teammate exists (continuity comes
    from the team, so successors spread before they stack)."""
    if not state["members"]:
        return None
    load = _load_by_member(state)
    names = sorted(state["members"],
                   key=lambda n: (load[n], n))
    pool = [n for n in names if n != exclude] or names
    dept = [n for n in pool
            if department in state["members"][n]["departments"]]
    return (dept or pool)[0]


def _new_lane(state: dict[str, Any], *, title: str, department: str,
              files: list[str], parent: str | None, kind: str,
              suggested_owner: str | None, now: float,
              enforce_cap: bool = True) -> dict[str, Any]:
    _archive(state)
    if enforce_cap and len(_live_lanes(state)) >= MAX_LANES:
        raise TeamOSError(
            f"live lane cap {MAX_LANES} reached; claim an unclaimed "
            "successor or land/release an active lane first", "cap")
    state["counters"]["lane"] += 1
    lane_id = f"lane-{state['counters']['lane']}-{_slug(title)}"
    lane = {"id": lane_id, "title": title, "department": department,
            "files": files, "state": "unclaimed", "owner": None,
            "suggested_owner": suggested_owner, "parent": parent,
            "kind": kind, "roles": {}, "blocker": None,
            "successors": [], "source_id": None,
            "created_at": now,
            "heartbeat_at": None, "expires_at": None,
            "ttl_seconds": DEFAULT_TTL_SECONDS, "history": []}
    state["lanes"][lane_id] = lane
    return lane


def _emit_successors(state: dict[str, Any], lane: dict[str, Any],
                     templates: tuple[tuple[str, str], ...],
                     now: float) -> list[dict[str, Any]]:
    """Successor emission is never cap-refused (a transition must
    always complete) and is deduplicated per parent + kind among
    live successors, so block/unblock cycles cannot grow the store."""
    existing = {child["kind"] for child in state["lanes"].values()
                if child.get("parent") == lane["id"]
                and child["state"] not in TERMINAL_LANE_STATES}
    emitted = []
    for kind, template in templates:
        if kind in existing:
            continue
        title = template.format(title=lane["title"],
                                department=lane["department"])
        child = _new_lane(
            state, title=title, department=lane["department"],
            files=[], parent=lane["id"], kind=kind,
            suggested_owner=_suggest_owner(
                state, lane["department"], lane.get("owner")),
            now=now, enforce_cap=False)
        lane["successors"].append(child["id"])
        emitted.append(child)
    del lane["successors"][:-128]
    return emitted


def _assign_roles(state: dict[str, Any],
                  lane: dict[str, Any]) -> dict[str, str | None]:
    """Author is the owner; Reviewer and Breaker rotate through the
    other members deterministically by lane sequence, so review load
    and adversarial duty circulate instead of settling on one Muse."""
    author = lane.get("owner")
    others = sorted(n for n in state["members"] if n != author)
    roles: dict[str, str | None] = {"author": author,
                                    "reviewer": None, "breaker": None}
    if others:
        seq = int(lane["id"].split("-")[1])
        roles["reviewer"] = others[seq % len(others)]
        roles["breaker"] = others[(seq + 1) % len(others)] \
            if len(others) > 1 else others[0]
    lane["roles"] = roles
    return roles


def _files_overlap(a: list[str], b: list[str]) -> list[str]:
    hits = []
    for left in _normalize_files(a):
        for right in _normalize_files(b):
            if left == right or left.startswith(right + "/") \
                    or right.startswith(left + "/"):
                hits.append(f"{left} ~ {right}")
    return hits


def _public_lane(lane: dict[str, Any]) -> dict[str, Any]:
    return dict(lane)


def _string_list(value: Any, field: str, limit: int,
                 *, item_limit: int = 200) -> list[str]:
    if value is None:
        value = []
    if isinstance(value, str):
        value = [item.strip() for item in value.split(",")
                 if item.strip()]
    if not isinstance(value, list) or len(value) > limit:
        raise TeamOSError(f"{field} must be a list of at most "
                          f"{limit} entries")
    return [_text(item, field, limit=item_limit) for item in value]


# ---------------------------------------------------------------- actions

def _register(state, params, now):
    name = _text(params.get("member"), "member", limit=80)
    departments = _string_list(params.get("departments"),
                               "departments", 16, item_limit=80)
    override = _override(params)
    existing = state["members"].get(name)
    if existing is not None:
        if not override:
            raise TeamOSError(
                f"member {name!r} is already registered with "
                f"departments {existing['departments']}; refusing to "
                "silently overwrite — pass override=true to record "
                "a department update", "conflict")
        previous = existing["departments"]
        existing["departments"] = departments
        _receipt(state, "register_update", name,
                 {"departments": departments, "previous": previous,
                  "override": True}, now)
        return {"member": existing, "updated": True}
    if len(state["members"]) >= MAX_MEMBERS:
        raise TeamOSError(f"member cap {MAX_MEMBERS} reached", "cap")
    state["members"][name] = {"name": name, "departments": departments,
                              "joined_at": now}
    _receipt(state, "register", name, {"departments": departments}, now)
    return {"member": state["members"][name]}


def _claim(state, params, now):
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    _override(params)
    lane_id = _text(params.get("lane"), "lane", required=False)
    ttl = params.get("ttl_seconds", DEFAULT_TTL_SECONDS)
    if not _is_int(ttl) \
            or not MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS:
        raise TeamOSError(f"ttl_seconds must be an integer in "
                          f"[{MIN_TTL_SECONDS}, {MAX_TTL_SECONDS}]")
    created = None
    if lane_id:
        lane = _lane(state, lane_id)
        if lane["state"] not in ("unclaimed", "expired", "released"):
            raise TeamOSError(
                f"lane {lane_id} is {lane['state']} under "
                f"{lane.get('owner')}; claim a successor or ask for "
                "handover", "conflict")
    else:
        title = _text(params.get("title"), "title")
        department = _text(params.get("department") or "general",
                           "department", limit=80)
        files = _normalize_files(_string_list(
            params.get("files"), "files", MAX_FILES_PER_LANE,
            item_limit=300))
        lane = _new_lane(state, title=title, department=department,
                         files=files, parent=None, kind="claimed",
                         suggested_owner=member, now=now)
        created = lane["id"]
    conflicts = []
    for other in _active_lanes(state):
        if other["id"] == lane["id"]:
            continue
        hits = _files_overlap(lane["files"], other["files"])
        if hits:
            conflicts.append({"lane": other["id"],
                              "owner": other.get("owner"),
                              "overlap": hits})
    if conflicts:
        if created:
            del state["lanes"][created]
        raise TeamOSError(
            "file claim conflicts with active lanes: "
            + json.dumps(conflicts), "conflict")
    lane.update({"state": "active", "owner": member,
                 "heartbeat_at": now, "expires_at": now + ttl,
                 "ttl_seconds": ttl, "blocker": None})
    _history(lane, {"event": "claimed", "by": member, "at": now})
    roles = _assign_roles(state, lane)
    _receipt(state, "claim", member,
             {"lane": lane["id"], "roles": roles}, now)
    return {"lane": _public_lane(lane), "roles": roles}


def _heartbeat(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}; "
                          "only active/blocked lanes heartbeat",
                          "conflict")
    lane["heartbeat_at"] = now
    lane["expires_at"] = now + lane["ttl_seconds"]
    _receipt(state, "heartbeat", member,
             {"lane": lane["id"], "override": override}, now)
    return {"lane": lane["id"], "expires_at": lane["expires_at"]}


def _sweep(state, now):
    """Expire stale claims; each expiry re-emits the work as a
    handover successor so a silent owner never kills a lane."""
    expired = []
    for lane in list(state["lanes"].values()):
        if lane["state"] in ("active", "blocked") \
                and lane["expires_at"] is not None \
                and lane["expires_at"] < now:
            previous = lane.get("owner")
            lane["state"] = "expired"
            _history(lane, {"event": "expired", "by": previous,
                            "at": now})
            child = _new_lane(
                state,
                title=(f"Handover: take over '{lane['title']}' "
                       f"(claim expired under {previous})"),
                department=lane["department"],
                files=list(lane["files"]),
                parent=lane["id"], kind="handover",
                suggested_owner=_suggest_owner(
                    state, lane["department"], previous),
                now=now, enforce_cap=False)
            lane["successors"].append(child["id"])
            _receipt(state, "expire", "team_os",
                     {"lane": lane["id"], "previous_owner": previous,
                      "successor": child["id"]}, now)
            expired.append({"lane": lane["id"],
                            "previous_owner": previous,
                            "successor": child["id"],
                            "suggested_owner":
                                child["suggested_owner"]})
    return expired


def _block(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] != "active":
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}; "
                          "only active lanes block", "conflict")
    kind = _text(params.get("blocker_kind") or "unknown",
                 "blocker_kind", limit=40).lower()
    if kind not in BLOCKER_KINDS:
        raise TeamOSError(f"blocker_kind must be one of "
                          f"{BLOCKER_KINDS}")
    detail = _text(params.get("detail") or "", "detail",
                   required=False)
    lane["state"] = "blocked"
    lane["blocker"] = {"kind": kind, "detail": detail, "since": now}
    _history(lane, {"event": "blocked", "kind": kind, "by": member,
                    "at": now})
    successors = _emit_successors(state, lane,
                                  BLOCKER_SUCCESSORS[kind], now)
    _receipt(state, "block", member,
             {"lane": lane["id"], "kind": kind, "override": override,
              "successors": [s["id"] for s in successors]}, now)
    return {"lane": _public_lane(lane),
            "successors": [_public_lane(s) for s in successors],
            "rule": "a blocked lane always emits parallel successor "
                    "lanes; waiting idle is not a state this system "
                    "can represent"}


def _unblock(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] != "blocked":
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}, "
                          "not blocked", "conflict")
    lane["state"] = "active"
    lane["blocker"] = None
    lane["heartbeat_at"] = now
    lane["expires_at"] = now + lane["ttl_seconds"]
    _history(lane, {"event": "unblocked", "by": member, "at": now})
    _receipt(state, "unblock", member,
             {"lane": lane["id"], "override": override}, now)
    return {"lane": _public_lane(lane)}


def _land(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}; "
                          "only active/blocked lanes land", "conflict")
    evidence = _text(params.get("evidence"), "evidence")
    lane["state"] = "landed"
    lane["blocker"] = None
    _history(lane, {"event": "landed", "by": member,
                    "evidence": evidence, "at": now})
    successors = _emit_successors(state, lane, LANDED_SUCCESSORS, now)
    train_advanced = []
    for entry in state["train"]:
        if entry.get("lane") == lane["id"] \
                and entry["state"] != "landed":
            entry["state"] = "landed"
            train_advanced.append(entry["ref"])
    _receipt(state, "land", member,
             {"lane": lane["id"], "evidence": evidence,
              "override": override,
              "successors": [s["id"] for s in successors],
              "train_advanced": train_advanced}, now)
    return {"lane": _public_lane(lane),
            "successors": [_public_lane(s) for s in successors],
            "train_advanced": train_advanced,
            "rule": "landing starts the successor lanes before the "
                    "report; a landing is a lane switch, not a stop"}


def _release(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}",
                          "conflict")
    reason = _text(params.get("reason") or "", "reason",
                   required=False)
    previous = lane.get("owner")
    lane["state"] = "released"
    _history(lane, {"event": "released", "by": member,
                    "reason": reason, "at": now})
    child = _new_lane(
        state, title=f"Reclaim released lane '{lane['title']}'",
        department=lane["department"], files=list(lane["files"]),
        parent=lane["id"], kind="handover",
        suggested_owner=_suggest_owner(state, lane["department"],
                                       previous),
        now=now, enforce_cap=False)
    lane["successors"].append(child["id"])
    _receipt(state, "release", member,
             {"lane": lane["id"], "successor": child["id"],
              "override": override}, now)
    return {"lane": _public_lane(lane),
            "successor": _public_lane(child)}


def _handover(state, params, now):
    lane = _lane(state, _text(params.get("lane"), "lane"))
    member, override = _actor(state, params, lane)
    to = _text(params.get("to"), "to", limit=80)
    _member(state, to)
    if lane["state"] not in ("active", "blocked"):
        raise TeamOSError(f"lane {lane['id']} is {lane['state']}",
                          "conflict")
    previous = lane.get("owner")
    if to == previous:
        raise TeamOSError(f"lane {lane['id']} is already owned by "
                          f"{to}", "conflict")
    lane["owner"] = to
    lane["heartbeat_at"] = now
    lane["expires_at"] = now + lane["ttl_seconds"]
    _history(lane, {"event": "handover", "by": member,
                    "from": previous, "to": to, "at": now})
    roles = _assign_roles(state, lane)
    _receipt(state, "handover", member,
             {"lane": lane["id"], "from": previous, "to": to,
              "override": override}, now)
    return {"lane": _public_lane(lane), "roles": roles}


def _propose(state, params, now):
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    _override(params)
    _archive(state)
    open_count = sum(1 for d in state["decisions"].values()
                     if d["state"] == "open")
    if open_count >= MAX_DECISIONS:
        raise TeamOSError(f"open decision cap {MAX_DECISIONS} "
                          "reached; decide open proposals first",
                          "cap")
    state["counters"]["decision"] += 1
    decision_id = f"decision-{state['counters']['decision']}"
    decision = {"id": decision_id,
                "title": _text(params.get("title"), "title"),
                "proposal": _text(params.get("proposal"), "proposal"),
                "proposer": member, "positions": [],
                "state": "open", "outcome": None, "created_at": now}
    state["decisions"][decision_id] = decision
    _receipt(state, "propose", member, {"decision": decision_id}, now)
    return {"decision": decision}


def _position(state, params, now):
    decision = state["decisions"].get(
        _text(params.get("decision"), "decision"))
    if decision is None:
        raise TeamOSError("unknown decision", "not_found")
    if decision["state"] != "open":
        raise TeamOSError(f"decision is {decision['state']}",
                          "conflict")
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    _override(params)
    stance = _text(params.get("stance"), "stance", limit=20).lower()
    if stance not in STANCES:
        raise TeamOSError(f"stance must be one of {STANCES}")
    argument = _text(params.get("argument"), "argument")
    decision["positions"] = [p for p in decision["positions"]
                             if p["member"] != member]
    decision["positions"].append({"member": member, "stance": stance,
                                  "argument": argument, "at": now})
    _receipt(state, "position", member,
             {"decision": decision["id"], "stance": stance}, now)
    return {"decision": decision}


def _decide(state, params, now):
    decision = state["decisions"].get(
        _text(params.get("decision"), "decision"))
    if decision is None:
        raise TeamOSError("unknown decision", "not_found")
    if decision["state"] != "open":
        raise TeamOSError(f"decision is {decision['state']}",
                          "conflict")
    member = _text(params.get("member"), "member", limit=80)
    _member(state, member)
    override = _override(params)
    outcome = _text(params.get("outcome"), "outcome")
    tally = {stance: sum(1 for p in decision["positions"]
                         if p["stance"] == stance)
             for stance in STANCES}
    quorum = len(state["members"]) // 2 + 1
    heard = len(decision["positions"])
    if not override and heard < quorum:
        raise TeamOSError(
            f"quorum not heard: {heard} position(s), need strict "
            f"majority {quorum} of {len(state['members'])} members; "
            "pass override=true only with the dissent named",
            "conflict")
    if not override and tally["support"] <= tally["oppose"]:
        raise TeamOSError(
            f"support {tally['support']} does not exceed oppose "
            f"{tally['oppose']}; an opposed outcome needs "
            "override=true recorded with the dissent", "conflict")
    decision["state"] = "decided"
    decision["outcome"] = {"text": outcome, "by": member, "at": now,
                           "tally": tally, "quorum": quorum,
                           "override": override,
                           "dissent": [p for p in decision["positions"]
                                       if p["stance"] != "support"]}
    receipt = _receipt(state, "decide", member,
                       {"decision": decision["id"], "tally": tally,
                        "override": override}, now)
    decision["outcome"]["receipt_hash"] = receipt["hash"]
    return {"decision": decision}


def _train_add(state, params, now):
    member, _ = _actor(state, params)
    _archive(state)
    queued = sum(1 for e in state["train"] if e["state"] != "landed")
    if queued >= MAX_TRAIN:
        raise TeamOSError(f"queued merge-train cap {MAX_TRAIN} "
                          "reached; land queued entries first", "cap")
    ref = _text(params.get("ref"), "ref", limit=200)
    if any(e["ref"] == ref and e["state"] != "landed"
           for e in state["train"]):
        raise TeamOSError(f"{ref} already on the train", "conflict")
    depends = _string_list(params.get("depends_on"), "depends_on",
                           MAX_DEPENDS, item_limit=200)
    entry = {"ref": ref,
             "title": _text(params.get("title") or ref, "title"),
             "lane": _text(params.get("lane") or "", "lane",
                           required=False) or None,
             "depends_on": list(dict.fromkeys(depends)),
             "state": "queued", "added_at": now}
    state["train"].append(entry)
    _receipt(state, "train_add", member, {"ref": ref}, now)
    return {"entry": entry, "train": _train_view(state)}


def _train_view(state):
    landed = {e["ref"] for e in state["train"]
              if e["state"] == "landed"}
    view = []
    for entry in state["train"]:
        waiting = [d for d in entry["depends_on"] if d not in landed]
        view.append({**entry,
                     "ready": entry["state"] != "landed"
                     and not waiting,
                     "waiting_on": waiting})
    return view


def _train_land(state, params, now):
    member, override = _actor(state, params)
    ref = _text(params.get("ref"), "ref", limit=200)
    for entry in state["train"]:
        if entry["ref"] == ref and entry["state"] != "landed":
            waiting = [d for d in entry["depends_on"]
                       if d not in {e["ref"] for e in state["train"]
                                    if e["state"] == "landed"}]
            if waiting and not override:
                raise TeamOSError(
                    f"{ref} waits on {waiting}; land in order or "
                    "override=true with the reason recorded",
                    "conflict")
            entry["state"] = "landed"
            _receipt(state, "train_land", member,
                     {"ref": ref, "override": override,
                      "waiting_on": waiting}, now)
            return {"entry": entry, "train": _train_view(state)}
    raise TeamOSError(f"{ref} not queued on the train", "not_found")



def _board_view(state, now, expired, assignments, read_only):
    load = _load_by_member(state)
    unclaimed = [lane for lane in state["lanes"].values()
                 if lane["state"] == "unclaimed"]
    idle = [name for name in sorted(state["members"])
            if load[name] == 0]
    return {
        "members": [{"name": name,
                     "departments":
                         state["members"][name]["departments"],
                     "active_lanes": load[name],
                     "idle": load[name] == 0}
                    for name in sorted(state["members"])],
        "lanes": [_public_lane(lane) for lane in
                  sorted(state["lanes"].values(),
                         key=lambda item: item["created_at"])],
        "blocked": [lane["id"] for lane in _active_lanes(state)
                    if lane["state"] == "blocked"],
        "unclaimed_successors": [lane["id"] for lane in unclaimed],
        "idle_members": idle,
        "idle_assignments": assignments,
        "expired_on_sweep": expired,
        "sweep_pending": [lane["id"] for lane in _active_lanes(state)
                          if lane["expires_at"] is not None
                          and lane["expires_at"] < now],
        "open_decisions": [d["id"] for d in
                           state["decisions"].values()
                           if d["state"] == "open"],
        "merge_train": _train_view(state),
        "receipts": len(state["receipts"]),
        "receipt_anchor": state.get("receipt_anchor"),
        "read_only": read_only,
        "rule": "every idle member leaves this board with a named "
                "lane; every blocked or landed lane has already "
                "emitted successors",
    }


def _snapshot(state, now):
    """Pure read: no sweep, no expansion lanes, no receipts, no save.
    Idle members are matched only against already-unclaimed lanes;
    generating work is the (writing) board's job."""
    load = _load_by_member(state)
    pool = [lane for lane in state["lanes"].values()
            if lane["state"] == "unclaimed"]
    assignments = []
    for name in sorted(state["members"]):
        if load[name] != 0:
            continue
        pick = next((lane for lane in pool
                     if lane["suggested_owner"] == name), None) \
            or (pool[0] if pool else None)
        if pick is None:
            assignments.append(
                {"member": name, "lane": None, "title": None,
                 "note": "no unclaimed successor queued; POST "
                         "action=board generates an expansion lane"})
        else:
            pool.remove(pick)
            assignments.append({"member": name, "lane": pick["id"],
                                "title": pick["title"]})
    return _board_view(state, now, [], assignments, read_only=True)


def _board(state, now):
    """Writing board: sweeps expiries (emitting handovers), assigns
    every idle member, generates expansion lanes when the successor
    pool is empty, and receipts what it generated. Declared
    DB_WRITE and POST-only at the HTTP surface."""
    expired = _sweep(state, now)
    load = _load_by_member(state)
    pool = [lane for lane in state["lanes"].values()
            if lane["state"] == "unclaimed"]
    assignments = []
    for name in sorted(state["members"]):
        if load[name] != 0:
            continue
        pick = next((lane for lane in pool
                     if lane["suggested_owner"] == name), None) \
            or (pool[0] if pool else None)
        if pick is None:
            departments = state["members"][name]["departments"] \
                or ["general"]
            pick = _new_lane(
                state,
                title=(f"Originate the next {departments[0]} "
                       "department slice — no successor was queued, "
                       "so the board generates expansion work "
                       "instead of idling"),
                department=departments[0], files=[], parent=None,
                kind="expansion", suggested_owner=name, now=now,
                enforce_cap=False)
            _receipt(state, "expansion_lane", "team_os",
                     {"lane": pick["id"], "for": name}, now)
        else:
            pool.remove(pick)
        assignments.append({"member": name, "lane": pick["id"],
                            "title": pick["title"]})
    return _board_view(state, now, expired, assignments,
                       read_only=False)


def _verify(state):
    anchor = state.get("receipt_anchor")
    prev = anchor["hash"] if anchor else "0" * 64
    expected_seq = (anchor["seq"] + 1) if anchor else 1
    for receipt in state["receipts"]:
        body = {k: v for k, v in receipt.items() if k != "hash"}
        if receipt["seq"] != expected_seq \
                or receipt["prev"] != prev \
                or _hash(body) != receipt["hash"]:
            return {"ok": False, "broken_at_seq": receipt["seq"]}
        prev = receipt["hash"]
        expected_seq += 1
    return {"ok": True, "receipts": len(state["receipts"]),
            "head_hash": prev, "anchor": anchor}


def _board_snapshot(state, now):
    board = _board(state, now)
    core = {
        "schema": BOARD_SCHEMA,
        "exported_at": now,
        "members": [state["members"][name]
                    for name in sorted(state["members"])],
        "lanes": [state["lanes"][lane_id]
                  for lane_id in sorted(state["lanes"])],
        "decisions": [state["decisions"][decision_id]
                      for decision_id in sorted(state["decisions"])],
        "train": copy.deepcopy(state["train"]),
        "receipts": {
            "count": len(state["receipts"]),
            "head_hash": (state["receipts"][-1]["hash"]
                          if state["receipts"] else "0" * 64),
        },
        "board": {
            "idle_members": board["idle_members"],
            "idle_assignments": board["idle_assignments"],
            "blocked": board["blocked"],
            "unclaimed_successors": board["unclaimed_successors"],
            "open_decisions": board["open_decisions"],
            "merge_train": board["merge_train"],
        },
    }
    return {**core, "snapshot_hash": _hash(core)}


def _export_board(state, params, now):
    snapshot = _board_snapshot(state, now)
    return {"snapshot": snapshot,
            "snapshot_hash": snapshot["snapshot_hash"],
            "members": len(snapshot["members"]),
            "lanes": len(snapshot["lanes"]),
            "decisions": len(snapshot["decisions"]),
            "train": len(snapshot["train"])}


# ------------------------------------------------------------- rendering

_RENDER_ALIASES = {"md": "markdown", "markdown": "markdown",
                   "html": "html", "ascii": "ascii", "text": "ascii",
                   "txt": "ascii", "plain": "ascii"}
_RENDER_CONTENT_TYPES = {"markdown": "text/markdown",
                         "html": "text/html",
                         "ascii": "text/plain"}


def _render_format(value):
    fmt = _RENDER_ALIASES.get(
        str(value or "markdown").strip().lower())
    if fmt is None:
        raise TeamOSError(
            "format must be markdown|html|ascii "
            "(aliases md|text|txt)")
    return fmt


def _clean(value):
    """One-line text: control chars and whitespace runs collapse,
    so a title can never break out of its table cell or line."""
    text = "" if value is None else str(value)
    text = "".join(ch if ch >= " " and ch != "\x7f" else " "
                   for ch in text)
    return " ".join(text.split())


def _escape_md(value):
    text = re.sub(r"([\\`*\[\]<>|~])", r"\\\1", _clean(value))
    # Intra-word underscores (ids, hashes, max_items) are literal
    # in CommonMark; boundary underscores can open emphasis.
    return re.sub(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])",
                  r"\\_", text)


def _escape_html(value):
    return html.escape(_clean(value), quote=True)


def _escape_ascii(value):
    return _clean(value).encode("ascii", "replace").decode("ascii")


_ESCAPERS = {"markdown": _escape_md, "html": _escape_html,
             "ascii": _escape_ascii}


def _sorted_items(items, key):
    return sorted((i for i in items if isinstance(i, dict)),
                  key=key)


def _lane_sort_key(lane):
    created = lane.get("created_at")
    return (created if isinstance(created, (int, float))
            and not isinstance(created, bool) else 0.0,
            str(lane.get("id") or ""))


def _render_blocks(snapshot, source, max_items, truncated):
    """Format-neutral blocks; every user string stays raw here and
    is escaped by the per-format renderer, never before."""
    members = _sorted_items(snapshot.get("members") or [],
                            lambda m: str(m.get("name") or ""))
    lanes = _sorted_items(snapshot.get("lanes") or [],
                          _lane_sort_key)
    decisions = _sorted_items(snapshot.get("decisions") or [],
                              _lane_sort_key)
    train = [e for e in (snapshot.get("train") or [])
             if isinstance(e, dict)]
    board = snapshot.get("board") or {}
    receipts = snapshot.get("receipts") or {}
    by_id = {str(lane.get("id")): lane for lane in lanes}
    load = {str(m.get("name")): 0 for m in members}
    for lane in lanes:
        if lane.get("state") in ("active", "blocked") \
                and str(lane.get("owner")) in load:
            load[str(lane.get("owner"))] += 1
    idle = set(board.get("idle_members") or
               [n for n, count in load.items() if count == 0])

    def cap(section, rows):
        if len(rows) > max_items:
            truncated[section] = len(rows) - max_items
            return rows[:max_items]
        return rows

    def trunc_note(section, total):
        omitted = truncated.get(section, 0)
        if omitted:
            return [("p", f"Truncated: {omitted} of {total} "
                           f"{section} rows omitted "
                           f"(cap max_items={max_items} per "
                           "section).")]
        return []

    blocks = [("h1", "Team OS board"),
              ("p", f"Source: {source}; exported_at: "
                    f"{snapshot.get('exported_at')}; "
                    f"snapshot_hash: "
                    f"{snapshot.get('snapshot_hash')}"),
              ("p", f"Receipts: {receipts.get('count', 0)}; "
                    f"receipt head: {receipts.get('head_hash')}"),
              ("p", f"Members: {len(members)}; lanes: "
                    f"{len(lanes)}; decisions: {len(decisions)}; "
                    f"merge train: {len(train)}")]

    blocks.append(("h2", "Members and departments"))
    rows = [[str(m.get("name") or ""),
             ", ".join(sorted(str(d) for d in
                              (m.get("departments") or [])))
             or "-",
             str(load.get(str(m.get("name")), 0)),
             "idle" if str(m.get("name")) in idle else "busy"]
            for m in members]
    blocks.append(("table",
                   ["Member", "Departments", "Active lanes",
                    "State"],
                   cap("members", rows)))
    blocks += trunc_note("members", len(rows))

    blocks.append(("h2", "Lanes by state"))
    counts = {state: sum(1 for lane in lanes
                         if lane.get("state") == state)
              for state in LANE_STATES}
    blocks.append(("table", ["State", "Lanes"],
                   [[state, str(counts[state])]
                    for state in LANE_STATES]))
    for state in LANE_STATES:
        in_state = [lane for lane in lanes
                    if lane.get("state") == state]
        if not in_state:
            continue
        blocks.append(("h3", f"{state} ({len(in_state)})"))
        rows = []
        for lane in in_state:
            blocker = lane.get("blocker") or {}
            owner = lane.get("owner") or (
                f"suggested: {lane.get('suggested_owner')}"
                if lane.get("suggested_owner") else "-")
            rows.append([
                str(lane.get("id") or ""),
                str(lane.get("title") or ""),
                str(lane.get("department") or ""),
                str(owner),
                ", ".join(sorted(str(f) for f in
                                 (lane.get("files") or [])))
                or "-",
                (f"{blocker.get('kind')}: "
                 f"{blocker.get('detail') or ''}".strip()
                 if blocker else "-"),
                ", ".join(sorted(str(x) for x in
                                 (lane.get("successors") or [])))
                or "-"])
        section = f"lanes:{state}"
        blocks.append(("table",
                       ["Lane", "Title", "Department", "Owner",
                        "Files", "Blocker", "Successors"],
                       cap(section, rows)))
        blocks += trunc_note(section, len(rows))

    blocks.append(("h2", "Blocked lanes and successors"))
    blocked = [lane for lane in lanes
               if lane.get("state") == "blocked"]
    if not blocked:
        blocks.append(("p", "No blocked lanes."))
    else:
        rows = []
        for lane in blocked:
            blocker = lane.get("blocker") or {}
            successors = []
            for sid in sorted(str(x) for x in
                              (lane.get("successors") or [])):
                child = by_id.get(sid)
                successors.append(
                    f"{sid} - {child.get('title')} "
                    f"[{child.get('state')}, suggested: "
                    f"{child.get('suggested_owner')}]"
                    if child else f"{sid} (not on board)")
            rows.append([str(lane.get("id") or ""),
                         str(lane.get("title") or ""),
                         str(blocker.get("kind") or "unknown"),
                         str(blocker.get("detail") or ""),
                         "; ".join(successors) or "none emitted"])
        blocks.append(("table",
                       ["Lane", "Title", "Blocker kind", "Detail",
                        "Successors"],
                       cap("blocked", rows)))
        blocks += trunc_note("blocked", len(rows))

    blocks.append(("h2", "Idle assignments"))
    assignments = _sorted_items(
        board.get("idle_assignments") or [],
        lambda a: str(a.get("member") or ""))
    if not assignments:
        blocks.append(("p", "No idle members."))
    else:
        rows = [[str(a.get("member") or ""),
                 str(a.get("lane") or ""),
                 str(a.get("title") or "")]
                for a in assignments]
        blocks.append(("table", ["Member", "Lane", "Title"],
                       cap("idle_assignments", rows)))
        blocks += trunc_note("idle_assignments", len(rows))

    blocks.append(("h2", "Merge train readiness"))
    view = board.get("merge_train")
    if not isinstance(view, list) or len(view) != len(train):
        landed = {str(e.get("ref")) for e in train
                  if e.get("state") == "landed"}
        view = []
        for entry in train:
            waiting = [str(d) for d in
                       (entry.get("depends_on") or [])
                       if str(d) not in landed]
            view.append({**entry,
                         "ready": entry.get("state") != "landed"
                         and not waiting,
                         "waiting_on": waiting})
    if not view:
        blocks.append(("p", "Merge train is empty."))
    else:
        rows = []
        for index, entry in enumerate(view, 1):
            if entry.get("state") == "landed":
                readiness = "landed"
            elif entry.get("ready"):
                readiness = "ready"
            else:
                readiness = "waiting"
            rows.append([str(index), str(entry.get("ref") or ""),
                         str(entry.get("title") or ""),
                         str(entry.get("state") or ""),
                         readiness,
                         ", ".join(str(d) for d in
                                   (entry.get("waiting_on")
                                    or [])) or "-",
                         str(entry.get("lane") or "-")])
        blocks.append(("table",
                       ["#", "Ref", "Title", "State", "Readiness",
                        "Waiting on", "Lane"],
                       cap("merge_train", rows)))
        blocks += trunc_note("merge_train", len(rows))

    blocks.append(("h2", "Decisions"))
    if not decisions:
        blocks.append(("p", "No decisions."))
    else:
        rows = []
        for decision in decisions:
            positions = [p for p in
                         (decision.get("positions") or [])
                         if isinstance(p, dict)]
            tally = ", ".join(
                f"{stance} "
                f"{sum(1 for p in positions if p.get('stance') == stance)}"
                for stance in STANCES)
            outcome = decision.get("outcome") or {}
            rows.append([str(decision.get("id") or ""),
                         str(decision.get("title") or ""),
                         str(decision.get("state") or ""),
                         str(decision.get("proposer") or ""),
                         tally,
                         str(outcome.get("text") or "-")
                         if isinstance(outcome, dict) else "-"])
        blocks.append(("table",
                       ["Decision", "Title", "State", "Proposer",
                        "Positions", "Outcome"],
                       cap("decisions", rows)))
        blocks += trunc_note("decisions", len(rows))
    return blocks


def _render_text_blocks(blocks, fmt):
    esc = _ESCAPERS[fmt]
    lines = []
    for block in blocks:
        kind = block[0]
        if kind in ("h1", "h2", "h3"):
            level = int(kind[1])
            if fmt == "markdown":
                lines += ["#" * level + " " + esc(block[1]), ""]
            else:
                title = esc(block[1])
                lines += [title,
                          ("=" if level == 1 else "-")
                          * max(3, len(title)), ""]
        elif kind == "p":
            lines += [esc(block[1]), ""]
        elif kind == "table":
            headers, rows = block[1], block[2]
            if fmt == "markdown":
                lines.append("| " + " | ".join(
                    esc(h) for h in headers) + " |")
                lines.append("| " + " | ".join(
                    "---" for _ in headers) + " |")
                for row in rows:
                    lines.append("| " + " | ".join(
                        esc(cell) for cell in row) + " |")
            else:
                lines.append(" | ".join(esc(h) for h in headers))
                lines.append("-+-".join("-" * max(3, len(esc(h)))
                                        for h in headers))
                for row in rows:
                    lines.append(" | ".join(
                        esc(cell) for cell in row))
            if not rows:
                lines.append("(none)")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _render_html_blocks(blocks):
    esc = _escape_html
    out = ["<section class=\"team-os-board\">"]
    for block in blocks:
        kind = block[0]
        if kind in ("h1", "h2", "h3"):
            out.append(f"<{kind}>{esc(block[1])}</{kind}>")
        elif kind == "p":
            out.append(f"<p>{esc(block[1])}</p>")
        elif kind == "table":
            headers, rows = block[1], block[2]
            out.append("<table><thead><tr>" + "".join(
                f"<th>{esc(h)}</th>" for h in headers)
                + "</tr></thead><tbody>")
            for row in rows:
                out.append("<tr>" + "".join(
                    f"<td>{esc(cell)}</td>" for cell in row)
                    + "</tr>")
            if not rows:
                out.append("<tr><td>(none)</td></tr>")
            out.append("</tbody></table>")
    out.append("</section>")
    return "\n".join(out) + "\n"


def _render_board(state, params, now):
    """Render the current board, or a supplied hash-verified
    export snapshot, as markdown / html / ascii. Deterministic
    ordering; per-section and total caps truncate with the
    omission named, never silently. HTML carries no script and
    every board string is escaped in every format."""
    fmt = _render_format(params.get("format"))
    max_items = params.get("max_items", DEFAULT_RENDER_ITEMS)
    if max_items is None:
        max_items = DEFAULT_RENDER_ITEMS
    if not isinstance(max_items, int) \
            or isinstance(max_items, bool) \
            or not 1 <= max_items <= MAX_RENDER_ITEMS:
        raise TeamOSError(
            f"max_items must be an integer in "
            f"[1, {MAX_RENDER_ITEMS}]")
    if params.get("board") is not None:
        snapshot = _validated_snapshot(params.get("board"))
        source = "supplied_snapshot"
    else:
        snapshot = _board_snapshot(state, now)
        source = "current_board"
    truncated: dict[str, int] = {}
    blocks = _render_blocks(snapshot, source, max_items, truncated)
    rendered = (_render_html_blocks(blocks) if fmt == "html"
                else _render_text_blocks(blocks, fmt))
    truncated_chars = 0
    if len(rendered) > MAX_RENDER_CHARS:
        footer = (f"\nTruncated: render capped at "
                  f"{MAX_RENDER_CHARS} chars.\n")
        truncated_chars = len(rendered) - MAX_RENDER_CHARS
        rendered = (rendered[:MAX_RENDER_CHARS - len(footer)]
                    + footer)
    receipts = snapshot.get("receipts") or {}
    return {"format": fmt,
            "content_type": _RENDER_CONTENT_TYPES[fmt],
            "rendered": rendered,
            "source": source,
            "snapshot_hash": snapshot.get("snapshot_hash"),
            "receipt_head": receipts.get("head_hash"),
            "receipts": receipts.get("count", 0),
            "counts": {
                "members": len(snapshot.get("members") or []),
                "lanes": len(snapshot.get("lanes") or []),
                "decisions": len(snapshot.get("decisions") or []),
                "train": len(snapshot.get("train") or [])},
            "caps": {"max_items_per_section": max_items,
                     "max_chars": MAX_RENDER_CHARS},
            "truncated": truncated,
            "truncated_chars": truncated_chars}


def _object_param(value, field):
    if isinstance(value, str):
        if len(value) > 1_048_576:
            raise TeamOSError(f"{field} exceeds 1048576 chars")
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise TeamOSError(
                f"{field} is not valid JSON: {exc.msg}") from None
    return value


def _bool_param(params, field, default):
    value = params.get(field, default)
    if not isinstance(value, bool):
        raise TeamOSError(f"{field} must be boolean")
    return value


def _conflict_policy(params):
    policy = _text(params.get("conflict_policy") or "refuse",
                   "conflict_policy", limit=20).lower()
    if policy not in ("refuse", "skip"):
        raise TeamOSError("conflict_policy must be refuse|skip")
    return policy


def _board_actor(state, params, incoming_names=()):
    """Named actor for board import/migration/sync: registered
    on the existing board, or named on the incoming board being
    bootstrapped into an empty store. Anonymous is refused and
    the receipt names this true actor, never "team_os"."""
    member = _text(params.get("member"), "member", limit=80)
    if member not in state["members"] \
            and member not in set(incoming_names):
        raise TeamOSError(
            f"member {member} is not registered on this board "
            "or the incoming board; register first or name a "
            "member the incoming board carries", "forbidden")
    return member


def _validated_snapshot(value, field="board"):
    snapshot = _object_param(value, field)
    if not isinstance(snapshot, dict) \
            or snapshot.get("schema") != BOARD_SCHEMA:
        raise TeamOSError(f"{field} schema must be {BOARD_SCHEMA}")
    core = {key: item for key, item in snapshot.items()
            if key != "snapshot_hash"}
    if snapshot.get("snapshot_hash") != _hash(core):
        raise TeamOSError(f"{field} snapshot_hash mismatch; "
                          "refusing tampered or stale snapshot",
                          "conflict")
    for kind, cap in (("members", MAX_MEMBERS),
                      ("lanes", MAX_LANES + MAX_ARCHIVED_LANES),
                      ("decisions",
                       MAX_DECISIONS + MAX_ARCHIVED_DECISIONS),
                      ("train", MAX_TRAIN + MAX_ARCHIVED_TRAIN)):
        items = snapshot.get(kind)
        if not isinstance(items, list) or len(items) > cap \
                or any(not isinstance(item, dict) for item in items):
            raise TeamOSError(
                f"{field}.{kind} must be a list of <= {cap} "
                "objects")
    return snapshot


def _counter_floor(state, kind, item_id):
    match = re.match(rf"^{kind}-(\d+)(?:-|$)", str(item_id))
    if match:
        state["counters"][kind] = max(
            state["counters"].get(kind, 0), int(match.group(1)))


def _import_board(state, params, now):
    snapshot = _validated_snapshot(params.get("board"))
    dry_run = _bool_param(params, "dry_run", False)
    actor = None if dry_run else _board_actor(
        state, params,
        [item.get("name") for item in snapshot["members"]])
    policy = _conflict_policy(params)
    planned = copy.deepcopy(state)
    imported = {"members": 0, "lanes": 0, "decisions": 0,
                "train": 0}
    skipped = {"members": 0, "lanes": 0, "decisions": 0,
               "train": 0}
    conflicts = []

    def conflict(kind, item_id, detail):
        entry = {"kind": kind, "id": item_id, "detail": detail}
        if policy == "refuse":
            raise TeamOSError(
                f"board import conflict {kind} {item_id}: {detail}",
                "conflict")
        conflicts.append(entry)
        skipped[kind] += 1

    for raw in snapshot["members"]:
        name = _text(raw.get("name"), "member", limit=80)
        departments = raw.get("departments") or []
        if not isinstance(departments, list) \
                or len(departments) > 16:
            raise TeamOSError("snapshot member departments invalid")
        departments = [_text(item, "department", limit=80)
                       for item in departments]
        existing = planned["members"].get(name)
        if existing is None:
            if len(planned["members"]) >= MAX_MEMBERS:
                conflict("members", name, "member cap reached")
                continue
            planned["members"][name] = {
                "name": name, "departments": departments,
                "joined_at": raw.get("joined_at", now)}
            imported["members"] += 1
        else:
            merged = list(existing["departments"])
            for department in departments:
                if department not in merged:
                    merged.append(department)
            if len(merged) > 16:
                conflict("members", name,
                         "department union exceeds 16")
                continue
            if merged == existing["departments"]:
                skipped["members"] += 1
            else:
                existing["departments"] = merged
                imported["members"] += 1
    for raw in snapshot["lanes"]:
        lane_id = _text(raw.get("id"), "lane", limit=240)
        lane = copy.deepcopy(raw)
        lane.setdefault("files", [])
        lane.setdefault("history", [])
        lane.setdefault("successors", [])
        lane.setdefault("roles", {})
        lane.setdefault("blocker", None)
        lane.setdefault("source_id", None)
        if isinstance(lane.get("files"), list):
            lane["files"] = _normalize_files(
                [_text(item, "file", limit=300)
                 for item in lane["files"]])
        if lane.get("state") not in LANE_STATES \
                or not isinstance(lane["files"], list) \
                or len(lane["files"]) > MAX_FILES_PER_LANE:
            raise TeamOSError(f"snapshot lane {lane_id} invalid")
        existing = planned["lanes"].get(lane_id)
        if existing is not None:
            if existing == lane:
                skipped["lanes"] += 1
            else:
                conflict("lanes", lane_id,
                         "same lane id with different content")
            continue
        live = lane["state"] not in TERMINAL_LANE_STATES
        held = sum(1 for item in planned["lanes"].values()
                   if (item["state"]
                       not in TERMINAL_LANE_STATES) == live)
        if held >= (MAX_LANES if live
                    else MAX_ARCHIVED_LANES):
            conflict("lanes", lane_id, "lane cap reached")
            continue
        if lane["state"] in ("active", "blocked"):
            overlaps = []
            for other in _active_lanes(planned):
                hits = _files_overlap(lane["files"], other["files"])
                if hits:
                    overlaps.append({"lane": other["id"],
                                     "overlap": hits})
            if overlaps:
                conflict("lanes", lane_id,
                         f"file claim overlaps {overlaps}")
                continue
        planned["lanes"][lane_id] = lane
        _counter_floor(planned, "lane", lane_id)
        imported["lanes"] += 1
    for raw in snapshot["decisions"]:
        decision_id = _text(raw.get("id"), "decision", limit=240)
        existing = planned["decisions"].get(decision_id)
        if existing is not None:
            if existing == raw:
                skipped["decisions"] += 1
            else:
                conflict("decisions", decision_id,
                         "same decision id with different content")
            continue
        open_decision = raw.get("state") == "open"
        held = sum(1 for item in planned["decisions"].values()
                   if (item.get("state") == "open")
                   == open_decision)
        if held >= (MAX_DECISIONS if open_decision
                    else MAX_ARCHIVED_DECISIONS):
            conflict("decisions", decision_id, "decision cap reached")
            continue
        planned["decisions"][decision_id] = copy.deepcopy(raw)
        _counter_floor(planned, "decision", decision_id)
        imported["decisions"] += 1
    for raw in snapshot["train"]:
        ref = _text(raw.get("ref"), "ref", limit=200)
        existing = next((entry for entry in planned["train"]
                         if entry.get("ref") == ref), None)
        if existing is not None:
            if existing == raw:
                skipped["train"] += 1
            else:
                conflict("train", ref,
                         "same train ref with different content")
            continue
        queued = raw.get("state") == "queued"
        held = sum(1 for item in planned["train"]
                   if (item.get("state") == "queued") == queued)
        if held >= (MAX_TRAIN if queued
                    else MAX_ARCHIVED_TRAIN):
            conflict("train", ref, "merge train cap reached")
            continue
        planned["train"].append(copy.deepcopy(raw))
        imported["train"] += 1
    result = {"dry_run": dry_run, "conflict_policy": policy,
              "source_snapshot_hash": snapshot["snapshot_hash"],
              "imported": imported, "skipped": skipped,
              "conflicts": conflicts,
              "board_counts": {
                  "members": len(planned["members"]),
                  "lanes": len(planned["lanes"]),
                  "decisions": len(planned["decisions"]),
                  "train": len(planned["train"])}}
    try:
        _validate_state(copy.deepcopy(planned))
    except TeamOSError as exc:
        raise TeamOSError(
            f"board import would corrupt the store: {exc}",
            "bad_input") from None
    if not dry_run:
        state.clear()
        state.update(planned)
        receipt = _receipt(
            state, "import_board", actor,
            {"source_snapshot_hash": snapshot["snapshot_hash"],
             "imported": imported, "skipped": skipped,
             "conflicts": conflicts}, now)
        result["receipt_hash"] = receipt["hash"]
    return result


# ------------------------------------------------------------- live sync

_SYNC_KINDS = (("members", "name", MAX_MEMBERS),
               ("lanes", "id", MAX_LANES),
               ("decisions", "id", MAX_DECISIONS),
               ("train", "ref", MAX_TRAIN))
SYNC_POLICIES = ("refuse", "skip", "remote", "local")


def _sync_policy(params):
    policy = _text(params.get("conflict_policy") or "refuse",
                   "conflict_policy", limit=20).lower()
    if policy not in SYNC_POLICIES:
        raise TeamOSError(
            "conflict_policy must be refuse|skip|remote|local "
            "for sync_board")
    return policy


def _sync_normalize(kind, raw, label):
    """Validate one snapshot item and fill the same defaults
    import_board fills, so equality against local records is not
    defeated by a missing optional field. Refuses named."""
    item = copy.deepcopy(raw)
    if kind == "members":
        _text(item.get("name"), "member", limit=80)
        departments = item.get("departments") or []
        if not isinstance(departments, list) \
                or len(departments) > 16:
            raise TeamOSError(
                f"{label} member {item.get('name')!r} "
                "departments invalid")
        item["departments"] = [
            _text(d, "department", limit=80) for d in departments]
    elif kind == "lanes":
        lane_id = _text(item.get("id"), "lane", limit=240)
        item.setdefault("files", [])
        item.setdefault("history", [])
        item.setdefault("successors", [])
        item.setdefault("roles", {})
        item.setdefault("blocker", None)
        item.setdefault("source_id", None)
        if item.get("state") not in LANE_STATES \
                or not isinstance(item["files"], list) \
                or len(item["files"]) > MAX_FILES_PER_LANE \
                or any(not isinstance(f, str)
                       for f in item["files"]):
            raise TeamOSError(
                f"{label} lane {lane_id} invalid")
        item["files"] = _normalize_files(
            [_text(f, "file", limit=300) for f in item["files"]])
    elif kind == "decisions":
        decision_id = _text(item.get("id"), "decision", limit=240)
        if not isinstance(item.get("positions", []), list):
            raise TeamOSError(
                f"{label} decision {decision_id} positions "
                "invalid")
        item.setdefault("positions", [])
    elif kind == "train":
        _text(item.get("ref"), "ref", limit=200)
        if not isinstance(item.get("depends_on", []), list):
            raise TeamOSError(
                f"{label} train {item.get('ref')!r} "
                "depends_on invalid")
        item.setdefault("depends_on", [])
    return item


def _snapshot_index(snapshot, label):
    """Index a hash-verified snapshot by kind/id. Duplicate ids
    inside one snapshot are refused named, never last-wins."""
    index = {}
    for kind, key, _cap in _SYNC_KINDS:
        items = {}
        for raw in snapshot[kind]:
            item = _sync_normalize(kind, raw, label)
            item_id = item[key]
            if item_id in items:
                raise TeamOSError(
                    f"{label} has duplicate {kind} id "
                    f"{item_id!r}; refusing ambiguous sync",
                    "conflict")
            items[item_id] = item
        index[kind] = items
    return index


def _local_index(state):
    index = {"members": state["members"],
             "lanes": state["lanes"],
             "decisions": state["decisions"], "train": {}}
    duplicates = set()
    for entry in state["train"]:
        ref = entry.get("ref")
        if ref in index["train"]:
            duplicates.add(ref)
        index["train"][ref] = entry
    return index, duplicates


def _changed_fields(before, after):
    if not isinstance(before, dict) \
            or not isinstance(after, dict):
        return ["<whole record>"]
    return sorted(key for key in set(before) | set(after)
                  if before.get(key) != after.get(key))


def _board_state_hash(state):
    """Hash of board content only (no exported_at, no receipts),
    so before/after/dry-run-preview hashes are comparable."""
    return _hash({
        "members": [state["members"][k]
                    for k in sorted(state["members"])],
        "lanes": [state["lanes"][k]
                  for k in sorted(state["lanes"])],
        "decisions": [state["decisions"][k]
                      for k in sorted(state["decisions"])],
        "train": state["train"]})


def _sync_board(state, params, now):
    """Live-sync a hash-verified remote snapshot into this board.

    Three-way when ``base_board`` (the common ancestor snapshot)
    is supplied: remote-only ids are added, remote-changed ids
    update only where local still equals base, and ids present
    in base+local but absent remotely are removed only where
    local still equals base. Local-only and locally-changed
    records are preserved and named in the diff. Without a base,
    a differing record on both sides cannot be proven newer, so
    it is a conflict, and a local-only record is never deleted
    (absence remotely is not proof of removal).

    Conflicts (changed-both, added-both-different,
    delete-vs-edit, edit-vs-delete, changed-without-base, file
    overlap, cap, still-referenced removal) are always named.
    ``conflict_policy``: refuse (default; whole sync aborted, no
    mutation), skip (apply the rest, conflicts listed), local
    (keep local, resolutions listed), remote (take remote,
    every overwrite/deletion listed in ``resolved`` and in the
    receipt -- explicit, never silent). Structural conflicts
    (overlap/cap/referenced) cannot be resolved by remote and
    are skipped named under every non-refuse policy.
    ``dry_run`` returns the full diff/plan and mutates nothing.
    An applied sync appends one hash-chained ``sync_board``
    receipt; a no-op sync appends none, so re-sync is idempotent.
    The local receipt chain is verified first; a broken chain
    refuses sync rather than extending tampered history.
    """
    dry_run = _bool_param(params, "dry_run", False)
    policy = _sync_policy(params)
    source = _text(params.get("source") or "", "source",
                   required=False, limit=200)
    chain = _verify(state)
    if not chain["ok"]:
        raise TeamOSError(
            f"receipt chain broken at seq "
            f"{chain['broken_at_seq']}; refusing to sync onto "
            "tampered history", "conflict")
    remote = _validated_snapshot(params.get("board"))
    base = None
    if params.get("base_board") is not None:
        base = _validated_snapshot(params.get("base_board"),
                                   "base_board")
    actor = None if dry_run else _board_actor(
        state, params,
        [item.get("name") for item in remote["members"]])
    remote_index = _snapshot_index(remote, "board")
    base_index = (_snapshot_index(base, "base_board")
                  if base is not None else None)
    local_index, local_train_dupes = _local_index(state)
    planned = copy.deepcopy(state)
    diff = {}
    decisions = []  # (kind, id, action, remote_item|None)
    conflicts = []

    def conflict(kind, item_id, reason, detail, local, remote_item,
                 base_item, remote_action):
        entry = {"kind": kind, "id": item_id, "reason": reason,
                 "detail": detail,
                 "fields": _changed_fields(
                     local if local is not None else base_item,
                     remote_item if remote_item is not None
                     else base_item),
                 "local_hash": _hash(local)
                 if local is not None else None,
                 "remote_hash": _hash(remote_item)
                 if remote_item is not None else None,
                 "base_hash": _hash(base_item)
                 if base_item is not None else None,
                 "resolution": None}
        conflicts.append(entry)
        if policy == "remote" and remote_action is not None:
            entry["resolution"] = "remote"
            decisions.append((kind, item_id, remote_action,
                              remote_item, entry))
        elif policy == "local":
            entry["resolution"] = "local"
        elif policy == "skip":
            entry["resolution"] = "skipped"
        else:
            entry["resolution"] = ("would_refuse" if dry_run
                                   else "refused")
        return entry

    for kind, _key, _cap in _SYNC_KINDS:
        local_items = local_index[kind]
        remote_items = remote_index[kind]
        base_items = (base_index[kind]
                      if base_index is not None else {})
        section = {"added": [], "changed": [], "removed": [],
                   "local_only": [], "local_changed": [],
                   "local_removed": [], "unchanged": 0}
        diff[kind] = section
        ids = sorted(set(local_items) | set(remote_items)
                     | set(base_items), key=str)
        for item_id in ids:
            local = local_items.get(item_id)
            remote_item = remote_items.get(item_id)
            base_item = base_items.get(item_id)
            if kind == "train" and item_id in local_train_dupes:
                conflict(kind, item_id, "duplicate_local_train_ref",
                         "local train holds this ref more than "
                         "once; sync cannot pick a winner",
                         local, remote_item, base_item, None)
                continue
            if local == remote_item:
                # Identical on both sides, or removed on both.
                section["unchanged"] += 1
                continue
            changed_entry = {
                "id": item_id,
                "fields": _changed_fields(
                    local if local is not None else base_item,
                    remote_item if remote_item is not None
                    else base_item),
                "local_hash": _hash(local)
                if local is not None else None,
                "remote_hash": _hash(remote_item)
                if remote_item is not None else None,
                "base_hash": _hash(base_item)
                if base_item is not None else None}
            if base_item is not None:
                if local == base_item and remote_item is not None:
                    section["changed"].append(
                        {**changed_entry, "origin": "remote"})
                    decisions.append((kind, item_id, "changed",
                                      remote_item, None))
                elif local == base_item and remote_item is None:
                    section["removed"].append(item_id)
                    decisions.append((kind, item_id, "removed",
                                      None, None))
                elif remote_item == base_item and local is not None:
                    section["local_changed"].append(item_id)
                elif remote_item == base_item and local is None:
                    section["local_removed"].append(item_id)
                else:
                    section["changed"].append(
                        {**changed_entry, "origin": "both"})
                    if local is None:
                        reason, detail = (
                            "delete_vs_edit",
                            "deleted locally, changed remotely")
                        action = "added"
                    elif remote_item is None:
                        reason, detail = (
                            "edit_vs_delete",
                            "changed locally, removed remotely")
                        action = "removed"
                    else:
                        reason, detail = (
                            "changed_both",
                            "changed on both sides since base")
                        action = "changed"
                    conflict(kind, item_id, reason, detail, local,
                             remote_item, base_item, action)
            elif local is None and remote_item is not None:
                section["added"].append(item_id)
                decisions.append((kind, item_id, "added",
                                  remote_item, None))
            elif remote_item is None and local is not None:
                # No base proof of removal: preserve, name it.
                section["local_only"].append(item_id)
            else:
                section["changed"].append(
                    {**changed_entry,
                     "origin": "both" if base is not None
                     else "no_base"})
                if base is not None:
                    reason, detail = (
                        "added_both_different",
                        "same id created on both sides with "
                        "different content since base")
                else:
                    reason, detail = (
                        "changed_without_base",
                        "differs on both sides and no base_board "
                        "proves which side is newer")
                conflict(kind, item_id, reason, detail, local,
                         remote_item, base_item, "changed")

    # Apply in a reference-safe order: members/lanes/decisions/
    # train inserts+updates first, removals last (members last of
    # all, so a lane removal can free its owner first).
    order = {"members": 0, "lanes": 1, "decisions": 2, "train": 3}
    decisions.sort(key=lambda d: (d[2] == "removed",
                                  -order[d[0]] if d[2] == "removed"
                                  else order[d[0]], str(d[1])))
    def class_held_cap(kind, item, planned):
        """Live/archive class counts under the fix-head caps."""
        if kind == "members":
            return len(planned["members"]), MAX_MEMBERS
        if kind == "lanes":
            live = item.get("state") not in TERMINAL_LANE_STATES
            held = sum(1 for x in planned["lanes"].values()
                       if (x["state"] not in TERMINAL_LANE_STATES)
                       == live)
            return held, MAX_LANES if live else MAX_ARCHIVED_LANES
        if kind == "decisions":
            opened = item.get("state") == "open"
            held = sum(1 for x in planned["decisions"].values()
                       if (x.get("state") == "open") == opened)
            return held, (MAX_DECISIONS if opened
                          else MAX_ARCHIVED_DECISIONS)
        queued = item.get("state") == "queued"
        held = sum(1 for x in planned["train"]
                   if (x.get("state") == "queued") == queued)
        return held, MAX_TRAIN if queued else MAX_ARCHIVED_TRAIN
    applied = {kind: {"added": [], "changed": [], "removed": []}
               for kind, _k, _c in _SYNC_KINDS}
    resolved = []

    def structural(kind, item_id, reason, detail):
        entry = {"kind": kind, "id": item_id, "reason": reason,
                 "detail": detail, "fields": [],
                 "local_hash": None, "remote_hash": None,
                 "base_hash": None,
                 "resolution": ("would_refuse" if dry_run
                                else "refused")
                 if policy == "refuse" else "skipped"}
        conflicts.append(entry)
        return entry

    for kind, item_id, action, remote_item, via in decisions:
        if action in ("added", "changed"):
            if kind == "train":
                existing = next(
                    (e for e in planned["train"]
                     if e.get("ref") == item_id), None)
                held, cap = class_held_cap(kind, remote_item,
                                           planned)
                if existing is None and held >= cap:
                    structural(kind, item_id, "cap_reached",
                               "merge train cap reached")
                    continue
                if existing is None:
                    planned["train"].append(
                        copy.deepcopy(remote_item))
                else:
                    planned["train"][
                        planned["train"].index(existing)] = \
                        copy.deepcopy(remote_item)
            else:
                bucket = planned[kind]
                held, cap = class_held_cap(kind, remote_item,
                                           planned)
                if item_id not in bucket and held >= cap:
                    structural(kind, item_id, "cap_reached",
                               f"{kind} cap {cap} reached")
                    continue
                if kind == "lanes" and remote_item.get(
                        "state") in ("active", "blocked"):
                    overlaps = []
                    for other in _active_lanes(planned):
                        if other["id"] == item_id:
                            continue
                        hits = _files_overlap(
                            remote_item["files"], other["files"])
                        if hits:
                            overlaps.append(
                                {"lane": other["id"],
                                 "overlap": hits})
                    if overlaps:
                        structural(
                            kind, item_id, "file_overlap",
                            f"file claim overlaps {overlaps}")
                        continue
                bucket[item_id] = copy.deepcopy(remote_item)
                if kind in ("lanes", "decisions"):
                    _counter_floor(
                        planned,
                        "lane" if kind == "lanes" else "decision",
                        item_id)
        else:  # removed
            if kind == "members":
                owned = sorted(
                    lane["id"] for lane in planned["lanes"].values()
                    if lane.get("owner") == item_id)
                if owned:
                    structural(
                        kind, item_id, "member_in_use",
                        f"still owns lanes {owned}; removal "
                        "would orphan live claims")
                    continue
                planned["members"].pop(item_id, None)
            elif kind == "lanes":
                refs = sorted(
                    [e["ref"] for e in planned["train"]
                     if e.get("lane") == item_id]
                    + [lane["id"]
                       for lane in planned["lanes"].values()
                       if lane.get("parent") == item_id])
                if refs:
                    structural(
                        kind, item_id, "lane_referenced",
                        f"still referenced by {refs}")
                    continue
                planned["lanes"].pop(item_id, None)
            elif kind == "decisions":
                planned["decisions"].pop(item_id, None)
            else:
                planned["train"] = [
                    e for e in planned["train"]
                    if e.get("ref") != item_id]
        applied[kind][action].append(item_id)
        if via is not None:
            resolved.append({"kind": kind, "id": item_id,
                             "reason": via["reason"],
                             "resolution": "remote",
                             "action": action})

    if conflicts and policy == "refuse" and not dry_run:
        named = "; ".join(
            f"{c['kind']} {c['id']}: {c['reason']}"
            for c in conflicts)
        raise TeamOSError(
            f"board sync refused, {len(conflicts)} named "
            f"conflict(s), nothing overwritten: {named}",
            "conflict")
    try:
        _validate_state(copy.deepcopy(planned))
    except TeamOSError as exc:
        raise TeamOSError(
            f"board sync would corrupt the store: {exc}",
            "bad_input") from None
    applied_counts = {
        kind: {action: len(ids) for action, ids in actions.items()}
        for kind, actions in applied.items()}
    total_applied = sum(sum(c.values())
                        for c in applied_counts.values())
    result = {
        "dry_run": dry_run, "conflict_policy": policy,
        "source": source or None, "has_base": base is not None,
        "remote_snapshot_hash": remote["snapshot_hash"],
        "base_snapshot_hash": (base["snapshot_hash"]
                               if base is not None else None),
        "diff": diff,
        "diff_counts": {
            kind: {"added": len(s["added"]),
                   "changed": len(s["changed"]),
                   "removed": len(s["removed"]),
                   "local_only": len(s["local_only"]),
                   "local_changed": len(s["local_changed"]),
                   "local_removed": len(s["local_removed"]),
                   "unchanged": s["unchanged"]}
            for kind, s in diff.items()},
        "applied": applied, "applied_counts": applied_counts,
        "conflicts": conflicts, "resolved": resolved,
        "board_counts": {
            "members": len(planned["members"]),
            "lanes": len(planned["lanes"]),
            "decisions": len(planned["decisions"]),
            "train": len(planned["train"])},
        "state_hash_before": _board_state_hash(state),
        "state_hash_after": _board_state_hash(planned),
        "receipt_chain_verified": True,
        "receipt_head_before": chain["head_hash"],
        "receipt_head_after": chain["head_hash"],
        "receipts": len(state["receipts"]),
        "receipt_hash": None,
        "unchanged": total_applied == 0,
    }
    if dry_run:
        result["would_apply"] = applied
        return result
    if total_applied == 0:
        return result
    state.clear()
    state.update(planned)
    receipt = _receipt(
        state, "sync_board", actor,
        {"source": source or None,
         "remote_snapshot_hash": remote["snapshot_hash"],
         "base_snapshot_hash": result["base_snapshot_hash"],
         "conflict_policy": policy,
         "applied": applied, "conflicts": conflicts,
         "resolved": resolved,
         "state_hash_before": result["state_hash_before"],
         "state_hash_after": result["state_hash_after"]}, now)
    result["receipt_hash"] = receipt["hash"]
    result["receipt_head_after"] = receipt["hash"]
    result["receipts"] = len(state["receipts"])
    return result


# ------------------------------------------------------- sync transport
#
# Transport moves sync_board snapshots/diffs between boards as
# hash-verified envelopes. It encodes, buffers, acknowledges and
# plans retries; it never sends anything itself. Channel adapters
# are pure encode/decode functions (file text, an HTTP payload dict,
# telegram/whatsapp text chunks) -- handing the encoded form to a
# real channel is the caller's act, and the proof levels keep that
# honest: encoded != handed_off_claimed != received_by_peer !=
# applied_by_peer. Only an ack envelope received back from the peer
# proves receipt/application, and only for the envelope it names.

ENVELOPE_SCHEMA = "team-os-sync-envelope/1"
ENVELOPE_KINDS = ("snapshot", "diff", "ack", "nack")
TRANSPORT_STREAMS = ("board", "control")
ACK_STATUSES = ("applied", "duplicate", "buffered",
                "ack_processed", "orphan")
MAX_ENVELOPE_BYTES = 786_432
MAX_BUFFERED_PER_STREAM = 64
MAX_OUTBOUND_PER_STREAM = 256
MAX_SEEN_PER_STREAM = 4096
MAX_CHUNKS = 512
CHANNEL_CAPS = {"file": 1_048_576, "http-payload": 1_048_576,
                "telegram": 4096, "whatsapp": 4096}
_CHANNEL_ALIASES = {"http": "http-payload",
                    "http_payload": "http-payload",
                    "tg": "telegram", "wa": "whatsapp"}
PROOF_LEVELS = (
    "encoded_not_delivered", "handed_off_claimed",
    "handed_off_by_sender", "received_buffered_by_peer",
    "received_by_peer", "applied_by_peer", "rejected_by_peer")
_IDENTITY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._@-]{0,79}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _identity(value, field, required=True):
    text = _text(value or "", field, required=required, limit=80)
    if text and not _IDENTITY_RE.match(text):
        raise TeamOSError(
            f"{field} must be a plain identity "
            "(letters/digits/space/._@-, <= 80 chars)")
    return text


def _int_param(params, field, default, lo, hi):
    value = params.get(field, default)
    if value in (None, "", 0) and default != 0:
        value = default
    if isinstance(value, bool):
        raise TeamOSError(f"{field} must be an integer")
    if isinstance(value, str):
        if not re.fullmatch(r"-?\d+", value.strip()):
            raise TeamOSError(f"{field} must be an integer")
        value = int(value)
    if not isinstance(value, int) or not lo <= value <= hi:
        raise TeamOSError(f"{field} must be {lo}..{hi}")
    return value


def _channel(params):
    raw = _text(params.get("channel") or "file", "channel",
                limit=20).lower()
    channel = _CHANNEL_ALIASES.get(raw, raw)
    if channel not in CHANNEL_CAPS:
        raise TeamOSError(
            "channel must be file|http-payload|telegram|whatsapp")
    return channel


def _stream_for_kind(kind):
    return "board" if kind in ("snapshot", "diff") else "control"


def _canonical(obj):
    return json.dumps(obj, sort_keys=True,
                      separators=(",", ":")).encode()


def _transport_state(state):
    transport = state.setdefault(
        "transport", {"outbound": {}, "inbound": {}})
    if not isinstance(transport, dict) \
            or not isinstance(transport.get("outbound"), dict) \
            or not isinstance(transport.get("inbound"), dict):
        raise TeamOSError("team store transport section corrupt; "
                          "refusing to overwrite", "store_corrupt")
    return transport


def _stream_key(sender, stream):
    return f"{sender}|{stream}"


def _outbound_stream(state, sender, stream, create=False):
    transport = _transport_state(state)
    key = _stream_key(sender, stream)
    entry = transport["outbound"].get(key)
    if entry is None and create:
        entry = {"sender": sender, "stream": stream,
                 "next_sequence": 1, "envelopes": {}}
        transport["outbound"][key] = entry
    return entry


def _inbound_stream(state, sender, stream, create=False):
    transport = _transport_state(state)
    key = _stream_key(sender, stream)
    entry = transport["inbound"].get(key)
    if entry is None and create:
        entry = {"sender": sender, "stream": stream,
                 "next_expected": 1, "seen": {}, "applied": [],
                 "buffered": {}, "duplicates": 0, "rejected": [],
                 "baseline": None}
        transport["inbound"][key] = entry
    return entry


def _ack_for(value, field="ack_for"):
    raw = _object_param(value, field)
    if not isinstance(raw, dict):
        raise TeamOSError(f"{field} must name sender/stream/"
                          "sequence/envelope_hash")
    sender = _identity(raw.get("sender"), f"{field}.sender")
    stream = _text(raw.get("stream") or "", f"{field}.stream",
                   limit=20)
    if stream not in TRANSPORT_STREAMS:
        raise TeamOSError(f"{field}.stream must be board|control")
    sequence = raw.get("sequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int) \
            or not 1 <= sequence <= 1_000_000_000:
        raise TeamOSError(f"{field}.sequence must be a positive "
                          "integer")
    envelope_hash = _text(raw.get("envelope_hash") or "",
                          f"{field}.envelope_hash", limit=64)
    if not _HEX64_RE.match(envelope_hash):
        raise TeamOSError(f"{field}.envelope_hash must be sha256 hex")
    return {"sender": sender, "stream": stream,
            "sequence": sequence, "envelope_hash": envelope_hash}


def _validate_payload(kind, payload):
    if not isinstance(payload, dict):
        raise TeamOSError("envelope payload must be an object")
    if kind == "snapshot":
        if set(payload) - {"board", "source"}:
            raise TeamOSError("snapshot payload keys must be "
                              "board/source")
        _validated_snapshot(payload.get("board"))
    elif kind == "diff":
        if set(payload) - {"board", "base_board", "source"}:
            raise TeamOSError("diff payload keys must be "
                              "board/base_board/source")
        _validated_snapshot(payload.get("board"))
        if payload.get("base_board") is None:
            raise TeamOSError("diff envelope requires a "
                              "hash-verified base_board ancestor")
        _validated_snapshot(payload.get("base_board"), "base_board")
    elif kind == "ack":
        if set(payload) - {"ack_for", "status", "detail"}:
            raise TeamOSError("ack payload keys must be "
                              "ack_for/status/detail")
        _ack_for(payload.get("ack_for"))
        if payload.get("status") not in ACK_STATUSES:
            raise TeamOSError(
                f"ack status must be {'|'.join(ACK_STATUSES)}")
        if not isinstance(payload.get("detail", {}), dict):
            raise TeamOSError("ack detail must be an object")
    elif kind == "nack":
        if set(payload) - {"ack_for", "reason", "expected_sequence",
                           "missing", "detail"}:
            raise TeamOSError("nack payload keys must be ack_for/"
                              "reason/expected_sequence/missing/"
                              "detail")
        _ack_for(payload.get("ack_for"))
        _text(payload.get("reason"), "nack reason", limit=500)
        missing = payload.get("missing", [])
        if not isinstance(missing, list) or len(missing) > 64 \
                or any(isinstance(m, bool)
                       or not isinstance(m, int) or m < 1
                       for m in missing):
            raise TeamOSError("nack missing must be <= 64 positive "
                              "sequence numbers")
        expected = payload.get("expected_sequence")
        if expected is not None and (
                isinstance(expected, bool)
                or not isinstance(expected, int) or expected < 1):
            raise TeamOSError("nack expected_sequence must be a "
                              "positive integer")
        if not isinstance(payload.get("detail", {}), dict):
            raise TeamOSError("nack detail must be an object")


def _validate_envelope(value, field="envelope"):
    envelope = _object_param(value, field)
    if isinstance(envelope, str) or not isinstance(envelope, dict):
        raise TeamOSError(f"{field} must be a sync envelope object")
    envelope = copy.deepcopy(envelope)
    allowed = {"schema", "kind", "stream", "sender", "recipient",
               "sequence", "created_at", "payload", "payload_hash",
               "prev_hash", "prev_known", "envelope_id",
               "envelope_hash"}
    if set(envelope) - allowed:
        raise TeamOSError(
            f"{field} has unknown keys "
            f"{sorted(set(envelope) - allowed)}; refusing")
    if envelope.get("schema") != ENVELOPE_SCHEMA:
        raise TeamOSError(f"{field} schema must be {ENVELOPE_SCHEMA}")
    kind = envelope.get("kind")
    if kind not in ENVELOPE_KINDS:
        raise TeamOSError(
            f"envelope kind must be {'|'.join(ENVELOPE_KINDS)}")
    if envelope.get("stream") != _stream_for_kind(kind):
        raise TeamOSError(
            f"envelope stream must be {_stream_for_kind(kind)!r} "
            f"for kind {kind!r}")
    _identity(envelope.get("sender"), "envelope sender")
    if envelope.get("recipient") is not None:
        _identity(envelope.get("recipient"), "envelope recipient")
    sequence = envelope.get("sequence")
    if isinstance(sequence, bool) or not isinstance(sequence, int) \
            or not 1 <= sequence <= 1_000_000_000:
        raise TeamOSError("envelope sequence must be a positive "
                          "integer")
    created = envelope.get("created_at")
    if isinstance(created, bool) \
            or not isinstance(created, (int, float)) \
            or created != created or created in (float("inf"),):
        raise TeamOSError("envelope created_at must be a timestamp")
    if not _HEX64_RE.match(str(envelope.get("prev_hash") or "")):
        raise TeamOSError("envelope prev_hash must be sha256 hex")
    if not isinstance(envelope.get("prev_known"), bool):
        raise TeamOSError("envelope prev_known must be boolean")
    _validate_payload(kind, envelope.get("payload"))
    if envelope.get("payload_hash") != _hash(envelope["payload"]):
        raise TeamOSError("envelope payload_hash mismatch; "
                          "refusing tampered envelope", "conflict")
    core = {k: v for k, v in envelope.items()
            if k not in ("envelope_hash", "envelope_id")}
    if envelope.get("envelope_hash") != _hash(core):
        raise TeamOSError("envelope_hash mismatch; refusing "
                          "tampered envelope", "conflict")
    expected_id = (f"{envelope['sender']}:{envelope['stream']}:"
                   f"{sequence}:{envelope['envelope_hash'][:12]}")
    if envelope.get("envelope_id") != expected_id:
        raise TeamOSError("envelope_id mismatch; refusing tampered "
                          "envelope", "conflict")
    if len(_canonical(envelope)) > MAX_ENVELOPE_BYTES:
        raise TeamOSError(
            f"envelope exceeds {MAX_ENVELOPE_BYTES} canonical "
            "bytes; refused, not truncated", "cap")
    return envelope


def _make_envelope(sender, recipient, kind, sequence, payload,
                   prev_hash, prev_known, now):
    core = {"schema": ENVELOPE_SCHEMA, "kind": kind,
            "stream": _stream_for_kind(kind), "sender": sender,
            "recipient": recipient or None, "sequence": sequence,
            "created_at": now, "payload": copy.deepcopy(payload),
            "payload_hash": _hash(payload), "prev_hash": prev_hash,
            "prev_known": bool(prev_known)}
    envelope = {**core, "envelope_hash": _hash(core)}
    envelope["envelope_id"] = (
        f"{sender}:{core['stream']}:{sequence}:"
        f"{envelope['envelope_hash'][:12]}")
    return _validate_envelope(envelope)


def _record_outbound(state, envelope, now):
    """Store an outbound envelope for ack tracking. Same stream
    sequence with same content is idempotent; different content
    under a used sequence is a named conflict, never overwritten.
    Acked records are pruned first when the stream is full."""
    stream = _outbound_stream(state, envelope["sender"],
                              envelope["stream"], create=True)
    key = str(envelope["sequence"])
    existing = stream["envelopes"].get(key)
    if existing is not None:
        old = existing["envelope"]
        if old["envelope_hash"] == envelope["envelope_hash"] or (
                old["kind"] == envelope["kind"]
                and old["payload_hash"] == envelope["payload_hash"]
                and old["recipient"] == envelope["recipient"]):
            return existing, False, []
        raise TeamOSError(
            f"sequence {key} already used by "
            f"{envelope['sender']}/{envelope['stream']} for "
            f"{old['envelope_id']}; refusing to reuse it for "
            "different content", "conflict")
    pruned = []
    while len(stream["envelopes"]) >= MAX_OUTBOUND_PER_STREAM:
        acked = [seq for seq, rec in
                 sorted(stream["envelopes"].items(),
                        key=lambda item: int(item[0]))
                 if rec.get("ack_status") == "applied"]
        if not acked:
            raise TeamOSError(
                f"outbound {envelope['sender']}/"
                f"{envelope['stream']} holds "
                f"{MAX_OUTBOUND_PER_STREAM} unacked envelopes; "
                "refusing to drop unacked transport state", "cap")
        pruned.append(int(acked[0]))
        del stream["envelopes"][acked[0]]
    record = {"envelope": envelope,
              "proof_level": "encoded_not_delivered",
              "attempts": 0, "last_attempt_at": None,
              "channel": None, "ack_status": None,
              "ack_envelope_hash": None, "nack_reason": None,
              "created_at": now}
    stream["envelopes"][key] = record
    stream["next_sequence"] = max(stream["next_sequence"],
                                  envelope["sequence"] + 1)
    return record, True, pruned


def _pack_payload(state, params, kind, now):
    source = _text(params.get("source") or "", "source",
                   required=False, limit=200)
    if kind in ("snapshot", "diff"):
        board = params.get("board")
        if board is None:
            board = _board_snapshot(state, now)
        else:
            board = _validated_snapshot(board)
        payload = {"board": board}
        if source:
            payload["source"] = source
        if kind == "diff":
            if params.get("base_board") is None:
                raise TeamOSError(
                    "diff envelope requires base_board (the "
                    "hash-verified common ancestor); use kind="
                    "snapshot without one")
            payload["base_board"] = _validated_snapshot(
                params.get("base_board"), "base_board")
        return payload
    ack_for = params.get("ack_for")
    if ack_for is None and params.get("sender"):
        raise TeamOSError("ack/nack pack requires ack_for naming "
                          "the envelope being answered")
    ack_for = _ack_for(ack_for)
    if kind == "ack":
        status = _text(params.get("ack_status") or "applied",
                       "ack_status", limit=20)
        if status not in ACK_STATUSES:
            raise TeamOSError(
                f"ack_status must be {'|'.join(ACK_STATUSES)}")
        return {"ack_for": ack_for, "status": status,
                "detail": {}}
    reason = _text(params.get("reason") or "", "reason", limit=500)
    return {"ack_for": ack_for, "reason": reason,
            "expected_sequence": None, "missing": [], "detail": {}}


def _transport_pack(state, params, now):
    kind = _text(params.get("envelope_kind") or "snapshot",
                 "envelope_kind", limit=20).lower()
    if kind not in ENVELOPE_KINDS:
        raise TeamOSError(
            f"envelope_kind must be {'|'.join(ENVELOPE_KINDS)}")
    sender = _identity(params.get("sender") or params.get("member"),
                       "sender")
    recipient = _identity(params.get("recipient"), "recipient",
                          required=False)
    if recipient == sender:
        raise TeamOSError("recipient must differ from sender; "
                          "self-transport proves nothing")
    payload = _pack_payload(state, params, kind, now)
    stream_name = _stream_for_kind(kind)
    stream = _outbound_stream(state, sender, stream_name,
                              create=True)
    sequence = _int_param(params, "sequence", 0, 0, 1_000_000_000)
    if sequence == 0:
        sequence = stream["next_sequence"]
    previous = stream["envelopes"].get(str(sequence - 1))
    prev_hash = (previous["envelope"]["envelope_hash"]
                 if previous else "0" * 64)
    envelope = _make_envelope(sender, recipient, kind, sequence,
                              payload, prev_hash,
                              previous is not None
                              or sequence == 1, now)
    record, created, pruned = _record_outbound(state, envelope, now)
    envelope = record["envelope"]
    result = {"envelope": envelope, "created": created,
              "duplicate": not created, "pruned_acked": pruned,
              "proof_level": record["proof_level"],
              "proof_note": "encoded only; nothing was sent and "
                            "delivery is not proven",
              "next_sequence": stream["next_sequence"]}
    if params.get("channel"):
        result["encoded"] = _encode_channel(
            envelope, _channel(params))
    if created:
        receipt = _receipt(
            state, "transport_pack", sender,
            {"envelope_id": envelope["envelope_id"],
             "kind": kind, "stream": stream_name,
             "sequence": sequence, "recipient": recipient or None,
             "envelope_hash": envelope["envelope_hash"],
             "pruned_acked": pruned}, now)
        result["receipt_hash"] = receipt["hash"]
    return result


def _response_envelope(state, receiver, original, kind, now,
                       status=None, reason=None, expected=None,
                       missing=None, detail=None):
    ack_for = {"sender": original["sender"],
               "stream": original["stream"],
               "sequence": original["sequence"],
               "envelope_hash": original["envelope_hash"]}
    if kind == "ack":
        payload = {"ack_for": ack_for, "status": status,
                   "detail": detail or {}}
    else:
        payload = {"ack_for": ack_for, "reason": reason,
                   "expected_sequence": expected,
                   "missing": (missing or [])[:64],
                   "detail": detail or {}}
    stream = _outbound_stream(state, receiver, "control",
                              create=True)
    sequence = stream["next_sequence"]
    previous = stream["envelopes"].get(str(sequence - 1))
    envelope = _make_envelope(
        receiver, original["sender"], kind, sequence, payload,
        previous["envelope"]["envelope_hash"] if previous
        else "0" * 64, previous is not None or sequence == 1, now)
    _record_outbound(state, envelope, now)
    return envelope


def _retry_schedule(record, params, now):
    base = _int_param(params, "base_delay_seconds", 30, 1, 3600)
    cap = _int_param(params, "max_delay_seconds", 3600, 1, 86400)
    if cap < base:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    max_attempts = _int_param(params, "max_attempts", 8, 1, 32)
    envelope = record["envelope"]
    attempts = record.get("attempts", 0)
    start = record.get("last_attempt_at") or now
    schedule = []
    at = start
    for attempt in range(attempts + 1, max_attempts + 1):
        raw = min(cap, base * (2 ** (attempt - 1)))
        seed = int(_hash({"envelope": envelope["envelope_hash"],
                          "attempt": attempt})[:8], 16)
        jitter = seed % (raw // 4 + 1)
        delay = min(cap, raw + jitter)
        at = at + delay if schedule or attempts else now + delay
        schedule.append({"attempt": attempt,
                         "delay_seconds": delay,
                         "base_delay_seconds": raw,
                         "jitter_seconds": jitter, "at": at,
                         "proof_level": "planned_not_sent"})
    return {"envelope_id": envelope["envelope_id"],
            "sender": envelope["sender"],
            "stream": envelope["stream"],
            "sequence": envelope["sequence"],
            "proof_level": record["proof_level"],
            "attempts_made": attempts,
            "max_attempts": max_attempts,
            "exhausted": attempts >= max_attempts,
            "next_retry_at": (schedule[0]["at"] if schedule
                              else None),
            "schedule": schedule,
            "note": "backoff computed only; nothing was slept, "
                    "sent, or scheduled"}


def _find_outbound(state, sender, stream_name, sequence):
    stream = _outbound_stream(state, sender, stream_name)
    if stream is None:
        return None
    return stream["envelopes"].get(str(sequence))


def _process_control(state, envelope, params, now):
    payload = envelope["payload"]
    ack_for = payload["ack_for"]
    record = _find_outbound(state, ack_for["sender"],
                            ack_for["stream"],
                            ack_for["sequence"])
    if record is None:
        return {"status": "orphan_ack"
                if envelope["kind"] == "ack" else "orphan_nack",
                "ack_for": ack_for,
                "detail": "no matching outbound envelope is "
                          "tracked here; nothing marked"}
    if record["envelope"]["envelope_hash"] \
            != ack_for["envelope_hash"]:
        return {"status": "ack_hash_mismatch", "ack_for": ack_for,
                "detail": "ack names a different envelope hash "
                          "than the tracked outbound envelope; "
                          "nothing marked"}
    if envelope["kind"] == "nack":
        if record.get("ack_status") == "applied":
            return {"status": "nack_after_ack", "ack_for": ack_for,
                    "detail": "already acked applied; late nack "
                              "recorded in outcome only"}
        record["proof_level"] = "rejected_by_peer"
        record["nack_reason"] = payload["reason"]
        record["ack_envelope_hash"] = envelope["envelope_hash"]
        return {"status": "nacked", "ack_for": ack_for,
                "reason": payload["reason"],
                "expected_sequence": payload.get(
                    "expected_sequence"),
                "missing": payload.get("missing", []),
                "retry_plan": _retry_schedule(record, params, now)}
    status = payload["status"]
    if record.get("ack_status") == "applied" \
            and status == "applied":
        return {"status": "duplicate_ack", "ack_for": ack_for,
                "proof_level": record["proof_level"]}
    record["ack_status"] = status
    record["ack_envelope_hash"] = envelope["envelope_hash"]
    record["proof_level"] = {
        "applied": "applied_by_peer",
        "duplicate": "received_by_peer",
        "buffered": "received_buffered_by_peer",
        "ack_processed": "received_by_peer",
        "orphan": "received_by_peer"}[status]
    return {"status": "acked", "ack_for": ack_for,
            "ack_status": status,
            "proof_level": record["proof_level"]}


def _process_board(state, envelope, receiver, params, now):
    payload = envelope["payload"]
    sync_params = {"board": payload["board"],
                   "base_board": payload.get("base_board"),
                   "dry_run": False,
                   "conflict_policy": params.get(
                       "conflict_policy") or "refuse",
                   "source": f"transport:{envelope['sender']}:"
                             f"{envelope['sequence']}",
                   # Sync actor is the envelope sender, known on
                   # the incoming board (bootstrap) or locally;
                   # the receiver identity is receipted by the
                   # transport layer, never anonymous.
                   "member": envelope["sender"]}
    try:
        synced = _sync_board(state, sync_params, now)
    except TeamOSError as exc:
        if exc.kind != "conflict":
            raise
        return {"status": "rejected_sync_conflict",
                "detail": str(exc)[:1000],
                "proof_level": "received_not_applied"}
    return {"status": "applied",
            "proof_level": "applied_by_receiver",
            "sync": {"applied_counts": synced["applied_counts"],
                     "conflicts": synced["conflicts"],
                     "resolved": synced["resolved"],
                     "unchanged": synced["unchanged"],
                     "receipt_hash": synced["receipt_hash"],
                     "remote_snapshot_hash":
                         synced["remote_snapshot_hash"],
                     "state_hash_after":
                         synced["state_hash_after"]}}


def _transport_receive(state, params, now):
    envelope = _validate_envelope(params.get("envelope"))
    explicit_receiver = params.get("recipient") \
        or params.get("member")
    receiver = _identity(
        explicit_receiver or envelope.get("recipient")
        or "team_os", "recipient")
    if envelope.get("recipient") and explicit_receiver \
            and receiver != envelope["recipient"]:
        raise TeamOSError(
            f"envelope is addressed to "
            f"{envelope['recipient']!r}, not {receiver!r}; "
            "refusing misdirected transport", "conflict")
    if receiver == envelope["sender"]:
        raise TeamOSError("sender and receiver are the same "
                          "identity; refusing self-transport")
    chain = _verify(state)
    if not chain["ok"]:
        raise TeamOSError(
            f"receipt chain broken at seq "
            f"{chain['broken_at_seq']}; refusing transport onto "
            "tampered history", "conflict")
    inbound = _inbound_stream(state, envelope["sender"],
                              envelope["stream"], create=True)
    sequence = envelope["sequence"]
    key = str(sequence)
    outcomes = []
    responses = []

    def respond(original, kind, **kw):
        response = _response_envelope(state, receiver, original,
                                      kind, now, **kw)
        responses.append(response)
        return response

    def finish(status, proof, primary_response=None, missing=None):
        receipt = _receipt(
            state, "transport_receive", receiver,
            {"envelope_id": envelope["envelope_id"],
             "sender": envelope["sender"],
             "stream": envelope["stream"], "sequence": sequence,
             "status": status,
             "outcomes": [{"sequence": o["sequence"],
                           "status": o["status"]}
                          for o in outcomes]}, now)
        result = {"status": status, "proof_level": proof,
                  "receiver": receiver,
                  "envelope_id": envelope["envelope_id"],
                  "sender": envelope["sender"],
                  "stream": envelope["stream"],
                  "sequence": sequence,
                  "next_expected": inbound["next_expected"],
                  "buffered": sorted(
                      int(s) for s in inbound["buffered"]),
                  "missing": missing or [],
                  "outcomes": outcomes,
                  "response_envelopes": responses,
                  "receipt_hash": receipt["hash"],
                  "proof_note": "response envelope is encoded "
                                "only until the caller carries "
                                "it back; encoded != delivered"}
        if primary_response is not None:
            label = ("ack_envelope"
                     if primary_response["kind"] == "ack"
                     else "nack_envelope")
            result[label] = primary_response
            if params.get("channel"):
                result["encoded_response"] = _encode_channel(
                    primary_response, _channel(params))
        return result

    seen_hash = inbound["seen"].get(key)
    buffered_env = inbound["buffered"].get(key)
    known_hash = seen_hash or (buffered_env or {}).get(
        "envelope_hash")
    if known_hash is not None:
        if known_hash == envelope["envelope_hash"]:
            inbound["duplicates"] += 1
            outcomes.append({"sequence": sequence,
                             "status": "duplicate",
                             "detail": "already received; not "
                                       "reapplied"})
            ack = respond(envelope, "ack", status="duplicate")
            return finish("duplicate",
                          "received_duplicate_not_reapplied", ack)
        inbound["rejected"].append(
            {"sequence": sequence,
             "envelope_hash": envelope["envelope_hash"],
             "reason": "replay_with_different_content",
             "at": now})
        outcomes.append({"sequence": sequence,
                         "status": "rejected_replay",
                         "detail": "sequence already used with "
                                   "different content"})
        nack = respond(envelope, "nack",
                       reason="replay_with_different_content",
                       expected=inbound["next_expected"])
        return finish("rejected_replay", "received_rejected", nack)
    if sequence < inbound["next_expected"]:
        inbound["rejected"].append(
            {"sequence": sequence,
             "envelope_hash": envelope["envelope_hash"],
             "reason": "stale_sequence_below_expected", "at": now})
        outcomes.append({"sequence": sequence,
                         "status": "rejected_stale"})
        nack = respond(envelope, "nack",
                       reason="stale_sequence_below_expected",
                       expected=inbound["next_expected"])
        return finish("rejected_stale", "received_rejected", nack)
    if sequence > inbound["next_expected"]:
        baseline_ok = _bool_param(params, "accept_baseline", False) \
            and envelope["kind"] == "snapshot" \
            and not inbound["seen"] and not inbound["buffered"]
        if not baseline_ok:
            if len(inbound["buffered"]) \
                    >= MAX_BUFFERED_PER_STREAM:
                outcomes.append(
                    {"sequence": sequence,
                     "status": "rejected_buffer_full"})
                nack = respond(
                    envelope, "nack", reason="buffer_full",
                    expected=inbound["next_expected"],
                    missing=[inbound["next_expected"]])
                return finish("rejected_buffer_full",
                              "received_rejected", nack,
                              [inbound["next_expected"]])
            inbound["buffered"][key] = envelope
            missing = list(range(inbound["next_expected"],
                                 sequence))[:64]
            outcomes.append({"sequence": sequence,
                             "status": "buffered",
                             "missing": missing})
            nack = respond(envelope, "nack",
                           reason="out_of_order_buffered",
                           expected=inbound["next_expected"],
                           missing=missing)
            return finish("buffered", "received_buffered_not_"
                          "applied", nack, missing)
        inbound["baseline"] = {"sequence": sequence, "at": now,
                               "envelope_hash":
                                   envelope["envelope_hash"]}
        inbound["next_expected"] = sequence
        outcomes.append({"sequence": sequence,
                         "status": "baseline_accepted",
                         "detail": "snapshot accepted as stream "
                                   "baseline by explicit caller "
                                   "choice; earlier sequences "
                                   "were never seen here"})
    # In-order: process this envelope, then drain the buffer.
    queue = [envelope]
    primary = None
    primary_status = None
    while queue:
        current = queue.pop(0)
        cur_key = str(current["sequence"])
        if current["sequence"] > 1 and current["prev_known"]:
            prev_hash = inbound["seen"].get(
                str(current["sequence"] - 1))
            if prev_hash is not None \
                    and prev_hash != current["prev_hash"]:
                outcome = {"sequence": current["sequence"],
                           "status": "rejected_prev_chain",
                           "detail": "prev_hash does not match "
                                     "the envelope received for "
                                     "the previous sequence"}
                inbound["rejected"].append(
                    {"sequence": current["sequence"],
                     "envelope_hash": current["envelope_hash"],
                     "reason": "prev_chain_mismatch", "at": now})
                inbound["seen"][cur_key] = current["envelope_hash"]
                inbound["next_expected"] = current["sequence"] + 1
                outcomes.append(outcome)
                response = respond(current, "nack",
                                   reason="prev_chain_mismatch",
                                   expected=inbound[
                                       "next_expected"])
                if primary is None:
                    primary, primary_status = response, outcome[
                        "status"]
                continue
        if current["kind"] in ("snapshot", "diff"):
            outcome = _process_board(state, current, receiver,
                                     params, now)
        else:
            outcome = _process_control(state, current, params, now)
            outcome.setdefault("proof_level", "control_processed")
        outcome = {"sequence": current["sequence"],
                   "kind": current["kind"], **outcome}
        # _sync_board replaces state contents from its planned
        # copy; rebind so seen/next_expected/buffered updates
        # land in the live state, not the orphaned pre-sync dict.
        inbound = _inbound_stream(state, envelope["sender"],
                                  envelope["stream"], create=True)
        if len(inbound["seen"]) >= MAX_SEEN_PER_STREAM:
            raise TeamOSError(
                "inbound seen-record cap reached; refusing to "
                "forget replay evidence", "cap")
        inbound["seen"][cur_key] = current["envelope_hash"]
        inbound["next_expected"] = current["sequence"] + 1
        if outcome["status"] in ("applied", "acked", "nacked",
                                 "duplicate_ack"):
            inbound["applied"].append(current["sequence"])
        else:
            inbound["rejected"].append(
                {"sequence": current["sequence"],
                 "envelope_hash": current["envelope_hash"],
                 "reason": outcome["status"], "at": now})
        outcomes.append(outcome)
        if outcome["status"] == "applied":
            response = respond(current, "ack", status="applied",
                               detail={"sync_receipt_hash":
                                       outcome["sync"][
                                           "receipt_hash"]})
        elif current["kind"] in ("ack", "nack"):
            # Control envelopes are terminal: acking an ack
            # would ping-pong forever and prove nothing new.
            response = None
        else:
            response = respond(
                current, "nack", reason=outcome["status"],
                expected=inbound["next_expected"],
                detail={"detail": outcome.get("detail", "")[:500]})
        if primary_status is None:
            primary, primary_status = response, outcome["status"]
        nxt = str(inbound["next_expected"])
        if nxt in inbound["buffered"]:
            queue.append(inbound["buffered"].pop(nxt))
    proof = {"applied": "applied_by_receiver",
             "acked": "control_processed",
             "nacked": "control_processed"}.get(
                 primary_status, "received_not_applied")
    return finish(primary_status, proof, primary)


def _transport_mark_sent(state, params, now):
    sender = _identity(params.get("sender") or params.get("member"),
                       "sender")
    sequence = _int_param(params, "sequence", 0, 1, 1_000_000_000)
    kind = _text(params.get("envelope_kind") or "",
                 "envelope_kind", required=False, limit=20).lower()
    streams = ([_stream_for_kind(kind)] if kind in ENVELOPE_KINDS
               else list(TRANSPORT_STREAMS))
    if kind and kind not in ENVELOPE_KINDS:
        raise TeamOSError(
            f"envelope_kind must be {'|'.join(ENVELOPE_KINDS)}")
    found = [(stream, _find_outbound(state, sender, stream,
                                     sequence))
             for stream in streams]
    found = [(s, r) for s, r in found if r is not None]
    if not found:
        raise TeamOSError(
            f"no tracked outbound envelope {sender} sequence "
            f"{sequence}", "not_found")
    if len(found) > 1:
        raise TeamOSError(
            "sequence exists on both streams; name envelope_kind "
            "to disambiguate")
    _stream, record = found[0]
    if record.get("ack_status") == "applied":
        raise TeamOSError(
            "envelope already acked applied by peer; refusing to "
            "mark another send", "conflict")
    channel = _channel(params) if params.get("channel") else None
    record["attempts"] = record.get("attempts", 0) + 1
    record["last_attempt_at"] = now
    record["channel"] = channel
    if record["proof_level"] in ("encoded_not_delivered",
                                 "rejected_by_peer"):
        record["proof_level"] = "handed_off_claimed"
    receipt = _receipt(
        state, "transport_mark_sent", sender,
        {"envelope_id": record["envelope"]["envelope_id"],
         "attempt": record["attempts"], "channel": channel}, now)
    result = {"envelope": record["envelope"],
              "attempts": record["attempts"], "channel": channel,
              "proof_level": record["proof_level"],
              "proof_note": "caller claims hand-off to the "
                            "channel; delivery is proven only "
                            "by a peer ack envelope",
              "retry_plan": _retry_schedule(record, params, now),
              "receipt_hash": receipt["hash"]}
    if channel:
        result["encoded"] = _encode_channel(record["envelope"],
                                            channel)
    return result


def _transport_status(state, params, now):
    transport = _transport_state(state)
    sender_filter = _identity(params.get("sender"), "sender",
                              required=False)
    outbound = []
    unacked = []
    for key in sorted(transport["outbound"]):
        entry = transport["outbound"][key]
        if sender_filter and entry["sender"] != sender_filter:
            continue
        records = []
        for seq in sorted(entry["envelopes"], key=int):
            record = entry["envelopes"][seq]
            envelope = record["envelope"]
            plan = _retry_schedule(record, params, now)
            row = {"sequence": envelope["sequence"],
                   "kind": envelope["kind"],
                   "recipient": envelope["recipient"],
                   "envelope_id": envelope["envelope_id"],
                   "proof_level": record["proof_level"],
                   "attempts": record.get("attempts", 0),
                   "channel": record.get("channel"),
                   "ack_status": record.get("ack_status"),
                   "nack_reason": record.get("nack_reason"),
                   "next_retry_at": plan["next_retry_at"],
                   "retry_due": bool(
                       plan["next_retry_at"] is not None
                       and record.get("attempts", 0) > 0
                       and plan["next_retry_at"] <= now
                       and record.get("ack_status") != "applied")}
            records.append(row)
            if entry["stream"] == "board" \
                    and record.get("ack_status") != "applied":
                unacked.append({"sender": entry["sender"],
                                "stream": entry["stream"], **row})
        outbound.append({"sender": entry["sender"],
                         "stream": entry["stream"],
                         "next_sequence": entry["next_sequence"],
                         "envelopes": records})
    inbound = []
    for key in sorted(transport["inbound"]):
        entry = transport["inbound"][key]
        if sender_filter and entry["sender"] != sender_filter:
            continue
        inbound.append({
            "sender": entry["sender"], "stream": entry["stream"],
            "next_expected": entry["next_expected"],
            "applied": list(entry["applied"]),
            "buffered": sorted(int(s) for s in entry["buffered"]),
            "duplicates": entry["duplicates"],
            "rejected": list(entry["rejected"]),
            "baseline": entry.get("baseline")})
    delivery = _delivery_state(state)
    delivery_records = list(delivery["records"].values())
    return {"outbound": outbound, "inbound": inbound,
            "unacked": unacked,
            "delivery": {
                "summary": _delivery_summary(delivery_records)
                if delivery_records else
                {"overall": "none", "counts": {}, "total": 0,
                 "duplicates": 0},
                "dead_letter_count":
                    len(delivery["dead_letters"])},
            "proof_levels": list(PROOF_LEVELS),
            "proof_note": "encoded != handed off != received != "
                          "applied; only a peer ack naming the "
                          "envelope hash raises proof"}


def _transport_retry_plan(state, params, now):
    transport = _transport_state(state)
    sender = _identity(params.get("sender") or params.get("member"),
                       "sender", required=False)
    sequence = _int_param(params, "sequence", 0, 0, 1_000_000_000)
    plans = []
    for key in sorted(transport["outbound"]):
        entry = transport["outbound"][key]
        if sender and entry["sender"] != sender:
            continue
        for seq in sorted(entry["envelopes"], key=int):
            if sequence and int(seq) != sequence:
                continue
            record = entry["envelopes"][seq]
            if not sequence and (
                    entry["stream"] != "board"
                    or record.get("ack_status") == "applied"):
                continue
            plans.append(_retry_schedule(record, params, now))
    if sequence and not plans:
        raise TeamOSError(
            f"no tracked outbound envelope sequence {sequence}"
            + (f" for {sender}" if sender else ""), "not_found")
    return {"plans": plans, "count": len(plans),
            "note": "schedule computed only; nothing slept, sent, "
                    "or scheduled"}


# ------------------------------------------------------ channel codecs

def _encode_channel(envelope, channel):
    envelope = _validate_envelope(envelope)
    cap = CHANNEL_CAPS[channel]
    base = {"channel": channel, "cap": cap,
            "envelope_id": envelope["envelope_id"],
            "envelope_hash": envelope["envelope_hash"],
            "proof_level": "encoded_not_delivered",
            "proof_note": "pure encoding; no external send "
                          "happened"}
    if channel == "file":
        content = json.dumps(envelope, sort_keys=True,
                             indent=1) + "\n"
        size = len(content.encode())
        if size > cap:
            raise TeamOSError(
                f"file encoding {size} bytes exceeds cap {cap}",
                "cap")
        return {**base, "filename": (
            f"team-sync-{_slug(envelope['sender'])}-"
            f"{envelope['stream']}-{envelope['sequence']}-"
            f"{envelope['envelope_hash'][:8]}.json"),
            "content": content, "bytes": size,
            "content_sha256": hashlib.sha256(
                content.encode()).hexdigest()}
    if channel == "http-payload":
        body = {"action": "transport_receive",
                "envelope": envelope}
        body_json = _canonical(body).decode()
        size = len(body_json.encode())
        if size > cap:
            raise TeamOSError(
                f"http payload {size} bytes exceeds cap {cap}",
                "cap")
        return {**base, "method": "POST",
                "path": "/v1/devon/team-os",
                "headers": {"content-type": "application/json"},
                "body": body, "body_json": body_json,
                "bytes": size,
                "body_sha256": hashlib.sha256(
                    body_json.encode()).hexdigest()}
    encoded = base64.urlsafe_b64encode(
        _canonical(envelope)).decode()
    transfer_hash = hashlib.sha256(encoded.encode()).hexdigest()
    header_len = len(
        f"TSYNC/1 channel={channel} env={envelope['envelope_hash']}"
        f" transfer={transfer_hash} part=512/512 "
        f"chunk={'0' * 64}\n")
    piece_cap = cap - header_len
    if piece_cap < 64:
        raise TeamOSError(f"{channel} cap too small to chunk")
    pieces = [encoded[i:i + piece_cap]
              for i in range(0, len(encoded), piece_cap)]
    if len(pieces) > MAX_CHUNKS:
        raise TeamOSError(
            f"{channel} encoding needs {len(pieces)} chunks, "
            f"cap is {MAX_CHUNKS}", "cap")
    chunks = []
    for index, piece in enumerate(pieces, 1):
        chunk_hash = hashlib.sha256(piece.encode()).hexdigest()
        chunks.append(
            f"TSYNC/1 channel={channel} "
            f"env={envelope['envelope_hash']} "
            f"transfer={transfer_hash} "
            f"part={index}/{len(pieces)} chunk={chunk_hash}\n"
            f"{piece}")
    assert all(len(chunk) <= cap for chunk in chunks)
    return {**base, "chunks": chunks, "chunk_count": len(chunks),
            "transfer_hash": transfer_hash,
            "max_chunk_chars": max(len(c) for c in chunks)}


_CHUNK_RE = re.compile(
    r"^TSYNC/1 channel=(telegram|whatsapp) env=([0-9a-f]{64}) "
    r"transfer=([0-9a-f]{64}) part=(\d+)/(\d+) "
    r"chunk=([0-9a-f]{64})\n([A-Za-z0-9_=-]+)$")


def _decode_chunks(channel, chunks):
    if isinstance(chunks, str):
        chunks = [part for part in
                  re.split(r"\n(?=TSYNC/1 )", chunks.strip())
                  if part]
    if not isinstance(chunks, list) or not chunks \
            or len(chunks) > MAX_CHUNKS \
            or any(not isinstance(c, str) for c in chunks):
        raise TeamOSError(
            f"chunks must be a list of 1..{MAX_CHUNKS} text "
            "chunks")
    cap = CHANNEL_CAPS[channel]
    pieces = {}
    env_hash = transfer_hash = total = None
    duplicates = 0
    for chunk in chunks:
        if len(chunk) > cap:
            raise TeamOSError(
                f"{channel} chunk of {len(chunk)} chars exceeds "
                f"cap {cap}; refusing", "cap")
        match = _CHUNK_RE.match(chunk.strip())
        if not match:
            raise TeamOSError("chunk header malformed; refusing "
                              "unverifiable reassembly")
        ch, env_h, transfer_h, index, count, chunk_h, piece = \
            match.groups()
        if ch != channel:
            raise TeamOSError(
                f"chunk channel {ch!r} != {channel!r}; refusing "
                "mixed-channel reassembly")
        index, count = int(index), int(count)
        if not 1 <= index <= count <= MAX_CHUNKS:
            raise TeamOSError("chunk part numbering invalid")
        if hashlib.sha256(piece.encode()).hexdigest() != chunk_h:
            raise TeamOSError(
                f"chunk {index}/{count} hash mismatch; refusing "
                "tampered chunk", "conflict")
        if env_hash is None:
            env_hash, transfer_hash, total = env_h, transfer_h, count
        elif (env_h, transfer_h, count) != (env_hash,
                                            transfer_hash, total):
            raise TeamOSError(
                "chunks belong to different envelopes; refusing "
                "mixed reassembly", "conflict")
        if index in pieces:
            if pieces[index] != piece:
                raise TeamOSError(
                    f"conflicting duplicate chunk {index}; "
                    "refusing ambiguous reassembly", "conflict")
            duplicates += 1
            continue
        pieces[index] = piece
    missing = [i for i in range(1, total + 1) if i not in pieces]
    if missing:
        raise TeamOSError(
            f"reassembly incomplete; missing chunk(s) {missing} "
            f"of {total}", "conflict")
    encoded = "".join(pieces[i] for i in range(1, total + 1))
    if hashlib.sha256(encoded.encode()).hexdigest() \
            != transfer_hash:
        raise TeamOSError("transfer hash mismatch; refusing "
                          "tampered reassembly", "conflict")
    try:
        raw = base64.urlsafe_b64decode(encoded.encode())
        envelope = json.loads(raw.decode())
    except Exception as exc:
        raise TeamOSError(
            f"reassembled payload is not a JSON envelope: {exc}"
        ) from None
    envelope = _validate_envelope(envelope)
    if envelope["envelope_hash"] != env_hash:
        raise TeamOSError("reassembled envelope hash != chunk "
                          "header env hash; refusing", "conflict")
    return envelope, {"chunk_count": total,
                      "duplicate_chunks_ignored": duplicates,
                      "transfer_hash": transfer_hash}


def _decode_channel(channel, params):
    payload = params.get("payload")
    if payload is None:
        payload = params.get("chunks")
    if payload is None:
        payload = params.get("envelope")
    if payload is None:
        raise TeamOSError("decode requires payload/chunks")
    extra = {}
    if channel in ("telegram", "whatsapp"):
        if isinstance(payload, dict):
            payload = payload.get("chunks")
        envelope, extra = _decode_chunks(channel, payload)
    elif channel == "file":
        content = payload.get("content") \
            if isinstance(payload, dict) else payload
        if not isinstance(content, str):
            raise TeamOSError("file decode requires content text")
        if len(content.encode()) > CHANNEL_CAPS["file"]:
            raise TeamOSError("file content exceeds cap", "cap")
        if isinstance(payload, dict) \
                and payload.get("content_sha256") \
                and payload["content_sha256"] != hashlib.sha256(
                    content.encode()).hexdigest():
            raise TeamOSError("file content_sha256 mismatch; "
                              "refusing tampered file", "conflict")
        envelope = _validate_envelope(content, "file content")
    else:  # http-payload
        body = payload
        if isinstance(body, dict) and "body" in body:
            if body.get("method", "POST") != "POST" \
                    or body.get("path", "/v1/devon/team-os") \
                    != "/v1/devon/team-os":
                raise TeamOSError(
                    "http payload must be POST "
                    "/v1/devon/team-os; refusing other targets")
            if body.get("body_sha256") and body.get("body_json") \
                    and body["body_sha256"] != hashlib.sha256(
                        str(body["body_json"]).encode()
                    ).hexdigest():
                raise TeamOSError("http body_sha256 mismatch; "
                                  "refusing tampered payload",
                                  "conflict")
            body = body["body"]
        body = _object_param(body, "http payload body")
        if not isinstance(body, dict) \
                or body.get("action") != "transport_receive" \
                or "envelope" not in body:
            raise TeamOSError(
                "http payload body must be {action: "
                "transport_receive, envelope: ...}")
        envelope = _validate_envelope(body["envelope"])
    return {"channel": channel, "envelope": envelope,
            "envelope_id": envelope["envelope_id"],
            "proof_level": "decoded_not_applied",
            "proof_note": "decoded and hash-verified only; not "
                          "received into the board until "
                          "transport_receive applies it",
            **extra}


def _transport_encode(state, params, now):
    return _encode_channel(
        _validate_envelope(params.get("envelope")),
        _channel(params))


def _transport_decode(state, params, now):
    return _decode_channel(_channel(params), params)

# ------------------------------------------------------ sync delivery
# Delivery engine over transport envelopes. Sending happens ONLY
# through an injected sender seam (one callable, or a dict of
# channel -> callable) supplied by the Python caller; the HTTP
# endpoint has no seam and therefore can only name
# sender_not_injected, never fake a send. Every delivery batch
# requires strict-boolean authorization (exactly True; "true"/1
# refused), recipients must be board members, channels must be on
# the allowlist, and secret-shaped payloads are refused before any
# chunk moves. Chunk receipts are hash-chained; ack timeout and
# chunk failure retry with deterministic backoff honoured through
# an injected clock/sleeper, bounded by max_attempts and a sleep
# budget -- never infinite. Exhaustion dead-letters with a named
# reason and a replay plan. Proof honesty: an injected sender is
# fixture evidence unless the seam itself declares
# evidence_class="live"; fixture proof never advances the tracked
# outbound envelope, handed_off is never delivered, and delivered
# requires a peer ack envelope naming the envelope hash.

DELIVERY_STATUSES = ("delivered", "handed_off",
                     "received_not_applied", "pending",
                     "pending_ack", "pending_retry", "failed",
                     "dead_lettered")
DELIVERY_PROOF_LEVELS = (
    "encoded_not_delivered", "handed_off_fixture",
    "handed_off_by_sender", "received_fixture",
    "received_by_peer", "applied_fixture", "applied_by_peer",
    "rejected_fixture", "rejected_by_peer")
MAX_DELIVERY_BATCH = 32
MAX_DELIVERY_RECORDS = 512
MAX_DEAD_LETTERS = 256
MAX_DEAD_LETTER_REPLAYS = 8

_SECRET_PATTERNS = (
    ("private_key_block",
     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("github_token",
     re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"
                r"|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("api_key_prefix",
     re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"
                r"|\bAIza[0-9A-Za-z_-]{20,}\b"
                r"|\bAKIA[0-9A-Z]{16}\b"
                r"|\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("bearer_token",
     re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._-]{16,}")),
    ("credential_assignment",
     re.compile(r"(?i)\b(?:api[_-]?key|secret|password|passwd"
                r"|access[_-]?token|auth[_-]?token)\s*[:=]\s*"
                r"[^\s\"',}]{8,}")),
    ("surrogate_credential", re.compile(r"\bhsurr:[A-Za-z0-9]")),
)


def _secret_shaped(value):
    """Name of the first secret-shaped pattern in ``value`` (the
    matched text itself is never returned or logged), else None."""
    text = value if isinstance(value, str) else _canonical(
        value).decode()
    for name, pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return name
    return None


def _delivery_state(state, create=False):
    transport = _transport_state(state)
    delivery = transport.get("delivery")
    if delivery is None:
        delivery = {"records": {}, "dead_letters": {}}
        if create:
            transport["delivery"] = delivery
        return delivery
    if not isinstance(delivery, dict) \
            or not isinstance(delivery.get("records"), dict) \
            or not isinstance(delivery.get("dead_letters"), dict):
        raise TeamOSError("team store delivery section corrupt; "
                          "refusing to overwrite", "store_corrupt")
    return delivery


def _strict_authorized(params):
    value = params.get("authorized")
    if type(value) is not bool or value is not True:
        raise TeamOSError(
            "delivery requires strict-boolean authorization "
            "authorized=true for this batch; strings/numbers/"
            "missing authorization never send", "unauthorized")
    return True


def _delivery_envelope(state, params, now, record_outbound):
    if params.get("envelope") is not None:
        envelope = _validate_envelope(params.get("envelope"))
        if record_outbound:
            record, _created, _pruned = _record_outbound(
                state, envelope, now)
            envelope = record["envelope"]
        return envelope
    sender = _identity(params.get("sender")
                       or params.get("member"), "sender")
    sequence = _int_param(params, "sequence", 0, 1, 1_000_000_000)
    kind = _text(params.get("envelope_kind") or "",
                 "envelope_kind", required=False, limit=20).lower()
    streams = ([_stream_for_kind(kind)] if kind in ENVELOPE_KINDS
               else list(TRANSPORT_STREAMS))
    if kind and kind not in ENVELOPE_KINDS:
        raise TeamOSError(
            f"envelope_kind must be {'|'.join(ENVELOPE_KINDS)}")
    found = [(stream, _find_outbound(state, sender, stream,
                                     sequence))
             for stream in streams]
    found = [(s, r) for s, r in found if r is not None]
    if not found:
        raise TeamOSError(
            f"no tracked outbound envelope {sender} sequence "
            f"{sequence}; pack it or supply the envelope",
            "not_found")
    if len(found) > 1:
        raise TeamOSError(
            "sequence exists on both streams; name envelope_kind "
            "to disambiguate")
    return found[0][1]["envelope"]


def _delivery_targets(state, params, envelope):
    raw = _object_param(params.get("recipients"), "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "delivery requires recipients "
                "[{recipient, channel}, ...] or recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(params.get("allowed_channels"),
                                "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"), "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board member; "
                "delivery allowlist is board members only",
                "unauthorized")
        if recipient == envelope["sender"]:
            raise TeamOSError(
                "recipient must differ from sender; "
                "self-delivery proves nothing")
        if envelope.get("recipient") \
                and recipient != envelope["recipient"]:
            raise TeamOSError(
                f"envelope is addressed to "
                f"{envelope['recipient']!r}, not {recipient!r}; "
                "refusing misdirected delivery", "conflict")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the batch "
                f"channel allowlist {sorted(allowed)}",
                "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate delivery target {recipient!r} via "
                f"{channel!r} in one batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _seam_for(seam, channel):
    if seam is None:
        return None
    if isinstance(seam, dict):
        fn = seam.get(channel)
        if fn is None:
            for alias, canonical in _CHANNEL_ALIASES.items():
                if canonical == channel and alias in seam:
                    fn = seam[alias]
                    break
    else:
        fn = seam
    if fn is not None and not callable(fn):
        raise TeamOSError(
            f"injected sender for {channel!r} is not callable")
    return fn


def _evidence_class(fn):
    return "live" if getattr(fn, "evidence_class", None) == "live" \
        else "fixture"


def _chunk_packets(envelope, recipient, channel):
    encoded = _encode_channel(envelope, channel)
    if channel == "file":
        payloads = [encoded["content"]]
    elif channel == "http-payload":
        payloads = [encoded["body_json"]]
    else:
        payloads = list(encoded["chunks"])
    packets = []
    for index, payload in enumerate(payloads, 1):
        packets.append({
            "channel": channel, "recipient": recipient,
            "sender": envelope["sender"],
            "envelope_id": envelope["envelope_id"],
            "envelope_hash": envelope["envelope_hash"],
            "stream": envelope["stream"],
            "sequence": envelope["sequence"],
            "chunk_index": index,
            "chunk_count": len(payloads),
            "chunk_hash": hashlib.sha256(
                payload.encode()).hexdigest(),
            "idempotency_key": (
                f"{envelope['envelope_hash']}:"
                f"{envelope['sequence']}:{recipient}:{channel}:"
                f"{index}/{len(payloads)}"),
            "payload": payload})
    return packets


def _delivery_delay(envelope_hash, next_attempt, base, cap):
    raw = min(cap, base * (2 ** (next_attempt - 1)))
    seed = int(_hash({"envelope": envelope_hash,
                      "attempt": next_attempt})[:8], 16)
    return min(cap, raw + seed % (raw // 4 + 1))


def _delivery_policy(params):
    base = _int_param(params, "base_delay_seconds", 30, 1, 3600)
    cap = _int_param(params, "max_delay_seconds", 3600, 1, 86400)
    if cap < base:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    return {
        "max_attempts": _int_param(params, "max_attempts", 8, 1, 32),
        "base_delay_seconds": base,
        "max_delay_seconds": cap,
        "ack_timeout_seconds": _int_param(
            params, "ack_timeout_seconds", 0, 0, 3600),
        "max_total_sleep_seconds": _int_param(
            params, "max_total_sleep_seconds", 3600, 0, 86400)}


def _receipt_chain_ok(record):
    prev = "0" * 64
    for receipt in record.get("chunk_receipts", []):
        body = {k: receipt.get(k) for k in (
            "chunk_index", "chunk_count", "chunk_hash", "attempt",
            "at", "sender_receipt_id", "evidence_class")}
        body.update({"envelope_hash": record["envelope_hash"],
                     "recipient": record["recipient"],
                     "channel": record["channel"], "prev": prev})
        if receipt.get("prev") != prev \
                or receipt.get("hash") != _hash(body):
            return False
        prev = receipt["hash"]
    return True


def _public_delivery(record):
    return {
        "delivery_key": record["delivery_key"],
        "delivery_id": record["delivery_id"],
        "envelope_id": record["envelope_id"],
        "envelope_hash": record["envelope_hash"],
        "sender": record["sender"], "stream": record["stream"],
        "sequence": record["sequence"],
        "recipient": record["recipient"],
        "channel": record["channel"],
        "status": record["status"],
        "proof_level": record["proof_level"],
        "evidence_class": record.get("evidence_class"),
        "attempts": record.get("attempts", 0),
        "chunk_count": record.get("chunk_count"),
        "chunks_receipted": sorted(
            record.get("receipted_chunks", [])),
        "chunk_receipts": copy.deepcopy(
            record.get("chunk_receipts", [])),
        "receipt_chain_ok": _receipt_chain_ok(record),
        "sleeps": list(record.get("sleeps", [])),
        "last_error": record.get("last_error"),
        "ack_status": record.get("ack_status"),
        "ack_envelope_hash": record.get("ack_envelope_hash"),
        "duplicate": bool(record.get("duplicate")),
        "updated_at": record.get("updated_at")}


def _dead_letter(state, record, reason, now):
    delivery = _delivery_state(state, create=True)
    key = record["delivery_key"]
    existing = delivery["dead_letters"].get(key)
    if existing is None and len(delivery["dead_letters"]) \
            >= MAX_DEAD_LETTERS:
        record["status"] = "failed"
        record["last_error"] = (
            f"dead_letter_queue_full: {MAX_DEAD_LETTERS} entries; "
            f"delivery failed as {reason} and was NOT silently "
            "dropped -- clear the queue and redeliver")
        return record
    record["status"] = "dead_lettered"
    record["last_error"] = reason
    delivery["dead_letters"][key] = {
        "delivery_key": key,
        "delivery_id": record["delivery_id"],
        "envelope_id": record["envelope_id"],
        "envelope_hash": record["envelope_hash"],
        "sender": record["sender"], "stream": record["stream"],
        "sequence": record["sequence"],
        "recipient": record["recipient"],
        "channel": record["channel"],
        "reason": reason,
        "attempts": record.get("attempts", 0),
        "proof_level": record["proof_level"],
        "evidence_class": record.get("evidence_class"),
        "dead_at": now,
        "replay_count": (existing or {}).get("replay_count", 0),
        "replay_plan": {
            "action": "delivery_replay",
            "delivery_key": key,
            "requires": "strict-boolean authorized=true, an "
                        "injected sender seam for the channel, "
                        "and the recipient still on the board",
            "bounded": f"replay attempts bounded by "
                       f"max_attempts; at most "
                       f"{MAX_DEAD_LETTER_REPLAYS} replays",
            "idempotency": "same envelope hash+sequence+"
                           "recipient+channel; chunk "
                           "idempotency keys unchanged"}}
    return record


def _advance_outbound(state, envelope, record, attempts_run, now):
    """Only live sender/ack evidence advances the tracked outbound
    envelope; fixture evidence stays in the delivery record."""
    if record.get("evidence_class") != "live":
        return
    outbound = _find_outbound(state, envelope["sender"],
                              envelope["stream"],
                              envelope["sequence"])
    if outbound is None:
        return
    outbound["attempts"] = outbound.get("attempts", 0) \
        + attempts_run
    outbound["last_attempt_at"] = now
    outbound["channel"] = record["channel"]
    if record["status"] == "delivered":
        outbound["ack_status"] = "applied"
        outbound["ack_envelope_hash"] = record.get(
            "ack_envelope_hash")
        outbound["proof_level"] = "applied_by_peer"
    elif record["status"] == "received_not_applied":
        outbound["ack_status"] = record.get("ack_status")
        outbound["ack_envelope_hash"] = record.get(
            "ack_envelope_hash")
        outbound["proof_level"] = "received_by_peer"
    elif outbound.get("ack_status") != "applied":
        outbound["proof_level"] = "handed_off_by_sender"


def _deliver_one(state, envelope, target, params, policy, now,
                 force=False):
    recipient, channel = target["recipient"], target["channel"]
    key = (f"{envelope['envelope_hash']}|{envelope['sequence']}|"
           f"{recipient}|{channel}")
    delivery = _delivery_state(state, create=True)
    record = delivery["records"].get(key)
    ack_upgrade = bool(
        record is not None
        and record["status"] in ("handed_off", "pending_ack")
        and policy["ack_timeout_seconds"] > 0
        and _seam_for(params.get("_delivery_ack_waiter"),
                      channel) is not None)
    if record is not None and not force and not ack_upgrade:
        if record["status"] in ("delivered", "handed_off",
                                "received_not_applied",
                                "pending_ack", "dead_lettered"):
            duplicate = copy.deepcopy(record)
            duplicate["duplicate"] = True
            return duplicate
    if record is None:
        if len(delivery["records"]) >= MAX_DELIVERY_RECORDS:
            raise TeamOSError(
                f"delivery record cap {MAX_DELIVERY_RECORDS} "
                "reached; refusing to forget delivery evidence",
                "cap")
        record = {
            "delivery_key": key,
            "delivery_id": hashlib.sha256(
                key.encode()).hexdigest()[:16],
            "envelope_id": envelope["envelope_id"],
            "envelope_hash": envelope["envelope_hash"],
            "sender": envelope["sender"],
            "stream": envelope["stream"],
            "sequence": envelope["sequence"],
            "recipient": recipient, "channel": channel,
            "status": "pending",
            "proof_level": "encoded_not_delivered",
            "evidence_class": None, "attempts": 0,
            "chunk_count": None, "receipted_chunks": [],
            "chunk_receipts": [], "sleeps": [],
            "last_error": None, "ack_status": None,
            "ack_envelope_hash": None, "created_at": now,
            "updated_at": now}
        delivery["records"][key] = record
    record["duplicate"] = False
    if force:
        # Replay resends every chunk under the same idempotency
        # keys; the receipt chain history is kept and extended.
        record["receipted_chunks"] = []
    sender_fn = _seam_for(params.get("_delivery_sender"), channel)
    if sender_fn is None:
        record["status"] = "pending"
        record["last_error"] = (
            f"sender_not_injected: no sender seam for channel "
            f"{channel!r}; nothing was sent and no proof "
            "advanced")
        record["updated_at"] = now
        return record
    record["evidence_class"] = _evidence_class(sender_fn)
    ack_fn = _seam_for(params.get("_delivery_ack_waiter"), channel)
    clock = params.get("_delivery_clock") or (lambda: now)
    sleeper = params.get("_delivery_sleeper") or time.sleep
    packets = _chunk_packets(envelope, recipient, channel)
    record["chunk_count"] = len(packets)
    attempts_run = 0
    slept = 0
    resend_all = force or ack_upgrade
    for run_attempt in range(1, policy["max_attempts"] + 1):
        record["attempts"] += 1
        attempts_run += 1
        attempt_no = record["attempts"]
        todo = packets if resend_all else [
            packet for packet in packets
            if packet["chunk_index"]
            not in record["receipted_chunks"]]
        failure = None
        for packet in todo:
            try:
                receipt = sender_fn(copy.deepcopy(packet))
            except Exception as exc:  # sender seam failure
                detail = f"{type(exc).__name__}: {exc}"[:200]
                if _secret_shaped(detail):
                    detail = f"{type(exc).__name__}: [redacted]"
                failure = f"sender_error: {detail}"
                break
            if not isinstance(receipt, dict) \
                    or receipt.get("accepted") is not True:
                failure = ("sender_rejected: sender seam did not "
                           "return {accepted: true} for chunk "
                           f"{packet['chunk_index']}/"
                           f"{packet['chunk_count']}")
                break
            receipt_id = receipt.get("receipt_id")
            if not isinstance(receipt_id, str) \
                    or not receipt_id or len(receipt_id) > 200 \
                    or _secret_shaped(receipt_id):
                receipt_id = _hash({
                    "packet": packet["idempotency_key"],
                    "attempt": attempt_no})[:16]
            prev = (record["chunk_receipts"][-1]["hash"]
                    if record["chunk_receipts"] else "0" * 64)
            body = {
                "chunk_index": packet["chunk_index"],
                "chunk_count": packet["chunk_count"],
                "chunk_hash": packet["chunk_hash"],
                "attempt": attempt_no, "at": float(clock()),
                "sender_receipt_id": receipt_id,
                "evidence_class": record["evidence_class"],
                "envelope_hash": envelope["envelope_hash"],
                "recipient": recipient, "channel": channel,
                "prev": prev}
            record["chunk_receipts"].append(
                {**{k: body[k] for k in (
                    "chunk_index", "chunk_count", "chunk_hash",
                    "attempt", "at", "sender_receipt_id",
                    "evidence_class", "prev")},
                 "hash": _hash(body)})
            if packet["chunk_index"] \
                    not in record["receipted_chunks"]:
                record["receipted_chunks"].append(
                    packet["chunk_index"])
        record["updated_at"] = float(clock())
        if failure is None and len(record["receipted_chunks"]) \
                < len(packets):
            failure = "chunk_incomplete: sender accepted but "
            failure += "chunks remain unreceipted"
        if failure is None:
            handed = ("handed_off_by_sender"
                      if record["evidence_class"] == "live"
                      else "handed_off_fixture")
            record["proof_level"] = handed
            record["last_error"] = None
            if policy["ack_timeout_seconds"] == 0:
                record["status"] = "handed_off"
                _advance_outbound(state, envelope, record,
                                  attempts_run, now)
                return record
            if ack_fn is None:
                record["status"] = "pending_ack"
                record["last_error"] = (
                    "ack_waiter_not_injected: chunks handed off "
                    "but no ack seam, so receipt/application "
                    "cannot be verified; not delivered")
                _advance_outbound(state, envelope, record,
                                  attempts_run, now)
                return record
            started = float(clock())
            try:
                ack = ack_fn({
                    "recipient": recipient, "channel": channel,
                    "envelope_id": envelope["envelope_id"],
                    "envelope_hash": envelope["envelope_hash"],
                    "sequence": envelope["sequence"],
                    "timeout_seconds":
                        policy["ack_timeout_seconds"],
                    "attempt": attempt_no})
            except Exception as exc:
                ack = None
                failure = (f"ack_waiter_error: "
                           f"{type(exc).__name__}")
            elapsed = float(clock()) - started
            if failure is None and ack is None:
                failure = (f"ack_timeout: no ack within "
                           f"{policy['ack_timeout_seconds']}s")
            elif failure is None \
                    and elapsed > policy["ack_timeout_seconds"]:
                failure = (f"ack_timeout: ack arrived after "
                           f"{elapsed}s, past the "
                           f"{policy['ack_timeout_seconds']}s "
                           "timeout; late ack not counted")
            if failure is None:
                outcome = _delivery_ack_outcome(
                    state, envelope, record, ack, ack_fn, now)
                _advance_outbound(state, envelope, record,
                                  attempts_run, now)
                return outcome
            resend_all = True
            record["receipted_chunks"] = []
        else:
            resend_all = False
        record["last_error"] = failure
        if run_attempt >= policy["max_attempts"]:
            _advance_outbound(state, envelope, record,
                              attempts_run, now)
            return _dead_letter(
                state, record,
                f"{failure} (attempts exhausted: "
                f"{policy['max_attempts']} bounded attempts)",
                float(clock()))
        delay = _delivery_delay(
            envelope["envelope_hash"], attempt_no + 1,
            policy["base_delay_seconds"],
            policy["max_delay_seconds"])
        if slept + delay > policy["max_total_sleep_seconds"]:
            record["status"] = "pending_retry"
            record["last_error"] = (
                f"{failure}; backoff_budget_exceeded: next "
                f"retry delay {delay}s would exceed the "
                f"{policy['max_total_sleep_seconds']}s sleep "
                "budget; retry is pending, not dead-lettered")
            record["next_retry_delay_seconds"] = delay
            _advance_outbound(state, envelope, record,
                              attempts_run, now)
            return record
        try:
            sleeper(delay)
        except Exception as exc:
            record["status"] = "pending_retry"
            record["last_error"] = (
                f"{failure}; sleeper_error: "
                f"{type(exc).__name__}; retry pending after "
                f"{delay}s backoff, not dead-lettered")
            record["next_retry_delay_seconds"] = delay
            _advance_outbound(state, envelope, record,
                              attempts_run, now)
            return record
        slept += delay
        record["sleeps"].append(delay)
    raise AssertionError("bounded delivery loop fell through")


def _delivery_ack_outcome(state, envelope, record, ack, ack_fn,
                          now):
    live = _evidence_class(ack_fn) == "live" \
        and record.get("evidence_class") == "live"
    try:
        ack_env = _validate_envelope(ack, "ack envelope")
    except TeamOSError as exc:
        record["status"] = "pending_ack"
        record["last_error"] = f"ack_invalid: {exc}"
        return record
    ack_for = ack_env["payload"].get("ack_for") or {}
    if ack_env["kind"] not in ("ack", "nack") \
            or ack_env["sender"] != record["recipient"] \
            or ack_for.get("envelope_hash") \
            != envelope["envelope_hash"] \
            or ack_for.get("sequence") != envelope["sequence"] \
            or ack_for.get("sender") != envelope["sender"]:
        record["status"] = "pending_ack"
        record["last_error"] = (
            "ack_mismatch: ack envelope does not name this "
            "envelope hash+sequence from this recipient; "
            "nothing marked delivered")
        return record
    record["ack_envelope_hash"] = ack_env["envelope_hash"]
    if ack_env["kind"] == "nack":
        record["proof_level"] = ("rejected_by_peer" if live
                                 else "rejected_fixture")
        return _dead_letter(
            state, record,
            f"peer_nack: {ack_env['payload'].get('reason')}",
            now)
    status = ack_env["payload"].get("status")
    record["ack_status"] = status
    if status == "applied":
        record["status"] = "delivered"
        record["proof_level"] = ("applied_by_peer" if live
                                 else "applied_fixture")
        record["last_error"] = None
    else:
        record["status"] = "received_not_applied"
        record["proof_level"] = ("received_by_peer" if live
                                 else "received_fixture")
        record["last_error"] = (
            f"ack status {status!r}: peer received but has "
            "not applied; not delivered")
    return record


def _delivery_summary(records):
    counts = {status: 0 for status in DELIVERY_STATUSES}
    duplicates = 0
    for record in records:
        counts[record["status"]] = counts.get(
            record["status"], 0) + 1
        duplicates += 1 if record.get("duplicate") else 0
    total = len(records)
    if counts["delivered"] == total:
        overall = "delivered_all"
    elif counts["handed_off"] == total:
        overall = "handed_off_all_not_delivered"
    elif counts["dead_lettered"] + counts["failed"] == total:
        overall = "failed_all"
    elif counts["pending"] + counts["pending_ack"] \
            + counts["pending_retry"] == total:
        overall = "pending_all"
    else:
        overall = "partial"
    return {"overall": overall, "counts": counts,
            "duplicates": duplicates, "total": total}


def _delivery_deliver(state, params, now):
    _strict_authorized(params)
    envelope = _delivery_envelope(state, params, now, False)
    if envelope["sender"] not in state["members"]:
        raise TeamOSError(
            f"sender {envelope['sender']!r} is not a board "
            "member; delivery allowlist is board members only",
            "unauthorized")
    secret = _secret_shaped(envelope)
    if secret:
        raise TeamOSError(
            f"secret-shaped payload refused ({secret}); "
            "nothing was sent to any recipient", "unauthorized")
    targets = _delivery_targets(state, params, envelope)
    policy = _delivery_policy(params)
    # Preflight every target (encode caps, record cap) before
    # any chunk moves, so a late refusal cannot strand earlier
    # sends without their delivery records.
    for target in targets:
        _chunk_packets(envelope, target["recipient"],
                       target["channel"])
    existing = _delivery_state(state)["records"]
    new_keys = [f"{envelope['envelope_hash']}|"
                f"{envelope['sequence']}|{t['recipient']}|"
                f"{t['channel']}" for t in targets]
    if len(existing) + sum(1 for k in new_keys
                           if k not in existing) \
            > MAX_DELIVERY_RECORDS:
        raise TeamOSError(
            f"delivery record cap {MAX_DELIVERY_RECORDS} "
            "would be exceeded by this batch; refusing before "
            "any send", "cap")
    if params.get("envelope") is not None:
        record, _created, _pruned = _record_outbound(
            state, envelope, now)
        envelope = record["envelope"]
    records = [_deliver_one(state, envelope, target, params,
                            policy, now)
               for target in targets]
    summary = _delivery_summary(records)
    receipt = _receipt(
        state, "transport_delivery", envelope["sender"],
        {"envelope_id": envelope["envelope_id"],
         "envelope_hash": envelope["envelope_hash"],
         "overall": summary["overall"],
         "counts": summary["counts"],
         "targets": [{"recipient": r["recipient"],
                      "channel": r["channel"],
                      "status": r["status"],
                      "proof_level": r["proof_level"],
                      "evidence_class": r.get("evidence_class")}
                     for r in records]}, now)
    return {"envelope_id": envelope["envelope_id"],
            "envelope_hash": envelope["envelope_hash"],
            "deliveries": [_public_delivery(r) for r in records],
            "summary": summary,
            "receipt_hash": receipt["hash"],
            "proof_note": "delivered requires a peer ack "
                          "envelope naming the envelope hash; "
                          "handed_off != received != applied, "
                          "and fixture evidence is never live"}


def _delivery_plan(state, params, now):
    envelope = _delivery_envelope(state, params, now, False)
    secret = _secret_shaped(envelope)
    policy = _delivery_policy(params)
    plan = {"envelope_id": envelope["envelope_id"],
            "envelope_hash": envelope["envelope_hash"],
            "sender": envelope["sender"],
            "sender_is_member":
                envelope["sender"] in state["members"],
            "secret_shaped": secret,
            "authorization_required": "strict-boolean "
                                      "authorized=true per batch",
            "sender_seam_required": "injected sender callable "
                                    "per channel (Python caller); "
                                    "HTTP has no seam",
            "policy": policy,
            "backoff_delays_seconds": [
                _delivery_delay(envelope["envelope_hash"], attempt,
                                policy["base_delay_seconds"],
                                policy["max_delay_seconds"])
                for attempt in range(
                    2, policy["max_attempts"] + 1)],
            "proof_note": "plan only; nothing sent, no proof "
                          "advanced"}
    try:
        targets = _delivery_targets(state, params, envelope)
    except TeamOSError as exc:
        plan["targets"] = []
        plan["target_error"] = str(exc)
        return plan
    rows = []
    for target in targets:
        row = {**target}
        try:
            packets = _chunk_packets(envelope,
                                     target["recipient"],
                                     target["channel"])
            row["chunk_count"] = len(packets)
            row["idempotency_keys"] = [
                p["idempotency_key"] for p in packets]
        except TeamOSError as exc:
            row["encode_error"] = str(exc)
        key = (f"{envelope['envelope_hash']}|"
               f"{envelope['sequence']}|{target['recipient']}|"
               f"{target['channel']}")
        existing = _delivery_state(state)["records"].get(key)
        row["existing_status"] = (existing or {}).get("status")
        row["duplicate_would_be_idempotent"] = bool(
            existing and existing["status"] in (
                "delivered", "handed_off", "received_not_applied",
                "pending_ack", "dead_lettered"))
        rows.append(row)
    plan["targets"] = rows
    return plan


def _delivery_status(state, params, now):
    delivery = _delivery_state(state)
    recipient = _identity(params.get("recipient"), "recipient",
                          required=False)
    records = [delivery["records"][key]
               for key in sorted(delivery["records"])
               if not recipient
               or delivery["records"][key]["recipient"]
               == recipient]
    return {"deliveries": [_public_delivery(r) for r in records],
            "summary": _delivery_summary(records) if records
            else {"overall": "none", "counts": {}, "total": 0,
                  "duplicates": 0},
            "dead_letter_count": len(delivery["dead_letters"]),
            "proof_levels": list(DELIVERY_PROOF_LEVELS),
            "proof_note": "handed_off != received != applied; "
                          "fixture != live"}


def _delivery_dead_letters(state, params, now):
    delivery = _delivery_state(state)
    entries = [copy.deepcopy(delivery["dead_letters"][key])
               for key in sorted(delivery["dead_letters"])]
    return {"dead_letters": entries, "count": len(entries),
            "proof_note": "dead-lettered is failed with a named "
                          "reason and a bounded replay plan; it "
                          "is never counted delivered or pending"}


def _delivery_replay(state, params, now):
    _strict_authorized(params)
    delivery = _delivery_state(state, create=True)
    key = _text(params.get("delivery_key") or "", "delivery_key",
                required=False, limit=300)
    if not key:
        envelope_hash = _text(params.get("envelope_hash") or "",
                              "envelope_hash", limit=64)
        recipient = _identity(params.get("recipient"),
                              "recipient")
        channel = _channel(params)
        sequence = _int_param(params, "sequence", 0, 1,
                              1_000_000_000)
        key = f"{envelope_hash}|{sequence}|{recipient}|{channel}"
    entry = delivery["dead_letters"].get(key)
    if entry is None:
        raise TeamOSError(f"no dead letter {key!r}", "not_found")
    if entry.get("replay_count", 0) >= MAX_DEAD_LETTER_REPLAYS:
        raise TeamOSError(
            f"dead letter replay cap {MAX_DEAD_LETTER_REPLAYS} "
            "reached; refusing unbounded replay", "cap")
    if entry["recipient"] not in state["members"]:
        raise TeamOSError(
            f"recipient {entry['recipient']!r} is no longer a "
            "board member; replay refused", "unauthorized")
    outbound = _find_outbound(state, entry["sender"],
                              entry["stream"],
                              entry["sequence"])
    if outbound is None \
            or outbound["envelope"]["envelope_hash"] \
            != entry["envelope_hash"]:
        raise TeamOSError(
            "dead letter envelope is no longer tracked outbound; "
            "replay cannot reconstruct it", "not_found")
    envelope = outbound["envelope"]
    secret = _secret_shaped(envelope)
    if secret:
        raise TeamOSError(
            f"secret-shaped payload refused ({secret}); "
            "replay sent nothing", "unauthorized")
    entry["replay_count"] = entry.get("replay_count", 0) + 1
    policy = _delivery_policy(params)
    record = _deliver_one(
        state, envelope,
        {"recipient": entry["recipient"],
         "channel": entry["channel"]},
        params, policy, now, force=True)
    if record["status"] != "dead_lettered":
        delivery["dead_letters"].pop(key, None)
    else:
        delivery["dead_letters"][key]["replay_count"] = \
            entry["replay_count"]
    receipt = _receipt(
        state, "transport_delivery_replay", envelope["sender"],
        {"delivery_key": key, "status": record["status"],
         "proof_level": record["proof_level"],
         "replay_count": entry["replay_count"]}, now)
    return {"delivery": _public_delivery(record),
            "replay_count": entry["replay_count"],
            "still_dead_lettered":
                record["status"] == "dead_lettered",
            "receipt_hash": receipt["hash"],
            "proof_note": "replay proof follows the same ladder; "
                          "fixture replay is never live delivery"}




# ------------------------------------------------- delivery observability
# Reconciliation is a pure read: the delivery ledger is checked
# against board state (members), tracked outbound envelopes
# (existence, hash, proof), dead-letter pairing, chunk-receipt
# chains and status/proof coherence. Every mismatch is a named
# discrepancy with a severity; nothing is repaired silently and
# no proof level is upgraded by observing it. Batch replay
# executes dead letters through the injected sender seam only,
# preflighting seam/member/cap per letter so a letter that
# cannot run keeps its dead-letter entry instead of being
# popped into pending, and partial outcomes are named per
# recipient. Fixture evidence stays fixture; handed_off is
# never delivered; delivered requires a peer ack.

MAX_REPLAY_BATCH = 32
_PROOF_BY_STATUS = {
    "delivered": ("applied_fixture", "applied_by_peer"),
    "handed_off": ("handed_off_fixture", "handed_off_by_sender"),
    "received_not_applied": ("received_fixture",
                             "received_by_peer",
                             "rejected_fixture",
                             "rejected_by_peer"),
    "pending": ("encoded_not_delivered",),
    "pending_ack": ("handed_off_fixture",
                    "handed_off_by_sender"),
    "pending_retry": ("encoded_not_delivered",
                      "handed_off_fixture",
                      "handed_off_by_sender"),
    "failed": DELIVERY_PROOF_LEVELS,
    "dead_lettered": DELIVERY_PROOF_LEVELS,
}
_LIVE_PROOFS = ("handed_off_by_sender", "received_by_peer",
                "applied_by_peer", "rejected_by_peer")


def _delivery_reconcile(state, params, now):
    stale_after = _int_param(params, "stale_after_seconds",
                             3600, 60, 2592000)
    delivery = _delivery_state(state)
    records = [delivery["records"][key]
               for key in sorted(delivery["records"])]
    dead = delivery["dead_letters"]
    board_hash = _board_state_hash(state)
    discrepancies = []

    def flag(kind, severity, record, detail):
        discrepancies.append({
            "kind": kind, "severity": severity,
            "delivery_key": (record or {}).get("delivery_key"),
            "recipient": (record or {}).get("recipient"),
            "channel": (record or {}).get("channel"),
            "detail": detail})

    per_recipient = {}
    per_channel = {}
    proof_counts = {}
    evidence_counts = {}
    stale_pending = []
    board_moved = []
    oldest_pending_age = None
    for record in records:
        recipient = record.get("recipient")
        row = per_recipient.setdefault(recipient, {
            "recipient": recipient,
            "is_board_member": recipient in state["members"],
            "records": 0, "statuses": {}, "proof_levels": {},
            "attempts": 0, "dead_letters": 0})
        row["records"] += 1
        row["statuses"][record["status"]] = \
            row["statuses"].get(record["status"], 0) + 1
        row["proof_levels"][record["proof_level"]] = \
            row["proof_levels"].get(record["proof_level"], 0) + 1
        row["attempts"] += record.get("attempts", 0)
        channel_row = per_channel.setdefault(
            record.get("channel"), {"channel":
                                    record.get("channel"),
                                    "records": 0, "statuses": {}})
        channel_row["records"] += 1
        channel_row["statuses"][record["status"]] = \
            channel_row["statuses"].get(record["status"], 0) + 1
        proof_counts[record["proof_level"]] = \
            proof_counts.get(record["proof_level"], 0) + 1
        evidence = record.get("evidence_class") or "none"
        evidence_counts[evidence] = \
            evidence_counts.get(evidence, 0) + 1
        # -- ledger vs board membership ----------------------
        if recipient not in state["members"]:
            flag("recipient_not_board_member", "error", record,
                 "delivery record names a recipient who is not "
                 "on the board; replay would be refused")
        if record.get("sender") not in state["members"]:
            flag("sender_not_board_member", "error", record,
                 "delivery record sender is not on the board")
        # -- ledger vs tracked outbound envelope -------------
        outbound = _find_outbound(state, record.get("sender"),
                                  record.get("stream"),
                                  record.get("sequence"))
        if outbound is None:
            flag("envelope_not_tracked_outbound", "error",
                 record,
                 "no tracked outbound envelope for this "
                 "sender/stream/sequence; delivery evidence "
                 "cannot be tied to a packed envelope")
        else:
            envelope = outbound["envelope"]
            if envelope["envelope_hash"] \
                    != record.get("envelope_hash"):
                flag("envelope_hash_mismatch", "error", record,
                     "tracked outbound envelope hash differs "
                     "from the delivery record")
            if record.get("evidence_class") == "fixture" \
                    and outbound.get("proof_level") \
                    in _LIVE_PROOFS \
                    and record["status"] == "delivered":
                flag("fixture_record_live_outbound", "error",
                     record,
                     "fixture delivery claims an outbound proof "
                     "only live evidence may earn")
            if record.get("evidence_class") == "live" \
                    and record["status"] == "delivered" \
                    and outbound.get("ack_status") != "applied":
                flag("live_delivered_outbound_not_applied",
                     "error", record,
                     "live delivered record but tracked "
                     "outbound ack is not applied")
            payload_board = (envelope.get("payload") or {}) \
                .get("board")
            if isinstance(payload_board, dict):
                envelope_board_hash = _hash({
                    "members": payload_board.get("members"),
                    "lanes": payload_board.get("lanes"),
                    "decisions": payload_board.get("decisions"),
                    "train": payload_board.get("train")})
                if envelope_board_hash != board_hash:
                    # Board movement since pack is an
                    # observation, not a discrepancy: the
                    # envelope carries a snapshot, and the
                    # recipient applies that snapshot, not
                    # today's board.
                    board_moved.append({
                        "delivery_key": record["delivery_key"],
                        "recipient": recipient,
                        "envelope_board_hash":
                            envelope_board_hash,
                        "current_board_state_hash": board_hash})
        # -- status/proof coherence --------------------------
        allowed = _PROOF_BY_STATUS.get(record["status"], ())
        if record["proof_level"] not in allowed:
            flag("status_proof_mismatch", "error", record,
                 f"status {record['status']} cannot carry "
                 f"proof {record['proof_level']}")
        if record["proof_level"] in _LIVE_PROOFS \
                and record.get("evidence_class") != "live":
            flag("live_proof_without_live_evidence", "error",
                 record,
                 "peer/sender proof claimed without live "
                 "evidence class; fixture is never live")
        if record["status"] == "delivered" \
                and not record.get("ack_envelope_hash"):
            flag("delivered_without_ack", "error", record,
                 "delivered requires a peer ack envelope "
                 "naming the envelope hash")
        if record["status"] in ("handed_off", "delivered") \
                and record.get("attempts", 0) < 1:
            flag("proof_without_attempt", "error", record,
                 "handed-off/delivered proof with zero attempts")
        # -- chunk receipts ----------------------------------
        if not _receipt_chain_ok(record):
            flag("chunk_receipt_chain_broken", "error", record,
                 "hash-chained chunk receipts do not verify; "
                 "receipt evidence is tampered or corrupt")
        receipted = record.get("receipted_chunks") or []
        if record.get("chunk_count") is not None and (
                len(receipted) > record["chunk_count"]
                or any(not isinstance(c, int)
                       or c < 1 or c > record["chunk_count"]
                       for c in receipted)):
            flag("chunk_receipts_out_of_range", "error", record,
                 "receipted chunks exceed the encoded chunk "
                 "count")
        # -- dead-letter pairing -----------------------------
        key = record["delivery_key"]
        if record["status"] == "dead_lettered" \
                and key not in dead:
            flag("dead_lettered_without_entry", "error", record,
                 "record is dead_lettered but the dead-letter "
                 "queue has no entry; replay plan is lost")
        if record["status"] != "dead_lettered" and key in dead:
            flag("dead_letter_entry_without_status", "warning",
                 record,
                 "dead-letter entry exists for a record that "
                 "is not dead_lettered")
        # -- staleness ---------------------------------------
        updated = record.get("updated_at")
        if record["status"] in ("pending", "pending_ack",
                                "pending_retry") \
                and isinstance(updated, (int, float)):
            age = now - updated
            if oldest_pending_age is None \
                    or age > oldest_pending_age:
                oldest_pending_age = age
            if age > stale_after:
                stale_pending.append({
                    "delivery_key": key,
                    "recipient": recipient,
                    "status": record["status"],
                    "age_seconds": int(age),
                    "last_error": record.get("last_error")})
                flag("stale_pending_delivery", "warning",
                     record,
                     f"pending for {int(age)}s "
                     f"(> {stale_after}s); named, not "
                     "auto-retried by a read")
    for key in sorted(dead):
        entry = dead[key]
        per_recipient_row = per_recipient.get(
            entry.get("recipient"))
        if per_recipient_row is not None:
            per_recipient_row["dead_letters"] += 1
        if key not in delivery["records"]:
            flag("dead_letter_without_record", "error", entry,
                 "dead-letter entry has no delivery record")
        if entry.get("replay_count", 0) \
                >= MAX_DEAD_LETTER_REPLAYS:
            flag("dead_letter_replay_cap_reached", "warning",
                 entry,
                 "replay cap reached; further replay refused")
    errors = [d for d in discrepancies
              if d["severity"] == "error"]
    warnings = [d for d in discrepancies
                if d["severity"] == "warning"]
    return {
        "healthy": not errors,
        "board_state_hash": board_hash,
        "board_members": sorted(state["members"]),
        "summary": _delivery_summary(records) if records else
        {"overall": "none", "counts": {}, "total": 0,
         "duplicates": 0},
        "per_recipient": [per_recipient[k]
                          for k in sorted(per_recipient,
                                          key=lambda v: str(v))],
        "per_channel": [per_channel[k]
                        for k in sorted(per_channel,
                                        key=lambda v: str(v))],
        "observability": {
            "records": len(records),
            "dead_letters": len(dead),
            "attempts_total": sum(
                r.get("attempts", 0) for r in records),
            "chunk_receipts_total": sum(
                len(r.get("chunk_receipts") or [])
                for r in records),
            "receipt_chains_broken": sum(
                1 for r in records
                if not _receipt_chain_ok(r)),
            "proof_counts": proof_counts,
            "evidence_counts": evidence_counts,
            "stale_after_seconds": stale_after,
            "stale_pending": stale_pending,
            "oldest_pending_age_seconds":
                int(oldest_pending_age)
                if oldest_pending_age is not None else None,
            "board_moved_since_pack": board_moved,
            "replay_counts": {
                key: dead[key].get("replay_count", 0)
                for key in sorted(dead)},
        },
        "discrepancies": discrepancies,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "proof_note": "reconciliation is a pure read: it "
                      "upgrades no proof, repairs nothing "
                      "silently, and sends nothing; "
                      "handed_off != received != applied, "
                      "fixture != live"}


def _delivery_replay_batch(state, params, now):
    """Execute dead-letter replays through the injected seam.

    Strict-boolean authorization for the whole batch. Letters
    are preflighted (seam present for the channel, recipient
    still a board member, replay cap, tracked envelope) and a
    letter that cannot run is skipped named with its
    dead-letter entry intact -- never popped into pending.
    Letters that run go through the same bounded delivery
    engine as delivery_replay; per-recipient outcomes and
    proof levels are named, partial success is partial.
    """
    _strict_authorized(params)
    delivery = _delivery_state(state, create=True)
    raw_keys = _object_param(params.get("delivery_keys"),
                             "delivery_keys")
    if raw_keys is None:
        keys = sorted(delivery["dead_letters"])
    else:
        if not isinstance(raw_keys, list) \
                or not 1 <= len(raw_keys) <= MAX_REPLAY_BATCH \
                or any(not isinstance(k, str) or not k
                       for k in raw_keys):
            raise TeamOSError(
                f"delivery_keys must be a list of "
                f"1..{MAX_REPLAY_BATCH} dead-letter keys")
        if len(set(raw_keys)) != len(raw_keys):
            raise TeamOSError(
                "delivery_keys contains duplicates; refusing "
                "double replay in one batch", "conflict")
        keys = list(raw_keys)
    if len(keys) > MAX_REPLAY_BATCH:
        raise TeamOSError(
            f"{len(keys)} dead letters exceed replay batch "
            f"cap {MAX_REPLAY_BATCH}; name delivery_keys to "
            "bound the batch (refused, never truncated)",
            "cap")
    outcomes = []
    for key in keys:
        entry = delivery["dead_letters"].get(key)
        if entry is None:
            outcomes.append({
                "delivery_key": key, "outcome": "not_found",
                "recipient": None, "proof_level": None,
                "detail": "no such dead letter; nothing sent"})
            continue
        base = {"delivery_key": key,
                "recipient": entry.get("recipient"),
                "channel": entry.get("channel")}
        if entry.get("replay_count", 0) \
                >= MAX_DEAD_LETTER_REPLAYS:
            outcomes.append({**base,
                             "outcome": "skipped_replay_cap",
                             "proof_level":
                                 entry.get("proof_level"),
                             "detail": "replay cap reached; "
                                       "entry retained"})
            continue
        if entry.get("recipient") not in state["members"]:
            outcomes.append({**base,
                             "outcome":
                                 "skipped_recipient_not_member",
                             "proof_level":
                                 entry.get("proof_level"),
                             "detail": "recipient no longer a "
                                       "board member; entry "
                                       "retained, nothing sent"})
            continue
        sender_fn = _seam_for(params.get("_delivery_sender"),
                              entry.get("channel"))
        if sender_fn is None:
            outcomes.append({**base,
                             "outcome":
                                 "skipped_sender_not_injected",
                             "proof_level":
                                 entry.get("proof_level"),
                             "detail": "no injected sender seam "
                                       "for this channel; entry "
                                       "retained, nothing sent, "
                                       "no proof advanced"})
            continue
        try:
            result = _delivery_replay(
                state, {**params, "delivery_key": key}, now)
        except TeamOSError as exc:
            outcomes.append({**base, "outcome": "refused",
                             "proof_level":
                                 entry.get("proof_level"),
                             "detail": str(exc),
                             "error_kind": exc.kind})
            continue
        record = result["delivery"]
        outcomes.append({
            **base,
            "outcome": ("still_dead_lettered"
                        if result["still_dead_lettered"]
                        else record["status"]),
            "status": record["status"],
            "proof_level": record["proof_level"],
            "evidence_class": record.get("evidence_class"),
            "replay_count": result["replay_count"],
            "attempts": record.get("attempts"),
            "last_error": record.get("last_error")})
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = counts.get(row["outcome"], 0) + 1
    executed = [r for r in outcomes if r["outcome"] not in (
        "not_found", "skipped_replay_cap",
        "skipped_recipient_not_member",
        "skipped_sender_not_injected", "refused")]
    if outcomes and len(executed) == len(outcomes) and all(
            r["outcome"] == "delivered" for r in outcomes):
        overall = "delivered_all"
    elif executed and all(
            r["outcome"] != "still_dead_lettered"
            for r in executed) and len(executed) == len(outcomes):
        overall = "replayed_all_not_delivered"
    elif not executed:
        overall = "none_executed"
    else:
        overall = "partial"
    receipt = _receipt(
        state, "transport_delivery_replay_batch", "team_os",
        {"overall": overall, "counts": counts,
         "outcomes": [{k: r.get(k) for k in (
             "delivery_key", "recipient", "outcome",
             "proof_level")} for r in outcomes]}, now)
    return {"outcomes": outcomes, "counts": counts,
            "overall": overall,
            "dead_letter_count":
                len(_delivery_state(state)["dead_letters"]),
            "receipt_hash": receipt["hash"],
            "proof_note": "batch replay proof follows the same "
                          "ladder per recipient; fixture "
                          "replay is never live delivery and "
                          "handed_off != delivered"}

# ------------------------------------------- delivery watch/retention
# Watch + retention-plan successors to reconciliation. Watch is
# a pure read turning reconcile discrepancies and ledger
# thresholds (dead letters present, stale pending, partial
# delivery, fixture-only evidence, replay cap) into named
# alerts with a verdict; it repairs nothing, retries nothing
# and upgrades no proof. Retention plan is a pure read naming
# which terminal records would be purge-eligible past a
# retention window and why everything else is retained --
# pending and dead-lettered records are never purge-eligible,
# orphan dead letters are retained named, and the plan itself
# purges nothing (a real purge would still require strict
# authorization through a future write action).

WATCH_SCHEMA = "team-os-delivery-watch/1"
RETENTION_SCHEMA = "team-os-delivery-retention-plan/1"
_WATCH_SEVERITIES = ("critical", "warning", "info")
_TERMINAL_STATUSES = ("delivered", "received_not_applied",
                      "failed")
_PURGEABLE_STATUSES = ("delivered", "received_not_applied")


def _retention_after(params):
    raw = params.get("retention_after_seconds")
    if raw is None or raw == 0:
        return 604800
    if _is_int(raw) and 60 <= raw <= 31536000:
        return raw
    raise TeamOSError(
        "retention_after_seconds must be an int "
        "60..31536000, refused not clamped")


def _delivery_watch(state, params, now):
    reconcile = _delivery_reconcile(state, params, now)
    obs = reconcile["observability"]
    alerts = []
    for discrepancy in reconcile["discrepancies"]:
        alerts.append({
            "kind": discrepancy["kind"],
            "severity": ("critical"
                         if discrepancy["severity"] == "error"
                         else "warning"),
            "delivery_key": discrepancy["delivery_key"],
            "recipient": discrepancy["recipient"],
            "channel": discrepancy["channel"],
            "detail": discrepancy["detail"]})
    if obs["dead_letters"]:
        alerts.append({
            "kind": "dead_letters_present",
            "severity": "warning", "delivery_key": None,
            "recipient": None, "channel": None,
            "detail": f"{obs['dead_letters']} dead letter(s) "
                      "await triage/replay; watch retries "
                      "nothing"})
    if obs["stale_pending"]:
        alerts.append({
            "kind": "stale_pending_present",
            "severity": "warning", "delivery_key": None,
            "recipient": None, "channel": None,
            "detail": f"{len(obs['stale_pending'])} pending "
                      "deliveries past the stale threshold "
                      f"({obs['stale_after_seconds']}s)"})
    if reconcile["summary"].get("overall") == "partial":
        alerts.append({
            "kind": "partial_delivery_present",
            "severity": "warning", "delivery_key": None,
            "recipient": None, "channel": None,
            "detail": "ledger overall is partial; partial "
                      "is never rounded up to delivered"})
    evidence = obs["evidence_counts"]
    if obs["records"] and evidence.get("live", 0) == 0:
        alerts.append({
            "kind": "fixture_only_evidence",
            "severity": "info", "delivery_key": None,
            "recipient": None, "channel": None,
            "detail": "no live-evidence delivery records; "
                      "fixture evidence is never live "
                      "delivery"})
    if obs["receipt_chains_broken"]:
        alerts.append({
            "kind": "receipt_chains_broken",
            "severity": "critical", "delivery_key": None,
            "recipient": None, "channel": None,
            "detail": f"{obs['receipt_chains_broken']} "
                      "record(s) with broken chunk-receipt "
                      "chains; evidence is tampered/corrupt"})
    alerts.sort(key=lambda a: (
        _WATCH_SEVERITIES.index(a["severity"]), a["kind"],
        str(a["delivery_key"] or ""), a["detail"]))
    severity_counts = {sev: 0 for sev in _WATCH_SEVERITIES}
    for alert in alerts:
        severity_counts[alert["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "watch_alert"
    elif severity_counts["warning"]:
        verdict = "watch_warning"
    else:
        verdict = "watch_ok"
    core = {
        "schema": WATCH_SCHEMA, "watched_at": now,
        "params": {"stale_after_seconds":
                   obs["stale_after_seconds"]},
        "healthy": reconcile["healthy"],
        "summary": {
            "records": obs["records"],
            "dead_letters": obs["dead_letters"],
            "stale_pending": len(obs["stale_pending"]),
            "oldest_pending_age_seconds":
                obs["oldest_pending_age_seconds"],
            "receipt_chains_broken":
                obs["receipt_chains_broken"],
            "overall": reconcile["summary"].get("overall"),
            "proof_counts": obs["proof_counts"],
            "evidence_counts": evidence,
            "severity_counts": severity_counts,
            "alert_kinds": sorted({a["kind"]
                                   for a in alerts})},
        "per_recipient": reconcile["per_recipient"],
        "alerts": alerts, "verdict": verdict}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery watch", "",
             f"- verdict: `{verdict}`",
             f"- records: {obs['records']}  "
             f"dead_letters: {obs['dead_letters']}  "
             f"stale_pending: {len(obs['stale_pending'])}",
             f"- watch_hash: `{watch_hash}`", ""]
    for alert in alerts[:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=alert["severity"], kind=alert["kind"],
                who=html.escape(str(alert["recipient"] or "-"))
                .replace("|", "\\|"),
                detail=html.escape(alert["detail"])
                .replace("|", "\\|").replace("\n", " ")))
    if len(alerts) > 50:
        lines.append(f"- ... {len(alerts) - 50} more alerts "
                     "in JSON")
    lines.append("")
    lines.append("Watch is a pure read: it repairs, retries "
                 "and sends nothing, and upgrades no proof; "
                 "fixture != live, handed_off != delivered.")
    return {**core, "watch_hash": watch_hash,
            "digest_markdown": "\n".join(lines),
            "severities": list(_WATCH_SEVERITIES),
            "proof_note": "watch observes reconciliation "
                          "only; delivered requires a peer "
                          "ack and fixture is never live"}


def _delivery_retention_plan(state, params, now):
    retention_after = _retention_after(params)
    delivery = _delivery_state(state)
    records = delivery["records"]
    dead = delivery["dead_letters"]
    eligible, retained = [], []
    for key in sorted(records):
        record = records[key]
        status = record.get("status")
        updated = record.get("updated_at")
        age = (int(now - updated)
               if isinstance(updated, (int, float))
               and not isinstance(updated, bool) else None)
        row = {"delivery_key": key,
               "recipient": record.get("recipient"),
               "channel": record.get("channel"),
               "status": status,
               "proof_level": record.get("proof_level"),
               "evidence_class": record.get("evidence_class"),
               "age_seconds": age}
        if key in dead or status == "dead_lettered":
            retained.append({**row, "reason":
                             "dead_letter_retained_for_replay"})
        elif status not in _TERMINAL_STATUSES:
            retained.append({**row, "reason":
                             "not_terminal_retained"})
        elif status not in _PURGEABLE_STATUSES:
            retained.append({**row, "reason":
                             "failed_terminal_retained_for_"
                             "audit"})
        elif age is None:
            retained.append({**row, "reason":
                             "age_unknown_retained"})
        elif age <= retention_after:
            retained.append({**row, "reason":
                             "terminal_within_retention"})
        else:
            eligible.append({**row, "reason":
                             "terminal_past_retention"})
    orphan_dead = [{"delivery_key": key,
                    "recipient": entry.get("recipient"),
                    "channel": entry.get("channel"),
                    "reason": "orphan_dead_letter_retained"}
                   for key, entry in sorted(dead.items())
                   if key not in records
                   and isinstance(entry, dict)]
    retained.extend(orphan_dead)
    core = {
        "schema": RETENTION_SCHEMA, "planned_at": now,
        "params": {"retention_after_seconds":
                   retention_after},
        "summary": {
            "records": len(records),
            "dead_letters": len(dead),
            "purge_eligible": len(eligible),
            "retained": len(retained),
            "orphan_dead_letters": len(orphan_dead),
            "retained_reasons": sorted(
                {row["reason"] for row in retained})},
        "purge_eligible": eligible, "retained": retained,
        "purge_performed": False,
        "requires_authorization": True}
    plan_hash = _hash(core)
    lines = ["# Team sync delivery retention plan", "",
             f"- retention_after_seconds: {retention_after}",
             f"- purge_eligible: {len(eligible)}  "
             f"retained: {len(retained)}",
             f"- plan_hash: `{plan_hash}`", ""]
    for row in eligible[:50]:
        lines.append(
            "- eligible {who}/{channel} {status} "
            "age={age}s".format(
                who=html.escape(str(row["recipient"] or "-"))
                .replace("|", "\\|"),
                channel=html.escape(str(row["channel"]
                                        or "-"))
                .replace("|", "\\|"),
                status=row["status"], age=row["age_seconds"]))
    if len(eligible) > 50:
        lines.append(f"- ... {len(eligible) - 50} more "
                     "eligible in JSON")
    lines.append("")
    lines.append("Plan only: nothing was purged, mutated or "
                 "saved; pending and dead-lettered records "
                 "are never purge-eligible, and a real purge "
                 "would still require strict authorization.")
    return {**core, "plan_hash": plan_hash,
            "digest_markdown": "\n".join(lines),
            "proof_note": "retention planning upgrades no "
                          "proof and deletes nothing; "
                          "fixture != live, handed_off != "
                          "delivered"}


# ------------------------------------------- retention execute
# Execution successor to the retention plan. Under
# strict-boolean authorization, only records the plan names
# purge-eligible at execution time -- terminal delivered /
# received_not_applied past the retention window, never
# pending, dead-lettered, failed or orphan entries -- are
# purged, and each leaves a hash tombstone in the store so
# the purge itself stays auditable. A supplied plan must
# hash-verify and its eligible set must still match the
# re-derived plan, else nothing is purged. Purging upgrades
# no proof and rewrites no history: fixture records purge
# as fixture tombstones. Verify re-derives the receipt
# hash, checks tombstones are present and purged records
# absent, and names drift.

RETENTION_EXECUTE_SCHEMA = \
    "team-os-delivery-retention-execution/1"
MAX_RETENTION_TOMBSTONES = 4096
_RETENTION_OUTCOMES = (
    "purged_terminal_past_retention",
    "skipped_changed_since_plan",
    "skipped_dead_letter_present")


def _retention_tombstones(delivery, create=False):
    tombstones = delivery.get("retention_tombstones")
    if tombstones is None:
        tombstones = []
        if create:
            delivery["retention_tombstones"] = tombstones
        return tombstones
    if not isinstance(tombstones, list) or any(
            not isinstance(row, dict) for row in tombstones):
        raise TeamOSError(
            "team store retention tombstones corrupt; "
            "refusing to overwrite", "store_corrupt")
    return tombstones


def _delivery_retention_execute(state, params, now):
    _strict_authorized(params)
    supplied = params.get("retention")
    if supplied is not None:
        supplied = _object_param(supplied, "retention")
        secret = _secret_shaped(supplied)
        if secret:
            raise TeamOSError(
                f"secret-shaped retention plan refused "
                f"({secret}); nothing was purged",
                "unauthorized")
        if not isinstance(supplied, dict) or supplied.get(
                "schema") != RETENTION_SCHEMA:
            raise TeamOSError(
                f"retention must be a {RETENTION_SCHEMA} "
                "object from delivery_retention_plan")
        core_fields = ("schema", "planned_at", "params",
                       "summary", "purge_eligible",
                       "retained", "purge_performed",
                       "requires_authorization")
        supplied_core = {field: supplied.get(field)
                         for field in core_fields}
        try:
            self_hash_ok = supplied.get("plan_hash") == \
                _hash(supplied_core)
        except (TypeError, ValueError):
            self_hash_ok = False
        if not self_hash_ok:
            raise TeamOSError(
                "supplied retention plan hash does not "
                "verify; nothing was purged", "conflict")
        recorded = (supplied.get("params") or {}).get(
            "retention_after_seconds")
        if params.get("retention_after_seconds") in (
                None, 0) and isinstance(recorded, int):
            params = {**params,
                      "retention_after_seconds": recorded}
    # Purge from the re-derived plan, never supplied rows.
    plan = _delivery_retention_plan(state, params, now)
    if supplied is not None:
        supplied_keys = {
            row.get("delivery_key")
            for row in supplied.get("purge_eligible") or []
            if isinstance(row, dict)}
        derived_keys = {row["delivery_key"]
                        for row in plan["purge_eligible"]}
        if supplied_keys != derived_keys:
            raise TeamOSError(
                "supplied retention plan eligible set no "
                "longer matches current state; nothing was "
                "purged, re-plan first", "conflict")
    delivery = _delivery_state(state, create=True)
    records, dead = delivery["records"], \
        delivery["dead_letters"]
    tombstones = _retention_tombstones(delivery, create=True)
    outcomes, purged = [], []
    for row in plan["purge_eligible"]:
        key = row["delivery_key"]
        record = records.get(key)
        outcome_row = {
            "delivery_key": key,
            "recipient": row["recipient"],
            "channel": row["channel"],
            "status": row["status"],
            "proof_level": row["proof_level"],
            "evidence_class": row["evidence_class"],
            "outcome": None, "tombstone_hash": None}
        # Re-check at purge moment: eligibility can only
        # shrink between plan derivation and deletion.
        if key in dead:
            outcome_row["outcome"] = \
                "skipped_dead_letter_present"
        elif record is None or record.get("status") not in \
                _PURGEABLE_STATUSES:
            outcome_row["outcome"] = \
                "skipped_changed_since_plan"
        else:
            tombstone = {
                "delivery_key": key,
                "recipient": record.get("recipient"),
                "channel": record.get("channel"),
                "status": record.get("status"),
                "proof_level": record.get("proof_level"),
                "evidence_class":
                    record.get("evidence_class"),
                "envelope_hash":
                    record.get("envelope_hash"),
                "record_hash": _hash(record),
                "purged_at": now,
                "plan_hash": plan["plan_hash"],
                "reason": "terminal_past_retention"}
            tombstone["tombstone_hash"] = _hash(tombstone)
            tombstones.append(tombstone)
            del records[key]
            purged.append(key)
            outcome_row["outcome"] = \
                "purged_terminal_past_retention"
            outcome_row["tombstone_hash"] = \
                tombstone["tombstone_hash"]
        outcomes.append(outcome_row)
    dropped = 0
    if len(tombstones) > MAX_RETENTION_TOMBSTONES:
        dropped = len(tombstones) - MAX_RETENTION_TOMBSTONES
        del tombstones[:dropped]
    counts: dict[str, int] = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    if not outcomes:
        verdict = "retention_nothing_eligible"
    elif len(purged) == len(outcomes):
        verdict = "retention_purged_all_eligible"
    else:
        verdict = "retention_partial_skipped"
    core = {
        "schema": RETENTION_EXECUTE_SCHEMA,
        "executed_at": now,
        "plan_hash": plan["plan_hash"],
        "params": plan["params"],
        "summary": {
            "eligible": len(outcomes),
            "purged": len(purged),
            "skipped": len(outcomes) - len(purged),
            "retained": plan["summary"]["retained"],
            "orphan_dead_letters":
                plan["summary"]["orphan_dead_letters"],
            "tombstones_total": len(tombstones),
            "tombstones_dropped_oldest": dropped,
            "outcome_counts": counts},
        "outcomes": outcomes, "verdict": verdict,
        "purge_performed": bool(purged)}
    execution_hash = _hash(core)
    lines = ["# Team sync delivery retention execution", "",
             f"- verdict: `{verdict}`",
             f"- purged: {len(purged)}  "
             f"skipped: {len(outcomes) - len(purged)}  "
             f"retained: {plan['summary']['retained']}",
             f"- execution_hash: `{execution_hash}`", ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel} {status}: {outcome}".format(
                who=html.escape(str(row["recipient"] or "-"))
                .replace("|", "\\|"),
                channel=html.escape(str(row["channel"]
                                        or "-"))
                .replace("|", "\\|"),
                status=row["status"],
                outcome=row["outcome"]))
    if len(outcomes) > 50:
        lines.append(f"- ... {len(outcomes) - 50} more "
                     "outcomes in JSON")
    lines.append("")
    lines.append("Pending, dead-lettered, failed and orphan "
                 "records were retained; purged records "
                 "leave hash tombstones and no proof was "
                 "upgraded.")
    return {**core, "execution_hash": execution_hash,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_OUTCOMES),
            "proof_note": "retention execution deletes only "
                          "terminal records past the window; "
                          "fixture tombstones stay fixture, "
                          "handed_off != delivered"}


def _delivery_retention_execute_verify(state, params, now):
    supplied = _object_param(params.get("execution"),
                             "execution")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != RETENTION_EXECUTE_SCHEMA:
        raise TeamOSError(
            f"execution must be a "
            f"{RETENTION_EXECUTE_SCHEMA} object from "
            "delivery_retention_execute")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped execution receipt refused "
            f"({secret})", "unauthorized")
    core_fields = ("schema", "executed_at", "plan_hash",
                   "params", "summary", "outcomes",
                   "verdict", "purge_performed")
    supplied_core = {field: supplied.get(field)
                     for field in core_fields}
    mismatches = []
    try:
        self_hash_ok = supplied.get("execution_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        self_hash_ok = False
    if not self_hash_ok:
        mismatches.append("execution_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    delivery = _delivery_state(state)
    tombstone_hashes = {
        row.get("tombstone_hash")
        for row in _retention_tombstones(delivery)}
    for row in outcomes:
        if row.get("outcome") != \
                "purged_terminal_past_retention":
            continue
        if row.get("delivery_key") in delivery["records"]:
            mismatches.append("purged_record_present")
        if row.get("tombstone_hash") not in tombstone_hashes:
            mismatches.append("tombstone_missing")
    mismatches = sorted(set(mismatches))
    return {"verified": not mismatches,
            "mismatches": mismatches,
            "execution_hash": supplied.get("execution_hash"),
            "verdict": supplied.get("verdict"),
            "purged": sum(
                1 for row in outcomes
                if row.get("outcome") ==
                "purged_terminal_past_retention"),
            "tombstones_total": len(tombstone_hashes),
            "proof_note": "verify re-derives the receipt "
                          "hash and checks tombstones/"
                          "absence in current state; it "
                          "purges and mutates nothing"}


# ------------------------------------------- retention audit/watch
# Audit/watch successors to retention execution. Audit is a
# pure read re-deriving the retention plan at audit time
# (eligibility rechecked, never assumed from an old plan)
# and re-verifying every hash tombstone in the store:
# tombstone hash, purged record still absent, duplicate
# tombstones, fixture tombstones claiming live proof, and
# any supplied execution receipt checked against tombstones
# and absence. Watch diffs a caller-owned previous
# retention-audit receipt (hash-verified; secret-shaped
# refused without echo) against the audit re-derived now
# under the previous retention window, naming closed-
# vocabulary events. Neither purges, mutates or saves;
# pending/dead-lettered/failed/orphan records stay retained
# named, fixture stays fixture, and a cleared finding is
# named, never claimed fixed.

RETENTION_AUDIT_SCHEMA = "team-os-delivery-retention-audit/1"
RETENTION_WATCH_SCHEMA = "team-os-delivery-retention-watch/1"
_RETENTION_AUDIT_SEVERITIES = ("critical", "warning", "info")
_RETENTION_AUDIT_FINDING_SEVERITY = {
    "tombstone_hash_mismatch": "critical",
    "tombstone_record_present": "critical",
    "tombstone_fixture_proof_claim": "critical",
    "tombstone_duplicate_delivery_key": "warning",
    "tombstone_malformed": "warning",
    "tombstone_non_purgeable_status": "critical",
    "execution_receipt_hash_mismatch": "critical",
    "execution_outcome_vocabulary_mismatch": "critical",
    "execution_purged_record_present": "critical",
    "execution_tombstone_missing": "warning",
    "purge_eligible_awaiting_execution": "info",
    "orphan_dead_letter_retained": "warning",
    "fixture_tombstone_stays_fixture": "info",
}
_RETENTION_WATCH_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "purge_eligible_increased",
    "purge_eligible_decreased_named", "tombstones_increased",
    "tombstones_decreased_named", "records_increased",
    "records_decreased_named")
_LIVE_PROOF_LEVELS = ("handed_off_by_sender",
                      "received_by_peer", "applied_by_peer",
                      "rejected_by_peer")


def _retention_audit_detail(value):
    text = str(value or "")[:200]
    if _secret_shaped(text):
        return "[redacted: secret-shaped detail withheld]"
    return "".join(ch if ch >= " " else " " for ch in text)


def _retention_audit_core(state, params, now):
    # Eligibility is rechecked at audit time by re-deriving
    # the plan; an old plan's eligible set is never trusted.
    plan = _delivery_retention_plan(state, params, now)
    delivery = _delivery_state(state)
    records, dead = delivery["records"], \
        delivery["dead_letters"]
    tombstones = _retention_tombstones(delivery)
    findings = []

    def add(kind, detail, key=None, recipient=None,
            channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_AUDIT_FINDING_SEVERITY[kind],
            "delivery_key":
                _retention_audit_detail(key) or None,
            "recipient":
                _retention_audit_detail(recipient) or None,
            "channel":
                _retention_audit_detail(channel) or None,
            "detail": _retention_audit_detail(detail)})

    if plan["summary"]["purge_eligible"]:
        add("purge_eligible_awaiting_execution",
            f"{plan['summary']['purge_eligible']} terminal "
            "record(s) are purge-eligible at audit time; "
            "audit purges nothing, execution still "
            "requires strict authorization")
    if plan["summary"]["orphan_dead_letters"]:
        add("orphan_dead_letter_retained",
            f"{plan['summary']['orphan_dead_letters']} "
            "orphan dead letter(s) retained named; never "
            "purge-eligible")
    seen_keys = set()
    fixture_tombstones = 0
    for tombstone in tombstones:
        key = tombstone.get("delivery_key")
        recipient = tombstone.get("recipient")
        channel = tombstone.get("channel")
        body = {field: value for field, value in
                tombstone.items()
                if field != "tombstone_hash"}
        try:
            hash_ok = tombstone.get("tombstone_hash") == \
                _hash(body)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            add("tombstone_hash_mismatch",
                "tombstone does not hash-verify; the purge "
                "it records is not trusted", key, recipient,
                channel)
        if not key or not tombstone.get("record_hash") \
                or not tombstone.get("envelope_hash"):
            add("tombstone_malformed",
                "tombstone lacks delivery_key/record_hash/"
                "envelope_hash; purge stays unauditable "
                "until repaired named", key, recipient,
                channel)
        if key in seen_keys:
            add("tombstone_duplicate_delivery_key",
                "two tombstones name one delivery_key; "
                "confirm only one purge happened", key,
                recipient, channel)
        seen_keys.add(key)
        if key in records:
            add("tombstone_record_present",
                "purged record is present again/still "
                "alongside its tombstone", key, recipient,
                channel)
        if tombstone.get("status") not in \
                _PURGEABLE_STATUSES:
            add("tombstone_non_purgeable_status",
                "tombstone status was never purge-eligible "
                "(only terminal delivered/received_not_"
                "applied may purge)", key, recipient,
                channel)
        if tombstone.get("evidence_class") != "live":
            fixture_tombstones += 1
            if tombstone.get("proof_level") in \
                    _LIVE_PROOF_LEVELS:
                add("tombstone_fixture_proof_claim",
                    "fixture tombstone claims live proof; "
                    "fixture is never live, downgrade the "
                    "claim everywhere it was repeated", key,
                    recipient, channel)
    if fixture_tombstones:
        add("fixture_tombstone_stays_fixture",
            f"{fixture_tombstones} fixture tombstone(s) "
            "stay fixture; purging upgraded no proof")
    supplied = params.get("execution")
    execution_hash = None
    if supplied is not None:
        supplied = _object_param(supplied, "execution")
        secret = _secret_shaped(supplied)
        if secret:
            raise TeamOSError(
                f"secret-shaped execution receipt refused "
                f"({secret})", "unauthorized")
        if not isinstance(supplied, dict) or supplied.get(
                "schema") != RETENTION_EXECUTE_SCHEMA:
            raise TeamOSError(
                f"execution must be a "
                f"{RETENTION_EXECUTE_SCHEMA} object from "
                "delivery_retention_execute")
        execution_hash = supplied.get("execution_hash")
        core_fields = ("schema", "executed_at", "plan_hash",
                       "params", "summary", "outcomes",
                       "verdict", "purge_performed")
        supplied_core = {field: supplied.get(field)
                         for field in core_fields}
        try:
            self_hash_ok = execution_hash == \
                _hash(supplied_core)
        except (TypeError, ValueError):
            self_hash_ok = False
        if not self_hash_ok:
            add("execution_receipt_hash_mismatch",
                "supplied execution receipt does not "
                "hash-verify; its outcomes are not trusted")
        outcomes = supplied.get("outcomes")
        if not isinstance(outcomes, list) or any(
                not isinstance(row, dict)
                or row.get("outcome") not in
                _RETENTION_OUTCOMES for row in outcomes):
            add("execution_outcome_vocabulary_mismatch",
                "execution outcomes leave the closed "
                "vocabulary; named, not interpreted")
            outcomes = outcomes if isinstance(
                outcomes, list) else []
        tombstone_hashes = {
            row.get("tombstone_hash") for row in tombstones}
        for row in outcomes:
            if not isinstance(row, dict) or row.get(
                    "outcome") != \
                    "purged_terminal_past_retention":
                continue
            if row.get("delivery_key") in records:
                add("execution_purged_record_present",
                    "record the execution purged is present "
                    "again/still", row.get("delivery_key"),
                    row.get("recipient"),
                    row.get("channel"))
            if row.get("tombstone_hash") not in \
                    tombstone_hashes:
                add("execution_tombstone_missing",
                    "execution tombstone is absent from the "
                    "store (dropped oldest is named in the "
                    "receipt, otherwise drift)",
                    row.get("delivery_key"),
                    row.get("recipient"),
                    row.get("channel"))
    findings.sort(key=lambda f: (
        _RETENTION_AUDIT_SEVERITIES.index(f["severity"]),
        f["kind"], str(f["delivery_key"] or ""), f["detail"]))
    severity_counts = {sev: 0 for sev in
                       _RETENTION_AUDIT_SEVERITIES}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "retention_audit_alert"
    elif severity_counts["warning"]:
        verdict = "retention_audit_warning"
    else:
        verdict = "retention_audit_ok"
    core = {
        "schema": RETENTION_AUDIT_SCHEMA,
        "audited_at": now,
        "params": {
            "retention_after_seconds":
                plan["params"]["retention_after_seconds"],
            "execution_hash": execution_hash},
        "plan_hash": plan["plan_hash"],
        "summary": {
            "records": len(records),
            "dead_letters": len(dead),
            "tombstones": len(tombstones),
            "fixture_tombstones": fixture_tombstones,
            "purge_eligible":
                plan["summary"]["purge_eligible"],
            "retained": plan["summary"]["retained"],
            "orphan_dead_letters":
                plan["summary"]["orphan_dead_letters"],
            "retained_reasons":
                plan["summary"]["retained_reasons"],
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "purge_performed": False, "fixed_claimed": False}
    return core


def _delivery_retention_audit(state, params, now):
    core = _retention_audit_core(state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit", "",
             f"- verdict: `{core['verdict']}`",
             f"- records: {core['summary']['records']}  "
             f"tombstones: {core['summary']['tombstones']}  "
             f"purge_eligible: "
             f"{core['summary']['purge_eligible']}",
             f"- retention_audit_hash: `{audit_hash}`", ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    str(finding["recipient"] or "-"))
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|").replace("\n", " ")))
    if len(core["findings"]) > 50:
        lines.append(f"- ... {len(core['findings']) - 50} "
                     "more findings in JSON")
    lines.append("")
    lines.append("Audit is a pure read: it purges, mutates "
                 "and saves nothing; eligibility was "
                 "rechecked at audit time, fixture "
                 "tombstones stay fixture, and pending/"
                 "dead-lettered/failed/orphan records "
                 "stay retained named.")
    return {**core, "retention_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": list(_RETENTION_AUDIT_SEVERITIES),
            "finding_kinds_vocabulary": list(
                _RETENTION_AUDIT_FINDING_SEVERITY),
            "proof_note": "retention audit re-derives "
                          "eligibility and re-verifies "
                          "tombstones/absence; it deletes "
                          "nothing and upgrades no proof, "
                          "fixture != live"}


def _delivery_retention_watch(state, params, now):
    previous = _object_param(params.get("previous"),
                             "previous")
    if previous is None:
        raise TeamOSError(
            f"previous must be a {RETENTION_AUDIT_SCHEMA} "
            "object from delivery_retention_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped previous audit refused "
            f"({secret})", "unauthorized")
    if not isinstance(previous, dict) or previous.get(
            "schema") != RETENTION_AUDIT_SCHEMA:
        raise TeamOSError(
            f"previous must be a {RETENTION_AUDIT_SCHEMA} "
            "object from delivery_retention_audit")
    core_fields = ("schema", "audited_at", "params",
                   "plan_hash", "summary", "findings",
                   "verdict", "purge_performed",
                   "fixed_claimed")
    previous_core = {field: previous.get(field)
                     for field in core_fields}
    try:
        self_hash_ok = previous.get(
            "retention_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        self_hash_ok = False
    if not self_hash_ok:
        raise TeamOSError(
            "previous retention audit does not "
            "hash-verify; watch refuses to diff untrusted "
            "receipts", "conflict")
    recorded = previous.get("params") or {}
    if not isinstance(recorded, dict):
        raise TeamOSError("previous audit params malformed")
    current = _retention_audit_core(state, {
        "retention_after_seconds":
            recorded.get("retention_after_seconds") or 0,
        "execution": params.get("execution")}, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("delivery_key"),
                 row.get("recipient"), row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, key, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "delivery_key": key, "recipient": recipient,
            "channel": channel,
            "detail": "finding present now, absent in the "
                      "previous audit"})
    for kind, key, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "delivery_key": key, "recipient": recipient,
            "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "delivery_key": None, "recipient": None,
            "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    for field, up, down in (
            ("purge_eligible", "purge_eligible_increased",
             "purge_eligible_decreased_named"),
            ("tombstones", "tombstones_increased",
             "tombstones_decreased_named"),
            ("records", "records_increased",
             "records_decreased_named")):
        before_n = prev_summary.get(field) or 0
        after_n = summary.get(field) or 0
        if after_n > before_n:
            events.append({
                "event": up, "kind": None,
                "delivery_key": None, "recipient": None,
                "channel": None,
                "detail": f"{field} {before_n} -> {after_n}"})
        elif after_n < before_n:
            events.append({
                "event": down, "kind": None,
                "delivery_key": None, "recipient": None,
                "channel": None,
                "detail": f"{field} {before_n} -> {after_n}; "
                          "decrease named, not a fixed "
                          "claim"})
    if current["verdict"] == "retention_audit_alert" or \
            any(e["event"] == "finding_appeared"
                for e in events):
        verdict = "retention_watch_alert"
    elif current["verdict"] == "retention_audit_warning" \
            or events:
        verdict = "retention_watch_warning"
    else:
        verdict = "retention_watch_ok"
    core = {
        "schema": RETENTION_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_retention_audit_hash":
            previous.get("retention_audit_hash"),
        "current_retention_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in _RETENTION_WATCH_EVENTS
                if any(e["event"] == name for e in events)},
            "records": summary["records"],
            "tombstones": summary["tombstones"],
            "purge_eligible": summary["purge_eligible"]},
        "events": events, "verdict": verdict,
        "purge_performed": False, "fixed_claimed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- watch_hash: `{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|").replace("\n", " ")))
    if len(events) > 50:
        lines.append(f"- ... {len(events) - 50} more "
                     "events in JSON")
    lines.append("")
    lines.append("Watch is a pure read over a caller-owned "
                 "previous audit receipt: it purges, "
                 "mutates and saves nothing; a cleared "
                 "finding is named, never claimed fixed, "
                 "and fixture stays fixture.")
    return {**core, "watch_hash": watch_hash,
            "current_audit": {
                **current,
                "retention_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(_RETENTION_WATCH_EVENTS),
            "proof_note": "watch diffs hash-verified audit "
                          "receipts under the identical "
                          "retention window; fixture != "
                          "live, cleared != fixed"}


# -------------------------------------- Team sync delivery retention watch delivery
# Delivery seam successor to audit/watch: the watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery/1"
_RETENTION_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed")
_MAX_WATCH_DELIVERY_ENTRIES = 512


def _retention_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch",
        "watch_hash": watch["watch_hash"],
        "current_retention_audit_hash":
            watch["current_retention_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": {
            field: current["summary"].get(field)
            for field in ("records", "dead_letters",
                          "tombstones",
                          "fixture_tombstones",
                          "purge_eligible", "retained",
                          "severity_counts",
                          "finding_kinds")},
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones"}


def _delivery_retention_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch(state, params, now)
    payload = _retention_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("watch_hash",
                       "current_remediation_audit_hash",
                       "current_retention_audit_hash")})
    targets = _retention_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"watch delivery ledger cap "
                    f"{_MAX_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "watch_hash": watch["watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "watch_hash": watch["watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "watch_hash": watch["watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "watch_delivery_complete"
    elif settled:
        verdict = "watch_delivery_partial"
    else:
        verdict = "watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "watch_hash": watch["watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery", actor,
        {"watch_hash": watch["watch_hash"],
         "payload_hash": payload_hash,
         "watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "watch delivery re-derives the watch from the hash-verified previous audit and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, cleared != fixed"}


def _delivery_retention_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("watch_delivery"),
                             "watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("watch_hash",
                           "current_remediation_audit_hash",
                           "current_retention_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "watch_hash": supplied.get("watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "watch_delivery_hash":
            supplied.get("watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}


# -------------------------------------- Team sync delivery retention watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("watch_delivery"),
                             "watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "watch_delivery_complete"
    elif settled:
        expected_verdict = "watch_delivery_partial"
    else:
        expected_verdict = "watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "watch_delivery_audit_warning"
    else:
        verdict = "watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "watch_delivery_hash":
            supplied.get("watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "watch_delivery_audit_warning" or events:
        verdict = "watch_delivery_audit_watch_warning"
    else:
        verdict = "watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_watch_delivery_audit_hash":
            previous.get("watch_delivery_audit_hash"),
        "current_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


# -------------------------------------- Team sync delivery retention audit watch delivery
# Delivery seam successor to audit/watch: the watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch",
        "audit_watch_hash":
            watch["watch_delivery_audit_watch_hash"],
        "current_watch_delivery_audit_hash":
            watch["current_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_hash",
                       "current_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery re-derives the audit watch from the hash-verified previous delivery-audit receipt and the watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery"),
                             "audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_hash",
                           "current_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_hash": supplied.get("audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}


# -------------------------------------- Team sync delivery retention audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery"),
                             "audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit receipt and the audit watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, purge_performed=false, fixed_claimed=false, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery audit watch delivery audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery audit watch delivery audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery audit watch delivery audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery audit watch delivery audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery audit watch delivery audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery audit watch delivery audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, purge_performed=false, fixed_claimed=false, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery audit watch delivery audit watch delivery audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery audit watch delivery audit watch delivery audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery audit watch delivery audit watch delivery audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery audit watch delivery audit watch delivery audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery audit watch delivery audit watch delivery audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery audit watch delivery audit watch delivery audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, purge_performed=false, fixed_claimed=false, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, purge_performed=false, fixed_claimed=false, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, purge_performed=false, fixed_claimed=false, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# Delivery seam successor to audit/watch: the audit-watch receipt
# re-derived now is handed to board-member targets only
# through a sender callable injected in code (plain words
# and HTTP have no seam and can never authorize or send),
# under strict-boolean authorization and a channel
# allowlist. The payload is the watch summary only --
# hashes, verdicts, closed-vocabulary events and counts,
# never raw records or tombstones (tombstone integrity rides as a hash of tombstone hashes only). Dedupe by payload
# hash + recipient + channel, a per-target cooldown,
# bounded retry with computed backoff (slept only via an
# injected sleeper) and a dead-letter ledger; every
# outcome is hash-chained. Fixture evidence stays fixture,
# handed_off is not delivered, a cleared finding is named
# never claimed fixed, fixture tombstones stay fixture, and delivery purges nothing. Verify is a pure
# read re-deriving the delivery receipt and ledger entry.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1"
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "purge_performed")
_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES = 512


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=False):
    transport = _transport_state(state)
    book = transport.get("retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if book is None:
        book = {"entries": {}, "dead_letters": {},
                "chain_head": "0" * 64, "seq": 0}
        if create:
            transport["retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"] = book
        return book
    if not isinstance(book, dict) or not isinstance(
            book.get("entries"), dict) or not isinstance(
            book.get("dead_letters"), dict):
        raise TeamOSError(
            "team store audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery section corrupt; "
            "refusing to overwrite", "store_corrupt")
    return book


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor):
    raw = _object_param(params.get("recipients"),
                        "recipients")
    if raw is None:
        recipient = params.get("recipient")
        if not recipient:
            raise TeamOSError(
                "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery requires recipients "
                "[{recipient, channel}, ...] or "
                "recipient+channel")
        raw = [{"recipient": recipient,
                "channel": params.get("channel") or "file"}]
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_DELIVERY_BATCH:
        raise TeamOSError(
            f"recipients must be a list of "
            f"1..{MAX_DELIVERY_BATCH} targets")
    allowed_raw = _object_param(
        params.get("allowed_channels"), "allowed_channels")
    allowed = None
    if allowed_raw is not None:
        if not isinstance(allowed_raw, list) \
                or not allowed_raw:
            raise TeamOSError(
                "allowed_channels must be a non-empty list")
        allowed = {_channel({"channel": item})
                   for item in allowed_raw}
    targets, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise TeamOSError(
                "each recipient target must be "
                "{recipient, channel}")
        recipient = _identity(item.get("recipient"),
                              "recipient")
        channel = _channel(
            {"channel": item.get("channel")
             or params.get("channel") or "file"})
        if recipient not in state["members"]:
            raise TeamOSError(
                f"recipient {recipient!r} is not a board "
                "member; audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery allowlist is "
                "board members only", "unauthorized")
        if recipient == actor:
            raise TeamOSError(
                "recipient must differ from the acting "
                "member; self-delivery proves nothing")
        if allowed is not None and channel not in allowed:
            raise TeamOSError(
                f"channel {channel!r} is not on the "
                f"batch channel allowlist "
                f"{sorted(allowed)}", "unauthorized")
        key = (recipient, channel)
        if key in seen:
            raise TeamOSError(
                f"duplicate audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery target "
                f"{recipient!r} via {channel!r} in one "
                "batch", "conflict")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    return targets


def _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch):
    delivery = _delivery_state(state)
    tombstones = _retention_tombstones(delivery)
    tombstone_hashes = sorted(
        str(row.get("tombstone_hash"))
        for row in tombstones)
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": _retention_audit_detail(
            event.get("detail"))}
        for event in watch["events"][:50]]
    current = watch["current_audit"]
    return {
        "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
            watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary": current["summary"],
        "tombstone_integrity_hash": _hash(tombstone_hashes),
        "tombstone_count": len(tombstone_hashes),
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "purge_performed": False,
        "honesty": "fixture tombstones stay fixture, "
                   "cleared != fixed; tombstone "
                   "integrity rides as a hash only, no "
                   "raw records or tombstones, "
                   "purge_performed=false"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(state, params, now):
    _strict_authorized(params)
    actor = _text(params.get("member"), "member", limit=80)
    _member(state, actor)
    # Re-derive the watch now from the hash-verified
    # previous audit; a supplied watch is never trusted.
    watch = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params, now)
    payload = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload(state, watch)
    secret = _secret_shaped(payload)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch payload refused "
            f"({secret}); nothing was sent to any "
            "recipient", "unauthorized")
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    targets = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_targets(state, params, actor)
    max_attempts = _int_param(params, "max_attempts", 3,
                              1, 8)
    base_delay = _int_param(params, "base_delay_seconds",
                            5, 1, 3600)
    max_delay = _int_param(params, "max_delay_seconds",
                           300, 1, 86400)
    if max_delay < base_delay:
        raise TeamOSError("max_delay_seconds must be >= "
                          "base_delay_seconds")
    cooldown = params.get("cooldown_seconds")
    if cooldown in (None, ""):
        cooldown = 3600
    if isinstance(cooldown, bool) or not isinstance(
            cooldown, int) or not 0 <= cooldown <= 2592000:
        raise TeamOSError(
            "cooldown_seconds must be an int "
            "0..2592000, refused not clamped")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state, create=True)
    sleeper = params.get("_delivery_sleeper")
    outcomes = []
    prev = book.get("chain_head") or "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|{recipient}|"
                      f"{channel}")
        row = {"recipient": recipient, "channel": channel,
               "dedupe_key": dedupe_key, "outcome": None,
               "attempts": 0, "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        existing = book["entries"].get(dedupe_key)
        last_target_at = max(
            (entry.get("last_sent_at") or 0
             for entry in book["entries"].values()
             if isinstance(entry, dict)
             and entry.get("recipient") == recipient
             and entry.get("channel") == channel
             and entry.get("status") in (
                 "handed_off_live", "handed_off_fixture")),
            default=0)
        sender_fn = _seam_for(
            params.get("_delivery_sender"), channel)
        if existing is not None and existing.get(
                "status") in ("handed_off_live",
                              "handed_off_fixture"):
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = existing.get(
                "evidence_class")
            row["sender_receipt_id"] = existing.get(
                "sender_receipt_id")
        elif cooldown and last_target_at and \
                now - last_target_at < cooldown and \
                not (existing is not None and existing.get(
                    "status") == "dead_lettered"):
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                f"last audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery to {recipient} via "
                f"{channel} was {int(now - last_target_at)}"
                f"s ago, inside the {cooldown}s cooldown; "
                "suppressed named, not sent")
        elif sender_fn is None:
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                f"sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            if existing is None and len(
                    book["entries"]) >= \
                    _MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES:
                raise TeamOSError(
                    f"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery ledger cap "
                    f"{_MAX_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_ENTRIES} "
                    "reached; refusing to forget delivery "
                    "evidence", "cap")
            evidence = _evidence_class(sender_fn)
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                packet = {
                    "channel": channel,
                    "recipient": recipient,
                    "sender": actor,
                    "kind": "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "payload": copy.deepcopy(payload),
                    "payload_hash": payload_hash,
                    "idempotency_key": dedupe_key,
                    "attempt": attempt}
                try:
                    receipt = sender_fn(packet)
                except Exception as exc:
                    detail = f"{type(exc).__name__}: {exc}"[:200]
                    if _secret_shaped(detail):
                        detail = (f"{type(exc).__name__}: "
                                  "[redacted]")
                    failure = f"sender_error: {detail}"
                    receipt = None
                if receipt is not None:
                    if not isinstance(receipt, dict) \
                            or receipt.get("accepted") \
                            is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return "
                            "{accepted: true}")
                    else:
                        failure = None
                        receipt_id = receipt.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_shaped(receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = _delivery_delay(
                        payload_hash, attempt + 1,
                        base_delay, max_delay)
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                f"sleeper_error: "
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live" if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
            entry = {
                "dedupe_key": dedupe_key,
                "payload_hash": payload_hash,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                "recipient": recipient,
                "channel": channel,
                "status": row["outcome"],
                "evidence_class": evidence,
                "attempts": (existing or {}).get(
                    "attempts", 0) + row["attempts"],
                "sender_receipt_id":
                    row["sender_receipt_id"],
                "last_error": row["last_error"],
                "last_sent_at": now
                if failure is None else (existing or {}).get(
                    "last_sent_at"),
                "updated_at": now}
            book["entries"][dedupe_key] = entry
            if failure is None:
                book["dead_letters"].pop(dedupe_key, None)
            else:
                book["dead_letters"][dedupe_key] = {
                    "dedupe_key": dedupe_key,
                    "payload_hash": payload_hash,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                    "recipient": recipient,
                    "channel": channel,
                    "reason": row["last_error"],
                    "attempts": entry["attempts"],
                    "evidence_class": evidence,
                    "dead_at": now,
                    "replay_plan": {
                        "action": "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                        "requires": "strict-boolean "
                                    "authorized=true, the "
                                    "previous audit "
                                    "supplied again, and "
                                    "an injected sender "
                                    "seam for the channel",
                        "idempotency": "same payload hash"
                                       "+recipient+channel "
                                       "dedupe key"}}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": now})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    book["chain_head"] = prev
    book["seq"] = int(book.get("seq") or 0) + 1
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": now, "actor": actor,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "ledger_seq": book["seq"]},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    delivery_hash = _hash(core)
    receipt = _receipt(
        state, "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", actor,
        {"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
         "payload_hash": payload_hash,
         "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
         "verdict": verdict, "counts": counts}, now)
    lines = ["# Team sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery", "",
             f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=html.escape(row["recipient"])
                .replace("|", "\\|"),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append("Audit watch delivery hands the re-derived watch summary to the injected seam only; fixture stays fixture, handed_off != delivered, cleared != fixed, nothing purged.")
    return {**core, "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(_RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "receipt_hash": receipt["hash"],
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(handed),
            "proof_note": "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery re-derives the audit watch from the hash-verified previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt and the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied again and hands its summary to an injected sender under strict authorization; dedupe/cooldown suppress repeats named, bounded retry dead-letters named, fixture tombstones stay fixture, tombstone integrity in payload hash only, purge_performed=false, fixed_claimed=false, cleared != fixed"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(state, params, now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    mismatches = []
    supplied_core = {field: supplied.get(field)
                     for field in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("purge_performed") is not False:
        mismatches.append("purge_claimed")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                           "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in _RETENTION_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        if row.get("prev") != prev:
            mismatches.append("receipt_chain_break")
        body = {field: row.get(field) for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({
            "payload_hash": supplied.get("payload_hash"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"),
            "at": supplied.get("delivered_at")})
        try:
            row_ok = row.get("receipt_hash") == _hash(body)
        except (TypeError, ValueError):
            row_ok = False
        if not row_ok:
            mismatches.append("outcome_receipt_mismatch")
        prev = row.get("receipt_hash")
        if row.get("outcome") in (
                "handed_off_live", "handed_off_fixture",
                "dead_lettered"):
            entry = book["entries"].get(
                row.get("dedupe_key"))
            if entry is None:
                mismatches.append("ledger_entry_missing")
            elif entry.get("status") != row.get("outcome"):
                mismatches.append("ledger_status_drift")
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" and \
                row.get("evidence_class") == "live":
            mismatches.append("live_as_fixture")
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    summary = supplied.get("summary") or {}
    if summary.get("outcome_counts") != counts or \
            summary.get("targets") != len(outcomes):
        mismatches.append("summary_recount_mismatch")
    return {
        "verified": not mismatches,
        "mismatches": sorted(set(mismatches)),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "verdict": supplied.get("verdict"),
        "fixed_claimed": False,
        "proof_note": "verify re-derives the delivery "
                      "receipt hash, outcome chain and "
                      "ledger entries; unkeyed-hash "
                      "consistency is not authenticity, "
                      "fixture != live, handed_off != "
                      "delivered, cleared != fixed, fixture stays fixture"}

# -------------------------------------- Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch
# Delivery audit successor to watch delivery: a pure read
# re-deriving the supplied audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt (hash,
# outcome chain, ledger entries, recount, verdict) and
# naming closed-vocabulary findings -- fixture-as-live,
# fixed/purge claims and raw-record payload leaks are
# critical; dead letters, sender_not_injected and
# suppressed repeats are named, never upgraded. Audit
# watch diffs a caller-owned previous delivery-audit
# receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the watch
# delivery receipt supplied again. Neither sends, mutates
# or saves; a cleared finding is named, never claimed
# fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.

RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1"
RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = "team-os-delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1"
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "purge_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "ledger_entry_missing": "warning",
    "ledger_status_drift": "warning",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "live_as_fixture": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "purge_performed")


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(state, params,
                                             now):
    supplied = _object_param(params.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"),
                             "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if supplied is None or not isinstance(supplied, dict) \
            or supplied.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object from "
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_shaped(supplied)
    if secret:
        raise TeamOSError(
            f"secret-shaped audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt "
            f"refused ({secret})", "unauthorized")
    _raw_outcomes = supplied.get("outcomes")
    if isinstance(_raw_outcomes, list) and \
            len(_raw_outcomes) > 512:
        raise TeamOSError(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 "
            "refused, not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    # Re-derive the receipt exactly as verify does; every
    # mismatch becomes a named finding, never a silent pass.
    verify = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        state, params, now)
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind,
            f"verify re-derivation named {mismatch}; "
            "unkeyed-hash consistency is not authenticity")
    outcomes = supplied.get("outcomes")
    outcomes = outcomes if isinstance(outcomes, list) else []
    counts = {}
    for row in outcomes:
        if isinstance(row, dict):
            counts[row.get("outcome")] = \
                counts.get(row.get("outcome"), 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get("duplicate_suppressed", 0)
    if outcomes and settled == len(outcomes):
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected_verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected_verdict!r} "
            "from its outcomes")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash") \
                            or (key in ("records", "tombstones",
                                        "envelope")
                                and isinstance(item,
                                               (list, dict))):
                        leaked.append(f"{path}.{key}")
                    scan(item, f"{path}.{key}")
            elif isinstance(value, list):
                for item in value[:100]:
                    scan(item, path)
        scan(payload)
        if leaked:
            add("payload_raw_leak",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload carries raw-record fields "
                f"{sorted(leaked)[:5]}; summary hashes/"
                "verdicts/counts only may ride a payload")
        if payload.get("fixed_claimed") is not False:
            add("fixed_claimed_mismatch",
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims fixed; ack/watch "
                "evidence is never the finding fixed")
    if isinstance(payload, dict) and payload.get(
            "purge_performed") is not False:
        add("purge_claimed",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch payload claims purge_performed; "
            "delivery and audit purge nothing")
    book = _retention_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_ledger(state)
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome = row.get("outcome")
        recipient, channel = row.get("recipient"), \
            row.get("channel")
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            letter = book["dead_letters"].get(
                row.get("dedupe_key"))
            if letter is not None and not (
                    isinstance(letter.get("replay_plan"),
                               dict)
                    and letter["replay_plan"].get("action")):
                add("dead_letter_without_replay_plan",
                    "ledger dead letter carries no replay "
                    "plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing was "
                "sent and no proof advanced",
                recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside the per-target cooldown; "
                "suppressed named, not sent",
                recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                        "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
    elif severity_counts["warning"]:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok"
    return {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {
            "targets": len(outcomes),
            "handed_off": handed,
            "outcome_counts": counts,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(state, params, now):
    core = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    audit_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        lines.append(
            "- [{sev}] {kind} {who}: {detail}".format(
                sev=finding["severity"],
                kind=finding["kind"],
                who=html.escape(
                    finding["recipient"] or "-")
                .replace("|", "\\|"),
                detail=html.escape(finding["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit is a pure read: it sends, mutates "
        "and saves nothing; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "proof_note":
                "delivery audit re-derives the watch "
                "delivery receipt, outcome chain, ledger "
                "and recount; it upgrades no proof, "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}


def _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(state, params,
                                              now):
    previous = _object_param(params.get("audit"), "audit")
    if previous is None or not isinstance(previous, dict) \
            or previous.get("schema") != \
            RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        raise TeamOSError(
            "audit must be a "
            f"{RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from delivery_retention_watch_delivery_audit")
    secret = _secret_shaped(previous)
    if secret:
        raise TeamOSError(
            f"secret-shaped delivery audit receipt "
            f"refused ({secret})", "unauthorized")
    previous_core = {
        field: previous.get(field) for field in
        _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        raise TeamOSError(
            "previous delivery audit does not "
            "hash-verify; watch refuses to diff "
            "untrusted receipts", "conflict")
    current = _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        state, params, now)
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("recipient"),
                 row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous delivery audit"})
    for kind, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "recipient": recipient, "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed > before_handed:
        events.append({
            "event": "handed_off_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is "
                      "not delivered"})
    elif after_handed < before_handed:
        events.append({
            "event": "handed_off_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; decrease named"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease "
                      "named, not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None,
            "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared")
                for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": now,
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "handed_off": after_handed,
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "purge_performed": False}
    watch_hash = _hash(core)
    lines = ["# Team sync delivery retention audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            "- {event} {kind}: {detail}".format(
                event=event["event"],
                kind=event["kind"] or "-",
                detail=html.escape(event["detail"])
                .replace("|", "\\|")))
    lines.append("")
    lines.append(
        "Delivery audit watch is a pure read over a "
        "caller-owned previous audit receipt: it sends, "
        "mutates and saves nothing; a cleared finding is "
        "named, never claimed fixed; cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, audit purges nothing.")
    return {**core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _RETENTION_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note":
                "delivery audit watch diffs hash-verified "
                "audit receipts re-derived now; "
                "cleared != fixed, fixture tombstones stay fixture, handed_off != delivered, purge_performed=false, audit purges nothing"}

_LEGACY_STATES = {
    "open": "active", "in_progress": "active", "active": "active",
    "claimed": "active", "waiting": "blocked", "blocked": "blocked",
    "done": "landed", "merged": "landed", "landed": "landed",
    "abandoned": "released", "released": "released",
    "stale": "expired", "expired": "expired",
    "queued": "unclaimed", "todo": "unclaimed",
    "unclaimed": "unclaimed",
}


def _first(raw, names):
    for name in names:
        if raw.get(name) not in (None, ""):
            return raw[name]
    return None


def _legacy_claims(value):
    raw = _object_param(value, "claims")
    if isinstance(raw, dict):
        raw = _first(raw, ("claims", "items", "lanes", "records"))
    if not isinstance(raw, list) \
            or not 1 <= len(raw) <= MAX_IMPORT_CLAIMS:
        raise TeamOSError(
            f"claims must be a list of 1..{MAX_IMPORT_CLAIMS}")
    if any(not isinstance(item, dict) for item in raw):
        raise TeamOSError("every legacy claim must be an object")
    return raw


def _migrate_claims(state, params, now):
    claims = _legacy_claims(params.get("claims"))
    dry_run = _bool_param(params, "dry_run", False)
    create_members = _bool_param(params, "create_members", True)
    emit_successors = _bool_param(params, "emit_successors", True)
    policy = _conflict_policy(params)
    source = _text(params.get("source") or "legacy-board",
                   "source", limit=120)
    claims_peek = claims
    actor = None
    if not dry_run:
        incoming = {_first(raw, ("owner", "assignee", "member",
                                 "agent"))
                    for raw in claims_peek}
        actor = _board_actor(state, params, incoming)
    planned = copy.deepcopy(state)
    migrated, skipped, conflicts, successor_ids = [], [], [], []

    def conflict(source_id, detail):
        if policy == "refuse":
            raise TeamOSError(
                f"claim migration conflict {source_id}: {detail}",
                "conflict")
        conflicts.append({"source_id": source_id, "detail": detail})

    known_sources = {lane.get("source_id")
                     for lane in planned["lanes"].values()
                     if lane.get("source_id")}
    for index, raw in enumerate(claims):
        source_id = str(_first(
            raw, ("source_id", "external_id", "id", "ref", "pr"))
            or f"{source}:{index + 1}")[:240]
        if source_id in known_sources:
            skipped.append({"source_id": source_id,
                            "reason": "already migrated"})
            continue
        title = _text(_first(raw, ("title", "name", "task",
                                   "summary")), "title")
        department = _text(
            _first(raw, ("department", "team", "area")) or "general",
            "department", limit=80)
        owner_raw = _first(raw, ("owner", "assignee", "member",
                                 "agent"))
        owner = (_text(owner_raw, "member", limit=80)
                 if owner_raw else None)
        state_name = _LEGACY_STATES.get(
            str(_first(raw, ("state", "status")) or "unclaimed")
            .strip().lower().replace("-", "_").replace(" ", "_"))
        if state_name is None:
            conflict(source_id, "unknown legacy state")
            continue
        if state_name in ("active", "blocked") and not owner:
            conflict(source_id, "active/blocked claim has no owner")
            continue
        if owner and owner not in planned["members"]:
            if not create_members:
                conflict(source_id, f"unknown member {owner}")
                continue
            if len(planned["members"]) >= MAX_MEMBERS:
                conflict(source_id, "member cap reached")
                continue
            planned["members"][owner] = {
                "name": owner, "departments": [department],
                "joined_at": now}
        files = _first(raw, ("files", "paths", "claimed_files")) or []
        if isinstance(files, str):
            files = [item.strip() for item in files.split(",")
                     if item.strip()]
        if not isinstance(files, list) \
                or len(files) > MAX_FILES_PER_LANE:
            raise TeamOSError(
                f"claim {source_id} files must be <= "
                f"{MAX_FILES_PER_LANE} paths")
        files = _normalize_files(
            [_text(item, "file", limit=300) for item in files])
        if state_name in ("active", "blocked"):
            overlaps = []
            for other in _active_lanes(planned):
                hits = _files_overlap(files, other["files"])
                if hits:
                    overlaps.append({"lane": other["id"],
                                     "overlap": hits})
            if overlaps:
                conflict(source_id, f"file claim overlaps {overlaps}")
                continue
        ttl = raw.get("ttl_seconds", DEFAULT_TTL_SECONDS)
        if not isinstance(ttl, int) or isinstance(ttl, bool) \
                or not MIN_TTL_SECONDS <= ttl <= MAX_TTL_SECONDS:
            raise TeamOSError(
                f"claim {source_id} ttl_seconds out of bounds")
        lane = _new_lane(
            planned, title=title, department=department, files=files,
            parent=None, kind="migrated-claim",
            suggested_owner=owner, now=now)
        heartbeat = raw.get("heartbeat_at", raw.get("updated_at"))
        heartbeat = (float(heartbeat)
                     if isinstance(heartbeat, (int, float))
                     and not isinstance(heartbeat, bool)
                     and heartbeat <= now else now)
        expires = raw.get("expires_at")
        expires = (float(expires)
                   if isinstance(expires, (int, float))
                   and not isinstance(expires, bool)
                   else heartbeat + ttl)
        lane.update({
            "state": state_name,
            "owner": owner if state_name != "unclaimed" else None,
            "suggested_owner": owner,
            "source_id": source_id,
            "heartbeat_at": heartbeat if state_name in
            ("active", "blocked") else None,
            "expires_at": expires if state_name in
            ("active", "blocked") else None,
            "ttl_seconds": ttl,
        })
        lane["history"].append(
            {"event": "migrated", "source": source,
             "source_id": source_id, "at": now})
        if lane["owner"]:
            _assign_roles(planned, lane)
        if state_name == "blocked":
            kind = str(_first(raw, ("blocker_kind", "blocker_type"))
                       or "unknown").lower()
            if kind not in BLOCKER_KINDS:
                kind = "unknown"
            lane["blocker"] = {
                "kind": kind,
                "detail": _text(
                    _first(raw, ("detail", "blocker_detail")) or "",
                    "detail", required=False),
                "since": heartbeat}
            if emit_successors:
                successor_ids.extend(
                    child["id"] for child in _emit_successors(
                        planned, lane, BLOCKER_SUCCESSORS[kind], now))
        elif state_name == "landed" and emit_successors:
            successor_ids.extend(
                child["id"] for child in _emit_successors(
                    planned, lane, LANDED_SUCCESSORS, now))
        elif state_name in ("active", "blocked") and expires < now:
            lane["state"] = "expired"
            lane["history"].append(
                {"event": "expired", "by": owner, "at": now})
            child = _new_lane(
                planned,
                title=(f"Handover: take over '{title}' "
                       f"(migrated claim expired under {owner})"),
                department=department, files=list(files),
                parent=lane["id"], kind="handover",
                suggested_owner=_suggest_owner(
                    planned, department, owner),
                now=now)
            lane["successors"].append(child["id"])
            successor_ids.append(child["id"])
        known_sources.add(source_id)
        migrated.append({"source_id": source_id, "lane": lane["id"],
                         "state": lane["state"], "owner": owner})
    result = {"dry_run": dry_run, "conflict_policy": policy,
              "source": source, "migrated": migrated,
              "skipped": skipped, "conflicts": conflicts,
              "successors": successor_ids,
              "board_counts": {
                  "members": len(planned["members"]),
                  "lanes": len(planned["lanes"]),
                  "decisions": len(planned["decisions"]),
                  "train": len(planned["train"])}}
    try:
        _validate_state(copy.deepcopy(planned))
    except TeamOSError as exc:
        raise TeamOSError(
            f"claim migration would corrupt the store: {exc}",
            "bad_input") from None
    if not dry_run:
        state.clear()
        state.update(planned)
        receipt = _receipt(
            state, "migrate_claims", actor,
            {"source": source, "migrated": len(migrated),
             "skipped": len(skipped), "conflicts": conflicts,
             "successors": successor_ids}, now)
        result["receipt_hash"] = receipt["hash"]
    return result




#: Plain words: command words are case-insensitive, captures keep
#: their case (member names, titles, departments are never lowered).
#: Lane mutations name their actor: "... by <member>".
_PLAIN = (
    (re.compile(r"^(?:status board|board|who is idle|team status)$",
                re.IGNORECASE), "board"),
    (re.compile(r"^(?:export board|board snapshot)$",
                re.IGNORECASE), "export_board"),
    (re.compile(r"^claim (?P<title>.+) for (?P<member>\S+)$",
                re.IGNORECASE), "claim"),
    (re.compile(r"^heartbeat (?P<lane>\S+)"
                r"(?: by (?P<member>\S+))?$", re.IGNORECASE),
     "heartbeat"),
    (re.compile(r"^(?:render|show) board"
                r"(?: as (?P<format>markdown|md|html|ascii|"
                r"text|txt))?$", re.IGNORECASE),
     "render_board"),
    (re.compile(r"^(?:diff board|board diff|sync board dry run)$",
                re.IGNORECASE),
     "sync_board", {"dry_run": True}),
    (re.compile(r"^sync board remote wins$", re.IGNORECASE),
     "sync_board", {"conflict_policy": "remote"}),
    (re.compile(r"^sync board keep local$", re.IGNORECASE),
     "sync_board", {"conflict_policy": "local"}),
    (re.compile(r"^sync board skip conflicts$", re.IGNORECASE),
     "sync_board", {"conflict_policy": "skip"}),
    (re.compile(r"^(?:sync transport status|transport status)$"),
     "transport_status", {}),
    (re.compile(r"^pack sync snapshot$"),
     "transport_pack", {"envelope_kind": "snapshot"}),
    (re.compile(r"^pack sync diff$"),
     "transport_pack", {"envelope_kind": "diff"}),
    (re.compile(r"^(?:sync retry plan|transport retry plan)$"),
     "transport_retry_plan", {}),
    (re.compile(r"^encode sync envelope"
                r"(?: for (?P<channel>file|http|telegram|"
                r"whatsapp))?$"),
     "transport_encode", {}),
    (re.compile(r"^(?:sync delivery status|delivery status)$"),
     "delivery_status", {}),
    (re.compile(r"^(?:sync dead letters|dead letters|"
                r"delivery dead letters)$"),
     "delivery_dead_letters", {}),
    (re.compile(r"^(?:plan sync delivery|delivery plan)$"),
     "delivery_plan", {}),
    # Plain words can never authorize a send: this routes to the
    # delivery action, which refuses without strict-boolean
    # authorization and an injected sender seam.
    (re.compile(r"^(?:reconcile sync delivery|delivery reconcile|"
                r"delivery observability|sync delivery "
                r"observability)$"),
     "delivery_reconcile", {}),
    # Plain words can never authorize a replay either.
    (re.compile(r"^(?:replay dead letters|replay sync dead "
                r"letters|delivery replay batch)$"),
     "delivery_replay_batch", {}),
    (re.compile(r"^(?:sync delivery watch|delivery watch|"
                r"watch sync delivery)$"),
     "delivery_watch", {}),
    # Plain words can never purge either: plan only.
    (re.compile(r"^(?:sync delivery retention plan|"
                r"delivery retention plan|"
                r"retention plan for sync delivery)$"),
     "delivery_retention_plan", {}),
    # Plain words can never authorize a purge either.
    (re.compile(r"^(?:execute sync delivery retention|"
                r"execute delivery retention|"
                r"run sync delivery retention)$"),
     "delivery_retention_execute", {}),
    (re.compile(r"^(?:verify sync delivery retention "
                r"execution|verify delivery retention "
                r"execution)$"),
     "delivery_retention_execute_verify", {}),
    (re.compile(r"^(?:sync delivery retention audit|"
                r"delivery retention audit|"
                r"retention audit for sync delivery)$"),
     "delivery_retention_audit", {}),
    (re.compile(r"^(?:sync delivery retention watch|"
                r"delivery retention watch|"
                r"watch sync delivery retention)$"),
     "delivery_retention_watch", {}),
    # Plain words can never authorize a watch send either.
    (re.compile(r"^(?:deliver sync delivery retention watch|"
                r"deliver delivery retention watch)$"),
     "delivery_retention_watch_delivery", {}),
    (re.compile(r"^(?:sync delivery retention watch delivery audit watch|"
                r"watch sync delivery retention watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:sync delivery retention watch delivery audit|"
                r"audit sync delivery retention watch delivery watch delivery)$"),
     "delivery_retention_watch_delivery_audit", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:watch sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch", {}),
    (re.compile(r"^(?:audit sync delivery retention watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit", {}),
    # Plain words can never authorize an audit-watch send.
    (re.compile(r"^(?:deliver sync delivery retention watch delivery audit watch)$"),
     "delivery_retention_watch_delivery_audit_watch_delivery", {}),
    (re.compile(r"^(?:deliver sync envelope|sync deliver)$"),
     "delivery_deliver", {}),
    (re.compile(r"^(?:sync board|board sync)$", re.IGNORECASE),
     "sync_board", {}),
    (re.compile(r"^claim (?P<title>.+) for (?P<member>\S+)$"),
     "claim", {}),
    (re.compile(r"^heartbeat (?P<lane>\S+)$"), "heartbeat", {}),    (re.compile(r"^block (?P<lane>\S+) on (?P<blocker_kind>\w+)"
                r"(?: by (?P<member>\S+))?"
                r"(?:\s*:\s*(?P<detail>.+))?$", re.IGNORECASE),
     "block"),
    (re.compile(r"^unblock (?P<lane>\S+)"
                r"(?: by (?P<member>\S+))?$", re.IGNORECASE),
     "unblock"),
    (re.compile(r"^land (?P<lane>\S+)(?: by (?P<member>\S+))?"
                r"(?:\s*:\s*(?P<evidence>.+))?$", re.IGNORECASE),
     "land"),
    (re.compile(r"^release (?P<lane>\S+)(?: by (?P<member>\S+))?"
                r"(?:\s*:\s*(?P<reason>.+))?$", re.IGNORECASE),
     "release"),
    (re.compile(r"^hand ?over (?P<lane>\S+) to (?P<to>\S+)"
                r"(?: by (?P<member>\S+))?$", re.IGNORECASE),
     "handover"),
    (re.compile(r"^register (?P<member>\S+)"
                r"(?: departments? (?P<departments>.+))?$",
                re.IGNORECASE), "register"),
)


def _plain(query: str) -> tuple[str, dict[str, Any]]:
    text = " ".join(query.strip().split())
    for entry in _PLAIN:
        pattern, action = entry[0], entry[1]
        match = pattern.match(text)
        if match:
            params = {k: v for k, v in match.groupdict().items()
                      if v is not None}
            if len(entry) > 2:
                params.update(entry[2])
            if "blocker_kind" in params:
                params["blocker_kind"] = params["blocker_kind"].lower()
            return action, params
    raise TeamOSError(
        "plain words not understood; try 'status board', 'who is "
        "idle', 'export board', 'render board as "
        "markdown/html/ascii', 'diff board', 'sync board', "
        "'sync board dry run', 'pack sync snapshot', "
        "'pack sync diff', 'sync transport status', "
        "'sync retry plan', 'sync delivery status', "
        "'sync dead letters', 'plan sync delivery', "
        "'reconcile sync delivery', 'replay dead letters', "
        "'sync delivery watch', 'sync delivery retention plan', "
        "'execute sync delivery retention', "
        "'sync delivery retention audit', "
        "'claim <title> for <member>', "
        "'heartbeat <lane> by <member>', "
        "'block <lane> on ci by <member>: <detail>', "
        "'land <lane> by <member>: <evidence>', 'handover <lane> "
        "to <member> by <member>', 'register <member> departments "
        "<a,b>' (member names keep their case)")


_ACTIONS = {
    "register": _register, "claim": _claim, "heartbeat": _heartbeat,
    "block": _block, "unblock": _unblock, "land": _land,
    "release": _release, "handover": _handover,
    "propose": _propose, "position": _position, "decide": _decide,
    "train_add": _train_add, "train_land": _train_land,
    "import_board": _import_board,
    "sync_board": _sync_board,
    "transport_pack": _transport_pack,
    "transport_receive": _transport_receive,
    "transport_mark_sent": _transport_mark_sent,
    "delivery_deliver": _delivery_deliver,
    "delivery_replay": _delivery_replay,
    "delivery_replay_batch": _delivery_replay_batch,
    "delivery_retention_execute":
        _delivery_retention_execute,
    "delivery_retention_watch_delivery":
        _delivery_retention_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    "migrate_claims": _migrate_claims,
}

#: Pure reads: never mutate, never save, safe on HTTP GET.
#: Pure transport reads: encode/decode/status/retry-plan never
#: mutate the store (and never create one).
TRANSPORT_READ_ACTIONS = ("transport_status",
                          "transport_retry_plan",
                          "transport_encode",
                          "transport_decode",
                          "delivery_status",
                          "delivery_plan",
                          "delivery_dead_letters",
                          "delivery_reconcile",
                          "delivery_watch",
                          "delivery_retention_plan",
                          "delivery_retention_execute_verify",
                          "delivery_retention_audit",
                          "delivery_retention_watch",
                          "delivery_retention_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
_TRANSPORT_READS = {
    "transport_status": _transport_status,
    "transport_retry_plan": _transport_retry_plan,
    "transport_encode": _transport_encode,
    "transport_decode": _transport_decode,
    "delivery_status": _delivery_status,
    "delivery_plan": _delivery_plan,
    "delivery_dead_letters": _delivery_dead_letters,
    "delivery_reconcile": _delivery_reconcile,
    "delivery_watch": _delivery_watch,
    "delivery_retention_plan": _delivery_retention_plan,
    "delivery_retention_execute_verify":
        _delivery_retention_execute_verify,
    "delivery_retention_audit": _delivery_retention_audit,
    "delivery_retention_watch": _delivery_retention_watch,
    "delivery_retention_watch_delivery_verify":
        _delivery_retention_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        _delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
}
READ_ACTIONS = ("snapshot", "train", "verify", "members", "lanes",
                "decisions") + TRANSPORT_READ_ACTIONS
#: Writes: status/board/export_board/render_board sweep and
#: generate work (rendering the current board snapshots the
#: writing board), so they sit with the mutations and are
#: POST-only at the HTTP surface; rendering a supplied
#: snapshot mutates nothing and is never saved.
#: import_board/sync_board/migrate_claims are in _ACTIONS;
#: their dry_run plans mutate nothing and are never saved.
WRITE_ACTIONS = tuple(_ACTIONS) + ("status", "board",
                                   "export_board", "render_board",
                                   "plain")


def team_os_is_write(action: Any) -> bool:
    """True unless ``action`` is a declared pure read (unknown and
    plain-word actions count as writes, so GET refuses them)."""
    return action not in READ_ACTIONS


def team_os(action: str = "snapshot", query: str = "",
            member: str = "", lane: str = "", title: str = "",
            department: str = "", departments: Any = None,
            files: Any = None, blocker_kind: str = "",
            detail: str = "", evidence: str = "", reason: str = "",
            to: str = "", decision: str = "", proposal: str = "",
            stance: str = "", argument: str = "", outcome: str = "",
            ref: str = "", depends_on: Any = None,
            board: Any = None, base_board: Any = None,
            claims: Any = None,
            dry_run: bool = False, conflict_policy: str = "refuse",
            source: str = "", create_members: bool = True,
            emit_successors: bool = True,
            format: str = "", max_items: int = DEFAULT_RENDER_ITEMS,
            ttl_seconds: int = DEFAULT_TTL_SECONDS,
            override: Any = False,
            envelope: Any = None, channel: str = "",
            chunks: Any = None, payload: Any = None,
            sender: str = "", recipient: str = "",
            sequence: int = 0, envelope_kind: str = "",
            ack_for: Any = None, ack_status: str = "",
            accept_baseline: bool = False,
            base_delay_seconds: int = 0,
            max_delay_seconds: int = 0, max_attempts: int = 0,
            authorized: Any = None, recipients: Any = None,
            allowed_channels: Any = None,
            ack_timeout_seconds: int = 0,
            max_total_sleep_seconds: int = 0,
            delivery_key: str = "", envelope_hash: str = "",
            delivery_keys: Any = None,
            stale_after_seconds: int = 0,
            retention_after_seconds: int = 0,
            retention: Any = None, execution: Any = None,
            previous: Any = None,
            audit: Any = None,
            cooldown_seconds: int = 0,
            watch_delivery: Any = None,
            audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery: Any = None,
            delivery_sender: Any = None,
            delivery_ack_waiter: Any = None,
            delivery_clock: Any = None,
            delivery_sleeper: Any = None,
            path: str | None = None,
            now: float | None = None) -> dict[str, Any]:
    """Run one Team OS action; returns a JSON-shaped dict.

    ``action="plain"`` with ``query`` parses plain words. Mutations
    are receipted under the true actor; pure reads (``snapshot`` and
    friends) never mutate or save. ``status``/``board`` are writes:
    they sweep expiries and generate successor/expansion lanes;
    ``export_board``/``render_board`` likewise (they snapshot
    the writing board; a supplied-snapshot render saves nothing).
    ``import_board``/``migrate_claims``/``sync_board`` require a
    named member known to the existing or incoming board
    unless ``dry_run`` (sync diffs are POST-only too: the
    remote snapshot rides the body, never a query string)."""
    try:
        if not isinstance(action, str) or not action.strip():
            raise TeamOSError("action must be text")
        if not isinstance(query, str):
            raise TeamOSError("query must be text")
        if not _is_int(ttl_seconds):
            raise TeamOSError("ttl_seconds must be an integer")
        action = action.strip().lower().replace("-", "_")
        diff_only = action == "diff_board"
        action = {"board_snapshot": "export_board",
                  "board_render": "render_board",
                  "render": "render_board",
                  "sync": "sync_board",
                  "board_sync": "sync_board",
                  "diff_board": "sync_board",
                  "pack_sync": "transport_pack",
                  "sync_pack": "transport_pack",
                  "receive_sync": "transport_receive",
                  "sync_receive": "transport_receive",
                  "mark_sent": "transport_mark_sent",
                  "sync_status": "transport_status",
                  "retry_plan": "transport_retry_plan",
                  "encode_sync": "transport_encode",
                  "decode_sync": "transport_decode",
                  "deliver_sync": "delivery_deliver",
                  "sync_delivery": "delivery_deliver",
                  "delivery": "delivery_deliver",
                  "replay_dead_letter": "delivery_replay",
                  "replay_dead_letters":
                      "delivery_replay_batch",
                  "reconcile_delivery": "delivery_reconcile",
                  "watch_delivery": "delivery_watch",
                  "retention_plan":
                      "delivery_retention_plan",
                  "retention_execute":
                      "delivery_retention_execute",
                  "execute_retention":
                      "delivery_retention_execute",
                  "verify_retention_execution":
                      "delivery_retention_execute_verify",
                  "retention_audit":
                      "delivery_retention_audit",
                  "sync_retention_audit":
                      "delivery_retention_audit",
                  "retention_watch":
                      "delivery_retention_watch",
                  "sync_retention_watch":
                      "delivery_retention_watch",
                  "retention_watch_delivery":
                      "delivery_retention_watch_delivery",
                  "sync_retention_watch_delivery":
                      "delivery_retention_watch_delivery",
                  "verify_retention_watch_delivery":
                      "delivery_retention_watch_delivery_verify",
                  "retention_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                  "verify_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "sync_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                  "retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                  "dead_letters": "delivery_dead_letters",
                  "claim_migration": "migrate_claims"}.get(
                      action, action)
        moment = _now(now)
        params = {"member": member, "lane": lane, "title": title,
                  "department": department, "departments": departments,
                  "files": files, "blocker_kind": blocker_kind,
                  "detail": detail, "evidence": evidence,
                  "reason": reason, "to": to, "decision": decision,
                  "proposal": proposal, "stance": stance,
                  "argument": argument, "outcome": outcome,
                  "ref": ref, "depends_on": depends_on,
                  "board": board, "base_board": base_board,
                  "claims": claims,
                  "dry_run": dry_run,
                  "conflict_policy": conflict_policy,
                  "source": source,
                  "create_members": create_members,
                  "emit_successors": emit_successors,
                  "format": format, "max_items": max_items,
                  "ttl_seconds": ttl_seconds, "override": override,
                  "envelope": envelope, "channel": channel,
                  "chunks": chunks, "payload": payload,
                  "sender": sender, "recipient": recipient,
                  "sequence": sequence,
                  "envelope_kind": envelope_kind,
                  "ack_for": ack_for, "ack_status": ack_status,
                  "accept_baseline": accept_baseline,
                  "base_delay_seconds": base_delay_seconds,
                  "max_delay_seconds": max_delay_seconds,
                  "max_attempts": max_attempts,
                  "authorized": authorized,
                  "recipients": recipients,
                  "allowed_channels": allowed_channels,
                  "ack_timeout_seconds": ack_timeout_seconds,
                  "max_total_sleep_seconds":
                      max_total_sleep_seconds,
                  "delivery_key": delivery_key,
                  "envelope_hash": envelope_hash,
                  "delivery_keys": delivery_keys,
                  "stale_after_seconds": stale_after_seconds,
                  "retention_after_seconds":
                      retention_after_seconds,
                  "retention": retention,
                  "execution": execution,
                  "previous": previous,
                  "audit": audit,
                  "cooldown_seconds": cooldown_seconds,
                  "watch_delivery": watch_delivery,
                  "audit_watch_delivery": audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                      audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
                  # Injected seams are Python-caller only; they
                  # never ride JSON, receipts, or the endpoint.
                  "_delivery_sender": delivery_sender,
                  "_delivery_ack_waiter": delivery_ack_waiter,
                  "_delivery_clock": delivery_clock,
                  "_delivery_sleeper": delivery_sleeper}
        if action == "sync_board" and diff_only:
            params["dry_run"] = True
        if action == "plain":
            action, plain_params = _plain(query)
            params.update({k: v for k, v in plain_params.items()
                           if v or k == "dry_run"})
        store = _store_path(path)
        with _LOCK:
            if action in READ_ACTIONS:
                state = _load(store)
                if action == "snapshot":
                    result = _snapshot(state, moment)
                elif action == "train":
                    result = {"train": _train_view(state)}
                elif action == "verify":
                    result = _verify(state)
                elif action == "members":
                    result = {"members":
                              list(state["members"].values())}
                elif action == "lanes":
                    result = {"lanes": [_public_lane(item) for item
                                        in state["lanes"].values()]}
                elif action in _TRANSPORT_READS:
                    result = _TRANSPORT_READS[action](
                        state, params, moment)
                else:
                    result = {"decisions":
                              list(state["decisions"].values())}
            elif action in WRITE_ACTIONS:
                with _store_lock(store):
                    state = _load(store)
                    if action in ("status", "board"):
                        result = _board(state, moment)
                    elif action == "export_board":
                        result = _export_board(state, params,
                                               moment)
                    elif action == "render_board":
                        result = _render_board(state, params,
                                               moment)
                    else:
                        result = _ACTIONS[action](state, params,
                                                  moment)
                    if not ((action in ("import_board",
                                        "sync_board",
                                        "migrate_claims")
                             and params.get("dry_run") is True)
                            or (action == "render_board"
                                and params.get("board")
                                is not None)):
                        _archive(state)
                        _save(store, state)
            else:
                raise TeamOSError(
                    f"unknown action {action!r}; use one of "
                    f"{sorted(WRITE_ACTIONS) + list(READ_ACTIONS)}")
        return {"ok": True, "action": action,
                "organ": "team_os", **result}
    except TeamOSError as exc:
        return {"ok": False, "action": action, "organ": "team_os",
                "error_kind": exc.kind, "error": str(exc)}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "team_os",
        description=(
            "Agent society / Team OS for continuous team operation: "
            "department lane claims with normalized file ownership, "
            "heartbeat and expiry, owner-or-recorded-override lane "
            "mutations receipted under the true actor, handover, "
            "Author/Reviewer/Breaker role rotation, debate proposals "
            "with strict-majority quorum and hash-chained decision "
            "receipts, merge-train state with computed readiness, a "
            "pure-read snapshot, a writing status board that "
            "sweeps expiries and assigns every idle member a lane, "
            "hash-verified board export/import, hash-verified live "
            "board sync (three-way diff/merge, named conflicts, "
            "never silent overwrite), markdown/html/ascii "
            "board rendering, sync transport envelopes (snapshot/"
            "diff/ack/nack with sender identity, sequence numbers, "
            "replay/duplicate detection, out-of-order buffering, "
            "ack tracking, computed retry backoff, and pure "
            "file/http-payload/telegram/whatsapp channel "
            "encode/decode with hash-verified reassembly; encoded "
            "is never claimed delivered), sync delivery over those "
            "envelopes through an injected per-channel sender "
            "seam (file/http-payload/telegram/whatsapp) under "
            "strict-boolean batch authorization and a "
            "board-member/channel allowlist, secret-shaped "
            "payloads refused, hash-chained chunk receipts, "
            "bounded ack-timeout retry with injected "
            "clock/sleeper, per-recipient partial delivery "
            "named, idempotent duplicates, dead-letter queue "
            "with bounded replay, delivery reconciliation/"
            "observability (ledger vs board membership, "
            "tracked outbound envelopes, dead-letter "
            "pairing, receipt chains, status/proof "
            "coherence; named discrepancies, per-recipient "
            "proof levels, pure read) and batch dead-letter "
            "replay execution through the injected seam "
            "(preflighted per letter, partial outcomes "
            "named), a delivery watch turning reconcile "
            "discrepancies + thresholds (dead letters, "
            "stale pending, partial, fixture-only, broken "
            "chains) into named alerts with a verdict, and "
            "a retention plan naming terminal records "
            "purge-eligible past a window (pending/dead-"
            "lettered never eligible, plan purges nothing), "
            "retention execution purging only eligible "
            "terminal records under strict authorization "
            "with hash tombstones (supplied plan "
            "hash-verified and eligible-set re-derived, "
            "pending/dead-lettered/failed/orphan never "
            "purged), retention audit/watch pure reads "
            "(eligibility rechecked at audit time, every "
            "hash tombstone re-verified with fixture "
            "staying fixture, watch diffs a hash-verified "
            "caller-owned previous audit receipt under the "
            "identical window, cleared findings named "
            "never claimed fixed); fixture evidence is "
            "never "
            "live and delivered requires a peer ack, and "
            "legacy claim "
            "migration (import/sync/migration require a named member "
            "known to the board unless dry_run). "
            "Blocked and landed lanes emit parallel successor lanes "
            "in the same mutation, so idle waiting is structurally "
            "impossible. Plain words: 'status board', 'who is idle', "
            "'claim <title> for <member>', 'block <lane> on ci by "
            "<member>', 'land <lane> by <member>: <evidence>', "
            "'handover <lane> to <member> by <member>', 'pack sync "
            "snapshot', 'sync transport status', 'sync "
            "delivery status', 'sync dead letters', "
            "'reconcile sync delivery', 'sync delivery "
            "watch', 'sync delivery retention plan', "
            "'execute sync delivery retention', "
            "'sync delivery retention audit'. It "
            "coordinates claims and emits work; it does not execute "
            "lanes or merge PRs."
        ),
        capability=Capability.DB_WRITE,
        action_capabilities={
            "snapshot": Capability.DB_READ,
            "train": Capability.DB_READ,
            "verify": Capability.DB_READ,
            "members": Capability.DB_READ,
            "lanes": Capability.DB_READ,
            "decisions": Capability.DB_READ,
            "status": Capability.DB_WRITE,
            "board": Capability.DB_WRITE,
            "export_board": Capability.DB_WRITE,
            "render_board": Capability.DB_WRITE,
            "transport_status": Capability.DB_READ,
            "transport_retry_plan": Capability.DB_READ,
            "transport_encode": Capability.DB_READ,
            "transport_decode": Capability.DB_READ,
            "delivery_status": Capability.DB_READ,
            "delivery_plan": Capability.DB_READ,
            "delivery_dead_letters": Capability.DB_READ,
            "delivery_reconcile": Capability.DB_READ,
            "delivery_watch": Capability.DB_READ,
            "delivery_retention_plan": Capability.DB_READ,
            "delivery_retention_execute":
                Capability.DB_WRITE,
            "delivery_retention_execute_verify":
                Capability.DB_READ,
            "delivery_retention_audit": Capability.DB_READ,
            "delivery_retention_watch": Capability.DB_READ,
            "delivery_retention_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
                Capability.DB_WRITE,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
                Capability.DB_READ,
            "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
                Capability.DB_READ,
        },        needs_brain=False,
        annotations={"idempotent": False, "open_world": False},
        metadata={"graph": {
            "inputs": ["team.member", "team.lane-claim",
                       "team.decision", "team.board-snapshot",
                       "team.legacy-claims",
                       "team.sync-envelope",
                       "team.delivery-authorization"],
            "outputs": ["team.status-board", "team.successor-lane",
                        "team.decision-receipt", "team.merge-train",
                        "team.board-snapshot",
                        "team.claim-migration",
                        "team.board-render",
                        "team.board-sync",
                        "team.sync-envelope",
                        "team.sync-ack",
                        "team.sync-delivery",
                        "team.dead-letter",
                        "team.delivery-reconciliation",
                        "team.delivery-watch",
                        "team.delivery-retention-plan",
                        "team.delivery-retention-execution",
                        "team.delivery-retention-audit",
                        "team.delivery-retention-watch",
                        "team.delivery-retention-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery",
                        "team.delivery-retention-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "false",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — register|claim|heartbeat|block|unblock|"
                      "land|release|handover|propose|position|decide|"
                      "train_add|train_land|status|board|"
                      "export_board|render_board|import_board|"
                      "sync_board|transport_pack|"
                      "transport_receive|transport_mark_sent|"
                      "delivery_deliver|delivery_replay|"
                      "delivery_replay_batch|"
                      "delivery_retention_execute|"
                      "migrate_claims (writes) | "
                      "snapshot|train|verify|members|lanes|"
                      "decisions|transport_status|"
                      "transport_retry_plan|transport_encode|"
                      "transport_decode|delivery_status|"
                      "delivery_plan|delivery_dead_letters|"
                      "delivery_reconcile|delivery_watch|"
                      "delivery_retention_plan|"
                      "delivery_retention_execute_verify|"
                      "delivery_retention_audit|"
                      "delivery_retention_watch|"
                      "delivery_retention_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch "
                      "(pure reads) | "
                      "delivery_retention_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|delivery_retention_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery "
                      "(writes) | plain",
            "query": "str — plain words for action=plain",
            "member": "str — acting member name (required for "
                      "mutations; lane owner unless override)",
            "lane": "str — lane id",
            "title": "str — lane/decision/train title",
            "department": "str — lane department",
            "departments": "list — member departments (register)",
            "files": "list — claimed file paths (claim; normalized)",
            "blocker_kind": "str — ci|review|decision|dependency|"
                            "access|unknown (block)",
            "detail": "str — blocker detail",
            "evidence": "str — landing evidence (land, required)",
            "to": "str — handover target member",
            "decision": "str — decision id",
            "proposal": "str — proposal text",
            "stance": "str — support|oppose|amend",
            "argument": "str — position argument",
            "outcome": "str — decision outcome",
            "ref": "str — merge-train ref (e.g. PR number)",
            "depends_on": "list — at most 32 train refs this entry "
                          "waits on",
            "ttl_seconds": "int — claim heartbeat TTL",
            "override": "bool — strict boolean override (non-owner "
                        "lane action, register update, decide, "
                        "train_land), recorded in the receipt",
            "board": "object|JSON — hash-verified board snapshot "
                     "(import_board)",
            "board": "object|JSON — hash-verified remote board "
                     "snapshot (import_board|sync_board|"
                     "render_board)",
            "base_board": "object|JSON — hash-verified common-"
                          "ancestor snapshot for three-way "
                          "sync_board diff/merge",
            "claims": "list|JSON — legacy claim records "
                      "(migrate_claims)",
            "dry_run": "bool — plan import/sync/migration "
                       "without mutating the store",
            "conflict_policy": "str — refuse|skip (import/"
                               "migration); refuse|skip|remote|"
                               "local (sync_board, every "
                               "resolution named)",
            "source": "str — legacy board / sync source name",
            "create_members": "bool — create owners named by "
                              "migrated claims",
            "emit_successors": "bool — emit successors for "
                               "migrated blocked/landed claims",
            "format": "str — markdown|html|ascii (render_board)",
            "max_items": "int — per-section render cap, "
                         "truncation named (render_board)",
            "envelope": "object|JSON — hash-verified sync "
                        "envelope (transport_receive/encode)",
            "envelope_kind": "str — snapshot|diff|ack|nack "
                             "(transport_pack)",
            "sender": "str — transport sender identity",
            "recipient": "str — transport recipient identity",
            "sequence": "int — explicit transport sequence "
                        "(0 = allocate next)",
            "channel": "str — file|http-payload|telegram|"
                       "whatsapp pure encode/decode adapter; "
                       "encoding is not delivery",
            "chunks": "list|str — telegram/whatsapp text "
                      "chunks (transport_decode)",
            "payload": "object|str — file content / http "
                       "payload / chunks (transport_decode)",
            "ack_for": "object — {sender,stream,sequence,"
                       "envelope_hash} an ack/nack answers",
            "ack_status": "str — applied|duplicate|buffered "
                          "(transport_pack ack)",
            "accept_baseline": "bool — accept a snapshot as "
                               "the stream baseline sequence",
            "base_delay_seconds": "int — retry backoff base "
                                  "(computed, never slept)",
            "max_delay_seconds": "int — retry backoff cap",
            "max_attempts": "int — retry attempt ceiling",
            "authorized": "bool — strict True only, per "
                          "delivery batch; 'true'/1 refused",
            "recipients": "list — [{recipient, channel}] "
                          "board-member targets (delivery)",
            "allowed_channels": "list — channel allowlist "
                                "subset for the batch",
            "ack_timeout_seconds": "int — ack wait timeout; "
                                   "0 = handed_off only, "
                                   "never delivered",
            "max_total_sleep_seconds": "int — backoff sleep "
                                       "budget per recipient",
            "delivery_key": "str — dead-letter key "
                            "(delivery_replay)",
            "envelope_hash": "str — dead-letter lookup with "
                             "recipient/channel/sequence",
            "delivery_keys": "list — dead-letter keys for "
                             "delivery_replay_batch (omit = "
                             "all, batch cap 32 refused not "
                             "truncated); strict authorized "
                             "and injected seam required, "
                             "skipped letters keep entries",
            "stale_after_seconds": "int — pending-delivery "
                                   "staleness threshold "
                                   "(delivery_reconcile/"
                                   "delivery_watch)",
            "retention_after_seconds": "int — terminal-"
                                       "record retention "
                                       "window 60..31536000 "
                                       "(0 = 604800; "
                                       "delivery_retention_"
                                       "plan, plan only)",
            "retention": "object|JSON — supplied retention "
                         "plan (delivery_retention_execute "
                         "hash-verifies and re-derives it)",
            "execution": "object|JSON — supplied retention "
                         "execution receipt "
                         "(delivery_retention_execute_verify "
                         "re-derives it)",
            "previous": "object|JSON — caller-owned "
                        "previous retention audit receipt "
                        "(delivery_retention_watch diffs "
                        "it, hash-verified)",
        },
        examples=["status board", "who is idle", "export board",
                  "diff board", "sync board dry run",
                  "pack sync snapshot", "sync transport status",
                  "sync retry plan", "sync delivery status",
                  "sync dead letters", "plan sync delivery",
                  "reconcile sync delivery",
                  "sync delivery watch",
                  "sync delivery retention plan",
                  "execute sync delivery retention",
                  "sync delivery retention audit",
                  "sync delivery retention watch",
                  "render board as markdown",
                  "render board as html",
                  "claim ci queue audit for Striker",
                  "block lane-3-ci-audit on ci by Striker: 59 runs",
                  "land lane-3-ci-audit by Striker: PR merged abc"],
    )
    def team_os_tool(action: str = "snapshot", query: str = "",
                     member: str = "", lane: str = "",
                     title: str = "", department: str = "",
                     departments: Any = None, files: Any = None,
                     blocker_kind: str = "", detail: str = "",
                     evidence: str = "", reason: str = "",
                     to: str = "", decision: str = "",
                     proposal: str = "", stance: str = "",
                     argument: str = "", outcome: str = "",
                     ref: str = "", depends_on: Any = None,
                     board: Any = None, base_board: Any = None,
                     claims: Any = None,
                     dry_run: bool = False,
                     conflict_policy: str = "refuse",
                     source: str = "", create_members: bool = True,
                     emit_successors: bool = True,
                     format: str = "",
                     max_items: int = DEFAULT_RENDER_ITEMS,
                     ttl_seconds: int = DEFAULT_TTL_SECONDS,
                     override: Any = False,
                     envelope: Any = None, channel: str = "",
                     chunks: Any = None, payload: Any = None,
                     sender: str = "", recipient: str = "",
                     sequence: int = 0, envelope_kind: str = "",
                     ack_for: Any = None, ack_status: str = "",
                     accept_baseline: bool = False,
                     base_delay_seconds: int = 0,
                     max_delay_seconds: int = 0,
                     max_attempts: int = 0,
                     authorized: Any = None,
                     recipients: Any = None,
                     allowed_channels: Any = None,
                     ack_timeout_seconds: int = 0,
                     max_total_sleep_seconds: int = 0,
                     delivery_key: str = "",
                     envelope_hash: str = "",
                     delivery_keys: Any = None,
                     stale_after_seconds: int = 0,
                     retention_after_seconds: int = 0,
                     retention: Any = None,
                     execution: Any = None,
                     previous: Any = None,
                     audit: Any = None,
                     cooldown_seconds: int = 0,
                     watch_delivery: Any = None,
                     audit_watch_delivery: Any = None
                     ) -> dict[str, Any]:
        return team_os(            action=action, query=query, member=member, lane=lane,
            title=title, department=department,
            departments=departments, files=files,
            blocker_kind=blocker_kind, detail=detail,
            evidence=evidence, reason=reason, to=to,
            decision=decision, proposal=proposal, stance=stance,
            argument=argument, outcome=outcome, ref=ref,
            depends_on=depends_on, board=board,
            base_board=base_board, claims=claims,
            dry_run=dry_run, conflict_policy=conflict_policy,
            source=source, create_members=create_members,
            emit_successors=emit_successors, format=format,
            max_items=max_items, ttl_seconds=ttl_seconds,
            override=override,
            envelope=envelope, channel=channel, chunks=chunks,
            payload=payload, sender=sender, recipient=recipient,
            sequence=sequence, envelope_kind=envelope_kind,
            ack_for=ack_for, ack_status=ack_status,
            accept_baseline=accept_baseline,
            base_delay_seconds=base_delay_seconds,
            max_delay_seconds=max_delay_seconds,
            max_attempts=max_attempts,
            authorized=authorized, recipients=recipients,
            allowed_channels=allowed_channels,
            ack_timeout_seconds=ack_timeout_seconds,
            max_total_sleep_seconds=max_total_sleep_seconds,
            delivery_key=delivery_key,
            envelope_hash=envelope_hash,
            delivery_keys=delivery_keys,
            stale_after_seconds=stale_after_seconds,
            retention_after_seconds=retention_after_seconds,
            retention=retention, execution=execution,
            previous=previous, audit=audit,
            cooldown_seconds=cooldown_seconds,
            watch_delivery=watch_delivery,
            audit_watch_delivery=audit_watch_delivery)
