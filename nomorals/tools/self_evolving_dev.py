"""Self-evolving Dev organ: capability-gap discovery, experiment
design, candidate proposals, evaluator receipts and learned memory.

This organ composes evidence the system already knows how to
produce -- registry snapshots, graph declarations, proof levels,
incidents, failed requests and goal capabilities -- into the next
improvement cycle. It is deliberately not another evolution loop:
``agents/evolution.py`` evolves agents, anticipation self-evolution
builds curricula and change gates, capability-ladder runs claim
attempts, and self-improvement experiments store runs. None of
those expose one plain-word Devon surface that answers, from a
snapshot: where are we weak, what experiment would prove a fix,
what exact candidate change should a human/team review, did the
evidence actually earn promotion, and what did we learn last time?

Hard bounds, stated in every relevant output:

* Propose and evaluate only. Nothing here merges, deploys, edits
  code, or silently promotes a candidate. The strongest verdict is
  ``promote_to_review``.
* No unproven gains. A gain is claimed only when integer
  successes/trials evidence at or above the hard minimum-trials
  floor (10, or 30 for live proof -- a caller may raise the floor,
  never lower it), regression and breaker gates, proof level, a
  proposal bound to its receipt, and candidate/expected exact-head
  SHA equality all pass; otherwise the verdict names why not.
  Rates without trials, successes above trials, zero trials and
  unknown proof values are refused, never clamped or downgraded.
* Receipts are unsigned tamper-evidence, not provenance. A receipt
  hash binds a payload (proposal, evaluation, lesson) so later
  alteration is detectable, but anyone can mint a self-consistent
  receipt: ``signed`` and ``provenance_verified`` are always
  False, and a caller boolean such as ``exact_head_measured`` is
  never accepted as evidence. External proof (exact-head CI,
  reviewer seam clear, live tap-through) stays owed outside.
* Deterministic and local, except ``live_run``: that action
  fetches one allowlisted public HTTPS JSON source (a PyPI package
  or a GitHub repository, built from a fixed template -- never a
  caller-supplied URL, header or credential), derives its cases
  from the fetched payload, and earns ``proof_level=live`` only
  on a successful real fetch (an injected fetcher earns at most
  ``fixture``). Any fetch failure is a named rung-down
  inconclusive, never a faked live claim. No model or file state.
  The learned-chain memory is caller-owned JSON, chain-validated
  before append and on recall, capped at 500 lessons (appending
  to a full memory refuses). Secret-shaped keys and secret-shaped
  values are refused by pattern scan over the full input; that
  scan is a refusal net, not a proof that no secret can be
  encoded past it, and refused values are never echoed.
* Bounded inputs refuse named, never clamp and never crash:
  nesting depth, node/string totals, field lengths and limits
  are validated iteratively on every exported function.
* Unknown stays unknown. Missing graph dimensions, proof levels
  and capabilities are gaps to measure, never defaults dressed as
  facts.
* ``promotion_packet`` assembles the review packet for one
  experiment -- evaluator evidence (recomputed from raw evidence
  when supplied, never a caller-claimed verdict), the proof level
  the source evidence actually earns (an injected fetcher caps
  at ``fixture``; ``live`` needs network source evidence tied to
  a verified run receipt), deliver the re-derived execution watch summary through an injected sender under strict authorization (allowlisted targets, dedupe/cooldown from hash-verified prior receipts, bounded retry/dead-letter replay, fixture stays fixture, ack is evidence never the finding fixed, verify re-derives), audit/watch the watch delivery receipts as pure reads (closed-vocabulary findings, fixture-as-live/fixed/merge/raw-leak critical, cleared named never fixed, merge_authorized=false), audit/watch the execution receipt read-only (hash chain, recount, authorization evidence and post-execution reconcile re-derived; fixture-as-live, ack-as-fixed and merge-authorized critical; cleared findings named never fixed), the exact-head measurement
  requirement, breaker cases, the census recount, risk/rollback
  and a reviewer checklist. Missing evidence is named and the
  verdict is ``inconclusive``; the strongest verdict remains
  ``promote_to_review`` and ``merge_authorized`` is always
  ``False``, whatever the caller claims.
* ``review_board`` convenes Author/Reviewer/Breaker seats over
  a promotion packet: per-requirement verdicts bound to the
  packet hash and exact head, a quorum floor the caller cannot
  lower (two non-author approvals incl. one breaker; the
  author can never break their own packet), dissent recorded
  hash-chained and blocking, stale-head verdicts invalidated,
  and a tamper-evident export that ``review_board_import``
  verifies by recomputation. Strongest board decision is
  ``promote_to_review``; ``changes_requested`` and ``rejected``
  are the other outcomes, and merge is never authorised.
* Board transport moves that board between Muses/hosts as a
  hash-verified envelope (packet hash, exact head, board-state
  hash, sender, sequence chain, issued/expiry) with chunk
  codecs for file/http/telegram/whatsapp-sized messages.
  Decoding re-runs the board rules before applying anything,
  names duplicate/replay/out-of-order/expired/stale outcomes,
  and issues ack/nack receipts. The organ performs no external
  send: encoded is not handed off, handed off (a caller claim)
  is not received, and received is not applied.
* Board delivery is the send successor: chunks move only
  through a sender callable injected in code per channel, under
  a grant bound to the envelope hash/recipient/channel plus
  sender/recipient/channel allowlists. Chunk receipts are
  hash-chained, ack timeout and bounded retry run on an
  injected clock, partial delivery and dead letters are named
  with a replay plan, and fixture evidence never advances
  proof past encoded. Status/replay-plan are pure reads;
  deliver/ack are writes. Merge is never authorised.
* Board delivery reconciliation is the observability
  successor: ``board_delivery_reconcile`` re-verifies a whole
  caller-owned delivery ledger by recomputation and names
  duplicate identities, sequence conflicts, fixture proof
  claims, proof without a verified ack, dead-letter pairing,
  stale pending acks and expected-target gaps in a closed
  vocabulary; ``board_delivery_reconcile_verify`` re-derives
  it and names drift. Pure reads over POST; observation
  upgrades no proof and repairs nothing.
* Board delivery remediation is the plan successor:
  ``board_delivery_remediation_plan`` turns reconcile findings
  into ordered, owned next actions in a closed vocabulary
  (quarantine, downgrade proof claim, replay failed chunks,
  await/replay ack, deliver missing target, re-encode);
  steps that would resend/replay name the strict
  authorization and sender injected in code they still
  require, an ack is never the finding fixed until
  re-reconciled, and ``board_delivery_remediation_verify``
  re-derives the plan and names drift. Pure reads over POST;
  planning executes nothing and upgrades no proof.
* Board delivery remediation execution is the execute
  successor: ``board_delivery_remediation_execute`` runs
  only the plan steps marked requires_strict_grant whose
  action kind is replay/deliver-shaped, through
  board_delivery_deliver under strict-boolean authorization,
  a fresh grant bound to the envelope, allowlists and a
  sender callable injected in code (plain words/HTTP have
  no seam and can never authorize); a supplied plan must
  hash-verify and re-derive first, every other step is
  skipped named with its record intact, and an ack is
  evidence never the finding fixed -- the receipt carries
  a post-execution re-reconcile and fixed is never claimed.
  ``board_delivery_remediation_execute_verify`` re-derives
  the receipt and post-execution reconcile, naming drift.
* Board remediation execute audit/watch is the read-only
  successor: ``board_delivery_remediation_execute_audit``
  re-derives the hash chain, outcome recount, verdict,
  post-execution re-reconcile and supplied authorization
  evidence (strict boolean, bound grant, allowlists);
  fixture-as-live, ack-as-fixed and merge-authorized are
  critical in a closed finding vocabulary.
  ``board_delivery_remediation_execute_watch`` diffs a
  hash-verified previous audit against the audit
  re-derived now, cleared findings named never fixed, and
  ``board_delivery_remediation_execute_audit_verify``
  re-derives an audit receipt naming drift. Pure reads
  over POST; none executes, sends or authorizes.
* Board remediation execute watch delivery is the delivery
  seam successor: ``board_delivery_remediation_execute_
  watch_delivery`` re-derives the watch from the hash-
  verified previous audit and hands its summary payload
  (hashes, verdicts, events, counts -- never raw records)
  to allowlisted recipient/channel targets only through a
  sender callable injected in code under strict-boolean
  authorization, with dedupe/cooldown from hash-verified
  prior receipts, bounded retry and dead-letter replay
  plans; plain words/HTTP have no seam and can never
  authorize or send. Fixture stays fixture, handed_off is
  not delivered, ack != fixed, cleared != fixed,
  merge_authorized/fixed_claimed always false.
  ``board_delivery_remediation_execute_watch_delivery_
  verify`` is a pure read re-deriving the receipt.
* Board watch delivery audit/watch is the pure-read
  successor over those receipts:
  ``board_delivery_remediation_execute_watch_delivery_
  audit`` re-derives hash/chain/recount/verdict naming
  closed-vocabulary findings (fixture-as-live, fixed/
  merge claims, raw payload leaks critical), and
  ``..._audit_watch`` diffs a hash-verified previous
  delivery-audit receipt against the audit re-derived
  now. Neither sends/mutates/saves; cleared != fixed,
  ack != fixed, merge_authorized/fixed_claimed false.
* Board audit watch delivery is the delivery successor:
  ``board_delivery_remediation_execute_watch_delivery_
  audit_watch_delivery`` re-derives the audit watch
  (hash-verified previous delivery-audit receipt plus
  watch delivery receipt supplied again; a supplied
  audit watch is never trusted) and hands its summary
  payload (hashes, verdicts, events, counts -- never
  raw records) to allowlisted targets only through a
  sender injected in code under strict-boolean
  authorization, dedupe/cooldown from hash-verified
  prior receipts, bounded retry/dead-letter replay;
  ``..._audit_watch_delivery_verify`` is a pure read.
  Plain words/HTTP have no seam, name
  sender_not_injected, never fake a send; fixture !=
  live, ack/cleared != fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit/watch is the pure-
  read successor: ``board_delivery_remediation_
  execute_watch_delivery_audit_watch_delivery_audit``
  re-derives the audit watch delivery receipt (hash,
  outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit receipt against the audit
  re-derived now. Neither sends, mutates or saves;
  ack/cleared != fixed, fixture != live, handed_off
  != delivered, merge_authorized/fixed_claimed false.
* Board audit watch delivery audit watch delivery is
  the delivery successor: ``board_delivery_
  remediation_execute_watch_delivery_audit_watch_
  delivery_audit_watch_delivery`` re-derives the audit
  watch (hash-verified previous audit-watch-delivery-
  audit receipt plus audit watch delivery receipt
  supplied again; a supplied audit watch is never
  trusted) and hands its summary payload (hashes,
  verdicts, events, counts -- never raw records) to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization,
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; ``..._verify``
  is a pure read. Plain words/HTTP have no seam, name
  sender_not_injected, never fake a send; fixture !=
  live, ack/cleared != fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery
  audit/watch is the pure-read successor:
  ``board_delivery_remediation_execute_watch_delivery_
  audit_watch_delivery_audit_watch_delivery_audit``
  re-derives the audit-watch-delivery audit-watch
  delivery receipt (hash, outcome chain, recount,
  verdict, summary-only payload) naming closed-
  vocabulary findings -- fixture-as-live, fixed/merge
  claims and raw payload leaks critical; dead letters,
  sender_not_injected and suppressed repeats named,
  never upgraded. ``..._audit_watch`` diffs a hash-
  verified previous audit-watch-delivery-audit-watch-
  delivery-audit receipt against the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit
  watch delivery is the delivery successor over the
  audit/watch receipts: the audit watch is re-derived
  now from the hash-verified previous audit-watch-
  delivery-audit-watch-delivery-audit receipt plus the
  audit-watch-delivery audit-watch delivery receipt
  supplied again (a supplied audit watch is never
  trusted) and its summary payload (hashes, verdicts,
  events, counts -- never raw records) is handed to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization, with
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; verify is a pure
  read. Plain words/HTTP name sender_not_injected and
  never fake a send; fixture != live, ack/cleared !=
  fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit
  watch delivery audit/watch is the pure-read successor:
  ``board_delivery_remediation_execute_watch_delivery_
  audit_watch_delivery_audit_watch_delivery_audit_watch_
  delivery_audit`` re-derives the audit-watch-delivery
  audit-watch-delivery audit-watch delivery receipt
  (hash, outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit receipt against the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit
  watch delivery is the delivery successor over the
  audit/watch receipts: the audit watch is re-derived
  now from the hash-verified previous audit-watch-
  delivery-audit-watch-delivery-audit receipt plus the
  audit-watch-delivery audit-watch delivery receipt
  supplied again (a supplied audit watch is never
  trusted) and its summary payload (hashes, verdicts,
  events, counts -- never raw records) is handed to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization, with
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; verify is a pure
  read. Plain words/HTTP name sender_not_injected and
  never fake a send; fixture != live, ack/cleared !=
  fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit/watch is the
  pure-read successor: ``board_delivery_remediation_
  execute_watch_delivery_audit_watch_delivery_audit_
  watch_delivery_audit_watch_delivery_audit_watch_
  delivery_audit`` re-derives the audit-watch-delivery
  audit-watch-delivery audit-watch-delivery audit-watch
  delivery receipt
  (hash, outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit receipt against
  the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery is the delivery
  successor over the
  audit/watch receipts: the audit watch is re-derived
  now from the hash-verified previous audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-
  audit receipt plus the audit-watch-delivery audit-
  watch-delivery audit-watch delivery receipt
  supplied again (a supplied audit watch is never
  trusted) and its summary payload (hashes, verdicts,
  events, counts -- never raw records) is handed to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization, with
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; verify is a pure
  read. Plain words/HTTP name sender_not_injected and
  never fake a send; fixture != live, ack/cleared !=
  fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery audit/watch is the
  pure-read successor: ``board_delivery_remediation_
  execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_
  watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_
  delivery_audit`` re-derives the audit-watch-delivery-audit-watch-delivery
  audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery audit-watch
  delivery receipt
  (hash, outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit receipt against
  the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery is the delivery
  successor over the
  audit/watch receipts: the audit watch is re-derived
  now from the hash-verified previous audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
  audit receipt plus the audit-watch-delivery-audit-watch-delivery audit-
  watch-delivery audit-watch delivery receipt
  supplied again (a supplied audit watch is never
  trusted) and its summary payload (hashes, verdicts,
  events, counts -- never raw records) is handed to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization, with
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; verify is a pure
  read. Plain words/HTTP name sender_not_injected and
  never fake a send; fixture != live, ack/cleared !=
  fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch is the
  pure-read successor: ``board_delivery_remediation_
  execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_
  watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_
  delivery_audit`` re-derives the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch
  delivery receipt
  (hash, outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt against
  the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery audit watch delivery is the delivery
  successor over the
  audit/watch receipts: the audit watch is re-derived
  now from the hash-verified previous audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
  audit receipt plus the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-
  watch-delivery audit-watch delivery receipt
  supplied again (a supplied audit watch is never
  trusted) and its summary payload (hashes, verdicts,
  events, counts -- never raw records) is handed to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization, with
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; verify is a pure
  read. Plain words/HTTP name sender_not_injected and
  never fake a send; fixture != live, ack/cleared !=
  fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch is the
  pure-read successor: ``board_delivery_remediation_
  execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_
  watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_
  delivery_audit`` re-derives the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch
  delivery receipt
  (hash, outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt against
  the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery is the delivery
  successor over the
  audit/watch receipts: the audit watch is re-derived
  now from the hash-verified previous audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
  audit receipt plus the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-
  watch-delivery audit-watch delivery receipt
  supplied again (a supplied audit watch is never
  trusted) and its summary payload (hashes, verdicts,
  events, counts -- never raw records) is handed to
  allowlisted targets only through a sender injected
  in code under strict-boolean authorization, with
  dedupe/cooldown from hash-verified prior receipts,
  bounded retry/dead-letter replay; verify is a pure
  read. Plain words/HTTP name sender_not_injected and
  never fake a send; fixture != live, ack/cleared !=
  fixed, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
* Board audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit
  watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch is the
  pure-read successor: ``board_delivery_remediation_
  execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_
  watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_
  delivery_audit`` re-derives the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch
  delivery receipt
  (hash, outcome chain, recount, verdict, summary-only
  payload) naming closed-vocabulary findings --
  fixture-as-live, fixed/merge claims and raw payload
  leaks critical; dead letters, sender_not_injected
  and suppressed repeats named, never upgraded.
  ``..._audit_watch`` diffs a hash-verified previous
  audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
  delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt against
  the audit re-derived
  now from the delivery receipt supplied again.
  Neither sends, mutates or saves; ack/cleared !=
  fixed, fixture != live, handed_off != delivered,
  merge_authorized/fixed_claimed always false.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import math
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

__all__ = [
    "design_experiment", "discover_gaps", "evaluate_candidate",
    "promotion_packet", "propose_candidate", "recall_lessons",
    "review_board", "review_board_import",
    "board_transport_encode", "board_transport_decode",
    "board_transport_receipt", "board_delivery_deliver",
    "board_delivery_status", "board_delivery_replay_plan",
    "board_delivery_ack", "board_delivery_reconcile",
    "board_delivery_reconcile_verify",
    "board_delivery_remediation_plan",
    "board_delivery_remediation_verify",
    "board_delivery_remediation_execute",
    "board_delivery_remediation_execute_verify",
    "board_delivery_remediation_execute_audit",
    "board_delivery_remediation_execute_watch",
    "board_delivery_remediation_execute_audit_verify",
    "board_delivery_remediation_execute_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
    "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
    "remember_lesson",
    "run_experiment", "run_live_experiment", "self_evolving_dev",
    "verify_receipt",
    "register",
]

_MAX_TOOLS = 2000
_MAX_GOALS = 200
_MAX_FAILURES = 500
_MAX_MEMORY = 500
_MAX_CASES = 200
_MAX_RULES = 64
_MAX_ROUNDS = 10
_MAX_VARIANT_TRIALS = 2000
_RUN_OPS = ("eq", "ne", "in", "contains", "gte", "lte", "exists")
_LIVE_MAX_BYTES = 1048576
_LIVE_MIN_BYTES = 1024
_LIVE_MAX_TIMEOUT = 10.0
_LIVE_MIN_TIMEOUT = 0.1
# Fixed allowlist templates: the caller names a package or a repo,
# never a URL. Hosts are exactly these two public JSON services.
_LIVE_TEMPLATES = {
    "pypi_package": "https://pypi.org/pypi/{package}/json",
    "github_repo": "https://api.github.com/repos/{owner}/{repo}",
}
_LIVE_AUTO_CHECKS = {
    "pypi_package": ("info.name", "info.version", "info.summary",
                     "info.requires_python", "info.project_urls",
                     "urls", "releases", "last_serial"),
    "github_repo": ("full_name", "default_branch", "private",
                    "archived", "stargazers_count", "forks_count",
                    "open_issues_count", "language", "created_at",
                    "updated_at"),
}
_PACKAGE_NAME = re.compile(
    r"^(?:[A-Za-z0-9]|[A-Za-z0-9][A-Za-z0-9._-]*[A-Za-z0-9])$")
_GITHUB_OWNER = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_GITHUB_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_FIELD_PATH = re.compile(r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
_MAX_TEXT = 4000
_MAX_JSON_CHARS = 262144
_MAX_DEPTH = 32
_MAX_NODES = 200000
_MAX_STRING = 100000
_MAX_TOTAL_CHARS = 2000000
_MAX_LIST = 10000
_MAX_DICT = 1000
_MAX_TRIALS = 10000000
_GRAPH_DIMS = ("inputs", "outputs", "cost", "latency",
               "idempotency", "surfaces")
_PROOF_RANK = {"unknown": 0, "tree": 1, "fixture": 2,
               "local": 3, "live": 4}
#: Hard minimum-trials floor by required proof. The experiment
#: design uses the same numbers; a caller-supplied minimum below
#: the floor is refused, so zero-evidence promotion is impossible
#: by construction rather than by caller honesty.
_TRIAL_FLOOR = {"unknown": 10, "tree": 10, "fixture": 10,
                "local": 10, "live": 30}
_SECRET_KEY = re.compile(
    r"(api[_-]?key|access[_-]?key|secret|token|password|passwd|"
    r"passphrase|credential|private[_-]?key|authorization|cookie|"
    r"session|bearer|jwt|ssh[_-]?key|signing[_-]?key|"
    r"(^|[_-])auth($|[_-](key|token|header|value|secret|"
    r"credential))|(^|[_-])(pwd|pass)($|[_-]))", re.I)
_SECRET_VALUE = re.compile(
    r"(-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|\bsk-[A-Za-z0-9_-]{16,}"
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"\.[A-Za-z0-9_-]{10,}"
    r"|(?i:\b(?:api[_-]?key|access[_-]?token|auth|bearer|pwd|"
    r"password|passwd|secret|token)\s*[:=]\s*\S+))")
_NAME = re.compile(r"^[A-Za-z0-9_.:/-]{1,160}$")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_GAP_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_HEAD_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_VERDICTS = ("promote_to_review", "reject", "inconclusive")
_PROVENANCE = {
    "signed": False,
    "provenance_verified": False,
    "receipt_kind": "tamper_evidence_only_unsigned",
    "note": "hash binding detects alteration; it does not "
            "authenticate who produced the evidence",
}


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def _hash(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _receipt(kind: str, payload: Any, previous: str = "") -> dict[str, Any]:
    body = {"kind": kind, "previous": previous,
            "payload_hash": _hash(payload)}
    return {**body, "receipt_hash": _hash(body)}


def _validate_structure(value: Any, label: str) -> str | None:
    """Iteratively bound depth/size and refuse secret shapes.

    The whole input is scanned (no prefix slice), with an explicit
    stack so deeply nested objects refuse named instead of raising
    RecursionError. Error messages name the input and the refusal
    class only -- never the refused key or value.
    """
    stack: list[tuple[Any, int]] = [(value, 0)]
    nodes = 0
    chars = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > _MAX_NODES:
            return f"{label} exceeds {_MAX_NODES} total values"
        if depth > _MAX_DEPTH:
            return f"{label} nesting exceeds {_MAX_DEPTH} levels"
        if isinstance(item, dict):
            if len(item) > _MAX_DICT:
                return f"{label} object exceeds {_MAX_DICT} keys"
            for key, sub in item.items():
                if not isinstance(key, str):
                    return f"{label} object keys must be strings"
                if len(key) > 200:
                    return f"{label} object key exceeds 200 chars"
                if _SECRET_KEY.search(key):
                    return f"secret-shaped key refused in {label}"
                chars += len(key)
                stack.append((sub, depth + 1))
        elif isinstance(item, (list, tuple)):
            if len(item) > _MAX_LIST:
                return f"{label} list exceeds {_MAX_LIST} items"
            stack.extend((sub, depth + 1) for sub in item)
        elif isinstance(item, str):
            if len(item) > _MAX_STRING:
                return f"{label} string exceeds {_MAX_STRING} chars"
            chars += len(item)
            if _SECRET_VALUE.search(item):
                return f"secret-shaped value refused in {label}"
        elif isinstance(item, bool) or item is None:
            pass
        elif isinstance(item, int):
            pass
        elif isinstance(item, float):
            if not math.isfinite(item):
                return f"{label} numbers must be finite"
        else:
            return (f"{label} values must be JSON-shaped, "
                    f"got {type(item).__name__}")
        if chars > _MAX_TOTAL_CHARS:
            return f"{label} exceeds {_MAX_TOTAL_CHARS} total chars"
    return None


def _coerce(value: Any, label: str, default: Any) -> tuple[Any, str | None]:
    if value in (None, ""):
        return default, None
    if isinstance(value, str):
        if len(value) > _MAX_JSON_CHARS:
            return None, f"{label} exceeds {_MAX_JSON_CHARS} chars"
        try:
            value = json.loads(value)
        except RecursionError:
            return None, f"{label} nesting exceeds {_MAX_DEPTH} levels"
        except json.JSONDecodeError as exc:
            return None, f"{label} is not valid JSON: {exc.msg}"
    problem = _validate_structure(value, label)
    if problem:
        return None, problem
    return value, None


def _is_int(value: Any) -> bool:
    return type(value) is int


def _limit(value: Any) -> tuple[int | None, str | None]:
    if not _is_int(value):
        return None, "limit must be an integer, refused not coerced"
    if not 1 <= value <= 50:
        return None, "limit must be 1..50, refused not clamped"
    return value, None


def _bounded_str(value: Any, label: str, cap: int,
                 pattern: re.Pattern[str] | None = None,
                 ) -> tuple[str | None, str | None]:
    if not isinstance(value, str) or not value.strip():
        return None, f"{label} must be a non-empty string"
    text = value.strip()
    if len(text) > cap:
        return None, f"{label} exceeds {cap} chars, refused not truncated"
    if pattern is not None and not pattern.match(text):
        return None, f"{label} has an invalid shape"
    return text, None


def _strings(value: Any, label: str, cap: int = 100,
             cap_len: int = 240) -> tuple[list[str] | None, str | None]:
    if value is None:
        return [], None
    if isinstance(value, str):
        raw: list[Any] = re.split(r"[,\n]", value)
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        return None, f"{label} must be a string or list of strings"
    if len(raw) > cap:
        return None, f"{label} exceeds {cap} items, refused not truncated"
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            return None, f"{label} items must be strings"
        text = item.strip()
        if not text:
            continue
        if len(text) > cap_len:
            return None, (f"{label} item exceeds {cap_len} chars, "
                          "refused not truncated")
        if text not in out:
            out.append(text)
    return out, None


def _proof(value: Any, label: str) -> tuple[str | None, str | None]:
    if not isinstance(value, str) or value.strip().lower() not in _PROOF_RANK:
        return None, (f"{label} must be one of "
                      f"{'|'.join(_PROOF_RANK)}, refused not downgraded")
    return value.strip().lower(), None


def _count(value: Any, label: str, cap: int = _MAX_TRIALS,
           ) -> tuple[int | None, str | None]:
    if not _is_int(value):
        return None, f"{label} must be an integer, refused not coerced"
    if value < 0:
        return None, f"{label} must be >= 0"
    if value > cap:
        return None, f"{label} exceeds {cap}"
    return value, None


def verify_receipt(receipt: Any, payload: Any = None) -> dict[str, Any]:
    """Check a receipt's hash binding (tamper-evidence only).

    ``valid`` means the receipt is self-consistent and, when a
    payload is supplied, bound to that payload. It never means the
    receipt was authenticated: receipts are unsigned and anyone
    can mint a self-consistent one.
    """
    value, problem = _coerce(receipt, "receipt", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(value, dict):
        return _err("bad_input", "receipt must be an object")
    if payload is not None:
        problem = _validate_structure(payload, "payload")
        if problem:
            return _err("bad_input", problem)
    findings: list[str] = []
    if set(value) != {"kind", "previous", "payload_hash",
                      "receipt_hash"}:
        findings.append("receipt fields must be exactly kind, "
                        "previous, payload_hash, receipt_hash")
    kind = value.get("kind")
    if not isinstance(kind, str) or not 1 <= len(kind) <= 64:
        findings.append("receipt kind must be a string of 1..64 chars")
    previous = value.get("previous")
    if not isinstance(previous, str) or (
            previous and not _HASH.match(previous)):
        findings.append("receipt previous must be empty or a sha256 hash")
    for field in ("payload_hash", "receipt_hash"):
        field_value = value.get(field)
        if not isinstance(field_value, str) or not _HASH.match(field_value):
            findings.append(f"receipt {field} must be a sha256 hash")
    if not findings:
        body = {k: value.get(k) for k in
                ("kind", "previous", "payload_hash")}
        if value.get("receipt_hash") != _hash(body):
            findings.append("receipt_hash mismatch: receipt was altered")
        if payload is not None and value.get("payload_hash") != _hash(payload):
            findings.append("payload_hash mismatch: payload differs")
    return {"ok": True, "action": "verify", "valid": not findings,
            "findings": findings, "provenance": dict(_PROVENANCE),
            "merge_authorized": False}


def _graph_state(tool: dict[str, Any], dim: str,
                 ) -> tuple[str, Any, str | None]:
    graph = tool.get("graph") if isinstance(tool.get("graph"), dict) else {}
    if "graph" in tool and not isinstance(tool.get("graph"), dict):
        return "unknown", None, "graph must be an object"
    raw = graph.get(dim, tool.get(dim))
    if isinstance(raw, dict):
        state = raw.get("state")
        if state is not None and not isinstance(state, str):
            return "unknown", None, f"graph {dim} state must be a string"
        state_s = str(state or "unknown").strip().lower()
        if state_s not in ("declared", "derived", "unknown"):
            # An unrecognised state is unknown, with the declared
            # word preserved by the caller as evidence -- never
            # silently upgraded to declared.
            return "unknown", raw.get("value"), None
        return state_s, raw.get("value"), None
    if raw in (None, "", [], {}):
        return "unknown", None, None
    return "declared", raw, None


def _gap(kind: str, subject: str, severity: float, evidence: Any,
         experiment: str, proof_required: str) -> dict[str, Any]:
    core = {"kind": kind, "subject": subject, "evidence": evidence}
    return {"gap_id": _hash(core)[:16], **core,
            "severity": round(max(0.0, min(100.0, severity)), 2),
            "recommended_experiment": experiment,
            "proof_required": proof_required}


def discover_gaps(snapshot: Any, limit: int = 20) -> dict[str, Any]:
    """Rank capability gaps in a registry/graph/proof snapshot."""
    limit_i, problem = _limit(limit)
    if problem:
        return _err("bad_input", problem)
    snap, problem = _coerce(snapshot, "snapshot", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(snap, dict):
        return _err("bad_input", "snapshot must be an object")
    tools_raw = snap.get("tools", [])
    goals = snap.get("goals", [])
    failures = snap.get("failed_requests", [])
    if not isinstance(tools_raw, list) or len(tools_raw) > _MAX_TOOLS:
        return _err("bad_input", f"tools must be a list of <= {_MAX_TOOLS}")
    if not isinstance(goals, list) or len(goals) > _MAX_GOALS:
        return _err("bad_input", f"goals must be a list of <= {_MAX_GOALS}")
    if not isinstance(failures, list) or len(failures) > _MAX_FAILURES:
        return _err("bad_input",
                    f"failed_requests must be a list of <= {_MAX_FAILURES}")
    tools: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates: list[str] = []
    for raw in tools_raw:
        if not isinstance(raw, dict):
            return _err("bad_input", "every tool snapshot must be an object")
        name, problem = _bounded_str(raw.get("name"), "tool name",
                                     160, _NAME)
        if problem:
            return _err("bad_input", problem)
        assert name is not None
        if name in seen:
            duplicates.append(name)
        seen.add(name)
        tools.append(raw)

    gaps: list[dict[str, Any]] = []
    covered: set[str] = set()
    producers: Counter[str] = Counter()
    consumers: Counter[str] = Counter()
    proof_counts: Counter[str] = Counter()
    for tool in tools:
        name = str(tool["name"]).strip()
        capabilities, problem = _strings(
            tool.get("capabilities"), f"tool {name} capabilities")
        if problem:
            return _err("bad_input", problem)
        covered.update(capabilities or [])
        for dim in _GRAPH_DIMS:
            state, value, problem = _graph_state(tool, dim)
            if problem:
                return _err("bad_input", problem)
            if state == "unknown":
                gaps.append(_gap(
                    "graph_unknown", f"{name}.{dim}",
                    34 if dim in ("inputs", "outputs") else 22,
                    {"tool": name, "dimension": dim, "state": state},
                    "declare-or-derive-dimension", "fixture"))
            if dim in ("inputs", "outputs"):
                artifacts, problem = _strings(
                    value, f"tool {name} graph {dim}")
                if problem:
                    return _err("bad_input", problem)
                if dim == "outputs":
                    producers.update(artifacts or [])
                else:
                    consumers.update(artifacts or [])
        raw_proof = tool.get("proof_level", "unknown")
        if not isinstance(raw_proof, str):
            return _err("bad_input",
                        f"tool {name} proof_level must be a string")
        proof = raw_proof.strip().lower()
        declared_proof = None
        if proof not in _PROOF_RANK:
            # Invalid snapshot proof is unknown (rank 0) with the
            # declared word kept as evidence, never a mid rank.
            declared_proof = raw_proof.strip()[:40]
            proof = "unknown"
        proof_counts[proof] += 1
        if _PROOF_RANK[proof] < _PROOF_RANK["live"]:
            evidence: dict[str, Any] = {"tool": name,
                                        "proof_level": proof}
            if declared_proof is not None:
                evidence["declared_proof_level"] = declared_proof
            gaps.append(_gap(
                "proof_below_live", name,
                18 + (4 - _PROOF_RANK[proof]) * 7,
                evidence, "live-proof-probe", "live"))
        incidents, problem = _count(
            tool.get("incidents", 0), f"tool {name} incidents",
            cap=1000000)
        if problem:
            return _err("bad_input", problem)
        failed, problem = _count(
            tool.get("failures", 0), f"tool {name} failures",
            cap=1000000)
        if problem:
            return _err("bad_input", problem)
        assert incidents is not None and failed is not None
        if incidents or failed:
            gaps.append(_gap(
                "reliability_debt", name,
                min(90, 30 + incidents * 8 + failed * 4),
                {"tool": name, "incidents": incidents,
                 "failures": failed},
                "breaker-regression", "fixture"))
        declared = tool.get("needs_brain_declared")
        if declared is not None and not isinstance(declared, bool):
            return _err("bad_input",
                        f"tool {name} needs_brain_declared must be bool")
        if declared is False:
            gaps.append(_gap(
                "brain_dispatch_undeclared", name, 26,
                {"tool": name, "needs_brain_declared": False},
                "declare-needs-brain", "fixture"))
    for name in sorted(set(duplicates)):
        gaps.append(_gap("duplicate_tool", name, 80,
                         {"tool": name}, "registry-dedupe", "fixture"))
    for artifact, count in sorted(producers.items()):
        if consumers[artifact] == 0:
            gaps.append(_gap(
                "graph_dead_end", artifact, 28,
                {"artifact": artifact, "producers": count,
                 "consumers": 0},
                "compose-consumer", "fixture"))
    for artifact, count in sorted(consumers.items()):
        if producers[artifact] == 0:
            gaps.append(_gap(
                "graph_orphan_input", artifact, 36,
                {"artifact": artifact, "consumers": count,
                 "producers": 0},
                "compose-producer", "fixture"))
    for goal in goals:
        if not isinstance(goal, dict):
            return _err("bad_input", "every goal must be an object")
        goal_name, problem = _bounded_str(
            goal.get("name", "goal"), "goal name", 160)
        if problem:
            return _err("bad_input", problem)
        capabilities, problem = _strings(
            goal.get("capabilities"), "goal capabilities")
        if problem:
            return _err("bad_input", problem)
        for capability in capabilities or []:
            if capability not in covered:
                gaps.append(_gap(
                    "missing_capability", capability, 72,
                    {"goal": goal_name, "capability": capability},
                    "capability-build", "live"))
    failure_counts: Counter[str] = Counter()
    for failure in failures:
        if isinstance(failure, dict):
            label_raw = failure.get("capability",
                                    failure.get("request", "unknown"))
        else:
            label_raw = failure
        label, problem = _bounded_str(label_raw, "failed request", 240)
        if problem:
            return _err("bad_input", problem)
        assert label is not None
        failure_counts[label] += 1
    for label, count in sorted(failure_counts.items()):
        gaps.append(_gap(
            "failed_request", label, min(95, 42 + count * 9),
            {"request": label, "count": count},
            "capability-build", "live"))
    gaps.sort(key=lambda g: (-g["severity"], g["kind"], g["subject"]))
    assert limit_i is not None
    selected = gaps[:limit_i]
    summary = {
        "tools": len(tools), "goals": len(goals),
        "failed_requests": len(failures), "gaps_total": len(gaps),
        "gaps_returned": len(selected),
        "by_kind": dict(sorted(Counter(g["kind"] for g in gaps).items())),
        "proof_levels": dict(sorted(proof_counts.items())),
    }
    return {"ok": True, "action": "gaps", "summary": summary,
            "gaps": selected,
            "receipt": _receipt("gap-report",
                                {"summary": summary, "gaps": selected}),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False,
            "gain_claimed": False}


def _subject_gap(gap: Any) -> tuple[dict[str, Any] | None, str | None]:
    value, problem = _coerce(gap, "gap", {})
    if problem:
        return None, problem
    if not isinstance(value, dict):
        return None, "gap object with kind and subject is required"
    kind, problem = _bounded_str(value.get("kind"), "gap kind",
                                 64, _KIND)
    if problem:
        return None, problem
    subject, problem = _bounded_str(
        value.get("subject", "unknown"), "gap subject", 240)
    if problem:
        return None, problem
    proof, problem = _proof(value.get("proof_required", "fixture"),
                            "gap proof_required")
    if problem:
        return None, problem
    normalized: dict[str, Any] = {"kind": kind, "subject": subject,
                                  "proof_required": proof}
    if "gap_id" in value:
        gap_id, problem = _bounded_str(value.get("gap_id"), "gap_id",
                                       64, _GAP_ID)
        if problem:
            return None, problem
        normalized["gap_id"] = gap_id
    else:
        normalized["gap_id"] = _hash(normalized)[:16]
    return normalized, None


def design_experiment(gap: Any) -> dict[str, Any]:
    """Design a falsifiable experiment for one discovered gap."""
    item, problem = _subject_gap(gap)
    if problem:
        return _err("bad_input", problem)
    assert item is not None
    kind, subject = str(item["kind"]), str(item["subject"])
    proof = str(item["proof_required"])
    experiment = {
        "experiment_id": _hash({"gap": item["gap_id"], "v": 1})[:16],
        "gap_id": item["gap_id"], "kind": kind, "subject": subject,
        "hypothesis": (
            f"A bounded change addressing {kind} for {subject} "
            "improves the named metric without regressing existing "
            "capabilities."),
        "baseline": "Measure current behaviour on the same fixtures "
                    "and live rungs before changing code.",
        "intervention": "One candidate branch, one declared scope, "
                        "no unrelated refactors.",
        "controls": ["same inputs", "same proof rungs",
                     "same census/graph snapshot",
                     "exact-head measurement"],
        "metrics": ["success_rate", "regression_failures",
                    "breaker_failures", "proof_level",
                    "latency_ms", "cost_units"],
        "minimum_trials": _TRIAL_FLOOR[proof],
        "success_threshold": {
            "success_rate_delta_min": 0.05,
            "regression_failures_max": 0,
            "breaker_failures_max": 0,
            "proof_level_min": proof,
        },
        "breaker_cases": [
            "empty and oversized inputs", "duplicate names",
            "unknown graph dimensions", "tampered receipts",
            "secret-shaped keys and values", "rung-down/upstream failure",
            "second-merger census recount",
        ],
        "stop_conditions": [
            "any regression or breaker failure",
            "proof below required level",
            "sample below minimum trials",
            "candidate widens scope beyond the gap",
        ],
        "rollback": "Discard the candidate branch; memory keeps the "
                    "negative result so the chain does not retry it "
                    "blindly.",
        "merge_policy": "manual_review_only",
    }
    return {"ok": True, "action": "experiment",
            "experiment": experiment,
            "receipt": _receipt("experiment-design", experiment),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False, "gain_claimed": False}


def propose_candidate(gap: Any) -> dict[str, Any]:
    """Turn a gap into a reviewable candidate change proposal."""
    item, problem = _subject_gap(gap)
    if problem:
        return _err("bad_input", problem)
    assert item is not None
    kind, subject = str(item["kind"]), str(item["subject"])
    change_type = {
        "missing_capability": "new_capability",
        "failed_request": "new_capability",
        "graph_unknown": "graph_declaration",
        "graph_dead_end": "composition",
        "graph_orphan_input": "composition",
        "proof_below_live": "live_proof",
        "reliability_debt": "reliability_fix",
        "duplicate_tool": "registry_fix",
        "brain_dispatch_undeclared": "dispatch_declaration",
    }.get(kind, "bounded_improvement")
    proposal = {
        "proposal_id": _hash({"gap": item["gap_id"],
                              "type": change_type})[:16],
        "gap_id": item["gap_id"], "kind": kind, "subject": subject,
        "change_type": change_type,
        "title": f"{change_type.replace('_', ' ')}: {subject}",
        "scope": "Smallest complete capability unit: registry entry, "
                 "truthful schema, plain-word surface, endpoint where "
                 "applicable, graph declarations, tests and census "
                 "move together.",
        "required_evidence": [
            "exact-head measurement", "regression suite",
            "breaker pass", "proof at required level",
            "census/graph recount", "reviewer seam clear",
        ],
        "census_impact": "recount_required",
        "risk": "high" if change_type in (
            "new_capability", "registry_fix") else "medium",
        "expected_gain": "unproven_until_evaluated",
        "merge_policy": "manual_review_only",
        "silent_merge": False,
    }
    designed = design_experiment(item)
    proposal["experiment_id"] = designed["experiment"]["experiment_id"]
    return {"ok": True, "action": "propose", "proposal": proposal,
            "experiment": designed["experiment"],
            "receipt": _receipt("candidate-proposal", proposal),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False, "gain_claimed": False}


def _trial_block(block: Any, label: str,
                 ) -> tuple[tuple[float, int] | None, str | None]:
    """Strict successes/trials evidence; rates alone never count."""
    if not isinstance(block, dict):
        return None, f"{label} must be an object"
    if "successes" not in block or "trials" not in block:
        return None, (f"{label} must carry integer successes and "
                      "trials; a success_rate without trials is "
                      "refused, not promoted on")
    successes, problem = _count(block.get("successes"),
                                f"{label} successes")
    if problem:
        return None, problem
    trials, problem = _count(block.get("trials"), f"{label} trials")
    if problem:
        return None, problem
    assert successes is not None and trials is not None
    if trials == 0:
        return None, f"{label} trials must be > 0; zero evidence refused"
    if successes > trials:
        return None, (f"{label} successes exceeds trials, "
                      "refused not clamped")
    rate = successes / trials
    if "success_rate" in block:
        claimed = block["success_rate"]
        if isinstance(claimed, bool) or not isinstance(
                claimed, (int, float)) or not math.isfinite(claimed):
            return None, f"{label} success_rate must be a finite number"
        if not 0.0 <= float(claimed) <= 1.0:
            return None, f"{label} success_rate must be 0..1"
        if abs(float(claimed) - rate) > 1e-6:
            return None, (f"{label} success_rate disagrees with "
                          "successes/trials")
    return (rate, trials), None


def _head_sha(value: Any, label: str,
              ) -> tuple[str | None, str | None]:
    if value is None:
        return None, None
    if not isinstance(value, str) or not _HEAD_SHA.match(value.strip()):
        return None, f"{label} must be a full 40-hex commit SHA"
    return value.strip().lower(), None


def evaluate_candidate(evidence: Any) -> dict[str, Any]:
    """Evaluate baseline vs candidate evidence; never authorise merge.

    Promotion to review requires every gate: integer trial evidence
    at/above the hard floor for the required proof, effect size,
    clean regression/breaker counts (present, not assumed), proof
    at the required level, a proposal bound to its receipt, and
    candidate head SHA equal to the expected head SHA. The
    evaluation receipt binds proposal_id, head SHA and the evidence
    hash together as unsigned tamper-evidence.
    """
    ev, problem = _coerce(evidence, "evidence", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(ev, dict):
        return _err("bad_input", "evidence must be an object")
    proposal_id, problem = _bounded_str(
        ev.get("proposal_id"), "evidence proposal_id", 160, _NAME)
    if problem:
        return _err("bad_input", problem)
    required, problem = _proof(ev.get("proof_required", "fixture"),
                               "evidence proof_required")
    if problem:
        return _err("bad_input", problem)
    assert required is not None and proposal_id is not None
    floor = _TRIAL_FLOOR[required]
    if "minimum_trials" in ev:
        minimum, problem = _count(ev.get("minimum_trials"),
                                  "evidence minimum_trials")
        if problem:
            return _err("bad_input", problem)
        assert minimum is not None
        if minimum < floor:
            return _err(
                "bad_input",
                f"minimum_trials {minimum} is below the hard floor "
                f"{floor} for proof_required={required}; the floor "
                "may be raised, never lowered")
    else:
        minimum = floor
    baseline = ev.get("baseline")
    candidate = ev.get("candidate")
    base, problem = _trial_block(baseline, "baseline")
    if problem:
        return _err("bad_input", problem)
    cand, problem = _trial_block(candidate, "candidate")
    if problem:
        return _err("bad_input", problem)
    assert base is not None and cand is not None
    assert isinstance(candidate, dict)
    base_rate, base_trials = base
    cand_rate, cand_trials = cand
    if "proof_level" in candidate:
        proof, problem = _proof(candidate.get("proof_level"),
                                "candidate proof_level")
        if problem:
            return _err("bad_input", problem)
    else:
        proof = "unknown"
    assert proof is not None
    failure_counts: dict[str, int | None] = {}
    for field in ("regression_failures", "breaker_failures"):
        if field in candidate:
            value, problem = _count(candidate.get(field),
                                    f"candidate {field}",
                                    cap=1000000)
            if problem:
                return _err("bad_input", problem)
            failure_counts[field] = value
        else:
            failure_counts[field] = None
    expected_head, problem = _head_sha(ev.get("head_sha"),
                                       "evidence head_sha")
    if problem:
        return _err("bad_input", problem)
    candidate_head, problem = _head_sha(candidate.get("head_sha"),
                                        "candidate head_sha")
    if problem:
        return _err("bad_input", problem)
    claimed_exact = candidate.get("exact_head_measured")
    if claimed_exact is not None and not isinstance(claimed_exact, bool):
        return _err("bad_input",
                    "candidate exact_head_measured must be bool")
    proposal = ev.get("proposal")
    proposal_receipt = ev.get("proposal_receipt")
    if proposal is not None and not isinstance(proposal, dict):
        return _err("bad_input", "evidence proposal must be an object")
    proposal_bound = False
    if isinstance(proposal, dict) and proposal_receipt is not None:
        checked = verify_receipt(proposal_receipt, proposal)
        proposal_bound = bool(
            checked.get("valid")
            and isinstance(proposal_receipt, dict)
            and proposal_receipt.get("kind") == "candidate-proposal"
            and proposal.get("proposal_id") == proposal_id)
    delta = round(cand_rate - base_rate, 6)
    gates = {
        "metrics_present": True,
        "sample_size": min(base_trials, cand_trials) >= minimum,
        "effect_size": delta >= 0.05,
        "regressions_clean": failure_counts["regression_failures"] == 0,
        "breaker_clean": failure_counts["breaker_failures"] == 0,
        "proof_level": _PROOF_RANK[proof] >= _PROOF_RANK[required],
        "proposal_bound": proposal_bound,
        "exact_head_bound": bool(
            expected_head and candidate_head
            and expected_head == candidate_head),
    }
    findings = [name for name, passed in gates.items() if not passed]
    if delta < 0:
        verdict = "reject"
    elif not findings:
        verdict = "promote_to_review"
    else:
        verdict = "inconclusive"
    evaluation = {
        "proposal_id": proposal_id,
        "head_sha": candidate_head or expected_head,
        "evidence_hash": _hash(ev),
        "verdict": verdict, "gates": gates, "findings": findings,
        "baseline_success_rate": round(base_rate, 6),
        "candidate_success_rate": round(cand_rate, 6),
        "success_rate_delta": delta,
        "trials": {"baseline": base_trials, "candidate": cand_trials,
                   "minimum": minimum, "hard_floor": floor},
        "proof_level": proof, "proof_required": required,
        "gain_claimed": verdict == "promote_to_review",
        "merge_authorized": False,
        "provenance": {
            **_PROVENANCE,
            "binding": ["proposal_receipt", "head_sha_equality",
                        "evidence_hash", "evaluation_receipt"],
            "exact_head_measured_boolean_accepted": False,
        },
        "next_step": ("human/team review of exact head"
                      if verdict == "promote_to_review"
                      else "fix findings or discard candidate; "
                           "record the lesson"),
    }
    return {"ok": True, "action": "evaluate",
            "evaluation": evaluation,
            "receipt": _receipt("candidate-evaluation", evaluation),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False,
            "gain_claimed": evaluation["gain_claimed"]}


def _variant(name: str, raw: Any) -> tuple[dict[str, Any] | None,
                                           str | None]:
    if not isinstance(raw, dict):
        return None, f"{name} variant must be an object"
    rules = raw.get("rules") or []
    if not isinstance(rules, list) or len(rules) > _MAX_RULES:
        return None, f"{name}.rules must be a list of <= {_MAX_RULES}"
    if "default" not in raw:
        return None, f"{name}.default outcome is required"
    checked = []
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            return None, f"{name}.rules[{index}] must be an object"
        field_raw, op_raw = rule.get("field"), rule.get("op")
        field = field_raw.strip() if isinstance(field_raw, str) else ""
        op = op_raw.strip().lower() if isinstance(op_raw, str) else ""
        if not field or len(field) > 240:
            return None, f"{name}.rules[{index}].field is required"
        if op not in _RUN_OPS:
            return None, (f"{name}.rules[{index}].op must be one of "
                          f"{_RUN_OPS}")
        if op != "exists" and "value" not in rule:
            return None, f"{name}.rules[{index}].value is required"
        if "outcome" not in rule:
            return None, f"{name}.rules[{index}].outcome is required"
        checked.append({"field": field, "op": op,
                        "value": rule.get("value"),
                        "outcome": rule["outcome"]})
    label_raw = raw.get("name", name)
    if not isinstance(label_raw, str) \
            or len(label_raw.strip()) > 120:
        return None, (f"{name}.name must be a string of "
                      "<= 120 chars, refused not truncated")
    label = label_raw.strip() or name
    return {"name": label, "rules": checked,
            "default": raw["default"]}, None


def _path_value(data: dict[str, Any], field: str) -> tuple[bool, Any]:
    current: Any = data
    for part in field.split("."):
        if not isinstance(current, dict) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _rule_matches(rule: dict[str, Any],
                  data: dict[str, Any]) -> bool:
    present, actual = _path_value(data, rule["field"])
    op, expected = rule["op"], rule.get("value")
    if op == "exists":
        return present
    if not present:
        return False
    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "in":
        return isinstance(expected, list) and actual in expected
    if op == "contains":
        return (isinstance(actual, (list, tuple, set, str))
                and expected in actual)
    if op in ("gte", "lte"):
        if isinstance(actual, bool) or isinstance(expected, bool):
            return False
        try:
            left, right = float(actual), float(expected)
        except (TypeError, ValueError):
            return False
        return left >= right if op == "gte" else left <= right
    return False


def _run_variant(variant: dict[str, Any],
                 data: dict[str, Any]) -> tuple[Any, int, int | None]:
    for index, rule in enumerate(variant["rules"]):
        if _rule_matches(rule, data):
            return rule["outcome"], index + 1, index
    return variant["default"], len(variant["rules"]) + 1, None


def _percentile(values: list[int], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1,
                max(0, math.ceil(pct * len(ordered)) - 1))
    return float(ordered[index])


def _run_id(spec: dict[str, Any], field: str,
            default: str) -> str:
    value = spec.get(field, default)
    return value.strip() if isinstance(value, str) else default


def run_experiment(runner: Any, *, _proof_level: str = "local",
                   _source: dict[str, Any] | None = None,
                   _receipt_kind: str = "experiment-run",
                   ) -> dict[str, Any]:
    """Execute a bounded deterministic baseline-vs-candidate trial.

    Variants are declarative rule sets, never caller code. Cases are
    interleaved in seed-derived order, every trial is hash-chained,
    and inputs/outcomes are represented by hashes in the receipt
    trail. The runner emits evidence in exactly the shape
    ``evaluate_candidate`` consumes. Caller-supplied cases earn
    ``local`` proof only, so a live-proof requirement remains
    honestly unmet by this run; the underscore proof/source
    arguments are internal, set solely by ``run_live_experiment``
    after a successful allowlisted fetch, and are not reachable
    from the registry, endpoint or plain-word surfaces.
    """
    if _proof_level not in _PROOF_RANK:
        return _err("bad_input", "internal proof level is invalid")
    spec, problem = _coerce(runner, "runner", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(spec, dict):
        return _err("bad_input", "runner must be an object")
    for field in ("proposal_id", "experiment_id"):
        value = spec.get(field)
        if value is not None and (
                not isinstance(value, str)
                or len(value.strip()) > 160
                or (field == "proposal_id" and not value.strip())):
            return _err(
                "bad_input",
                f"runner {field} must be a string of <= 160 "
                "chars, refused not truncated")
    baseline, problem = _variant("baseline", spec.get("baseline"))
    if problem:
        return _err("bad_input", problem)
    candidate, problem = _variant("candidate", spec.get("candidate"))
    if problem:
        return _err("bad_input", problem)
    assert baseline is not None and candidate is not None
    cases_raw = spec.get("cases")
    if not isinstance(cases_raw, list) \
            or not 1 <= len(cases_raw) <= _MAX_CASES:
        return _err("bad_input",
                    f"cases must be a list of 1..{_MAX_CASES}")
    rounds = spec.get("rounds", 1)
    if not isinstance(rounds, int) or isinstance(rounds, bool) \
            or not 1 <= rounds <= _MAX_ROUNDS:
        return _err("bad_input",
                    f"rounds must be an integer in 1..{_MAX_ROUNDS}")
    if len(cases_raw) * rounds * 2 > _MAX_VARIANT_TRIALS:
        return _err("bad_input",
                    "variant trials exceed "
                    f"{_MAX_VARIANT_TRIALS}; refused, not truncated")
    seed_raw = spec.get("seed", "self-evolving-dev")
    if not isinstance(seed_raw, str) or not seed_raw.strip() \
            or len(seed_raw) > 160:
        return _err("bad_input",
                    "seed must be a string of 1..160 chars, "
                    "refused not truncated")
    seed = seed_raw.strip()
    proof_required, problem = _proof(
        spec.get("proof_required", "fixture"),
        "runner proof_required")
    if problem:
        return _err("bad_input", problem)
    assert proof_required is not None
    floor = _TRIAL_FLOOR[proof_required]
    minimum = spec.get("minimum_trials", floor)
    if not _is_int(minimum) \
            or not floor <= minimum <= _MAX_CASES * _MAX_ROUNDS:
        return _err(
            "bad_input",
            f"minimum_trials must be an integer in "
            f"{floor}..{_MAX_CASES * _MAX_ROUNDS}; the hard floor "
            f"for proof_required={proof_required} may be raised, "
            "never lowered")
    exact_measured = spec.get("candidate_exact_head_measured", False)
    if not isinstance(exact_measured, bool):
        return _err("bad_input",
                    "candidate_exact_head_measured must be boolean")
    head_sha, problem = _head_sha(spec.get("candidate_head_sha"),
                                  "candidate_head_sha")
    if problem:
        return _err("bad_input", problem)
    if exact_measured and not head_sha:
        return _err("bad_input",
                    "candidate_head_sha must be a full 40-hex SHA "
                    "when exact-head measurement is claimed")
    expected_head, problem = _head_sha(spec.get("head_sha"),
                                       "runner head_sha")
    if problem:
        return _err("bad_input", problem)
    proposal = spec.get("proposal")
    if proposal is not None and not isinstance(proposal, dict):
        return _err("bad_input", "runner proposal must be an object")
    proposal_receipt = spec.get("proposal_receipt")
    cases: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(cases_raw):
        if not isinstance(raw, dict) \
                or not isinstance(raw.get("input"), dict) \
                or "expected" not in raw:
            return _err("bad_input",
                        f"cases[{index}] needs input object and "
                        "expected outcome")
        for flag in ("regression", "breaker"):
            if flag in raw and not isinstance(raw[flag], bool):
                return _err("bad_input",
                            f"cases[{index}].{flag} must be boolean")
        raw_id = raw.get("id")
        if raw_id is not None and (
                not isinstance(raw_id, str)
                or not raw_id.strip() or len(raw_id) > 160):
            return _err("bad_input",
                        f"cases[{index}].id must be a string of "
                        "1..160 chars, refused not truncated")
        case_id = raw_id.strip() if raw_id else _hash(raw)[:16]
        if case_id in seen_ids:
            return _err("bad_input", f"duplicate case id {case_id!r}")
        seen_ids.add(case_id)
        cases.append({"id": case_id, "input": raw["input"],
                      "expected": raw["expected"],
                      "regression": raw.get("regression") is True,
                      "breaker": raw.get("breaker") is True})
    variants = {"baseline": baseline, "candidate": candidate}
    totals = {name: {"successes": 0, "trials": 0,
                     "regression_failures": 0,
                     "breaker_failures": 0, "ops": []}
              for name in variants}
    trials: list[dict[str, Any]] = []
    previous = ""
    stopped_reason = None
    stop_regression = spec.get("stop_on_regression", True)
    stop_breaker = spec.get("stop_on_breaker", True)
    if not isinstance(stop_regression, bool) \
            or not isinstance(stop_breaker, bool):
        return _err("bad_input", "stop flags must be boolean")
    for round_no in range(1, rounds + 1):
        ordered = sorted(
            cases,
            key=lambda case: _hash(
                {"seed": seed, "round": round_no,
                 "case": case["id"]}))
        for case in ordered:
            order = ["baseline", "candidate"]
            if int(_hash({"seed": seed, "round": round_no,
                          "case": case["id"],
                          "order": True})[:2], 16) % 2:
                order.reverse()
            for name in order:
                outcome, ops, matched = _run_variant(
                    variants[name], case["input"])
                success = outcome == case["expected"]
                total = totals[name]
                total["trials"] += 1
                total["successes"] += int(success)
                total["ops"].append(ops)
                if not success and case["regression"]:
                    total["regression_failures"] += 1
                if not success and case["breaker"]:
                    total["breaker_failures"] += 1
                core = {
                    "round": round_no, "case_id": case["id"],
                    "variant": name, "success": success,
                    "ops": ops, "matched_rule": matched,
                    "regression": case["regression"],
                    "breaker": case["breaker"],
                    "input_hash": _hash(case["input"]),
                    "expected_hash": _hash(case["expected"]),
                    "outcome_hash": _hash(outcome),
                    "previous": previous,
                }
                core["trial_hash"] = _hash(core)
                previous = core["trial_hash"]
                trials.append(core)
                if name == "candidate" and not success and (
                        (case["regression"] and stop_regression)
                        or (case["breaker"] and stop_breaker)):
                    stopped_reason = (
                        "candidate regression failure"
                        if case["regression"]
                        else "candidate breaker failure")
                    # Finish the paired baseline trial for this case
                    # before stopping, so the evidence stays paired.
            if stopped_reason:
                break
        if stopped_reason:
            break
    summary = {}
    for name, total in totals.items():
        ops = total.pop("ops")
        summary[name] = {
            **total,
            "success_rate": (round(total["successes"] / total["trials"], 6)
                             if total["trials"] else None),
            "mean_ops": (round(sum(ops) / len(ops), 6) if ops else 0.0),
            "p95_ops": _percentile(ops, 0.95),
            "cost_units": sum(ops),
        }
    run_core = {
        "run_id": _hash({"spec": spec, "trials": previous})[:16],
        "proposal_id": _run_id(spec, "proposal_id", "unknown"),
        "experiment_id": _run_id(spec, "experiment_id", ""),
        "seed": seed, "rounds_requested": rounds,
        "cases": len(cases), "trials_executed": len(trials),
        "stopped_reason": stopped_reason,
        "variants": {name: variant["name"]
                     for name, variant in variants.items()},
        "summary": summary, "trial_head_hash": previous,
        "proof_level": _proof_level, "proof_required": proof_required,
        "candidate_head_sha": head_sha or None,
        "candidate_exact_head_measured": exact_measured,
        "exact_head_measured_boolean_accepted": False,
    }
    evidence = {
        "proposal_id": run_core["proposal_id"],
        "proposal": proposal,
        "proposal_receipt": proposal_receipt,
        "head_sha": expected_head,
        "proof_required": proof_required,
        "minimum_trials": minimum,
        "baseline": {key: summary["baseline"][key] for key in
                     ("successes", "trials")},
        "candidate": {
            **{key: summary["candidate"][key] for key in
               ("successes", "trials", "regression_failures",
                "breaker_failures")},
            "proof_level": _proof_level,
            "head_sha": head_sha,
            "exact_head_measured": exact_measured,
        },
    }
    if _source is not None:
        run_core["source"] = _source
        evidence["source"] = _source
    evaluated = evaluate_candidate(evidence)
    if not evaluated.get("ok"):
        return evaluated
    evaluation = evaluated["evaluation"]
    return {"ok": True, "action": "run", "run": run_core,
            "trials": trials, "evidence": evidence,
            "evaluation": evaluation,
            "receipt": _receipt(_receipt_kind, run_core),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False,
            "gain_claimed": evaluation["gain_claimed"]}



class _RungDown(Exception):
    """A named live-source failure: inconclusive, never faked."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind
        self.detail = detail


def _live_source(source: Any) -> tuple[dict[str, Any] | None,
                                       str | None]:
    """Resolve a source spec to one allowlisted template URL.

    The caller names a PyPI package or a GitHub owner/repo; any
    URL, host, header or credential key is refused outright, so
    there is no caller-controlled destination to SSRF through.
    """
    if not isinstance(source, dict):
        return None, "source must be an object naming an allowlisted kind"
    forbidden = {"url", "uri", "endpoint", "host", "hostname",
                 "headers", "header", "auth", "method", "params",
                 "query"}
    present = sorted(forbidden & {str(k).lower() for k in source})
    if present:
        return None, (f"source.{present[0]} is refused: live sources "
                      "come from fixed allowlist templates, never a "
                      "caller-supplied URL/header")
    kind = str(source.get("kind") or "").strip().lower()
    kind = {"pypi": "pypi_package",
            "github": "github_repo"}.get(kind, kind)
    if kind == "pypi_package":
        package = str(source.get("package") or "").strip()
        if len(package) > 100 or not _PACKAGE_NAME.match(package) \
                or ".." in package:
            return None, "source.package is not a valid PyPI name"
        identity = {"package": package}
        url = _LIVE_TEMPLATES[kind].format(
            package=urllib.parse.quote(package, safe=""))
    elif kind == "github_repo":
        owner = str(source.get("owner") or "").strip()
        repo = str(source.get("repo") or "").strip()
        if not _GITHUB_OWNER.match(owner):
            return None, "source.owner is not a valid GitHub owner"
        if not _GITHUB_REPO.match(repo) or repo in (".", ".."):
            return None, "source.repo is not a valid GitHub repo"
        identity = {"owner": owner, "repo": repo}
        url = _LIVE_TEMPLATES[kind].format(
            owner=urllib.parse.quote(owner, safe=""),
            repo=urllib.parse.quote(repo, safe=""))
    else:
        return None, ("source.kind must be one of "
                      f"{sorted(_LIVE_TEMPLATES)} (allowlist only)")
    host = urllib.parse.urlsplit(url).hostname or ""
    return {"kind": kind, "identity": identity, "url": url,
            "host": host}, None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_fetcher(url: str, timeout: float,
                     max_bytes: int) -> tuple[int, dict[str, str],
                                              bytes]:
    """Unauthenticated GET of one allowlisted URL, bounded.

    No credentials, no caller headers, redirects refused (a 3xx is
    a rung-down, not a hop to an unallowlisted host), and the body
    read is capped at ``max_bytes + 1`` so oversize is detected
    without buffering an unbounded payload.
    """
    request = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "nomorals-self-evolving-dev/1",
    }, method="GET")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(max_bytes + 1)
            headers = {k.lower(): v for k, v in
                       response.headers.items()}
            return int(response.status), headers, body
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in
                   (exc.headers.items() if exc.headers else [])}
        return int(exc.code), headers, b""
    except (TimeoutError, socket.timeout) as exc:
        raise _RungDown("timeout",
                        f"fetch exceeded {timeout}s") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise _RungDown("timeout",
                            f"fetch exceeded {timeout}s") from exc
        raise _RungDown(
            "network_error",
            f"fetch failed: {type(exc.reason).__name__}") from exc


def _live_checks(raw: Any, kind: str) -> tuple[list[dict[str, Any]]
                                               | None, str | None]:
    """Validate caller checks, or fall back to schema checks."""
    if raw is None:
        return [{"id": field, "field": field, "expected": True,
                 "regression": False, "breaker": False}
                for field in _LIVE_AUTO_CHECKS[kind]], None
    if not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_CASES:
        return None, f"checks must be a list of 1..{_MAX_CASES}"
    checks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict) or "expected" not in item:
            return None, (f"checks[{index}] needs field and "
                          "expected outcome")
        field = str(item.get("field") or "").strip()
        if len(field) > 240 or not _FIELD_PATH.match(field):
            return None, f"checks[{index}].field is not a field path"
        if any(_SECRET_KEY.search(part) for part in field.split(".")):
            return None, (f"checks[{index}].field is secret-shaped; "
                          "refused")
        for flag in ("regression", "breaker"):
            if flag in item and not isinstance(item[flag], bool):
                return None, f"checks[{index}].{flag} must be boolean"
        check_id = str(item.get("id") or field)[:160]
        if check_id in seen:
            return None, f"duplicate check id {check_id!r}"
        seen.add(check_id)
        checks.append({"id": check_id, "field": field,
                       "expected": item["expected"],
                       "regression": item.get("regression") is True,
                       "breaker": item.get("breaker") is True})
    return checks, None


def _derive_live_cases(payload: dict[str, Any],
                       checks: list[dict[str, Any]],
                       source: dict[str, Any],
                       ) -> list[dict[str, Any]]:
    """Cases whose inputs are read from the fetched payload.

    Only scalar values ride into a case input (strings truncated);
    containers are represented by type and length, so a payload
    cannot smuggle bulk or secret-shaped content into receipts.
    """
    cases = []
    for check in checks:
        present, value = _path_value(payload, check["field"])
        scalar = value if isinstance(
            value, (str, int, float, bool)) or value is None else None
        if isinstance(scalar, str):
            scalar = scalar[:240]
        length = (len(value) if isinstance(value, (str, list, dict))
                  else None)
        cases.append({
            "id": check["id"],
            "input": {"field": check["field"], "present": present,
                      "value": scalar if present else None,
                      "value_type": (type(value).__name__
                                     if present else "missing"),
                      "value_length": length,
                      "source_kind": source["kind"],
                      "host": source["host"]},
            "expected": check["expected"],
            "regression": check["regression"],
            "breaker": check["breaker"],
        })
    return cases


def _identity_problem(kind: str, identity: dict[str, Any],
                      payload: dict[str, Any]) -> str | None:
    """The payload must actually be the named package/repo."""
    if kind == "pypi_package":
        info = payload.get("info")
        if not isinstance(info, dict) or not info.get("name"):
            return "payload has no info.name; unexpected PyPI shape"
        wanted = re.sub(r"[-_.]+", "-",
                        identity["package"]).lower()
        got = re.sub(r"[-_.]+", "-", str(info["name"])).lower()
        if got != wanted:
            return f"payload is for {info['name']!r}, not the package named"
    else:
        full = payload.get("full_name")
        if not isinstance(full, str) or "/" not in full:
            return "payload has no full_name; unexpected GitHub shape"
        if full.lower() != f"{identity['owner']}/{identity['repo']}".lower():
            return f"payload is for {full!r}, not the repo named"
    return None


def _rung_down(source: dict[str, Any], kind: str, detail: str,
               proof_required: str, retrieved_at: str,
               fetcher_name: str) -> dict[str, Any]:
    core = {
        "source": {**source, "retrieved_at": retrieved_at,
                   "payload_sha256": None, "payload_bytes": None,
                   "fetcher": fetcher_name},
        "rung_down": {"kind": kind, "detail": detail},
        "proof_level": "unknown", "proof_required": proof_required,
        "verdict": "inconclusive",
    }
    evaluation = {
        "verdict": "inconclusive",
        "findings": ["live_source_rung_down", kind],
        "proof_level": "unknown", "proof_required": proof_required,
        "gain_claimed": False, "merge_authorized": False,
        "next_step": "retry when the live source is reachable; "
                     "no live proof was earned by this attempt",
    }
    return {"ok": True, "action": "live_run", **core,
            "evaluation": evaluation,
            "receipt": _receipt("experiment-live-rung-down", core),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False, "gain_claimed": False}


def run_live_experiment(
        runner: Any,
        fetcher: Callable[[str, float, int],
                          Any] | None = None) -> dict[str, Any]:
    """Run baseline-vs-candidate trials on live-derived cases.

    ``runner.source`` names one allowlisted public JSON source
    (``pypi_package`` or ``github_repo``); the URL is built from a
    fixed template, so caller URLs, headers and credentials are
    refused before any fetch. Cases are derived from the fetched
    payload (caller ``checks`` name fields and expected outcomes,
    or schema checks are used); caller-supplied ``cases`` and
    ``proof_level`` are refused, because live proof is earned by
    the fetch, not claimed. ``proof_level`` is ``live`` only when
    the real network fetch succeeds and the payload identity
    matches, with source URL/host, ``retrieved_at`` and the raw
    payload SHA-256 recorded. An injected ``fetcher`` (tests) can
    earn at most ``fixture`` proof. Every fetch failure -- HTTP
    status, timeout, oversize, non-JSON, identity mismatch -- is
    a named rung-down ``inconclusive``; nothing is faked.
    """
    spec, problem = _coerce(runner, "runner", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(spec, dict):
        return _err("bad_input", "runner must be an object")
    for forbidden in ("cases", "proof_level", "url", "uri",
                      "endpoint", "host", "headers"):
        if forbidden in spec:
            return _err("bad_input",
                        f"runner.{forbidden} is refused for live_run: "
                        "cases are derived from the fetched payload "
                        "and proof is earned, not claimed")
    source, problem = _live_source(spec.get("source"))
    if problem:
        return _err("bad_input", problem)
    assert source is not None
    timeout = spec.get("timeout_seconds", 5.0)
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not _LIVE_MIN_TIMEOUT <= float(timeout) \
            <= _LIVE_MAX_TIMEOUT:
        return _err("bad_input",
                    "timeout_seconds must be in "
                    f"{_LIVE_MIN_TIMEOUT}..{_LIVE_MAX_TIMEOUT}")
    timeout = float(timeout)
    max_bytes = spec.get("max_bytes", _LIVE_MAX_BYTES)
    if isinstance(max_bytes, bool) \
            or not isinstance(max_bytes, int) \
            or not _LIVE_MIN_BYTES <= max_bytes <= _LIVE_MAX_BYTES:
        return _err("bad_input",
                    f"max_bytes must be in {_LIVE_MIN_BYTES}.."
                    f"{_LIVE_MAX_BYTES}; refused, not clamped")
    checks, problem = _live_checks(spec.get("checks"),
                                   source["kind"])
    if problem:
        return _err("bad_input", problem)
    assert checks is not None
    baseline_raw = spec.get("baseline") or {
        "name": "presence-blind", "rules": [], "default": False}
    candidate_raw = spec.get("candidate") or {
        "name": "presence-aware",
        "rules": [{"field": "present", "op": "eq", "value": True,
                   "outcome": True}],
        "default": False}
    for name, raw in (("baseline", baseline_raw),
                      ("candidate", candidate_raw)):
        _, problem = _variant(name, raw)
        if problem:
            return _err("bad_input", problem)
    proof_required, problem = _proof(
        spec.get("proof_required", "live"),
        "runner proof_required")
    if problem:
        return _err("bad_input", problem)
    assert proof_required is not None
    fetcher_name = "network" if fetcher is None else "injected"
    fetch = _default_fetcher if fetcher is None else fetcher
    try:
        fetched = fetch(source["url"], timeout, max_bytes)
    except _RungDown as exc:
        return _rung_down(source, exc.kind, exc.detail,
                          proof_required, _now_iso(), fetcher_name)
    except (TimeoutError, socket.timeout):
        return _rung_down(source, "timeout",
                          f"fetch exceeded {timeout}s",
                          proof_required, _now_iso(), fetcher_name)
    except Exception as exc:  # fetcher failure is rung-down data
        return _rung_down(source, "fetch_failed",
                          f"fetch failed: {type(exc).__name__}",
                          proof_required, _now_iso(), fetcher_name)
    retrieved_at = _now_iso()
    if isinstance(fetched, dict):
        status = fetched.get("status")
        headers = fetched.get("headers") or {}
        body = fetched.get("body") or b""
    elif isinstance(fetched, (tuple, list)) and len(fetched) == 3:
        status, headers, body = fetched
    else:
        return _rung_down(source, "malformed_fetch_result",
                          "fetcher did not return status/headers/body",
                          proof_required, retrieved_at, fetcher_name)
    if isinstance(body, str):
        body = body.encode()
    if not isinstance(body, (bytes, bytearray)):
        return _rung_down(source, "malformed_fetch_result",
                          "fetcher body is not bytes",
                          proof_required, retrieved_at, fetcher_name)
    body = bytes(body)
    if status != 200:
        return _rung_down(source, "http_status",
                          f"source returned HTTP {status}",
                          proof_required, retrieved_at, fetcher_name)
    if len(body) > max_bytes:
        return _rung_down(source, "oversize",
                          f"payload exceeds max_bytes={max_bytes}; "
                          "refused, not truncated",
                          proof_required, retrieved_at, fetcher_name)
    if not body:
        return _rung_down(source, "empty_payload",
                          "source returned an empty body",
                          proof_required, retrieved_at, fetcher_name)
    content_type = ""
    if isinstance(headers, dict):
        content_type = str(headers.get("content-type")
                           or headers.get("Content-Type") or "")
    if content_type and "json" not in content_type.lower():
        return _rung_down(source, "unexpected_content_type",
                          f"content-type {content_type[:80]!r} "
                          "is not JSON",
                          proof_required, retrieved_at, fetcher_name)
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return _rung_down(source, "invalid_json",
                          "payload is not valid UTF-8 JSON",
                          proof_required, retrieved_at, fetcher_name)
    if not isinstance(payload, dict):
        return _rung_down(source, "payload_not_object",
                          "payload JSON is not an object",
                          proof_required, retrieved_at, fetcher_name)
    problem = _identity_problem(source["kind"], source["identity"],
                                payload)
    if problem:
        return _rung_down(source, "identity_mismatch", problem,
                          proof_required, retrieved_at, fetcher_name)
    proof_level = "live" if fetcher is None else "fixture"
    source_evidence = {
        **source, "retrieved_at": retrieved_at,
        "payload_sha256": hashlib.sha256(body).hexdigest(),
        "payload_bytes": len(body), "fetcher": fetcher_name,
        "proof_level": proof_level,
    }
    run_spec = {k: v for k, v in spec.items()
                if k not in ("source", "checks", "timeout_seconds",
                             "max_bytes")}
    run_spec.update({
        "baseline": baseline_raw, "candidate": candidate_raw,
        "cases": _derive_live_cases(payload, checks, source),
        "proof_required": proof_required,
    })
    # Hard floor wins: default minimum is the floor for the
    # required proof (live 30); fewer derived trials than the
    # floor is an honest sample_size finding, never a lowered bar.
    run_spec.setdefault("minimum_trials",
                        _TRIAL_FLOOR[proof_required])
    out = run_experiment(
        run_spec, _proof_level=proof_level, _source=source_evidence,
        _receipt_kind=("experiment-live-run" if proof_level == "live"
                       else "experiment-injected-run"))
    if not out.get("ok"):
        return out
    out["action"] = "live_run"
    out["source"] = source_evidence
    out["proof_level"] = proof_level
    out["verdict"] = out["evaluation"]["verdict"]
    return out

_PACKET_CENSUS_KEYS = ("tools", "needs_brain",
                       "needs_brain_declared_false", "routes",
                       "tests", "files")
_PACKET_RISK_LEVELS = ("low", "medium", "high", "critical")
_RECOMMENDED_BREAKERS = [
    "empty and oversized inputs", "duplicate names",
    "unknown graph dimensions", "tampered receipts",
    "secret-shaped keys", "rung-down/upstream failure",
    "second-merger census recount",
]


def _sha40(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text if re.fullmatch(r"[0-9a-f]{40}", text) else None


def _packet_text(value: Any, cap: int = 500) -> str:
    """Packet text, never coerced or truncated.

    Non-strings read as absent here; overlong/non-string values
    on known packet fields are refused named by
    ``_packet_text_problem`` before assembly.
    """
    if not isinstance(value, str):
        return ""
    text = value.strip()
    return text if len(text) <= cap else ""


def _packet_count(value: Any) -> int:
    """Strict non-negative int count; anything else reads 0."""
    return value if _is_int(value) and value >= 0 else 0


def _packet_text_problem(spec: dict[str, Any]) -> str | None:
    fields: list[tuple[str, Any, int]] = [
        ("proposal_id", spec.get("proposal_id"), 160),
        ("experiment_id", spec.get("experiment_id"), 160),
        ("title", spec.get("title"), 240),
        ("scope", spec.get("scope"), 1000),
        ("rollback", spec.get("rollback"), 1000),
    ]
    gap = spec.get("gap") if isinstance(spec.get("gap"), dict) \
        else {}
    fields += [("gap.kind", gap.get("kind"), 120),
               ("gap.subject", gap.get("subject"), 240)]
    exact = spec.get("exact_head") \
        if isinstance(spec.get("exact_head"), dict) else {}
    fields += [("exact_head.measurement_ref",
                exact.get("measurement_ref"), 500),
               ("exact_head.run_id", exact.get("run_id"), 500),
               ("exact_head.url", exact.get("url"), 500)]
    census = spec.get("census") \
        if isinstance(spec.get("census"), dict) else {}
    fields.append(("census.method", census.get("method"), 500))
    tests = spec.get("tests") \
        if isinstance(spec.get("tests"), dict) else {}
    fields.append(("tests.command", tests.get("command"), 500))
    risk = spec.get("risk") \
        if isinstance(spec.get("risk"), dict) else {}
    fields += [("risk.blast_radius", risk.get("blast_radius"), 500),
               ("risk.rollback", risk.get("rollback"), 1000),
               ("risk.mitigation", risk.get("mitigation"), 1000),
               ("risk.reversibility", risk.get("reversibility"),
                500)]
    source = spec.get("source") \
        if isinstance(spec.get("source"), dict) else {}
    fields += [("source.url", source.get("url"), 500),
               ("source.host", source.get("host"), 500),
               ("source.retrieved_at",
                source.get("retrieved_at"), 500)]
    for label, value, cap in fields:
        if value is None:
            continue
        if not isinstance(value, str) or len(value.strip()) > cap:
            return (f"packet {label} must be a string of "
                    f"<= {cap} chars, refused not truncated")
    return None


def _census_block(raw: Any) -> dict[str, int] | None:
    if not isinstance(raw, dict):
        return None
    block: dict[str, int] = {}
    for key in _PACKET_CENSUS_KEYS:
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, bool) \
                or not isinstance(value, int) or value < 0:
            return None
        block[key] = value
    return block or None


def promotion_packet(spec: Any) -> dict[str, Any]:
    """Assemble the promotion packet for one experiment.

    The packet is the exact-head review bundle a human/team
    reviewer clears -- or refuses -- before any merge decision:
    evaluator evidence, the proof level the source evidence
    actually earns, the exact-head measurement requirement,
    breaker cases, the census recount, risk/rollback and a
    reviewer checklist.

    Honesty rules, all load-bearing:

    * Raw ``evidence`` is re-evaluated here; a caller-claimed
      verdict (in the spec or in a supplied ``evaluation`` whose
      gates do not support it) is ignored and named.
    * ``live`` proof is earned, never claimed: it needs network
      source evidence (URL/host, ``retrieved_at``, payload
      SHA-256 and byte count) tied to a run whose receipt
      verifies. An injected fetcher caps proof at ``fixture``
      however the caller labels it; a bare live claim with no
      source evidence is downgraded to ``unknown``.
    * Exact-head measurement means a measurement reference whose
      measured head SHA equals the candidate head SHA; a bare
      boolean, a stale head or a missing reference is named
      missing evidence, and the requirement restates that any
      head movement re-owes the measurement.
    * The census recount must be taken on the candidate head
      (the second-merger recount), with before/after counts and
      an explained tool delta when one is expected.
    * Missing evidence is named in ``missing_evidence`` and the
      verdict is ``inconclusive``. Evidence against the
      candidate -- negative delta, regression/breaker failures,
      a failed breaker case, failing tests, a tampered receipt
      -- is ``reject``. The strongest verdict is
      ``promote_to_review`` and ``merge_authorized`` is always
      ``False``; a caller-supplied merge authorization is
      ignored and named. Hash receipts are tamper-evidence, not
      signatures: the checklist still owes the reviewer
      independent verification of the measurement run and any
      live source.
    """
    packet_spec, problem = _coerce(spec, "packet", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(packet_spec, dict):
        return _err("bad_input", "packet must be an object")
    spec = packet_spec
    problem = _packet_text_problem(spec)
    if problem:
        return _err("bad_input", problem)
    findings: list[str] = []
    missing: list[str] = []
    reject_reasons: list[str] = []

    def miss(code: str) -> None:
        if code not in missing:
            missing.append(code)

    if spec.get("merge_authorized"):
        findings.append("caller_merge_authorization_ignored")
    if "verdict" in spec:
        findings.append("caller_verdict_ignored")
    gap = spec.get("gap") if isinstance(spec.get("gap"), dict) \
        else {}
    run = spec.get("run") if isinstance(spec.get("run"), dict) \
        else None
    if "run" in spec and run is None:
        return _err("bad_input", "packet.run must be an object")

    # -- evaluator evidence: recompute, never trust a claim ----
    evidence = spec.get("evidence")
    evaluation: dict[str, Any] | None = None
    evaluator_basis = "missing"
    if evidence is not None:
        evaluated = evaluate_candidate(evidence)
        if not evaluated.get("ok"):
            return evaluated
        evaluation = evaluated["evaluation"]
        evaluator_basis = "recomputed_from_evidence"
        if not isinstance(evidence, dict):
            evidence = {}
    elif isinstance(spec.get("evaluation"), dict):
        supplied = spec["evaluation"]
        gates = supplied.get("gates")
        verdict = str(supplied.get("verdict") or "")
        if verdict not in ("promote_to_review", "reject",
                           "inconclusive") \
                or not isinstance(gates, dict):
            miss("evaluator_evidence")
            findings.append("supplied_evaluation_malformed")
        else:
            evaluation = supplied
            evaluator_basis = "supplied_evaluation"
            if verdict == "promote_to_review" and not (
                    gates and all(gates.values())):
                miss("inconsistent_evaluation")
                findings.append(
                    "claimed_promote_without_all_gates_passing")
            # A supplied evaluation is a claim, however consistent:
            # receipts are unsigned tamper-evidence, so promotion
            # requires raw evidence recomputed here.
            miss("recomputed_evaluator_evidence")
            findings.append(
                "supplied_evaluation_alone_cannot_promote")
        evidence = {}
    else:
        miss("evaluator_evidence")
        evidence = {}
    if evaluation is not None:
        gates = evaluation.get("gates") or {}
        for name, passed in gates.items():
            if not passed:
                miss(f"evaluator_gate:{name}")
        if evaluation.get("verdict") == "reject":
            reject_reasons.append("evaluator_reject")
        elif evaluation.get("verdict") == "inconclusive" \
                and not gates:
            miss("evaluator_inconclusive")
    candidate_ev = evidence.get("candidate") \
        if isinstance(evidence.get("candidate"), dict) else {}
    run_summary = (run or {}).get("summary") \
        if isinstance((run or {}).get("summary"), dict) else {}
    run_candidate = run_summary.get("candidate") \
        if isinstance(run_summary.get("candidate"), dict) else {}
    for label, block in (("regression", candidate_ev),
                         ("breaker", candidate_ev),
                         ("regression", run_candidate),
                         ("breaker", run_candidate)):
        if _packet_count(block.get(f"{label}_failures")) > 0:
            reject_reasons.append(f"{label}_failures_present")

    # -- receipt integrity --------------------------------------
    receipt = spec.get("receipt")
    receipt_status = "missing"
    receipt_target = run if run is not None else evaluation
    if receipt is None:
        miss("receipt_evidence")
    elif receipt_target is None:
        miss("receipt_payload")
        receipt_status = "unverifiable"
    else:
        checked = verify_receipt(receipt, receipt_target)
        if checked.get("valid"):
            receipt_status = "verified"
        else:
            receipt_status = "invalid"
            reject_reasons.append("tampered_receipt")
            findings.extend(checked.get("findings") or [])

    # -- proof level: earned by source evidence, not claimed ---
    source = None
    for holder in (spec, run or {}, evidence):
        if isinstance(holder.get("source"), dict):
            source = holder["source"]
            break
    claimed_proof = str(
        (evaluation or {}).get("proof_level")
        or (run or {}).get("proof_level")
        or (source or {}).get("proof_level")
        or "unknown").lower()
    if claimed_proof not in _PROOF_RANK:
        claimed_proof = "unknown"
        findings.append("proof_claim_unknown_refused")
    proof_required_raw = next(
        (value for value in (
            spec.get("proof_required"), gap.get("proof_required"),
            (evaluation or {}).get("proof_required"),
            evidence.get("proof_required")) if value is not None),
        "fixture")
    proof_required, problem = _proof(proof_required_raw,
                                     "packet proof_required")
    if problem:
        return _err("bad_input", problem)
    assert proof_required is not None
    proof_missing_fields: list[str] = []
    if source is not None and source.get("fetcher") == "injected":
        if re.fullmatch(r"[0-9a-f]{64}",
                        str(source.get("payload_sha256") or "")):
            effective_proof = "fixture"
            proof_basis = "injected_fetcher_capped_at_fixture"
        else:
            effective_proof = "unknown"
            proof_basis = "injected_source_without_payload_hash"
            proof_missing_fields.append("payload_sha256")
    elif source is not None and source.get("fetcher") == "network":
        for field in ("url", "host", "retrieved_at"):
            if not _packet_text(source.get(field)):
                proof_missing_fields.append(field)
        if not re.fullmatch(
                r"[0-9a-f]{64}",
                str(source.get("payload_sha256") or "")):
            proof_missing_fields.append("payload_sha256")
        if not _packet_count(source.get("payload_bytes")) > 0:
            proof_missing_fields.append("payload_bytes")
        tied = bool(
            run is not None and receipt_status == "verified"
            and isinstance(run.get("source"), dict)
            and _hash(run["source"]) == _hash(source))
        if not tied:
            proof_missing_fields.append(
                "verified_run_receipt_tying_source")
        if proof_missing_fields:
            effective_proof = "unknown"
            proof_basis = "live_source_evidence_incomplete"
            miss("live_source_evidence")
        else:
            effective_proof = "live"
            proof_basis = "network_fetch_with_verified_receipt"
    elif source is not None:
        effective_proof = "unknown"
        proof_basis = "source_fetcher_unrecognised"
        proof_missing_fields.append("fetcher")
        miss("live_source_evidence")
    elif run is not None \
            and _packet_count(run.get("trials_executed")) > 0:
        effective_proof = claimed_proof \
            if _PROOF_RANK[claimed_proof] <= _PROOF_RANK["local"] \
            else "local"
        proof_basis = "local_run_trials"
        if claimed_proof == "live":
            miss("live_source_evidence")
    elif claimed_proof == "live":
        effective_proof = "unknown"
        proof_basis = "live_claimed_without_source_evidence"
        miss("live_source_evidence")
    else:
        effective_proof = claimed_proof
        proof_basis = "evaluator_evidence"
    if _PROOF_RANK[claimed_proof] > _PROOF_RANK[effective_proof]:
        findings.append("proof_claim_downgraded")
    if _PROOF_RANK[effective_proof] \
            < _PROOF_RANK[proof_required]:
        miss("proof_level_below_required")
    proof = {
        "level": effective_proof,
        "claimed_level": claimed_proof,
        "required": proof_required,
        "basis": proof_basis,
        "missing_fields": proof_missing_fields,
        "source": None if source is None else {
            key: source.get(key) for key in (
                "kind", "url", "host", "identity", "retrieved_at",
                "payload_sha256", "payload_bytes", "fetcher")},
        "satisfied": _PROOF_RANK[effective_proof]
        >= _PROOF_RANK[proof_required],
    }

    # -- exact-head measurement requirement ---------------------
    exact = spec.get("exact_head") \
        if isinstance(spec.get("exact_head"), dict) else {}
    candidate_sha = _sha40(
        exact.get("candidate_head_sha") or exact.get("head_sha")
        or spec.get("candidate_head_sha")
        or (run or {}).get("candidate_head_sha"))
    measured_sha = _sha40(exact.get("measured_head_sha"))
    measurement_ref = _packet_text(
        exact.get("measurement_ref") or exact.get("run_id")
        or exact.get("url"))
    if candidate_sha is None:
        miss("candidate_head_sha")
    if measured_sha is None:
        miss("measured_head_sha")
    elif candidate_sha is not None \
            and measured_sha != candidate_sha:
        miss("exact_head_measurement_mismatch")
        findings.append("measurement_is_for_a_different_head")
    if not measurement_ref:
        miss("measurement_ref")
    exact_head = {
        "candidate_head_sha": candidate_sha,
        "base_sha": _sha40(exact.get("base_sha")
                           or spec.get("base_sha")),
        "measured_head_sha": measured_sha,
        "measurement_ref": measurement_ref or None,
        "requirement": (
            "Fresh measurement on the exact candidate head SHA, "
            "compared against the base failing set; any head "
            "movement (rebase, amend, new commit) re-owes the "
            "measurement and the reviewer clear for the new "
            "head. A boolean claim or a run on another head "
            "does not satisfy this."),
        "satisfied": bool(candidate_sha
                          and measured_sha == candidate_sha
                          and measurement_ref),
    }

    # -- census recount ------------------------------------------
    census_raw = spec.get("census") \
        if isinstance(spec.get("census"), dict) else {}
    census_before = _census_block(census_raw.get("before"))
    census_after = _census_block(census_raw.get("after"))
    recount_sha = _sha40(census_raw.get("recount_head_sha"))
    if census_before is None or "tools" not in census_before:
        miss("census_before")
    if census_after is None or "tools" not in census_after:
        miss("census_after")
    if recount_sha is None:
        miss("census_recount_head_sha")
    elif candidate_sha is not None and recount_sha != candidate_sha:
        miss("census_recount_head_mismatch")
    census_delta = {}
    if census_before and census_after:
        census_delta = {
            key: census_after[key] - census_before[key]
            for key in census_before.keys() & census_after.keys()}
    expected_delta = census_raw.get("expected_tool_delta")
    if expected_delta is not None:
        if isinstance(expected_delta, bool) \
                or not isinstance(expected_delta, int):
            return _err("bad_input",
                        "census.expected_tool_delta must be "
                        "an integer")
        if census_delta.get("tools") != expected_delta:
            miss("census_delta_unexplained")
    census = {
        "before": census_before, "after": census_after,
        "delta": census_delta,
        "recount_head_sha": recount_sha,
        "expected_tool_delta": expected_delta,
        "method": _packet_text(census_raw.get("method")) or None,
        "requirement": (
            "Recount census/graph/ceiling counts on the exact "
            "candidate head at push time (second-merger "
            "recount): every merge moves shared counts, lint "
            "ceilings only move down, and a recount taken on "
            "another head does not satisfy this."),
        "satisfied": bool(
            census_before and census_after
            and "tools" in census_before
            and "tools" in census_after
            and candidate_sha and recount_sha == candidate_sha
            and (expected_delta is None
                 or census_delta.get("tools") == expected_delta)),
    }

    # -- breaker cases -------------------------------------------
    breaker_raw = spec.get("breaker_cases")
    if breaker_raw is not None and (
            not isinstance(breaker_raw, list)
            or len(breaker_raw) > 100):
        return _err("bad_input",
                    "breaker_cases must be a list of <= 100; "
                    "refused, not truncated")
    breaker_cases: list[dict[str, Any]] = []
    for item in breaker_raw or []:
        if isinstance(item, str):
            name, status, note = item, "not_run", ""
        elif isinstance(item, dict):
            name = _packet_text(item.get("name")
                                or item.get("id"), 240)
            status = str(item.get("status") or "not_run").lower()
            status = {"passed": "pass", "failed": "fail"}.get(
                status, status)
            if status not in ("pass", "fail", "not_run"):
                status = "not_run"
            note = _packet_text(item.get("evidence"))
        else:
            return _err("bad_input",
                        "each breaker case must be a name or an "
                        "object with name/status")
        if name:
            breaker_cases.append({"name": name, "status": status,
                                  "evidence": note or None})
    if not breaker_cases:
        miss("breaker_cases")
    if any(case["status"] == "fail" for case in breaker_cases):
        reject_reasons.append("breaker_case_failed")
    if any(case["status"] == "not_run" for case in breaker_cases):
        miss("breaker_cases_not_run")

    # -- changed files, tests, risk/rollback ---------------------
    changed_raw = spec.get("changed_files")
    if changed_raw is not None and (
            not isinstance(changed_raw, list)
            or len(changed_raw) > 200):
        return _err("bad_input",
                    "changed_files must be a list of <= 200; "
                    "refused, not truncated")
    changed_files, problem = _strings(
        changed_raw, "packet changed_files", cap=200) \
        if changed_raw else ([], None)
    if problem:
        return _err("bad_input", problem)
    assert changed_files is not None
    if not changed_files:
        miss("changed_files")
    tests_raw = spec.get("tests") \
        if isinstance(spec.get("tests"), dict) else {}
    tests_passed = tests_raw.get("passed")
    tests_failed = tests_raw.get("failed")
    tests_ok = (
        isinstance(tests_passed, int)
        and not isinstance(tests_passed, bool) and tests_passed > 0
        and isinstance(tests_failed, int)
        and not isinstance(tests_failed, bool)
        and tests_failed == 0)
    if tests_passed is None or tests_failed is None:
        miss("test_results")
    elif isinstance(tests_failed, int) and tests_failed > 0:
        reject_reasons.append("tests_failed")
    elif not tests_ok:
        miss("test_results")
    tests = {"passed": tests_passed, "failed": tests_failed,
             "command": _packet_text(tests_raw.get("command"))
             or None, "satisfied": tests_ok}
    risk_raw = spec.get("risk") \
        if isinstance(spec.get("risk"), dict) else {}
    surfaces_raw = risk_raw.get("surfaces")
    if surfaces_raw is not None and (
            not isinstance(surfaces_raw, list)
            or len(surfaces_raw) > 50):
        return _err("bad_input",
                    "risk.surfaces must be a list of <= 50; "
                    "refused, not truncated")
    _packet_surfaces, problem = _strings(
        surfaces_raw, "packet risk.surfaces", cap=50) \
        if surfaces_raw else ([], None)
    if problem:
        return _err("bad_input", problem)
    assert _packet_surfaces is not None
    risk_level = str(risk_raw.get("level") or "").lower()
    rollback = _packet_text(risk_raw.get("rollback")
                            or spec.get("rollback"), 1000)
    mitigation = _packet_text(risk_raw.get("mitigation"), 1000)
    if risk_level not in _PACKET_RISK_LEVELS:
        miss("risk_level")
    if not _packet_text(risk_raw.get("blast_radius")):
        miss("blast_radius")
    if not rollback:
        miss("rollback_plan")
    if risk_level in ("high", "critical") and not mitigation:
        miss("risk_mitigation")
    risk = {
        "level": risk_level or None,
        "blast_radius": _packet_text(
            risk_raw.get("blast_radius")) or None,
        "surfaces": _packet_surfaces,
        "rollback": rollback or None,
        "mitigation": mitigation or None,
        "reversibility": _packet_text(
            risk_raw.get("reversibility")) or None,
        "satisfied": bool(
            risk_level in _PACKET_RISK_LEVELS
            and _packet_text(risk_raw.get("blast_radius"))
            and rollback
            and (risk_level not in ("high", "critical")
                 or mitigation)),
    }

    # -- verdict + reviewer checklist ----------------------------
    reject_reasons = sorted(set(reject_reasons))
    if reject_reasons:
        verdict = "reject"
    elif missing:
        verdict = "inconclusive"
    else:
        verdict = "promote_to_review"

    def check(item_id: str, label: str, satisfied: bool,
              blocking: bool = True,
              failed: bool = False) -> dict[str, Any]:
        status = "fail" if failed else (
            "pass" if satisfied else
            "missing" if blocking else "owed")
        return {"id": item_id, "label": label, "status": status,
                "blocking": blocking}

    checklist = [
        check("evaluator_gates",
              "Evaluator gates all pass on recomputed evidence",
              bool(evaluation and (evaluation.get("gates") or {})
                   and all((evaluation.get("gates") or {})
                           .values())),
              failed="evaluator_reject" in reject_reasons),
        check("proof_level",
              f"Proof level earns the required "
              f"{proof_required} rung",
              proof["satisfied"]),
        check("exact_head_measurement",
              "Fresh measurement on the exact candidate head",
              exact_head["satisfied"]),
        check("breaker_cases",
              "Breaker cases executed and passing",
              bool(breaker_cases) and all(
                  case["status"] == "pass"
                  for case in breaker_cases),
              failed="breaker_case_failed" in reject_reasons),
        check("census_recount",
              "Census recount on the exact candidate head",
              census["satisfied"]),
        check("risk_rollback",
              "Risk, blast radius and rollback stated",
              risk["satisfied"]),
        check("changed_files",
              "Changed files and scope declared",
              bool(changed_files)),
        check("test_results", "Test results recorded, none "
              "failing", tests_ok,
              failed="tests_failed" in reject_reasons),
        check("receipt_integrity",
              "Run/evaluation receipt verifies against its "
              "payload", receipt_status == "verified",
              failed=receipt_status == "invalid"),
        check("verify_measurement_run",
              "Reviewer verifies the measurement run is on the "
              "exact head and compares its failing set with the "
              "base", False, blocking=False),
        check("breaker_reviewer_clear",
              "Breaker reviewer clears this exact head",
              False, blocking=False),
        check("seam_reviewer_clear",
              "Seam reviewer clears this exact head",
              False, blocking=False),
    ]
    if proof_required == "live" or effective_proof == "live":
        checklist.append(check(
            "verify_live_source",
            "Reviewer independently verifies the live source "
            "evidence (hash receipts are tamper-evidence, not "
            "signatures)", False, blocking=False))
    checklist.append(check(
        "merge_decision",
        "Merge decision by a human/team reviewer; this packet "
        "never authorises merge", False, blocking=False))
    packet = {
        "proposal_id": _packet_text(
            spec.get("proposal_id")
            or (evaluation or {}).get("proposal_id")
            or (run or {}).get("proposal_id") or "unknown", 160),
        "experiment_id": _packet_text(
            spec.get("experiment_id")
            or (run or {}).get("experiment_id"), 160) or None,
        "gap": {"kind": _packet_text(gap.get("kind"), 120)
                or None,
                "subject": _packet_text(gap.get("subject"), 240)
                or None},
        "title": _packet_text(spec.get("title"), 240) or None,
        "scope": _packet_text(spec.get("scope"), 1000) or None,
        "verdict": verdict,
        "evaluator": {
            "basis": evaluator_basis, "evaluation": evaluation},
        "run": None if run is None else {
            key: run.get(key) for key in (
                "run_id", "seed", "cases", "trials_executed",
                "stopped_reason", "summary", "trial_head_hash",
                "proof_level", "proof_required",
                "candidate_head_sha",
                "candidate_exact_head_measured")},
        "receipt_status": receipt_status,
        "proof": proof,
        "exact_head": exact_head,
        "census": census,
        "breaker_cases": breaker_cases,
        "recommended_breaker_cases": list(_RECOMMENDED_BREAKERS),
        "changed_files": changed_files,
        "tests": tests,
        "risk": risk,
        "reviewer_checklist": checklist,
        "missing_evidence": missing,
        "reject_reasons": reject_reasons,
        "findings": findings,
        "next_steps": (
            [f"supply missing evidence: {code}"
             for code in missing]
            + ["discard or fix the candidate; record the lesson"]
            if verdict == "reject" else
            [f"supply missing evidence: {code}"
             for code in missing]
            if verdict == "inconclusive" else
            ["human/team review of the exact head; breaker and "
             "seam clears owed on this head",
             "merge only on reviewer clear plus green exact-"
             "head measurement; this packet does not authorise "
             "merge"]),
        "gain_claimed": verdict == "promote_to_review",
        "merge_authorized": False,
    }
    packet["packet_id"] = _hash(packet)[:16]
    return {"ok": True, "action": "promotion_packet",
            "packet": packet, "verdict": verdict,
            "missing_evidence": missing,
            "findings": findings,
            "receipt": _receipt("promotion-packet", packet),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False,
            "gain_claimed": packet["gain_claimed"]}


_BOARD_ROLES = ("author", "reviewer", "breaker")
_BOARD_DECISIONS = {
    "approve": "approve", "approved": "approve",
    "promote_to_review": "approve", "clear": "approve",
    "changes_requested": "changes_requested",
    "request_changes": "changes_requested",
    "reject": "reject", "rejected": "reject",
    "abstain": "abstain",
}
_BOARD_REQ_VERDICTS = {
    "pass": "pass", "passed": "pass", "fail": "fail",
    "failed": "fail", "abstain": "abstain",
    "not_checked": "not_checked", "missing": "not_checked",
}
_BOARD_QUORUM_FLOOR = {"min_approvals": 2,
                       "min_breaker_approvals": 1}


def _board_name(value: Any) -> str:
    return _packet_text(value, 120)


def _board_requirements(packet: dict[str, Any]) -> list[str]:
    checklist = packet.get("reviewer_checklist")
    requirements: list[str] = []
    if isinstance(checklist, list):
        for item in checklist:
            if isinstance(item, dict) and item.get("blocking") \
                    and _packet_text(item.get("id"), 80):
                req = _packet_text(item.get("id"), 80)
                if req not in requirements:
                    requirements.append(req)
    return requirements[:50]


def _board_chain(entries: list[dict[str, Any]],
                 kind: str) -> list[dict[str, Any]]:
    chained: list[dict[str, Any]] = []
    previous = ""
    for seq, entry in enumerate(entries):
        body = {"seq": seq, "kind": kind, "previous": previous,
                **entry}
        digest = _hash(body)
        chained.append({**body, "entry_hash": digest})
        previous = digest
    return chained


def review_board(spec: Any) -> dict[str, Any]:
    """Convene a multi-reviewer board over a promotion packet.

    The board is the step after ``promotion_packet``: named
    people in Author / Reviewer / Breaker roles record
    per-requirement verdicts bound to the packet hash and the
    exact candidate head, and the board -- not any single
    reviewer, and never the author alone -- decides.

    Honesty rules, all load-bearing:

    * The packet is verified, not trusted: its ``packet_id``
      must recompute from its contents, an optional packet
      receipt must verify against it, and a packet claiming
      ``merge_authorized`` is tampered by definition (the organ
      never authorises merge). When ``packet_spec`` is supplied
      the packet is recomputed from that spec and a supplied
      packet that differs is named. A tampered packet is
      ``rejected``; an ``inconclusive`` packet can only earn
      ``changes_requested`` and a ``reject`` packet is
      ``rejected``, however the reviewers vote.
    * Conflict of interest: the author cannot be the breaker
      on their own packet and author verdicts never count
      toward quorum. Verdicts from people not on the roster,
      or claiming a role the roster does not give them, do
      not count as claimed.
    * Quorum has a floor the caller cannot lower: at least
      two distinct non-author approvals, at least one of them
      from a breaker seat. A caller may raise the quorum,
      never lower it; a lowered quorum is named and the floor
      is enforced.
    * Every verdict binds to the packet hash (or packet id)
      and the exact head SHA. A verdict on another head, or
      for another packet, is invalidated as stale -- and if
      the current head has moved past the packet head, every
      verdict is stale and the board can only ask for a fresh
      packet on the new head. Approving while a requirement
      verdict is missing or failing is not an approval; it is
      recorded as ``changes_requested``.
    * Dissent is recorded, hash-chained, and blocks
      promotion: any counted ``changes_requested`` or failed
      requirement holds the board at ``changes_requested``; a
      breaker reject, or two reviewer rejects, is
      ``rejected``. The strongest decision remains
      ``promote_to_review`` and ``merge_authorized`` is always
      ``False``.
    * The returned ``export`` bundle is tamper-evident:
      ``review_board_import`` re-runs the board from the
      bundle's embedded inputs and compares decision, chains
      and board hash, so editing a verdict, the packet or the
      decision after export is detected. Hash chains are
      tamper-evidence, not signatures: they prove the bundle
      was not altered, not who wrote it.
    """
    board_spec, problem = _coerce(spec, "board", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(board_spec, dict):
        return _err("bad_input", "board must be an object")
    spec = board_spec
    findings: list[str] = []
    missing: list[str] = []
    reject_reasons: list[str] = []

    def miss(code: str) -> None:
        if code not in missing:
            missing.append(code)

    def find(code: str) -> None:
        if code not in findings:
            findings.append(code)

    if spec.get("merge_authorized"):
        find("caller_merge_authorization_ignored")
    if "decision" in spec or "verdict" in spec:
        find("caller_decision_ignored")

    # -- packet: verify or recompute, never trust --------------
    packet: dict[str, Any] | None = None
    supplied = spec.get("packet")
    if isinstance(supplied, dict) \
            and isinstance(supplied.get("packet"), dict):
        supplied = supplied["packet"]
    if spec.get("packet_spec") is not None:
        recomputed = promotion_packet(spec["packet_spec"])
        if not recomputed.get("ok"):
            return recomputed
        packet = recomputed["packet"]
        if isinstance(supplied, dict) \
                and _hash(supplied) != _hash(packet):
            find("supplied_packet_differs_from_recomputed")
    elif isinstance(supplied, dict):
        packet = supplied
    elif supplied is not None:
        return _err("bad_input", "board.packet must be an object")
    if packet is None:
        miss("promotion_packet")
        packet = {}
    packet_hash = _hash(packet) if packet else None
    packet_id = _packet_text(packet.get("packet_id"), 80) or None
    tampered = False
    if packet:
        body = {k: v for k, v in packet.items()
                if k != "packet_id"}
        if packet_id != _hash(body)[:16]:
            tampered = True
            find("packet_id_does_not_recompute")
        if packet.get("merge_authorized"):
            tampered = True
            find("packet_claims_merge_authorization")
        receipt = spec.get("packet_receipt")
        if receipt is not None:
            checked = verify_receipt(receipt, packet)
            if not checked.get("valid"):
                tampered = True
                find("packet_receipt_invalid")
    packet_verdict = str(packet.get("verdict") or "")
    if packet and packet_verdict not in (
            "promote_to_review", "inconclusive", "reject"):
        find("packet_verdict_unrecognised")
        packet_verdict = "inconclusive"
    exact = packet.get("exact_head") \
        if isinstance(packet.get("exact_head"), dict) else {}
    packet_head = _sha40(exact.get("candidate_head_sha"))
    if packet and packet_head is None:
        miss("packet_candidate_head_sha")
    current_head = _sha40(spec.get("current_head_sha")
                          or spec.get("head_sha"))
    if spec.get("current_head_sha") is not None \
            and current_head is None:
        return _err("bad_input",
                    "current_head_sha must be a 40-hex SHA")
    stale_board = bool(packet_head and current_head
                       and current_head != packet_head)
    if stale_board:
        find("head_moved_since_packet")
        miss("fresh_packet_on_current_head")
    requirements = _board_requirements(packet)
    if packet and not requirements:
        find("packet_checklist_missing")
        miss("packet_requirements")

    # -- roster: author / reviewer / breaker seats --------------
    roster_raw = spec.get("roster") or spec.get("reviewers") or []
    if not isinstance(roster_raw, list) or len(roster_raw) > 50:
        return _err("bad_input",
                    "roster must be a list of <= 50; refused, "
                    "not truncated")
    roster: list[dict[str, str]] = []
    roles_by_key: dict[str, set[str]] = {}
    display_by_key: dict[str, str] = {}
    for item in roster_raw:
        if isinstance(item, str):
            name, role = _board_name(item), "reviewer"
        elif isinstance(item, dict):
            name = _board_name(item.get("name")
                               or item.get("reviewer"))
            role = str(item.get("role") or "reviewer").lower()
            role = {"seam": "reviewer"}.get(role, role)
        else:
            return _err("bad_input",
                        "each roster seat must be a name or "
                        "{name, role}")
        if not name:
            return _err("bad_input", "roster seat needs a name")
        if role not in _BOARD_ROLES:
            return _err("bad_input",
                        "roster role must be author|reviewer|"
                        "breaker")
        key = name.lower()
        display_by_key.setdefault(key, name)
        if role not in roles_by_key.setdefault(key, set()):
            roles_by_key[key].add(role)
            roster.append({"name": display_by_key[key],
                           "role": role})
    author = _board_name(spec.get("author"))
    authors = {key for key, roles in roles_by_key.items()
               if "author" in roles}
    if author:
        key = author.lower()
        display_by_key.setdefault(key, author)
        if key not in authors:
            authors.add(key)
            roles_by_key.setdefault(key, set()).add("author")
            roster.append({"name": author, "role": "author"})
    if not authors:
        miss("board_author")
    if len(authors) > 1:
        find("multiple_authors_named")
        miss("single_board_author")
    author_key = next(iter(authors)) if len(authors) == 1 \
        else None
    author_name = display_by_key.get(author_key) \
        if author_key else None
    if author_key and "breaker" in roles_by_key.get(
            author_key, set()):
        find("conflict_of_interest_author_is_breaker")
    eligible = {key: roles for key, roles in roles_by_key.items()
                if key != author_key
                and roles & {"reviewer", "breaker"}}
    breaker_seats = {key for key, roles in eligible.items()
                     if "breaker" in roles}
    if len(eligible) < _BOARD_QUORUM_FLOOR["min_approvals"]:
        miss("quorum_roster_reviewers")
    if not breaker_seats:
        miss("quorum_roster_breaker")

    # -- quorum: caller may raise, never lower ------------------
    quorum_raw = spec.get("quorum") \
        if isinstance(spec.get("quorum"), dict) else {}
    quorum: dict[str, int] = {}
    for field, floor in _BOARD_QUORUM_FLOOR.items():
        value = quorum_raw.get(field)
        if value is None:
            quorum[field] = floor
        elif isinstance(value, bool) \
                or not isinstance(value, int) \
                or not 1 <= value <= 50:
            return _err("bad_input",
                        f"quorum.{field} must be an int 1..50")
        elif value < floor:
            find("quorum_below_floor_enforced")
            quorum[field] = floor
        else:
            quorum[field] = value

    # -- verdicts: bound, role-checked, hash-chained ------------
    verdicts_raw = spec.get("verdicts") or []
    if not isinstance(verdicts_raw, list) \
            or len(verdicts_raw) > 200:
        return _err("bad_input",
                    "verdicts must be a list of <= 200; "
                    "refused, not truncated")
    normalized: list[dict[str, Any]] = []
    for item in verdicts_raw:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each verdict must be an object")
        name = _board_name(item.get("reviewer")
                           or item.get("name"))
        if not name:
            return _err("bad_input", "verdict needs a reviewer")
        key = name.lower()
        claimed_role = str(item.get("role") or "").lower()
        claimed_role = {"seam": "reviewer"}.get(
            claimed_role, claimed_role) or None
        decision = _BOARD_DECISIONS.get(
            str(item.get("decision")
                or item.get("verdict") or "").lower())
        if decision is None:
            return _err("bad_input",
                        "verdict decision must be approve|"
                        "changes_requested|reject|abstain")
        req_raw = item.get("requirements") or {}
        req_verdicts: dict[str, dict[str, Any]] = {}
        if isinstance(req_raw, dict):
            pairs = [{"id": k, "verdict": v}
                     if not isinstance(v, dict)
                     else {"id": k, **v}
                     for k, v in req_raw.items()]
        elif isinstance(req_raw, list):
            pairs = req_raw
        else:
            return _err("bad_input",
                        "verdict.requirements must be an object "
                        "or a list")
        if len(pairs) > 50:
            return _err("bad_input",
                        "verdict.requirements capped at 50")
        for pair in pairs:
            if not isinstance(pair, dict):
                return _err("bad_input",
                            "requirement verdict must be an "
                            "object")
            req_id = _packet_text(pair.get("id"), 80)
            req_verdict = _BOARD_REQ_VERDICTS.get(str(
                pair.get("verdict") or pair.get("status")
                or "").lower())
            if not req_id or req_verdict is None:
                return _err("bad_input",
                            "requirement verdict needs id and "
                            "pass|fail|abstain|not_checked")
            if req_id in req_verdicts:
                return _err("bad_input",
                            f"duplicate requirement verdict "
                            f"{req_id}")
            req_verdicts[req_id] = {
                "verdict": req_verdict,
                "note": _packet_text(pair.get("note"), 500)
                or None}
        head = _sha40(item.get("head_sha")
                      or item.get("candidate_head_sha"))
        bound_hash = _packet_text(
            item.get("packet_hash"), 80).lower() or None
        bound_id = _packet_text(item.get("packet_id"), 80) \
            or None
        reasons: list[str] = []
        roster_roles = roles_by_key.get(key, set())
        if key == author_key:
            reasons.append("author_verdict_not_counted")
            find("author_verdict_not_counted")
            role = "author"
        elif key not in eligible:
            reasons.append("reviewer_not_on_roster")
            find("unrostered_verdict_not_counted")
            role = claimed_role or "reviewer"
        else:
            role = "breaker" if "breaker" in roster_roles \
                else "reviewer"
            if claimed_role and claimed_role != role:
                find("verdict_role_claim_overridden_by_roster")
        if stale_board:
            reasons.append("stale_head_board")
        elif head is None:
            reasons.append("verdict_head_unbound")
        elif packet_head and head != packet_head:
            reasons.append("stale_head_verdict")
            find("stale_head_verdict_invalidated")
        if bound_hash is None and bound_id is None:
            reasons.append("verdict_packet_unbound")
        elif bound_hash is not None \
                and bound_hash != packet_hash:
            reasons.append("verdict_packet_mismatch")
            find("verdict_for_another_packet_invalidated")
        elif bound_id is not None and bound_id != packet_id:
            reasons.append("verdict_packet_mismatch")
            find("verdict_for_another_packet_invalidated")
        unknown = sorted(set(req_verdicts) - set(requirements))
        if unknown:
            reasons.append("unknown_requirement_verdict")
            find("unknown_requirement_verdict")
        effective = decision
        failed = sorted(r for r, v in req_verdicts.items()
                        if v["verdict"] == "fail")
        unchecked = [r for r in requirements
                     if req_verdicts.get(r, {}).get("verdict")
                     != "pass"]
        if decision == "approve" and failed:
            effective = "changes_requested"
            find("approve_with_failed_requirement_recorded_"
                 "as_changes_requested")
        elif decision == "approve" and unchecked:
            effective = "changes_requested"
            find("approve_without_all_requirements_passing_"
                 "recorded_as_changes_requested")
        normalized.append({
            "reviewer": display_by_key.get(key, name),
            "reviewer_key": key, "role": role,
            "decision": decision,
            "effective_decision": effective,
            "head_sha": head, "packet_hash": bound_hash,
            "packet_id": bound_id,
            "requirements": req_verdicts,
            "failed_requirements": failed,
            "note": _packet_text(item.get("note")
                                 or item.get("dissent"), 1000)
            or None,
            "at": _packet_text(item.get("at"), 40) or None,
            "invalid_reasons": reasons,
            "counted": False, "superseded": False,
        })
    # Latest verdict per reviewer is the one that can count; an
    # earlier clear never resurrects past a later verdict.
    latest: dict[str, int] = {}
    for index, verdict in enumerate(normalized):
        latest[verdict["reviewer_key"]] = index
    for index, verdict in enumerate(normalized):
        if latest[verdict["reviewer_key"]] != index:
            verdict["superseded"] = True
        elif not verdict["invalid_reasons"]:
            verdict["counted"] = True
    counted = [v for v in normalized if v["counted"]]
    invalidated = [
        {"reviewer": v["reviewer"], "role": v["role"],
         "decision": v["decision"],
         "reasons": v["invalid_reasons"]
         or (["superseded_by_later_verdict"]
             if v["superseded"] else [])}
        for v in normalized if not v["counted"]]
    verdict_chain = _board_chain([
        {k: v[k] for k in (
            "reviewer", "role", "decision",
            "effective_decision", "head_sha", "packet_hash",
            "packet_id", "requirements",
            "failed_requirements", "note", "at",
            "invalid_reasons", "counted", "superseded")}
        for v in normalized], "board-verdict")
    dissent_chain = _board_chain([
        {"reviewer": v["reviewer"], "role": v["role"],
         "decision": v["effective_decision"],
         "failed_requirements": v["failed_requirements"],
         "note": v["note"], "head_sha": v["head_sha"],
         "packet_hash": packet_hash, "packet_id": packet_id}
        for v in counted
        if v["effective_decision"] in (
            "changes_requested", "reject")
        or v["failed_requirements"]], "board-dissent")

    # -- per-requirement aggregate + quorum tally ---------------
    requirement_board: list[dict[str, Any]] = []
    for req in requirements:
        tally = Counter(
            v["requirements"][req]["verdict"]
            for v in counted if req in v["requirements"])
        status = "fail" if tally.get("fail") else (
            "pass" if tally.get("pass", 0)
            >= quorum["min_approvals"] else "pending")
        requirement_board.append({
            "id": req, "status": status,
            "passed_count": tally.get("pass", 0),
            "failed_count": tally.get("fail", 0),
            "abstain": tally.get("abstain", 0),
            "not_checked": tally.get("not_checked", 0),
            "failed_by": [v["reviewer"] for v in counted
                          if v["requirements"].get(
                              req, {}).get("verdict")
                          == "fail"]})
    approvals = [v for v in counted
                 if v["effective_decision"] == "approve"]
    breaker_approvals = [v for v in approvals
                         if v["role"] == "breaker"]
    rejects = [v for v in counted
               if v["effective_decision"] == "reject"]
    changes = [v for v in counted
               if v["effective_decision"]
               == "changes_requested"]
    abstains = [v for v in counted
                if v["effective_decision"] == "abstain"]
    quorum_met = bool(
        len(approvals) >= quorum["min_approvals"]
        and len(breaker_approvals)
        >= quorum["min_breaker_approvals"])
    if not quorum_met:
        miss("board_quorum")
    if len(breaker_approvals) \
            < quorum["min_breaker_approvals"]:
        miss("breaker_approval")

    # -- decision ------------------------------------------------
    if tampered:
        decision = "rejected"
        reject_reasons.append("tampered_packet")
    elif stale_board:
        decision = "changes_requested"
    elif packet_verdict == "reject":
        decision = "rejected"
        reject_reasons.append("packet_reject")
    elif any(v["role"] == "breaker" for v in rejects) \
            or len(rejects) >= 2:
        decision = "rejected"
        reject_reasons.append("board_reject_quorum")
    elif packet_verdict != "promote_to_review" or missing \
            or changes or rejects \
            or any(r["status"] != "pass"
                   for r in requirement_board) \
            or not quorum_met:
        decision = "changes_requested"
        if packet_verdict == "inconclusive":
            miss("packet_promote_to_review")
    else:
        decision = "promote_to_review"
    owed: list[str] = []
    if stale_board:
        owed.append("assemble a fresh packet and verdicts on "
                    "the current head; every verdict here is "
                    "stale")
    if decision == "changes_requested" and not stale_board:
        if len(approvals) < quorum["min_approvals"]:
            owed.append(
                f"{quorum['min_approvals'] - len(approvals)} "
                "more distinct non-author approval(s) bound "
                "to this packet hash and exact head")
        if len(breaker_approvals) \
                < quorum["min_breaker_approvals"]:
            owed.append("a breaker-seat approval (never the "
                        "author) on this exact head")
        for verdict in changes + rejects:
            owed.append(
                f"resolve dissent from {verdict['reviewer']} "
                f"({verdict['role']})")
        for code in missing:
            owed.append(f"supply missing evidence: {code}")
    if decision == "promote_to_review":
        owed.append("human/team merge decision on this exact "
                    "head; the board promotes to review only "
                    "and never authorises merge")
    if decision == "rejected":
        owed.append("discard or fix the candidate, record the "
                    "lesson, and convene a fresh board on a "
                    "new packet")
    summary = (
        f"Board decision: {decision} for packet "
        f"{packet_id or 'unknown'} on head "
        f"{(packet_head or 'unknown')[:12]} -- "
        f"{len(approvals)} approval(s) "
        f"({len(breaker_approvals)} breaker), "
        f"{len(changes)} changes-requested, "
        f"{len(rejects)} reject(s), {len(abstains)} "
        f"abstention(s), {len(dissent_chain)} dissent "
        f"entr{'y' if len(dissent_chain) == 1 else 'ies'} "
        "hash-chained; quorum "
        f"{'met' if quorum_met else 'not met'} "
        f"({quorum['min_approvals']} approvals incl. "
        f"{quorum['min_breaker_approvals']} breaker, author "
        "never counts). Merge is not authorised by this board.")
    core = {
        "packet_id": packet_id, "packet_hash": packet_hash,
        "packet_verdict": packet_verdict or None,
        "candidate_head_sha": packet_head,
        "current_head_sha": current_head,
        "stale": stale_board,
        "author": author_name, "roster": roster,
        "quorum": quorum, "quorum_met": quorum_met,
        "requirements": requirement_board,
        "counted_verdicts": [
            {k: v[k] for k in (
                "reviewer", "role", "decision",
                "effective_decision", "head_sha",
                "failed_requirements", "note")}
            for v in counted],
        "invalidated_verdicts": invalidated,
        "verdict_chain": verdict_chain,
        "dissent_chain": dissent_chain,
        "approvals": len(approvals),
        "breaker_approvals": len(breaker_approvals),
        "decision": decision,
        "missing_evidence": missing,
        "reject_reasons": sorted(set(reject_reasons)),
        "findings": findings, "owed": owed,
        "summary": summary,
        "merge_authorized": False,
    }
    board_hash = _hash(core)
    export = {
        "kind": "experiment-review-board", "version": 1,
        "board_hash": board_hash, "decision": decision,
        "packet": packet, "packet_hash": packet_hash,
        "packet_id": packet_id,
        "candidate_head_sha": packet_head,
        "inputs": {
            "packet": packet,
            "packet_receipt": spec.get("packet_receipt"),
            "author": author_name, "roster": roster,
            "quorum": quorum_raw,
            "verdicts": verdicts_raw,
            "current_head_sha": current_head},
        "core": core,
        "receipt": _receipt("experiment-review-board",
                            {"board_hash": board_hash,
                             "decision": decision,
                             "packet_hash": packet_hash,
                             "candidate_head_sha":
                                 packet_head}),
        "merge_authorized": False,
    }
    return {"ok": True, "action": "review_board",
            "board": {**core, "board_hash": board_hash},
            "decision": decision, "summary": summary,
            "export": export,
            "receipt": export["receipt"],
            "missing_evidence": missing, "findings": findings,
            "merge_authorized": False,
            "gain_claimed": decision == "promote_to_review"}


def review_board_import(spec: Any) -> dict[str, Any]:
    """Import and verify an exported review-board bundle.

    Verification is recomputation, not trust: the board is
    re-run from the bundle's embedded inputs and the decision,
    verdict/dissent chains and board hash must match the
    bundle exactly. Editing a verdict, the packet, a chain
    entry or the decision after export makes the bundle
    invalid and its claimed decision is not returned as
    trusted. A bundle that verifies but whose packet head no
    longer equals the supplied current head is reported
    stale, with ``promote_to_review`` downgraded to
    ``changes_requested`` -- a clear for a head that moved
    clears nothing. ``merge_authorized`` is always ``False``.
    """
    import_spec, problem = _coerce(spec, "board_import", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(import_spec, dict):
        return _err("bad_input",
                    "board_import must be an object")
    bundle = import_spec.get("bundle") \
        or import_spec.get("export") or import_spec
    if not isinstance(bundle, dict):
        return _err("bad_input", "bundle must be an object")
    findings: list[str] = []
    if bundle.get("kind") != "experiment-review-board":
        findings.append("bundle_kind_unrecognised")
    if bundle.get("merge_authorized"):
        findings.append("bundle_claims_merge_authorization")
    inputs = bundle.get("inputs")
    if not isinstance(inputs, dict):
        return {"ok": True, "action": "review_board_import",
                "valid": False,
                "findings": findings + ["bundle_inputs_missing"],
                "decision": None, "stale": None,
                "merge_authorized": False,
                "gain_claimed": False}
    packet = bundle.get("packet")
    if not isinstance(packet, dict) \
            or _hash(packet) != bundle.get("packet_hash"):
        findings.append("packet_hash_mismatch")
    if isinstance(inputs.get("packet"), dict) \
            and isinstance(packet, dict) \
            and _hash(inputs["packet"]) != _hash(packet):
        findings.append("inputs_packet_differs_from_bundle")
    rerun = review_board(inputs)
    if not rerun.get("ok"):
        return {"ok": True, "action": "review_board_import",
                "valid": False,
                "findings": findings
                + [f"board_rerun_failed: "
                   f"{rerun.get('error')}"],
                "decision": None, "stale": None,
                "merge_authorized": False,
                "gain_claimed": False}
    board = rerun["board"]
    if bundle.get("board_hash") != board["board_hash"]:
        findings.append("board_hash_mismatch")
    if bundle.get("decision") != board["decision"]:
        findings.append("decision_mismatch")
    core = bundle.get("core")
    if not isinstance(core, dict) \
            or _hash(core) != bundle.get("board_hash"):
        findings.append("core_hash_mismatch")
    elif core.get("verdict_chain") != board["verdict_chain"] \
            or core.get("dissent_chain") \
            != board["dissent_chain"]:
        findings.append("chain_mismatch")
    receipt = bundle.get("receipt")
    checked = verify_receipt(receipt, {
        "board_hash": bundle.get("board_hash"),
        "decision": bundle.get("decision"),
        "packet_hash": bundle.get("packet_hash"),
        "candidate_head_sha":
            bundle.get("candidate_head_sha")}) \
        if isinstance(receipt, dict) else {"valid": False}
    if not checked.get("valid"):
        findings.append("bundle_receipt_invalid")
    valid = not findings
    current_head = _sha40(import_spec.get("current_head_sha")
                          or import_spec.get("head_sha"))
    packet_head = board["candidate_head_sha"]
    stale = bool(current_head and packet_head
                 and current_head != packet_head) \
        or board["stale"]
    decision = board["decision"] if valid else None
    effective = decision
    if valid and stale and decision == "promote_to_review":
        effective = "changes_requested"
        findings.append("head_moved_since_board")
    summary = (
        "Imported board bundle "
        + ("verifies: decision "
           f"{decision}, effective decision {effective}"
           + (" (stale head; fresh packet and verdicts owed)"
              if stale else "")
           if valid else
           "does NOT verify; its claimed decision is not "
           "trusted")
        + ". Merge is not authorised by this board.")
    return {"ok": True, "action": "review_board_import",
            "valid": valid, "findings": findings,
            "decision": decision,
            "effective_decision": effective,
            "recomputed_decision": board["decision"],
            "stale": stale,
            "board_hash": board["board_hash"],
            "packet_id": board["packet_id"],
            "candidate_head_sha": packet_head,
            "summary": summary,
            "merge_authorized": False,
            "gain_claimed": bool(
                valid and effective == "promote_to_review")}


# -- board transport: hash-verified envelopes between hosts ----
#
# Transport is a codec and a plan, never a send. Encoding proves
# only that an envelope exists; handed_off is a caller claim the
# organ cannot verify; received means a decoder was presented the
# envelope; applied means it verified, re-ran the board rules and
# was accepted in sequence. Those four proof levels never blur.

_TRANSPORT_CHANNELS = {"file": 262144, "http": 32768,
                       "telegram": 3500, "whatsapp": 3500}
_TRANSPORT_MAX_CHARS = 1048576
_TRANSPORT_MAX_CHUNKS = 2000
_TRANSPORT_MAX_TTL = 604800
_IDENTITY = re.compile(r"^[A-Za-z0-9_.:/@-]{1,160}$")
_HASH64 = re.compile(r"^[0-9a-f]{64}$")
_TRANSPORT_SECRET_VALUES = (
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._-]{16,}"),
    re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|secret|"
               r"password)\s*[:=]\s*\S+"),
)
_CHUNK_HEADER = re.compile(
    r"^NOMORALS-BOARD/1 ([0-9a-f]{16}) (\d+)/(\d+) "
    r"([0-9a-f]{16})\n([A-Za-z0-9_-]+)$")


def _secret_value_scan(value: Any, path: str = "",
                       skip: frozenset = frozenset()) -> str | None:
    """Refuse secret-shaped values by path only; never echo one."""
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key) in skip and not path:
                continue
            found = _secret_value_scan(
                item, f"{path}.{key}", skip)
            if found:
                return found
    elif isinstance(value, list):
        for i, item in enumerate(value[:2000]):
            found = _secret_value_scan(
                item, f"{path}[{i}]", skip)
            if found:
                return found
    elif isinstance(value, str) and any(
            pattern.search(value) for pattern in _TRANSPORT_SECRET_VALUES):
        return f"secret-shaped value refused at {path or '.'}"
    return None


def _identity(value: Any) -> dict[str, str] | None:
    if isinstance(value, str):
        name, host = _packet_text(value, 160), ""
    elif isinstance(value, dict):
        name = _packet_text(value.get("name")
                            or value.get("identity"), 160)
        host = _packet_text(value.get("host"), 160)
    else:
        return None
    if not _IDENTITY.match(name):
        return None
    if host and not _IDENTITY.match(host):
        return None
    return {"name": name, "host": host or None}


def _parse_iso(value: Any) -> datetime | None:
    text = _packet_text(value, 40)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(
            text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _transport_bundle(spec: dict[str, Any]
                      ) -> tuple[dict[str, Any] | None, str | None]:
    bundle = spec.get("bundle") or spec.get("export") \
        or spec.get("board_export")
    if bundle is None and spec.get("kind") == \
            "experiment-review-board":
        bundle = spec
    if bundle is None and isinstance(spec.get("board"), dict):
        board_out = review_board(spec["board"])
        if not board_out.get("ok"):
            return None, str(board_out.get("error"))
        bundle = board_out["export"]
    if not isinstance(bundle, dict):
        return None, ("transport needs a review-board bundle "
                      "(bundle/export) or a board spec")
    return bundle, None


def _chunk_envelope(envelope: dict[str, Any],
                    cap: int) -> list[str]:
    payload = base64.urlsafe_b64encode(
        _canonical(envelope).encode()).decode().rstrip("=")
    total = 1
    while True:
        header = (f"NOMORALS-BOARD/1 {envelope['envelope_id']} "
                  f"{total}/{total} {'0' * 16}\n")
        slice_size = cap - len(header)
        needed = -(-len(payload) // slice_size)
        if needed == total:
            break
        total = needed
    chunks = []
    for index in range(total):
        piece = payload[index * slice_size:
                        (index + 1) * slice_size]
        digest = hashlib.sha256(piece.encode()).hexdigest()[:16]
        chunks.append(
            f"NOMORALS-BOARD/1 {envelope['envelope_id']} "
            f"{index + 1}/{total} {digest}\n{piece}")
    return chunks


def _reassemble(raw: Any) -> tuple[dict[str, Any] | None,
                                   list[str]]:
    if isinstance(raw, str):
        pieces = re.split(r"(?=NOMORALS-BOARD/1 )", raw.strip())
        chunks = [piece.strip() for piece in pieces if piece.strip()]
    elif isinstance(raw, list):
        chunks = [str(chunk).strip() for chunk in raw]
    else:
        return None, ["chunks_must_be_a_list_or_text"]
    if not chunks or len(chunks) > _TRANSPORT_MAX_CHUNKS:
        return None, ["chunk_count_out_of_bounds"]
    findings: list[str] = []
    envelope_id = None
    total = None
    slices: dict[int, str] = {}
    for chunk in chunks:
        match = _CHUNK_HEADER.match(chunk)
        if not match:
            findings.append("chunk_header_unrecognised")
            continue
        cid, index, count, digest, piece = match.groups()
        index, count = int(index), int(count)
        if envelope_id is None:
            envelope_id, total = cid, count
        elif cid != envelope_id or count != total:
            findings.append("chunk_envelope_mismatch")
        if not 1 <= index <= count or count > \
                _TRANSPORT_MAX_CHUNKS:
            findings.append("chunk_index_out_of_bounds")
        elif index in slices:
            findings.append("duplicate_chunk")
        elif hashlib.sha256(piece.encode()).hexdigest()[:16] \
                != digest:
            findings.append("chunk_hash_mismatch")
        else:
            slices[index] = piece
    if total is None or len(slices) != total:
        findings.append("chunks_incomplete")
    if findings:
        return None, sorted(set(findings))
    payload = "".join(slices[i] for i in range(1, total + 1))
    try:
        decoded = base64.urlsafe_b64decode(
            payload + "=" * (-len(payload) % 4))
        envelope = json.loads(decoded.decode())
    except (ValueError, UnicodeDecodeError):
        return None, ["chunk_payload_undecodable"]
    if not isinstance(envelope, dict) \
            or envelope.get("envelope_id") != envelope_id:
        return None, ["chunk_envelope_id_mismatch"]
    return envelope, []


def _envelope_findings(envelope: Any) -> list[str]:
    """Integrity + binding checks; board rules re-run separately."""
    if not isinstance(envelope, dict):
        return ["envelope_not_an_object"]
    findings: list[str] = []
    if envelope.get("kind") != "experiment-review-board-transport" \
            or envelope.get("version") != 1:
        findings.append("envelope_kind_unrecognised")
    if envelope.get("merge_authorized"):
        findings.append("envelope_claims_merge_authorization")
    body = {k: v for k, v in envelope.items()
            if k not in ("envelope_id", "envelope_hash")}
    if envelope.get("envelope_hash") != _hash(body):
        findings.append("envelope_hash_mismatch")
    if envelope.get("envelope_id") != \
            str(envelope.get("envelope_hash") or "")[:16]:
        findings.append("envelope_id_mismatch")
    bundle = envelope.get("bundle")
    if not isinstance(bundle, dict):
        findings.append("envelope_bundle_missing")
        return findings
    core = bundle.get("core") \
        if isinstance(bundle.get("core"), dict) else {}
    dissent = core.get("dissent_chain") \
        if isinstance(core.get("dissent_chain"), list) else None
    bindings = (
        ("payload_hash", _hash(bundle)),
        ("packet_hash", bundle.get("packet_hash")),
        ("packet_id", bundle.get("packet_id")),
        ("candidate_head_sha",
         bundle.get("candidate_head_sha")),
        ("board_hash", bundle.get("board_hash")),
        ("board_state_hash", _hash(core) if core else None),
        ("decision", bundle.get("decision")),
        ("dissent_chain_hash",
         _hash(dissent) if dissent is not None else None),
        ("dissent_count",
         len(dissent) if dissent is not None else None),
    )
    for field, expected in bindings:
        if envelope.get(field) != expected:
            findings.append(f"envelope_{field}_mismatch")
    if dissent is None:
        findings.append("dissent_chain_missing")
    sequence = envelope.get("sequence")
    if isinstance(sequence, bool) \
            or not isinstance(sequence, int) or sequence < 1:
        findings.append("envelope_sequence_invalid")
    previous = envelope.get("previous_envelope_hash") or ""
    if previous and not _HASH64.match(str(previous)):
        findings.append("previous_envelope_hash_invalid")
    if sequence == 1 and previous:
        findings.append("genesis_envelope_has_previous")
    if isinstance(sequence, int) and sequence > 1 \
            and not previous:
        findings.append("previous_envelope_hash_missing")
    if _identity(envelope.get("sender")) is None:
        findings.append("envelope_sender_invalid")
    if envelope.get("recipient") is not None and _identity(
            envelope.get("recipient")) is None:
        findings.append("envelope_recipient_invalid")
    issued = _parse_iso(envelope.get("issued_at"))
    expires = _parse_iso(envelope.get("expires_at"))
    if issued is None or expires is None or expires <= issued \
            or (expires - issued).total_seconds() \
            > _TRANSPORT_MAX_TTL:
        findings.append("envelope_validity_window_invalid")
    return findings


def board_transport_encode(spec: Any) -> dict[str, Any]:
    """Encode a verified board bundle into a transport envelope.

    The envelope binds packet hash/id, exact head, board hash and
    board-state hash, dissent-chain hash and count, sender and
    recipient identity, sequence with previous-envelope hash
    chain, and an issued/expiry window. The bundle is verified by
    recomputation before encoding, so a tampered board is refused
    rather than transported. Chunk codecs size the envelope for
    file/http/telegram/whatsapp-sized messages. This is a codec
    and a transport plan only: the organ performs no external
    send, and the proof level is ``encoded`` -- not handed off,
    not received, not applied, never delivered. Hashes are
    tamper-evidence, not signatures: they bind contents, they do
    not prove who the sender is. ``merge_authorized`` is always
    ``False``; ``promote_to_review`` is not merge.
    """
    encode_spec, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(encode_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = encode_spec
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    bundle, problem = _transport_bundle(spec)
    if problem:
        return _err("bad_input", problem)
    verified = review_board_import({"bundle": bundle})
    if not verified.get("valid"):
        return _err("bad_input",
                    "board bundle does not verify; refused, "
                    "not transported: "
                    + ",".join(verified.get("findings") or []))
    sender = _identity(spec.get("sender"))
    if sender is None:
        return _err("bad_input",
                    "sender identity {name, host?} is required")
    recipient = None
    if spec.get("recipient") is not None:
        recipient = _identity(spec.get("recipient"))
        if recipient is None:
            return _err("bad_input",
                        "recipient identity is invalid")
    sequence = spec.get("sequence", 1)
    if isinstance(sequence, bool) \
            or not isinstance(sequence, int) \
            or not 1 <= sequence <= 1000000000:
        return _err("bad_input",
                    "sequence must be an int >= 1")
    previous = str(spec.get("previous_envelope_hash")
                   or "").lower()
    if previous and not _HASH64.match(previous):
        return _err("bad_input",
                    "previous_envelope_hash must be 64-hex")
    if sequence > 1 and not previous:
        return _err("bad_input",
                    "sequence > 1 needs previous_envelope_hash "
                    "so the chain can be verified")
    if sequence == 1 and previous:
        return _err("bad_input",
                    "genesis envelope (sequence 1) has no "
                    "previous envelope")
    issued = _parse_iso(spec.get("issued_at")) \
        if spec.get("issued_at") else \
        datetime.now(timezone.utc).replace(microsecond=0)
    if issued is None:
        return _err("bad_input", "issued_at must be ISO-8601")
    if spec.get("expires_at"):
        expires = _parse_iso(spec.get("expires_at"))
        if expires is None:
            return _err("bad_input",
                        "expires_at must be ISO-8601")
    else:
        ttl = spec.get("ttl_seconds", 86400)
        if isinstance(ttl, bool) or not isinstance(ttl, int) \
                or not 60 <= ttl <= _TRANSPORT_MAX_TTL:
            return _err("bad_input",
                        "ttl_seconds must be an int 60..604800")
        expires = issued + timedelta(seconds=ttl)
    if expires <= issued or (expires - issued).total_seconds() \
            > _TRANSPORT_MAX_TTL:
        return _err("bad_input",
                    "expiry must be after issue, within 7 days")
    channels = spec.get("channels") or spec.get("channel") \
        or list(_TRANSPORT_CHANNELS)
    if isinstance(channels, str):
        channels = [channels]
    if not isinstance(channels, list) or not channels or any(
            channel not in _TRANSPORT_CHANNELS
            for channel in channels):
        return _err("bad_input",
                    "channels must be a subset of file|http|"
                    "telegram|whatsapp")
    chunk_size = spec.get("chunk_size")
    if chunk_size is not None and (
            isinstance(chunk_size, bool)
            or not isinstance(chunk_size, int)
            or not 256 <= chunk_size <= 262144):
        return _err("bad_input",
                    "chunk_size must be an int 256..262144")
    core = bundle["core"]
    dissent = core["dissent_chain"]
    body = {
        "kind": "experiment-review-board-transport",
        "version": 1,
        "sender": sender, "recipient": recipient,
        "sequence": sequence,
        "previous_envelope_hash": previous or None,
        "issued_at": _iso(issued), "expires_at": _iso(expires),
        "packet_hash": bundle["packet_hash"],
        "packet_id": bundle["packet_id"],
        "candidate_head_sha": bundle["candidate_head_sha"],
        "board_hash": bundle["board_hash"],
        "board_state_hash": _hash(core),
        "decision": bundle["decision"],
        "dissent_chain_hash": _hash(dissent),
        "dissent_count": len(dissent),
        "payload_hash": _hash(bundle),
        "bundle": bundle,
        "external_send_performed_by_organ": False,
        "merge_authorized": False,
    }
    envelope_hash = _hash(body)
    envelope = {**body, "envelope_id": envelope_hash[:16],
                "envelope_hash": envelope_hash}
    if len(_canonical(envelope)) > _TRANSPORT_MAX_CHARS:
        return _err("bad_input",
                    "envelope exceeds transport size cap; "
                    "refused, not truncated")
    chunks: dict[str, list[str]] = {}
    plan = []
    for channel in channels:
        cap = min(_TRANSPORT_CHANNELS[channel],
                  chunk_size or _TRANSPORT_CHANNELS[channel])
        encoded = _chunk_envelope(envelope, cap)
        if len(encoded) > _TRANSPORT_MAX_CHUNKS:
            return _err("bad_input",
                        f"{channel} chunking exceeds chunk cap")
        chunks[channel] = encoded
        plan.append({
            "channel": channel, "codec_cap_chars": cap,
            "chunk_count": len(encoded),
            "max_chunk_chars": max(len(c) for c in encoded),
            "total_chars": sum(len(c) for c in encoded),
            "external_send_performed": False,
            "delivery_proof": "none_encoded_only"})
    summary = (
        f"Encoded board envelope {envelope['envelope_id']} "
        f"sequence {sequence} from {sender['name']}"
        + (f" to {recipient['name']}" if recipient else "")
        + f": decision {bundle['decision']} on head "
        f"{str(bundle['candidate_head_sha'])[:12]}, "
        f"{len(dissent)} dissent entr"
        f"{'y' if len(dissent) == 1 else 'ies'} preserved, "
        f"expires {_iso(expires)}. Encoded only -- not handed "
        "off, not received, not applied; the organ performed "
        "no external send. Merge is not authorised.")
    return {"ok": True, "action": "board_transport_encode",
            "envelope": envelope, "chunks": chunks,
            "transport_plan": plan,
            "proof_level": "encoded",
            "proof": {"encoded": True, "handed_off": False,
                      "received": False, "applied": False},
            "delivered": False,
            "external_send_performed": False,
            "decision": bundle["decision"],
            "dissent_count": len(dissent),
            "summary": summary,
            "merge_authorized": False,
            "gain_claimed": False}


def _transport_receipt(kind: str, envelope: Any, receiver: Any,
                       outcome: str, received_at: str,
                       previous_receipt: str,
                       extra: dict[str, Any]) -> dict[str, Any]:
    env = envelope if isinstance(envelope, dict) else {}
    body = {
        "kind": kind,
        "envelope_id": env.get("envelope_id"),
        "envelope_hash": env.get("envelope_hash"),
        "sequence": env.get("sequence"),
        "sender": env.get("sender"),
        "receiver": receiver,
        "outcome": outcome,
        "decision": env.get("decision"),
        "board_hash": env.get("board_hash"),
        "packet_hash": env.get("packet_hash"),
        "candidate_head_sha": env.get("candidate_head_sha"),
        "received_at": received_at,
        "previous_receipt_hash": previous_receipt or None,
        "external_send_performed_by_organ": False,
        "merge_authorized": False,
        **extra,
    }
    return {**body, "receipt_hash": _hash(body)}


def _transport_ledger(spec: dict[str, Any]
                      ) -> tuple[dict[str, Any] | None, str | None]:
    raw = spec.get("ledger")
    if raw is None and spec.get("last_sequence") is None \
            and spec.get("seen_envelope_hashes") is None:
        return None, None
    if raw is None:
        raw = {"last_sequence": spec.get("last_sequence", 0),
               "seen_envelope_hashes":
                   spec.get("seen_envelope_hashes") or [],
               "last_envelope_hash":
                   spec.get("last_envelope_hash")}
    if not isinstance(raw, dict):
        return None, "ledger must be an object"
    last = raw.get("last_sequence", 0)
    if isinstance(last, bool) or not isinstance(last, int) \
            or not 0 <= last <= 1000000000:
        return None, "ledger.last_sequence must be an int >= 0"
    applied_raw = raw.get("applied") or []
    if not isinstance(applied_raw, list) \
            or len(applied_raw) > 10000:
        return None, "ledger.applied capped at 10000"
    applied = []
    for entry in applied_raw:
        if not isinstance(entry, dict) \
                or isinstance(entry.get("sequence"), bool) \
                or not isinstance(entry.get("sequence"), int) \
                or not _HASH64.match(str(
                    entry.get("envelope_hash") or "")):
            return None, ("ledger.applied entries need "
                          "{sequence, envelope_hash}")
        applied.append({"sequence": entry["sequence"],
                        "envelope_hash":
                            entry["envelope_hash"]})
    seen = raw.get("seen_envelope_hashes") or []
    if not isinstance(seen, list) or len(seen) > 10000 or any(
            not _HASH64.match(str(item)) for item in seen):
        return None, ("ledger.seen_envelope_hashes must be "
                      "<= 10000 64-hex hashes")
    seen = list(dict.fromkeys(
        list(seen) + [e["envelope_hash"] for e in applied]))
    last_hash = raw.get("last_envelope_hash")
    if last_hash is not None and not _HASH64.match(
            str(last_hash)):
        return None, "ledger.last_envelope_hash must be 64-hex"
    return {"last_sequence": last,
            "seen_envelope_hashes": seen,
            "applied": applied,
            "last_envelope_hash": last_hash}, None


def _transport_decode_spec(
        spec: Any) -> tuple[Any, str | None]:
    """Coerce a decode spec under the stronger structure scan.

    Chunk payloads are base64url slices of the envelope, sized by
    the channel codecs (file chunks reach 262144 chars, past the
    generic per-string cap), so they are held out of ``_coerce``
    and bounded here instead: count, per-chunk and total size are
    refused named, never truncated. The decoded envelope bundle
    is secret-scanned after reassembly, and every other field
    still passes the full key+value scan in ``_coerce``.
    """
    if not isinstance(spec, dict) or not (
            {"chunks", "chunk_text"} & set(spec)):
        return _coerce(spec, "transport", {})
    held = {key: spec[key] for key in ("chunks", "chunk_text")
            if key in spec}
    rest = {key: value for key, value in spec.items()
            if key not in held}
    coerced, problem = _coerce(rest, "transport", {})
    if problem or not isinstance(coerced, dict):
        return coerced, problem
    for key, value in held.items():
        if value is None:
            continue
        pieces = value if isinstance(value, list) else [value]
        if key == "chunks" and not isinstance(value, list):
            return None, "transport chunks must be a list"
        if len(pieces) > _TRANSPORT_MAX_CHUNKS:
            return None, ("transport chunks exceed "
                          f"{_TRANSPORT_MAX_CHUNKS} chunks")
        if any(not isinstance(piece, str)
               or len(piece) > max(_TRANSPORT_CHANNELS.values())
               for piece in pieces):
            return None, ("transport chunk exceeds the largest "
                          "codec cap, refused not truncated")
        if sum(len(piece) for piece in pieces) > _MAX_TOTAL_CHARS:
            return None, ("transport chunks exceed "
                          f"{_MAX_TOTAL_CHARS} total chars")
    return {**coerced, **held}, None


def board_transport_decode(spec: Any) -> dict[str, Any]:
    """Receive a board envelope: verify, re-run, sequence-check.

    Accepts an envelope object or chunk codecs (list or joined
    text) with reassembly hash verification. Before anything is
    applied the envelope hash chain and bindings are verified and
    the board itself is re-run from the embedded bundle, so COI,
    quorum floor and stale-head rules are enforced at the
    receiving host exactly as at the sender -- a transported
    ``promote_to_review`` whose head has moved is not applied.
    Against the caller-owned ledger, outcomes are named:
    ``accepted``, ``duplicate_not_applied`` (idempotent ack),
    ``replay_conflict``, ``stale_sequence``,
    ``out_of_order_held`` (missing sequences named; the caller
    retains the envelope, the organ stores nothing),
    ``chain_mismatch``, ``expired``, ``not_yet_valid``,
    ``recipient_mismatch``, ``stale_head_not_applied`` and
    ``tampered``. Every outcome returns a hash-bound ack or nack
    receipt; dissent is preserved and returned on every path
    where the bundle verifies. Proof level is ``received`` until
    an envelope is ``accepted``, when it becomes ``applied``;
    neither is delivery proof for any other host, and
    ``merge_authorized`` is always ``False``.
    """
    decode_spec, problem = _transport_decode_spec(spec)
    if problem:
        return _err("bad_input", problem)
    if not isinstance(decode_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = decode_spec
    secret = _secret_value_scan(
        spec, skip=frozenset({"chunks", "chunk_text"}))
    if secret:
        return _err("bad_input", secret)
    receiver = _identity(spec.get("receiver"))
    if receiver is None:
        return _err("bad_input",
                    "receiver identity {name, host?} is required")
    received = _parse_iso(spec.get("received_at")
                          or spec.get("now")) \
        if (spec.get("received_at") or spec.get("now")) else \
        datetime.now(timezone.utc).replace(microsecond=0)
    if received is None:
        return _err("bad_input",
                    "received_at must be ISO-8601")
    ledger, problem = _transport_ledger(spec)
    if problem:
        return _err("bad_input", problem)
    previous_receipt = str(
        spec.get("previous_receipt_hash") or "").lower()
    if previous_receipt and not _HASH64.match(previous_receipt):
        return _err("bad_input",
                    "previous_receipt_hash must be 64-hex")
    findings: list[str] = []
    envelope = spec.get("envelope")
    if envelope is None and (spec.get("chunks") is not None
                             or spec.get("chunk_text")):
        envelope, chunk_findings = _reassemble(
            spec.get("chunks")
            if spec.get("chunks") is not None
            else spec.get("chunk_text"))
        findings.extend(chunk_findings)
    if envelope is None and spec.get("kind") == \
            "experiment-review-board-transport":
        envelope = spec
    if not isinstance(envelope, dict):
        findings.append("envelope_missing_or_unreadable")
        envelope = {}
    else:
        secret = _secret_value_scan(envelope.get("bundle"))
        if secret:
            return _err("bad_input", secret)
        findings.extend(_envelope_findings(envelope))
    bundle = envelope.get("bundle") \
        if isinstance(envelope.get("bundle"), dict) else {}
    core = bundle.get("core") \
        if isinstance(bundle.get("core"), dict) else {}
    dissent = core.get("dissent_chain") \
        if isinstance(core.get("dissent_chain"), list) else []
    current_head = _sha40(spec.get("current_head_sha")
                          or spec.get("head_sha"))
    if spec.get("current_head_sha") is not None \
            and current_head is None:
        return _err("bad_input",
                    "current_head_sha must be a 40-hex SHA")
    imported = review_board_import(
        {"bundle": bundle, "current_head_sha": current_head}) \
        if bundle else {"valid": False, "findings": [],
                        "decision": None,
                        "effective_decision": None,
                        "stale": None}
    if bundle and not imported.get("valid"):
        findings.append("board_rerun_invalid")
        findings.extend(
            f"board:{code}"
            for code in imported.get("findings") or [])
    issued = _parse_iso(envelope.get("issued_at"))
    expires = _parse_iso(envelope.get("expires_at"))
    recipient = envelope.get("recipient")
    sequence = envelope.get("sequence")
    sequence = sequence if isinstance(sequence, int) \
        and not isinstance(sequence, bool) else None
    envelope_hash = envelope.get("envelope_hash")
    owed: list[str] = []
    missing_sequences: list[int] = []
    if findings:
        outcome = "tampered"
    elif ledger is not None and envelope_hash in \
            ledger["seen_envelope_hashes"]:
        outcome = "duplicate_not_applied"
        findings.append("envelope_already_applied")
    elif recipient is not None and _identity(recipient)[
            "name"].lower() != receiver["name"].lower():
        outcome = "recipient_mismatch"
    elif expires is not None and received > expires:
        outcome = "expired"
        owed.append("sender re-encodes a fresh envelope; an "
                    "expired board clears nothing")
    elif issued is not None and \
            (issued - received).total_seconds() > 300:
        outcome = "not_yet_valid"
    elif ledger is not None and sequence is not None \
            and sequence <= ledger["last_sequence"]:
        known = {e["sequence"]: e["envelope_hash"]
                 for e in ledger["applied"]}
        outcome = "replay_conflict" \
            if sequence in known else "stale_sequence"
    elif ledger is not None and sequence is not None \
            and sequence > ledger["last_sequence"] + 1:
        outcome = "out_of_order_held"
        missing_sequences = list(range(
            ledger["last_sequence"] + 1,
            min(sequence, ledger["last_sequence"] + 101)))
        owed.append("apply missing sequence(s) "
                    + ",".join(str(s)
                               for s in missing_sequences)
                    + " first; caller retains this envelope, "
                    "the organ stores nothing")
    elif ledger is not None and sequence is not None \
            and ledger["last_envelope_hash"] \
            and envelope.get("previous_envelope_hash") != \
            ledger["last_envelope_hash"]:
        outcome = "chain_mismatch"
    elif imported.get("stale"):
        outcome = "stale_head_not_applied"
        findings.append("head_moved_since_board")
        owed.append("fresh packet, verdicts and envelope on "
                    "the current head")
    else:
        outcome = "accepted"
        if ledger is None:
            findings.append("sequence_unanchored_no_ledger")
    applied = outcome == "accepted"
    ack = outcome in ("accepted", "duplicate_not_applied",
                      "out_of_order_held")
    updated_ledger = ledger
    if applied and sequence is not None:
        base = ledger or {"last_sequence": 0,
                          "seen_envelope_hashes": [],
                          "applied": [],
                          "last_envelope_hash": None}
        updated_ledger = {
            "last_sequence": sequence,
            "seen_envelope_hashes": list(dict.fromkeys(
                base["seen_envelope_hashes"] + [envelope_hash])),
            "applied": base["applied"] + [
                {"sequence": sequence,
                 "envelope_hash": envelope_hash}],
            "last_envelope_hash": envelope_hash}
    effective = imported.get("effective_decision") \
        if not findings or outcome in (
            "duplicate_not_applied", "stale_head_not_applied") \
        else None
    if outcome == "stale_head_not_applied" \
            and effective == "promote_to_review":
        effective = "changes_requested"
    receipt = _transport_receipt(
        "board-transport-ack" if ack else "board-transport-nack",
        envelope, receiver, outcome, _iso(received),
        previous_receipt,
        {"effective_decision": effective,
         "dissent_count": len(dissent),
         "dissent_chain_hash": envelope.get(
             "dissent_chain_hash"),
         "findings": sorted(set(findings))})
    summary = (
        f"Transport outcome: {outcome} for envelope "
        f"{envelope.get('envelope_id') or 'unknown'} sequence "
        f"{sequence if sequence is not None else 'unknown'} "
        f"at {receiver['name']}; decision "
        f"{envelope.get('decision') or 'unknown'}, effective "
        f"{effective or 'none'}, {len(dissent)} dissent entr"
        f"{'y' if len(dissent) == 1 else 'ies'} preserved; "
        f"proof level {'applied' if applied else 'received'} "
        f"({'ack' if ack else 'nack'} receipt issued). "
        "Merge is not authorised.")
    return {"ok": True, "action": "board_transport_decode",
            "outcome": outcome, "applied": applied,
            "valid": not findings or outcome in (
                "duplicate_not_applied",
                "out_of_order_held",
                "stale_head_not_applied"),
            "findings": sorted(set(findings)),
            "decision": envelope.get("decision")
            if outcome != "tampered" else None,
            "effective_decision": effective,
            "stale": bool(imported.get("stale")),
            "dissent_chain": dissent,
            "dissent_count": len(dissent),
            "missing_sequences": missing_sequences,
            "ledger": updated_ledger,
            "receipt": receipt,
            "proof_level": "applied" if applied else "received",
            "proof": {"encoded": True, "handed_off": None,
                      "received": True, "applied": applied},
            "owed": owed, "summary": summary,
            "merge_authorized": False,
            "gain_claimed": bool(
                applied
                and effective == "promote_to_review")}


def board_transport_receipt(spec: Any) -> dict[str, Any]:
    """Record a handoff claim or verify an ack/nack receipt.

    With ``handoff`` {channel, external_ref, at, by} the organ
    issues a hash-bound receipt recording the caller's claim that
    the envelope was handed to a channel: proof level
    ``handed_off``, explicitly ``claim_unverified`` -- the organ
    performed no send and cannot verify one. With ``receipt`` it
    verifies the receipt hash and its binding to the envelope and
    reports the proof level that receipt actually earns:
    accepted ack -> ``applied``, duplicate/held ack and any nack
    -> ``received``, handoff claim -> ``handed_off``. Receipts
    are tamper-evidence, not signatures. ``merge_authorized`` is
    always ``False``.
    """
    receipt_spec, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(receipt_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = receipt_spec
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    envelope = spec.get("envelope")
    if not isinstance(envelope, dict):
        return _err("bad_input", "envelope is required")
    findings = _envelope_findings(envelope)
    if spec.get("handoff") is not None:
        handoff = spec["handoff"]
        if not isinstance(handoff, dict):
            return _err("bad_input", "handoff must be an object")
        channel = str(handoff.get("channel") or "").lower()
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "handoff.channel must be file|http|"
                        "telegram|whatsapp")
        by = _identity(handoff.get("by")
                       or envelope.get("sender"))
        at = _parse_iso(handoff.get("at")) \
            if handoff.get("at") else \
            datetime.now(timezone.utc).replace(microsecond=0)
        if by is None or at is None:
            return _err("bad_input",
                        "handoff needs a valid by identity "
                        "and ISO-8601 at")
        sender = _identity(envelope.get("sender")) or {}
        if by["name"].lower() != str(
                sender.get("name") or "").lower():
            findings.append("handoff_by_not_sender")
        receipt = _transport_receipt(
            "board-transport-handoff-claim", envelope, None,
            "handed_off_claimed", _iso(at),
            str(spec.get("previous_receipt_hash") or "").lower(),
            {"channel": channel,
             "external_ref": _packet_text(
                 handoff.get("external_ref"), 200) or None,
             "handed_off_by": by,
             "claim_unverified": True,
             "findings": sorted(set(findings))})
        return {"ok": True, "action": "board_transport_receipt",
                "valid": not findings,
                "findings": sorted(set(findings)),
                "receipt": receipt,
                "proof_level": "handed_off",
                "proof": {"encoded": True, "handed_off": True,
                          "received": False, "applied": False},
                "claim_unverified": True,
                "external_send_performed": False,
                "summary": (
                    "Handoff claim recorded for envelope "
                    f"{envelope.get('envelope_id')} via "
                    f"{channel}; the organ performed no send "
                    "and cannot verify delivery -- handed_off "
                    "is not received and not applied. Merge "
                    "is not authorised."),
                "merge_authorized": False,
                "gain_claimed": False}
    receipt = spec.get("receipt")
    if not isinstance(receipt, dict):
        return _err("bad_input",
                    "transport needs handoff or receipt")
    body = {k: v for k, v in receipt.items()
            if k != "receipt_hash"}
    if receipt.get("receipt_hash") != _hash(body):
        findings.append("receipt_hash_mismatch")
    if receipt.get("merge_authorized"):
        findings.append("receipt_claims_merge_authorization")
    for field in ("envelope_id", "envelope_hash", "sequence",
                  "board_hash", "packet_hash",
                  "candidate_head_sha"):
        if receipt.get(field) != envelope.get(field):
            findings.append(f"receipt_{field}_mismatch")
    kind = receipt.get("kind")
    outcome = receipt.get("outcome")
    if kind == "board-transport-ack" \
            and outcome == "accepted":
        proof_level = "applied"
    elif kind == "board-transport-handoff-claim":
        proof_level = "handed_off"
    elif kind in ("board-transport-ack",
                  "board-transport-nack"):
        proof_level = "received"
    else:
        findings.append("receipt_kind_unrecognised")
        proof_level = "encoded"
    valid = not findings
    return {"ok": True, "action": "board_transport_receipt",
            "valid": valid,
            "findings": sorted(set(findings)),
            "outcome": outcome if valid else None,
            "proof_level": proof_level if valid else "encoded",
            "proof": {"encoded": True,
                      "handed_off": proof_level in (
                          "handed_off", "received", "applied")
                      if valid else False,
                      "received": proof_level in (
                          "received", "applied") if valid
                      else False,
                      "applied": proof_level == "applied"
                      and valid},
            "claim_unverified": kind ==
            "board-transport-handoff-claim",
            "external_send_performed": False,
            "summary": (
                "Receipt "
                + (f"verifies against envelope "
                   f"{envelope.get('envelope_id')}; proof "
                   f"level {proof_level}"
                   if valid else
                   "does NOT verify against this envelope; "
                   "no proof level beyond encoded is earned")
                + ". Merge is not authorised."),
            "merge_authorized": False,
            "gain_claimed": False}


# --- Board delivery: the send successor to board transport. ---
# Transport encoded; delivery hands chunks to an injected sender
# seam under a strict grant + allowlists. The organ owns no
# built-in external send, no credential and no URL: a sender is a
# callable injected in code per channel, never JSON data. Fixture
# evidence (the default for any seam that does not declare
# evidence_class="live") never advances proof past encoded.

_DELIVERY_WRITE_ACTIONS = ("board_delivery_deliver",
                           "board_delivery_ack",
                           "board_delivery_remediation_execute",
                           "board_delivery_remediation_execute_watch_delivery")
_DELIVERY_READ_ACTIONS = ("board_delivery_status",
                          "board_delivery_replay_plan",
                          "board_delivery_reconcile",
                          "board_delivery_reconcile_verify",
                          "board_delivery_remediation_plan",
                          "board_delivery_remediation_verify",
                          "board_delivery_remediation_execute_verify",
                          "board_delivery_remediation_execute_audit",
                          "board_delivery_remediation_execute_watch",
                          "board_delivery_remediation_execute_audit_verify",
                          "board_delivery_remediation_execute_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                          "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
_DELIVERY_STATUSES = (
    "handed_off", "pending_ack", "received", "applied",
    "partial_delivery_dead_lettered", "dead_lettered",
    "rejected_dead_lettered", "ack_timeout_pending_retry",
    "ack_timeout_dead_lettered", "fixture_handed_off",
    "fixture_partial_delivery", "fixture_failed",
    "fixture_ack_recorded")


def _delivery_now(clock: Any, spec: dict[str, Any]
                  ) -> datetime | None:
    value = None
    if callable(clock):
        try:
            value = clock()
        except Exception:
            return None
    elif clock is not None:
        value = clock
    if value is None:
        value = spec.get("now") or spec.get("at")
    if value is None:
        return datetime.now(timezone.utc).replace(microsecond=0)
    if isinstance(value, datetime):
        parsed = value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).replace(
            microsecond=0)
    return _parse_iso(value)


def _allowlist(value: Any) -> list[str] | None:
    if not isinstance(value, list) or not value \
            or len(value) > 64:
        return None
    names = []
    for item in value:
        identity = _identity(item)
        if identity is None:
            return None
        names.append(identity["name"])
    return names


def _delivery_policy(spec: dict[str, Any]
                     ) -> tuple[dict[str, Any] | None, str | None]:
    raw = spec.get("policy") or {}
    if not isinstance(raw, dict):
        return None, "policy must be an object"
    bounds = {"max_attempts": (3, 1, 5),
              "ack_timeout_seconds": (300, 0, 3600),
              "backoff_base_seconds": (5, 1, 3600),
              "backoff_cap_seconds": (300, 1, 86400)}
    policy: dict[str, Any] = {}
    for field, (default, low, high) in bounds.items():
        value = raw.get(field, spec.get(field, default))
        if isinstance(value, bool) or not isinstance(value, int) \
                or not low <= value <= high:
            return None, f"{field} must be an int {low}..{high}"
        policy[field] = value
    if policy["backoff_cap_seconds"] < \
            policy["backoff_base_seconds"]:
        return None, "backoff cap must be >= backoff base"
    require_ack = raw.get("require_ack",
                          spec.get("require_ack", False))
    if not isinstance(require_ack, bool):
        return None, "require_ack must be a boolean"
    policy["require_ack"] = require_ack
    chunk_size = spec.get("chunk_size")
    if chunk_size is not None and (
            isinstance(chunk_size, bool)
            or not isinstance(chunk_size, int)
            or not 256 <= chunk_size <= 262144):
        return None, "chunk_size must be an int 256..262144"
    policy["chunk_size"] = chunk_size
    return policy, None


def _delivery_grant_check(spec: dict[str, Any],
                          envelope: dict[str, Any],
                          channel: str, now: datetime
                          ) -> tuple[dict[str, Any] | None,
                                     str | None]:
    """Strict grant + sender/recipient/channel allowlists."""
    sender = _identity(envelope.get("sender")) or {}
    recipient = _identity(envelope.get("recipient"))
    if recipient is None:
        return None, ("delivery requires an envelope recipient; "
                      "broadcast envelopes are not delivered")
    allowed_senders = _allowlist(spec.get("allowed_senders"))
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_senders is None or allowed_recipients is None \
            or not isinstance(allowed_channels, list) \
            or not allowed_channels \
            or any(c not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return None, ("allowed_senders, allowed_recipients and "
                      "allowed_channels allowlists are all "
                      "required and must be valid")
    if sender.get("name", "").lower() not in {
            n.lower() for n in allowed_senders}:
        return None, "envelope sender is not in allowed_senders"
    if recipient["name"].lower() not in {
            n.lower() for n in allowed_recipients}:
        return None, ("envelope recipient is not in "
                      "allowed_recipients")
    if channel not in allowed_channels:
        return None, "channel is not in allowed_channels"
    grant = spec.get("grant")
    if not isinstance(grant, dict):
        return None, ("a delivery grant {granted_by, scope, "
                      "envelope_hash, recipient, channels, "
                      "expires_at} is required; encoding alone "
                      "never authorises a send")
    if grant.get("scope") != "board_delivery":
        return None, "grant scope must be exactly board_delivery"
    granted_by = _identity(grant.get("granted_by"))
    if granted_by is None or granted_by["name"].lower() != \
            str(sender.get("name") or "").lower():
        return None, "grant granted_by must be the envelope sender"
    if grant.get("envelope_hash") != envelope.get("envelope_hash"):
        return None, "grant is not bound to this envelope_hash"
    grant_recipient = _identity(grant.get("recipient"))
    if grant_recipient is None or \
            grant_recipient["name"].lower() != \
            recipient["name"].lower():
        return None, "grant recipient does not match envelope"
    grant_channels = grant.get("channels")
    if not isinstance(grant_channels, list) \
            or channel not in grant_channels or any(
                c not in _TRANSPORT_CHANNELS
                for c in grant_channels):
        return None, "grant does not cover this channel"
    grant_expires = _parse_iso(grant.get("expires_at"))
    envelope_expires = _parse_iso(envelope.get("expires_at"))
    issued = _parse_iso(envelope.get("issued_at"))
    if grant_expires is None or grant_expires <= now:
        return None, "grant is expired or has no valid expiry"
    if envelope_expires is None or grant_expires > envelope_expires:
        return None, "grant expiry must not outlive the envelope"
    if issued is None or now < issued or now >= envelope_expires:
        return None, "envelope is not valid at delivery time"
    if grant.get("merge_authorized"):
        return None, "grant claims merge authorization; refused"
    return {"granted_by": granted_by, "scope": "board_delivery",
            "recipient": recipient, "channels": grant_channels,
            "expires_at": _iso(grant_expires),
            "grant_hash": _hash(grant)}, None


def _delivery_receipt(envelope: dict[str, Any], channel: str,
                      recipient: dict[str, Any], chunk_index: Any,
                      chunk_count: int, chunk_hash: Any,
                      attempt: int, outcome: str, at: datetime,
                      previous: str, evidence: str,
                      external_ref: Any = None,
                      failure: Any = None,
                      delay: Any = None) -> dict[str, Any]:
    body = {
        "kind": "board-delivery-chunk-receipt",
        "envelope_id": envelope.get("envelope_id"),
        "envelope_hash": envelope.get("envelope_hash"),
        "sequence": envelope.get("sequence"),
        "channel": channel, "recipient": recipient,
        "chunk_index": chunk_index, "chunk_count": chunk_count,
        "chunk_hash": chunk_hash, "attempt": attempt,
        "outcome": outcome, "at": _iso(at),
        "external_ref": external_ref, "failure": failure,
        "next_retry_delay_seconds": delay,
        "evidence_class": evidence,
        "idempotency_key": _hash({
            "envelope_hash": envelope.get("envelope_hash"),
            "channel": channel,
            "recipient": recipient.get("name"),
            "chunk_index": chunk_index})[:32],
        "previous_receipt_hash": previous or None,
        "external_send_performed_by_organ": False,
        "merge_authorized": False,
    }
    return {**body, "receipt_hash": _hash(body)}


def _seal_delivery_record(core: dict[str, Any]) -> dict[str, Any]:
    record = {k: v for k, v in core.items()
              if k != "record_hash"}
    return {**record, "record_hash": _hash(record)}


def _verify_delivery_record(record: Any) -> list[str]:
    if not isinstance(record, dict):
        return ["delivery_record_not_an_object"]
    findings: list[str] = []
    if record.get("kind") != "experiment-board-delivery" \
            or record.get("version") != 1:
        findings.append("delivery_record_kind_unrecognised")
    if record.get("merge_authorized"):
        findings.append("record_claims_merge_authorization")
    body = {k: v for k, v in record.items() if k != "record_hash"}
    if record.get("record_hash") != _hash(body):
        findings.append("delivery_record_hash_mismatch")
    if record.get("status") not in _DELIVERY_STATUSES:
        findings.append("delivery_status_unrecognised")
    receipts = record.get("receipts")
    if not isinstance(receipts, list) or len(receipts) > 10000:
        findings.append("delivery_receipts_invalid")
        receipts = []
    previous = None
    for receipt in receipts:
        if not isinstance(receipt, dict):
            findings.append("delivery_receipt_invalid")
            continue
        rbody = {k: v for k, v in receipt.items()
                 if k != "receipt_hash"}
        if receipt.get("receipt_hash") != _hash(rbody):
            findings.append("delivery_receipt_hash_mismatch")
        if receipt.get("previous_receipt_hash") != previous:
            findings.append("delivery_receipt_chain_broken")
        if receipt.get("envelope_hash") != \
                record.get("envelope_hash"):
            findings.append("delivery_receipt_envelope_mismatch")
        if receipt.get("merge_authorized"):
            findings.append("receipt_claims_merge_authorization")
        previous = receipt.get("receipt_hash")
    delivered = record.get("delivered_chunks") or []
    failed = record.get("failed_chunks") or []
    count = record.get("chunk_count")
    if not isinstance(count, int) or isinstance(count, bool) \
            or count < 1 or any(
                not isinstance(i, int) or not 1 <= i <= count
                for i in list(delivered) + list(failed)) \
            or set(delivered) & set(failed):
        findings.append("delivery_chunk_sets_invalid")
    return sorted(set(findings))


def _replay_plan(record: dict[str, Any], now: datetime,
                 envelope: Any = None) -> dict[str, Any]:
    failed = list(record.get("failed_chunks") or [])
    blocked: list[str] = []
    if record.get("status") in ("applied", "handed_off",
                                "received", "pending_ack"):
        blocked.append("nothing_to_replay_delivery_complete")
    if not failed and record.get("status") not in (
            "ack_timeout_pending_retry",
            "ack_timeout_dead_lettered",
            "rejected_dead_lettered"):
        blocked.append("no_failed_chunks_to_replay")
    expires = None
    if isinstance(envelope, dict):
        expires = _parse_iso(envelope.get("expires_at"))
        if envelope.get("envelope_hash") != \
                record.get("envelope_hash"):
            blocked.append("envelope_does_not_match_record")
    if expires is not None and now >= expires:
        blocked.append("envelope_expired_reencode_required")
    resend = failed or list(range(
        1, int(record.get("chunk_count") or 0) + 1))
    return {
        "replayable": not blocked,
        "blocked_reasons": blocked,
        "action": "board_delivery_deliver",
        "resend_chunks": resend if not blocked else [],
        "idempotency_keys": [
            _hash({"envelope_hash": record.get("envelope_hash"),
                   "channel": record.get("channel"),
                   "recipient": (record.get("recipient") or {})
                   .get("name"),
                   "chunk_index": index})[:32]
            for index in resend],
        "requires_fresh_grant": True,
        "requires_allowlists": True,
        "envelope_expires_at": _iso(expires) if expires else None,
        "steps": [
            "re-encode if the envelope has expired; never replay "
            "an expired envelope",
            "issue a fresh board_delivery grant bound to the "
            "envelope hash, recipient and channel",
            "re-check sender/recipient/channel allowlists",
            "resend only the named chunks through the injected "
            "sender seam with the same idempotency keys",
            "continue the chunk receipt hash chain from the "
            "dead-letter record; do not restart it",
            "a fixture replay never advances proof; only a "
            "live seam plus a verified ack earns received/"
            "applied"],
        "merge_authorized": False,
    }


def _dead_letter(record_core: dict[str, Any], reason: str,
                 now: datetime, envelope: Any = None
                 ) -> dict[str, Any]:
    plan = _replay_plan(record_core, now, envelope)
    return {"reason": reason, "dead_lettered_at": _iso(now),
            "failed_chunks": list(
                record_core.get("failed_chunks") or []),
            "replay_plan": plan, "merge_authorized": False}


def board_delivery_deliver(spec: Any, sender: Any = None,
                           clock: Any = None) -> dict[str, Any]:
    """Deliver board envelope chunks via an injected sender seam.

    Strictly authorised: a grant bound to the envelope hash,
    recipient and channel, granted by the envelope sender, plus
    sender/recipient/channel allowlists, all checked before any
    chunk moves. The sender is a callable injected in code --
    one callable, or a per-channel dict of callables -- called as
    ``sender(channel, recipient, chunk_text, chunk_index,
    chunk_count, envelope_id)``; the organ has no built-in
    external send, credential or URL, and a sender named in JSON
    data is refused. Each attempt issues a hash-chained chunk
    receipt; failures retry bounded by policy with deterministic
    backoff recorded (never slept; time comes from the injected
    clock). Partial delivery is named, exhausted chunks
    dead-letter with a replay plan, and fixture evidence -- any
    seam not declaring ``evidence_class="live"`` -- never
    advances proof past ``encoded``. A verified live ack earns
    received/applied; merge is never authorised.
    """
    deliver_spec, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(deliver_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = deliver_spec
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code as a "
                    "callable, never named in JSON data")
    secret = _secret_value_scan(spec, skip=frozenset({"envelope"}))
    if secret:
        return _err("bad_input", secret)
    envelope = spec.get("envelope")
    if not isinstance(envelope, dict):
        return _err("bad_input", "envelope is required")
    secret = _secret_value_scan(envelope)
    if secret:
        return _err("bad_input", secret)
    findings = _envelope_findings(envelope)
    if findings:
        return _err("bad_input",
                    "envelope does not verify; refused, not "
                    "delivered: " + ",".join(findings))
    channel = str(spec.get("channel") or "").lower()
    if channel not in _TRANSPORT_CHANNELS:
        return _err("bad_input",
                    "channel must be file|http|telegram|whatsapp")
    seam = sender.get(channel) if isinstance(sender, dict) \
        else sender
    if not callable(seam):
        return _err("bad_input",
                    f"injected sender seam required for channel "
                    f"{channel}; the organ has no built-in "
                    "external send")
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input", "clock/now must be ISO-8601")
    grant, problem = _delivery_grant_check(
        spec, envelope, channel, now)
    if problem:
        return _err("refused", problem)
    policy, problem = _delivery_policy(spec)
    if problem:
        return _err("bad_input", problem)
    recipient = grant["recipient"]
    cap = min(_TRANSPORT_CHANNELS[channel],
              policy["chunk_size"] or _TRANSPORT_CHANNELS[channel])
    chunks = _chunk_envelope(envelope, cap)
    if len(chunks) > _TRANSPORT_MAX_CHUNKS:
        return _err("bad_input", "chunking exceeds chunk cap")
    chunk_hashes = [hashlib.sha256(c.encode()).hexdigest()
                    for c in chunks]
    replay_of = spec.get("replay_of") or spec.get("record")
    receipts: list[dict[str, Any]] = []
    delivered: set[int] = set()
    attempts: dict[str, int] = {}
    created = now
    if replay_of is not None:
        record_findings = _verify_delivery_record(replay_of)
        if record_findings:
            return _err("bad_input",
                        "replay record does not verify: "
                        + ",".join(record_findings))
        if replay_of.get("envelope_hash") != \
                envelope.get("envelope_hash") \
                or replay_of.get("channel") != channel \
                or (replay_of.get("recipient") or {}).get(
                    "name", "").lower() != recipient["name"].lower():
            return _err("refused",
                        "replay record does not match envelope, "
                        "channel and recipient")
        plan = _replay_plan(replay_of, now, envelope)
        if not plan["replayable"]:
            return _err("refused",
                        "not replayable: "
                        + ",".join(plan["blocked_reasons"]))
        if replay_of.get("chunk_hashes") != chunk_hashes:
            return _err("refused",
                        "replay chunking differs from the "
                        "dead-letter record; use the same "
                        "channel and chunk_size")
        receipts = list(replay_of.get("receipts") or [])
        delivered = set(replay_of.get("delivered_chunks") or [])
        attempts = dict(replay_of.get("attempts") or {})
        created = _parse_iso(replay_of.get("created_at")) or now
        targets = plan["resend_chunks"]
    else:
        targets = list(range(1, len(chunks) + 1))
    seam_evidence = getattr(seam, "evidence_class", None)
    evidence = "live" if seam_evidence == "live" else "fixture"
    ack_receipt = None
    ack_at = None
    failed: set[int] = set()
    last_sent_at = None
    for index in targets:
        sent = False
        for try_no in range(policy["max_attempts"]):
            attempt = int(attempts.get(str(index), 0)) + 1
            attempts[str(index)] = attempt
            at = _delivery_now(clock, spec) or now
            outcome, failure, external_ref = "failed", None, None
            try:
                result = seam(channel, recipient, chunks[index - 1],
                              index, len(chunks),
                              envelope["envelope_id"])
            except Exception as exc:  # seam failure, named only
                result = {"ok": False,
                          "failure": f"sender_error:{type(exc).__name__}"}
            if isinstance(result, bool):
                result = {"ok": result}
            elif isinstance(result, str):
                result = {"ok": True, "external_ref": result}
            if not isinstance(result, dict):
                result = {"ok": False,
                          "failure": "sender_result_unrecognised"}
            if _secret_value_scan(result) or any(
                    _SECRET_KEY.search(str(k))
                    for k in result):
                result = {"ok": False,
                          "failure": "secret_refused_from_sender",
                          "evidence_class":
                              result.get("evidence_class")}
            if result.get("evidence_class") != "live":
                evidence = "fixture"
            if result.get("ok") or result.get("sent"):
                outcome, sent = "sent", True
                external_ref = _packet_text(
                    result.get("external_ref"), 200) or None
                last_sent_at = at
                if isinstance(result.get("ack"), dict):
                    ack_receipt = result["ack"]
                    ack_at = _parse_iso(
                        result.get("ack_at")
                        or ack_receipt.get("received_at")) or at
            else:
                failure = _packet_text(
                    result.get("failure") or result.get("error")
                    or "sender_refused", 120)
            delay = None
            if not sent and try_no < policy["max_attempts"] - 1:
                base = policy["backoff_base_seconds"]
                delay = min(
                    policy["backoff_cap_seconds"],
                    base * (2 ** (attempt - 1))
                    + int(_hash({"envelope": envelope[
                        "envelope_hash"], "chunk": index,
                        "attempt": attempt})[:4], 16) % base)
            receipts.append(_delivery_receipt(
                envelope, channel, recipient, index, len(chunks),
                chunk_hashes[index - 1], attempt, outcome, at,
                receipts[-1]["receipt_hash"] if receipts else None,
                evidence, external_ref, failure, delay))
            if sent:
                break
        if sent:
            delivered.add(index)
        else:
            failed.add(index)
    failed -= delivered
    updated = _delivery_now(clock, spec) or now
    all_sent = len(delivered) == len(chunks) and not failed
    proof = {"encoded": True, "handed_off": False,
             "received": False, "applied": False}
    ack_info = None
    dead = None
    ack_deadline = None
    next_retry_at = None
    if evidence != "live":
        status = ("fixture_handed_off" if all_sent else
                  "fixture_partial_delivery" if delivered
                  else "fixture_failed")
        proof_level = "encoded"
    elif not all_sent:
        status = ("partial_delivery_dead_lettered" if delivered
                  else "dead_lettered")
        proof_level = "encoded"
    else:
        proof["handed_off"] = True
        proof_level = "handed_off"
        status = "handed_off"
        if policy["ack_timeout_seconds"] > 0 or \
                policy["require_ack"]:
            status = "pending_ack"
            ack_deadline = _iso(
                (last_sent_at or updated) + timedelta(
                    seconds=policy["ack_timeout_seconds"]))
        if ack_receipt is not None:
            verified = board_transport_receipt(
                {"envelope": envelope, "receipt": ack_receipt})
            ack_info = {
                "outcome": verified.get("outcome"),
                "valid": bool(verified.get("valid")),
                "receipt_hash": ack_receipt.get("receipt_hash"),
                "ack_at": _iso(ack_at) if ack_at else None}
            timed_out = bool(
                policy["ack_timeout_seconds"] > 0 and ack_at
                and last_sent_at and (ack_at - last_sent_at)
                .total_seconds() > policy["ack_timeout_seconds"])
            if timed_out:
                status = "ack_timeout_pending_retry"
                proof_level = "handed_off"
                ack_info["outcome"] = "ack_timeout"
                next_retry_at = _iso(updated + timedelta(
                    seconds=policy["backoff_base_seconds"]))
            elif not verified.get("valid"):
                status = "pending_ack"
                ack_info["outcome"] = "ack_invalid_not_proof"
            elif verified.get("proof_level") == "applied":
                status, proof_level = "applied", "applied"
                proof.update(received=True, applied=True)
                ack_deadline = None
            elif ack_receipt.get("kind") == "board-transport-nack":
                status = "rejected_dead_lettered"
                proof_level = "received"
                proof["received"] = True
                ack_deadline = None
            else:
                status, proof_level = "received", "received"
                proof["received"] = True
                ack_deadline = None
    core = {
        "kind": "experiment-board-delivery", "version": 1,
        "envelope_id": envelope["envelope_id"],
        "envelope_hash": envelope["envelope_hash"],
        "sequence": envelope["sequence"],
        "sender": envelope["sender"], "recipient": recipient,
        "channel": channel, "chunk_count": len(chunks),
        "chunk_hashes": chunk_hashes,
        "delivered_chunks": sorted(delivered),
        "failed_chunks": sorted(failed),
        "attempts": attempts, "receipts": receipts,
        "status": status, "evidence_class": evidence,
        "proof_level": proof_level, "proof": proof,
        "ack": ack_info, "ack_deadline": ack_deadline,
        "ack_timeout_count": 1 if status ==
        "ack_timeout_pending_retry" else 0,
        "next_retry_at": next_retry_at,
        "policy": policy, "grant": grant,
        "created_at": _iso(created), "updated_at": _iso(updated),
        "replay_of_record_hash": (replay_of or {}).get(
            "record_hash"),
        "external_send_performed_by_organ": False,
        "send_performed_by_injected_seam": bool(delivered),
        "merge_authorized": False,
    }
    if status in ("partial_delivery_dead_lettered",
                  "dead_lettered", "rejected_dead_lettered",
                  "fixture_partial_delivery", "fixture_failed"):
        reason = ("partial_delivery_chunks_exhausted" if delivered
                  and failed else
                  "recipient_nack" if status ==
                  "rejected_dead_lettered" else
                  "chunk_attempts_exhausted")
        dead = _dead_letter(core, reason, updated, envelope)
    core["dead_letter"] = dead
    record = _seal_delivery_record(core)
    summary = (
        f"Board delivery {status} via {channel} to "
        f"{recipient['name']}: {len(delivered)}/{len(chunks)} "
        f"chunks sent by the injected seam, evidence "
        f"{evidence}, proof {proof_level}"
        + ("; fixture evidence never advances proof"
           if evidence != "live" else "")
        + ("; partial delivery is named, failed chunks "
           "dead-lettered with a replay plan" if dead and
           delivered and failed else "")
        + ". Merge is not authorised.")
    return {"ok": True, "action": "board_delivery_deliver",
            "status": status, "record": record,
            "receipts": receipts, "dead_letter": dead,
            "delivered_chunks": sorted(delivered),
            "failed_chunks": sorted(failed),
            "partial_delivery": bool(delivered and failed),
            "proof_level": proof_level, "proof": proof,
            "evidence_class": evidence,
            "delivered": proof_level in ("received", "applied"),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(delivered),
            "summary": summary, "merge_authorized": False,
            "gain_claimed": proof_level == "applied"}


def _delivery_record_from(spec: dict[str, Any]
                          ) -> tuple[dict[str, Any] | None,
                                     str | None]:
    record = spec.get("record") or spec.get("delivery_record")
    if record is None and spec.get("kind") == \
            "experiment-board-delivery":
        record = spec
    if not isinstance(record, dict):
        return None, "delivery record is required"
    findings = _verify_delivery_record(record)
    if findings:
        return None, ("delivery record does not verify: "
                      + ",".join(findings))
    return record, None


def board_delivery_status(spec: Any, clock: Any = None
                          ) -> dict[str, Any]:
    """Pure read: verify a delivery record and name its state.

    Recomputes the record hash and chunk receipt chain, then
    reports the effective status at the injected clock: a
    pending ack past its deadline is ``ack_timeout`` with retry
    due/dead-letter named, partial and dead-lettered states keep
    their names, and fixture records report proof ``encoded``
    however they were sent. Mutates nothing, sends nothing.
    """
    status_spec, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(status_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = status_spec
    secret = _secret_value_scan(spec, skip=frozenset({"envelope"}))
    if secret:
        return _err("bad_input", secret)
    record, problem = _delivery_record_from(spec)
    if problem:
        return _err("bad_input", problem)
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input", "clock/now must be ISO-8601")
    effective = record["status"]
    ack_overdue = False
    retry_due = False
    deadline = _parse_iso(record.get("ack_deadline"))
    if effective == "pending_ack" and deadline and now > deadline:
        ack_overdue = True
        policy = record.get("policy") or {}
        exhausted = int(record.get("ack_timeout_count") or 0) \
            + 1 >= int(policy.get("max_attempts") or 3)
        effective = ("ack_timeout_dead_lettered" if exhausted
                     else "ack_timeout_pending_retry")
        retry_due = not exhausted
    next_retry = _parse_iso(record.get("next_retry_at"))
    if effective == "ack_timeout_pending_retry" and next_retry \
            and now >= next_retry:
        retry_due = True
    fixture = record.get("evidence_class") != "live"
    proof = {"encoded": True, "handed_off": False,
             "received": False, "applied": False} if fixture \
        else dict(record.get("proof") or {})
    return {"ok": True, "action": "board_delivery_status",
            "status": record["status"],
            "effective_status": effective,
            "ack_overdue": ack_overdue, "retry_due": retry_due,
            "ack_deadline": record.get("ack_deadline"),
            "next_retry_at": record.get("next_retry_at"),
            "delivered_chunks": record.get("delivered_chunks"),
            "failed_chunks": record.get("failed_chunks"),
            "partial_delivery": bool(
                record.get("delivered_chunks")
                and record.get("failed_chunks")),
            "dead_letter": record.get("dead_letter"),
            "replay_plan": _replay_plan(
                record, now, spec.get("envelope")),
            "evidence_class": record.get("evidence_class"),
            "proof_level": "encoded" if fixture else
            record.get("proof_level"),
            "proof": proof, "record_hash": record["record_hash"],
            "receipt_count": len(record.get("receipts") or []),
            "external_send_performed": False,
            "summary": (f"Board delivery {effective} via "
                        f"{record.get('channel')}; proof "
                        f"{'encoded (fixture)' if fixture else record.get('proof_level')}. "
                        "Merge is not authorised."),
            "merge_authorized": False, "gain_claimed": False}


def board_delivery_replay_plan(spec: Any, clock: Any = None
                               ) -> dict[str, Any]:
    """Pure read: dead-letter replay plan, no send performed."""
    plan_spec, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(plan_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = plan_spec
    secret = _secret_value_scan(spec, skip=frozenset({"envelope"}))
    if secret:
        return _err("bad_input", secret)
    record, problem = _delivery_record_from(spec)
    if problem:
        return _err("bad_input", problem)
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input", "clock/now must be ISO-8601")
    plan = _replay_plan(record, now, spec.get("envelope"))
    return {"ok": True, "action": "board_delivery_replay_plan",
            "status": record["status"], "replay_plan": plan,
            "dead_letter": record.get("dead_letter"),
            "external_send_performed": False,
            "summary": ("Replay plan for dead-lettered board "
                        "delivery: "
                        + ("replayable with a fresh grant"
                           if plan["replayable"] else
                           "blocked: " + ",".join(
                               plan["blocked_reasons"]))
                        + "; plan only, nothing sent. Merge is "
                        "not authorised."),
            "merge_authorized": False, "gain_claimed": False}


def board_delivery_ack(spec: Any, clock: Any = None
                       ) -> dict[str, Any]:
    """Apply a verified ack/nack receipt to a delivery record.

    The ack is verified against the envelope by recomputation;
    a late ack past the ack deadline is named ``ack_timeout``
    and bounded-retry/dead-letter state is recorded instead of
    proof. Fixture records never advance proof from an ack.
    Returns the updated caller-owned record with the ack entry
    hash-chained onto the chunk receipts.
    """
    ack_spec, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(ack_spec, dict):
        return _err("bad_input", "transport must be an object")
    spec = ack_spec
    secret = _secret_value_scan(spec, skip=frozenset({"envelope"}))
    if secret:
        return _err("bad_input", secret)
    record, problem = _delivery_record_from(spec)
    if problem:
        return _err("bad_input", problem)
    envelope = spec.get("envelope")
    if not isinstance(envelope, dict) or envelope.get(
            "envelope_hash") != record.get("envelope_hash"):
        return _err("bad_input",
                    "envelope matching the delivery record is "
                    "required")
    ack = spec.get("ack") or spec.get("ack_receipt") \
        or spec.get("receipt")
    if not isinstance(ack, dict):
        return _err("bad_input", "ack receipt is required")
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input", "clock/now must be ISO-8601")
    verified = board_transport_receipt(
        {"envelope": envelope, "receipt": ack})
    if not verified.get("valid"):
        return {"ok": True, "action": "board_delivery_ack",
                "status": record["status"],
                "outcome": "ack_invalid_not_proof",
                "findings": verified.get("findings"),
                "record": record,
                "proof_level": record.get("proof_level"),
                "proof": record.get("proof"),
                "external_send_performed": False,
                "merge_authorized": False, "gain_claimed": False}
    updated = copy.deepcopy(record)
    deadline = _parse_iso(record.get("ack_deadline"))
    ack_at = _parse_iso(ack.get("received_at")) or now
    fixture = record.get("evidence_class") != "live"
    policy = record.get("policy") or {}
    if deadline and ack_at > deadline and not fixture:
        count = int(record.get("ack_timeout_count") or 0) + 1
        updated["ack_timeout_count"] = count
        exhausted = count >= int(policy.get("max_attempts") or 3)
        updated["status"] = ("ack_timeout_dead_lettered"
                             if exhausted else
                             "ack_timeout_pending_retry")
        updated["next_retry_at"] = None if exhausted else _iso(
            now + timedelta(seconds=int(
                policy.get("backoff_base_seconds") or 5)))
        outcome = "ack_timeout"
    elif fixture:
        updated["status"] = "fixture_ack_recorded"
        updated["proof_level"] = "encoded"
        updated["proof"] = {"encoded": True, "handed_off": False,
                            "received": False, "applied": False}
        outcome = "fixture_ack_not_proof"
    elif verified.get("proof_level") == "applied":
        updated["status"] = "applied"
        updated["proof_level"] = "applied"
        updated["proof"] = {"encoded": True, "handed_off": True,
                            "received": True, "applied": True}
        updated["ack_deadline"] = None
        outcome = "accepted"
    elif ack.get("kind") == "board-transport-nack":
        updated["status"] = "rejected_dead_lettered"
        updated["proof_level"] = "received"
        updated["proof"] = {"encoded": True, "handed_off": True,
                            "received": True, "applied": False}
        updated["ack_deadline"] = None
        outcome = str(ack.get("outcome") or "nack")
    else:
        updated["status"] = "received"
        updated["proof_level"] = "received"
        updated["proof"] = {"encoded": True, "handed_off": True,
                            "received": True, "applied": False}
        updated["ack_deadline"] = None
        outcome = str(ack.get("outcome") or "received")
    updated["ack"] = {"outcome": outcome, "valid": True,
                      "receipt_hash": ack.get("receipt_hash"),
                      "ack_at": _iso(ack_at)}
    updated["updated_at"] = _iso(now)
    receipts = list(updated.get("receipts") or [])
    receipts.append(_delivery_receipt(
        envelope, record["channel"], record["recipient"], None,
        int(record["chunk_count"]), None, 0,
        f"ack:{outcome}", now,
        receipts[-1]["receipt_hash"] if receipts else None,
        record.get("evidence_class") or "fixture",
        ack.get("receipt_hash")))
    updated["receipts"] = receipts
    if updated["status"] in ("rejected_dead_lettered",
                             "ack_timeout_dead_lettered"):
        updated["dead_letter"] = _dead_letter(
            updated, outcome, now, envelope)
    sealed = _seal_delivery_record(updated)
    return {"ok": True, "action": "board_delivery_ack",
            "status": sealed["status"], "outcome": outcome,
            "record": sealed, "proof_level": sealed["proof_level"],
            "proof": sealed["proof"],
            "dead_letter": sealed.get("dead_letter"),
            "external_send_performed": False,
            "summary": (f"Board delivery ack {outcome}: status "
                        f"{sealed['status']}, proof "
                        f"{sealed['proof_level']}. Merge is not "
                        "authorised."),
            "merge_authorized": False,
            "gain_claimed": sealed["proof_level"] == "applied"}


# --- Board delivery reconciliation: observability successor. ---
# Pure reads over caller-owned delivery records: every record is
# re-verified by recomputation (record hash, receipt chain, chunk
# sets), then the ledger as a whole is checked for duplicate
# delivery identities, sequence conflicts, fixture proof claims,
# live proof without a verified ack, dead-letter pairing, stale
# pending acks and expected-target completeness. Findings use a
# closed vocabulary with fixed severities; observation upgrades
# no proof, repairs nothing and sends nothing. The reconcile
# carries a hash over its core; the verify action re-derives it
# from the records supplied again and names any drift.

_RECONCILE_SCHEMA = "experiment-board-delivery-reconcile/1"
_RECONCILE_SEVERITIES = ("critical", "high", "medium", "low",
                         "info")
_RECONCILE_FINDING_SEVERITY = {
    "record_unverifiable": "critical",
    "fixture_proof_claim": "critical",
    "duplicate_delivery_identity": "high",
    "sequence_conflict": "high",
    "live_proof_without_ack": "high",
    "status_proof_mismatch": "high",
    "dead_letter_missing": "high",
    "envelope_mismatch": "high",
    "expected_target_missing": "high",
    "duplicate_record": "medium",
    "dead_letter_unexpected": "medium",
    "dead_letter_chunks_mismatch": "medium",
    "partial_delivery": "medium",
    "stale_pending_ack": "medium",
    "envelope_expired_pending": "medium",
    "chunk_coverage_incomplete": "medium",
    "replay_chain": "info",
    "unexpected_record": "info",
}
_RECONCILE_PROOF_BY_STATUS = {
    "applied": ("applied",),
    "received": ("received",),
    "rejected_dead_lettered": ("received",),
    "handed_off": ("handed_off",),
    "pending_ack": ("handed_off",),
    "ack_timeout_pending_retry": ("handed_off",),
    "ack_timeout_dead_lettered": ("handed_off",),
    "partial_delivery_dead_lettered": ("encoded", "handed_off"),
    "dead_lettered": ("encoded", "handed_off"),
    "fixture_handed_off": ("encoded",),
    "fixture_partial_delivery": ("encoded",),
    "fixture_failed": ("encoded",),
    "fixture_ack_recorded": ("encoded",),
}
_DEAD_LETTER_STATUSES = (
    "partial_delivery_dead_lettered", "dead_lettered",
    "rejected_dead_lettered", "ack_timeout_dead_lettered",
    "fixture_partial_delivery", "fixture_failed")
_MAX_RECONCILE_RECORDS = 256


def _reconcile_escape(value: Any) -> str:
    text = str(value or "")[:200]
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace("|", "\\|")
            .replace("\n", " "))


def _reconcile_inputs(spec: Any, clock: Any = None):
    """Coerce + bound reconcile inputs; (parsed, problem)."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return None, problem
    if not isinstance(coerced, dict):
        return None, "transport must be an object"
    spec = coerced
    secret = _secret_value_scan(spec)
    if secret:
        return None, secret
    records = spec.get("records")
    if records is None and spec.get("record") is not None:
        records = [spec["record"]]
    if records is None and spec.get("kind") == \
            "experiment-board-delivery":
        records = [spec]
    if not isinstance(records, list) \
            or len(records) > _MAX_RECONCILE_RECORDS:
        return None, (f"records must be a list of "
                      f"0..{_MAX_RECONCILE_RECORDS} delivery "
                      "records, refused not truncated")
    if any(not isinstance(r, dict) for r in records):
        return None, "every delivery record must be an object"
    envelopes = spec.get("envelopes")
    if envelopes is None and isinstance(
            spec.get("envelope"), dict):
        envelopes = [spec["envelope"]]
    if envelopes is None:
        envelopes = []
    if not isinstance(envelopes, list) \
            or len(envelopes) > _MAX_RECONCILE_RECORDS \
            or any(not isinstance(e, dict) for e in envelopes):
        return None, "envelopes must be a list of objects"
    expected_raw = spec.get("expected") or []
    if not isinstance(expected_raw, list) \
            or len(expected_raw) > _MAX_RECONCILE_RECORDS:
        return None, "expected must be a list of targets"
    expected, seen = [], set()
    for item in expected_raw:
        if not isinstance(item, dict):
            return None, ("each expected target must be "
                          "{recipient, channel, envelope_hash?}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel") or "").lower()
        envelope_hash = item.get("envelope_hash")
        if recipient is None or channel not in \
                _TRANSPORT_CHANNELS:
            return None, ("expected target recipient/channel "
                          "is invalid")
        if envelope_hash is not None and not (
                isinstance(envelope_hash, str)
                and _HASH.match(envelope_hash)):
            return None, ("expected envelope_hash must be "
                          "64 hex chars")
        key = (recipient["name"].lower(), channel,
               envelope_hash)
        if key in seen:
            return None, "duplicate expected target refused"
        seen.add(key)
        expected.append({"recipient": recipient["name"],
                         "channel": channel,
                         "envelope_hash": envelope_hash})
    stale = spec.get("stale_after_seconds", 3600)
    if isinstance(stale, bool) or not isinstance(stale, int) \
            or not 0 <= stale <= 2592000:
        return None, ("stale_after_seconds must be an int "
                      "0..2592000, refused not clamped")
    now = _delivery_now(clock, spec)
    if now is None:
        return None, "clock/now must be ISO-8601"
    return {"records": records, "envelopes": envelopes,
            "expected": expected, "stale_after_seconds": stale,
            "now": now}, None


def _board_delivery_reconcile_core(parsed: dict[str, Any]
                                   ) -> dict[str, Any]:
    records, envelopes = parsed["records"], parsed["envelopes"]
    expected, stale, now = (parsed["expected"],
                            parsed["stale_after_seconds"],
                            parsed["now"])
    findings: list[dict[str, Any]] = []

    def add(kind, record, detail):
        findings.append({
            "kind": kind,
            "severity": _RECONCILE_FINDING_SEVERITY[kind],
            "record_hash": (record or {}).get("record_hash"),
            "envelope_hash": (record or {}).get(
                "envelope_hash"),
            "recipient": ((record or {}).get("recipient")
                          or {}).get("name")
            if isinstance((record or {}).get("recipient"),
                          dict) else None,
            "channel": (record or {}).get("channel"),
            "detail": str(detail)[:240]})

    envelope_by_hash = {}
    for envelope in envelopes:
        if isinstance(envelope.get("envelope_hash"), str):
            envelope_by_hash[envelope["envelope_hash"]] = \
                envelope
    rows, by_identity, by_sequence, seen_hashes = [], {}, {}, {}
    status_counts: dict[str, int] = {}
    proof_counts: dict[str, int] = {}
    evidence_counts: dict[str, int] = {}
    for record in records:
        status = record.get("status")
        proof_level = record.get("proof_level")
        evidence = record.get("evidence_class") or "none"
        status_counts[str(status)] = \
            status_counts.get(str(status), 0) + 1
        proof_counts[str(proof_level)] = \
            proof_counts.get(str(proof_level), 0) + 1
        evidence_counts[str(evidence)] = \
            evidence_counts.get(str(evidence), 0) + 1
        verify_findings = _verify_delivery_record(record)
        verified = not verify_findings
        if verify_findings:
            add("record_unverifiable", record,
                "record does not verify by recomputation: "
                + ",".join(verify_findings))
        record_hash = record.get("record_hash")
        if isinstance(record_hash, str) \
                and record_hash in seen_hashes:
            add("duplicate_record", record,
                "same record_hash appears more than once in "
                "the ledger")
        if isinstance(record_hash, str):
            seen_hashes[record_hash] = record
        recipient_name = ((record.get("recipient") or {})
                          .get("name")
                          if isinstance(record.get("recipient"),
                                        dict) else None)
        identity = (record.get("envelope_hash"),
                    str(recipient_name or "").lower(),
                    record.get("channel"))
        prior = by_identity.get(identity)
        if prior is not None and prior.get("record_hash") != \
                record_hash:
            chained = record.get("replay_of_record_hash") == \
                prior.get("record_hash") or prior.get(
                    "replay_of_record_hash") == record_hash
            add("replay_chain" if chained
                else "duplicate_delivery_identity", record,
                "another record already covers this envelope/"
                "recipient/channel"
                + (" as its replay predecessor" if chained
                   else " with no replay chain between them"))
        elif prior is None:
            by_identity[identity] = record
        sender_name = ((record.get("sender") or {}).get("name")
                       if isinstance(record.get("sender"), dict)
                       else None)
        stream_key = (str(sender_name or "").lower(),
                      record.get("sequence"))
        prior_env = by_sequence.get(stream_key)
        if prior_env is not None and prior_env != \
                record.get("envelope_hash"):
            add("sequence_conflict", record,
                "sender/sequence already names a different "
                "envelope_hash in this ledger")
        elif prior_env is None:
            by_sequence[stream_key] = record.get(
                "envelope_hash")
        proof = record.get("proof") or {}
        if evidence != "live" and (
                proof_level not in (None, "encoded")
                or proof.get("handed_off")
                or proof.get("received")
                or proof.get("applied")):
            add("fixture_proof_claim", record,
                "non-live evidence claims proof past encoded; "
                "fixture is never live")
        allowed = _RECONCILE_PROOF_BY_STATUS.get(
            status, ())
        if status in _RECONCILE_PROOF_BY_STATUS \
                and proof_level not in allowed:
            add("status_proof_mismatch", record,
                f"status {status} cannot carry proof "
                f"{proof_level}")
        ack = record.get("ack") or {}
        if proof_level in ("received", "applied") and not (
                isinstance(ack, dict) and ack.get("valid")
                and ack.get("receipt_hash")):
            add("live_proof_without_ack", record,
                "received/applied proof without a verified "
                "ack receipt on the record")
        delivered = record.get("delivered_chunks") or []
        failed = record.get("failed_chunks") or []
        if delivered and failed:
            add("partial_delivery", record,
                f"{len(delivered)} chunk(s) delivered, "
                f"{len(failed)} failed; partial is named, "
                "never rounded up")
        chunk_count = record.get("chunk_count")
        if status in ("applied", "received", "handed_off",
                      "pending_ack") and isinstance(
                          chunk_count, int) and (
                len(delivered) != chunk_count or failed):
            add("chunk_coverage_incomplete", record,
                "complete-delivery status but delivered "
                "chunks do not cover the chunk count")
        dead = record.get("dead_letter")
        if status in _DEAD_LETTER_STATUSES and not isinstance(
                dead, dict):
            add("dead_letter_missing", record,
                "dead-lettered status carries no dead-letter "
                "entry; the replay plan is lost")
        if isinstance(dead, dict) and status not in \
                _DEAD_LETTER_STATUSES:
            add("dead_letter_unexpected", record,
                "dead-letter entry on a record that is not "
                "dead-lettered")
        if isinstance(dead, dict) and sorted(
                dead.get("failed_chunks") or []) != sorted(
                    failed):
            add("dead_letter_chunks_mismatch", record,
                "dead-letter failed_chunks disagree with the "
                "record")
        if status in ("pending_ack",
                      "ack_timeout_pending_retry"):
            deadline = _parse_iso(record.get("ack_deadline"))
            updated = _parse_iso(record.get("updated_at"))
            overdue = deadline is not None and now > deadline
            aged = updated is not None and (
                now - updated).total_seconds() > stale
            if overdue or aged:
                add("stale_pending_ack", record,
                    "pending ack past its deadline/stale "
                    "threshold; named, not auto-retried by "
                    "a read")
        envelope = envelope_by_hash.get(
            record.get("envelope_hash"))
        if envelopes and envelope is None:
            add("envelope_mismatch", record,
                "no supplied envelope matches this record's "
                "envelope_hash")
        elif envelope is not None:
            env_recipient = _identity(
                envelope.get("recipient"))
            if env_recipient is None or \
                    env_recipient["name"].lower() != \
                    str(recipient_name or "").lower():
                add("envelope_mismatch", record,
                    "supplied envelope recipient disagrees "
                    "with the delivery record")
            expires = _parse_iso(envelope.get("expires_at"))
            if expires is not None and now >= expires \
                    and status in (
                        "pending_ack",
                        "ack_timeout_pending_retry"):
                add("envelope_expired_pending", record,
                    "envelope expired while delivery is "
                    "still pending; re-encode, never replay "
                    "an expired envelope")
        rows.append({
            "record_hash": record_hash,
            "envelope_hash": record.get("envelope_hash"),
            "envelope_id": record.get("envelope_id"),
            "sequence": record.get("sequence"),
            "sender": sender_name,
            "recipient": recipient_name,
            "channel": record.get("channel"),
            "status": status,
            "evidence_class": evidence,
            "proof_level": proof_level,
            "effective_proof_level": (
                "encoded" if evidence != "live"
                else proof_level),
            "delivered_chunks": len(delivered),
            "failed_chunks": len(failed),
            "chunk_count": chunk_count,
            "receipt_count": len(record.get("receipts")
                                 or []),
            "verified": verified,
            "dead_lettered": isinstance(dead, dict)})
    if expected:
        covered = {(str(r["recipient"] or "").lower(),
                    r["channel"], r["envelope_hash"])
                   for r in rows}
        covered_any = {(str(r["recipient"] or "").lower(),
                        r["channel"]) for r in rows}
        for target in expected:
            key = (target["recipient"].lower(),
                   target["channel"],
                   target["envelope_hash"])
            hit = key in covered if target["envelope_hash"] \
                else key[:2] in covered_any
            if not hit:
                findings.append({
                    "kind": "expected_target_missing",
                    "severity": _RECONCILE_FINDING_SEVERITY[
                        "expected_target_missing"],
                    "record_hash": None,
                    "envelope_hash": target["envelope_hash"],
                    "recipient": target["recipient"],
                    "channel": target["channel"],
                    "detail": "expected delivery target has "
                              "no record in the ledger"})
        wanted = {(t["recipient"].lower(), t["channel"])
                  for t in expected}
        for row in rows:
            if (str(row["recipient"] or "").lower(),
                    row["channel"]) not in wanted:
                findings.append({
                    "kind": "unexpected_record",
                    "severity": _RECONCILE_FINDING_SEVERITY[
                        "unexpected_record"],
                    "record_hash": row["record_hash"],
                    "envelope_hash": row["envelope_hash"],
                    "recipient": row["recipient"],
                    "channel": row["channel"],
                    "detail": "record outside the expected "
                              "target set"})
    findings.sort(key=lambda f: (
        _RECONCILE_SEVERITIES.index(f["severity"]), f["kind"],
        str(f["record_hash"] or ""), f["detail"]))
    severity_counts = {sev: 0 for sev in _RECONCILE_SEVERITIES}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"] or severity_counts["high"]:
        verdict = "reconcile_broken"
    elif findings:
        verdict = "reconcile_warnings"
    else:
        verdict = "reconcile_clean"
    return {
        "schema": _RECONCILE_SCHEMA,
        "audited_at": _iso(now),
        "params": {"stale_after_seconds": stale,
                   "expected": expected,
                   "envelope_hashes": sorted(
                       envelope_by_hash)},
        "summary": {"records": len(records),
                    "verified_records": sum(
                        1 for r in rows if r["verified"]),
                    "by_status": status_counts,
                    "by_proof_level": proof_counts,
                    "by_evidence_class": evidence_counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "rows": rows, "findings": findings,
        "verdict": verdict}


def board_delivery_reconcile(spec: Any, clock: Any = None
                             ) -> dict[str, Any]:
    """Pure read: reconcile a board delivery ledger.

    Re-verifies every caller-owned record by recomputation and
    names ledger-level discrepancies (duplicate identities,
    sequence conflicts, fixture proof claims, proof without a
    verified ack, dead-letter pairing, stale pending acks,
    expected-target completeness) in a closed vocabulary.
    Sends nothing, mutates nothing, upgrades no proof.
    """
    parsed, problem = _reconcile_inputs(spec, clock)
    if problem:
        return _err("bad_input", problem)
    assert parsed is not None
    core = _board_delivery_reconcile_core(parsed)
    reconcile_hash = _hash(core)
    lines = ["# Board delivery reconcile", "",
             f"- verdict: `{core['verdict']}`",
             f"- records: {core['summary']['records']}  "
             f"verified: "
             f"{core['summary']['verified_records']}",
             "- severities: " + ", ".join(
                 f"{sev}="
                 f"{core['summary']['severity_counts'][sev]}"
                 for sev in _RECONCILE_SEVERITIES),
             f"- reconcile_hash: `{reconcile_hash}`", ""]
    for finding in core["findings"][:50]:
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{_reconcile_escape(finding['recipient'] or '-')}"
            f"/{_reconcile_escape(finding['channel'] or '-')}"
            f": {_reconcile_escape(finding['detail'])}")
    if len(core["findings"]) > 50:
        lines.append(f"- ... {len(core['findings']) - 50} "
                     "more findings in JSON")
    lines.append("")
    lines.append("Read-only reconcile; no external send was "
                 "made, no proof was upgraded and fixture "
                 "evidence is never live. Merge is not "
                 "authorised.")
    return {"ok": True, "action": "board_delivery_reconcile",
            **core, "reconcile_hash": reconcile_hash,
            "digest_markdown": "\n".join(lines),
            "finding_kinds_vocabulary": list(
                _RECONCILE_FINDING_SEVERITY),
            "severities": list(_RECONCILE_SEVERITIES),
            "external_send_performed": False,
            "summary_text": (
                f"Board delivery reconcile "
                f"{core['verdict']}: "
                f"{core['summary']['records']} record(s), "
                f"{len(core['findings'])} finding(s). Merge "
                "is not authorised."),
            "merge_authorized": False, "gain_claimed": False}


def board_delivery_reconcile_verify(spec: Any,
                                    clock: Any = None
                                    ) -> dict[str, Any]:
    """Pure read: re-derive a reconcile and name any drift."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input", "transport must be an object")
    supplied = coerced.get("reconcile") or coerced.get("audit")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _RECONCILE_SCHEMA:
        return _err(
            "bad_input",
            f"reconcile must be a {_RECONCILE_SCHEMA} object "
            "from board_delivery_reconcile")
    core_fields = ("schema", "audited_at", "params", "summary",
                   "rows", "findings", "verdict")
    supplied_core = {field: supplied.get(field)
                     for field in core_fields}
    mismatches = []
    try:
        self_hash_ok = supplied.get("reconcile_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        self_hash_ok = False
    if not self_hash_ok:
        mismatches.append("reconcile_hash_mismatch")
    recorded = supplied.get("params") or {}
    if not isinstance(recorded, dict) or _parse_iso(
            supplied.get("audited_at")) is None:
        return _err("bad_input",
                    "reconcile params/audited_at malformed")
    replay_spec = {
        "records": coerced.get("records"),
        "record": coerced.get("record"),
        "envelopes": coerced.get("envelopes"),
        "envelope": coerced.get("envelope"),
        "expected": recorded.get("expected") or [],
        "stale_after_seconds": recorded.get(
            "stale_after_seconds", 3600),
        "now": supplied["audited_at"]}
    parsed, problem = _reconcile_inputs(replay_spec, clock)
    if problem:
        return _err("bad_input", problem)
    assert parsed is not None
    rederived = _board_delivery_reconcile_core(parsed)
    if sorted({e.get("envelope_hash")
               for e in parsed["envelopes"]
               if isinstance(e.get("envelope_hash"), str)}) \
            != (recorded.get("envelope_hashes") or []):
        mismatches.append("envelope_set_changed")
    if rederived["findings"] != supplied.get("findings"):
        mismatches.append("findings_mismatch")
    if rederived["rows"] != supplied.get("rows"):
        mismatches.append("rows_mismatch")
    if rederived["verdict"] != supplied.get("verdict"):
        mismatches.append("verdict_mismatch")
    rederived_hash = _hash(rederived)
    if rederived_hash != supplied.get("reconcile_hash") \
            and "reconcile_hash_mismatch" not in mismatches:
        mismatches.append("reconcile_hash_mismatch")
    return {"ok": True,
            "action": "board_delivery_reconcile_verify",
            "verified": not mismatches,
            "mismatches": mismatches,
            "reconcile_hash": supplied.get("reconcile_hash"),
            "rederived_reconcile_hash": rederived_hash,
            "verdict": supplied.get("verdict"),
            "rederived_verdict": rederived["verdict"],
            "external_send_performed": False,
            "summary": ("Reconcile verifies against the "
                        "supplied records"
                        if not mismatches else
                        "Reconcile does NOT verify: "
                        + ",".join(mismatches))
            + ". Merge is not authorised.",
            "merge_authorized": False, "gain_claimed": False}


# --- Board delivery remediation plan: successor to reconcile. ---
# Pure reads over caller-owned delivery records: reconcile
# findings become an ordered, owned, hash-receipted plan of
# named next actions. The plan executes nothing -- steps that
# would resend/replay name the strict authorization and the
# sender callable injected in code they still require, fixture
# proof claims are downgraded never upgraded, and an ack is
# never treated as the finding being fixed. Verify re-derives
# the plan from the records supplied again and names drift.

_BOARD_REMEDIATION_SCHEMA = \
    "experiment-board-delivery-remediation/1"
_MAX_BOARD_REMEDIATION_STEPS = 512
# kind -> (action_kind, owner_role, blocking,
#          requires_strict_grant, instruction)
_BOARD_REMEDIATION_MAP = {
    "record_unverifiable": (
        "quarantine_record", "breaker", True, False,
        "record does not verify by recomputation; quarantine "
        "it and re-encode from the board, never replay it"),
    "fixture_proof_claim": (
        "downgrade_proof_claim", "operator", True, False,
        "downgrade the claim to fixture/encoded everywhere "
        "it was repeated; fixture is never live"),
    "duplicate_delivery_identity": (
        "sequence_repair", "operator", True, False,
        "two records cover one envelope/recipient/channel "
        "with no replay chain; retire one named, confirm "
        "the peer deduplicated by idempotency key"),
    "sequence_conflict": (
        "quarantine_record", "breaker", True, False,
        "sender/sequence names two envelopes; quarantine "
        "both until the sender stream is repaired"),
    "live_proof_without_ack": (
        "downgrade_proof_claim", "sender", True, False,
        "withdraw the received/applied claim until a "
        "verified ack receipt exists; an ack alone is not "
        "the finding fixed, re-reconcile after it lands"),
    "status_proof_mismatch": (
        "downgrade_proof_claim", "operator", True, False,
        "status and proof disagree; trust the lower proof "
        "until re-derived from receipts/ack"),
    "dead_letter_missing": (
        "dead_letter_triage", "operator", True, False,
        "dead-lettered status has no entry; restore the "
        "entry with its replay plan before any replay"),
    "envelope_mismatch": (
        "quarantine_record", "breaker", True, False,
        "supplied envelope disagrees with the record; "
        "quarantine and re-encode, never route on it"),
    "expected_target_missing": (
        "deliver_missing_target", "sender", True, True,
        "expected target has no record; deliver through "
        "the injected sender under a fresh grant or "
        "withdraw the expectation named"),
    "duplicate_record": (
        "sequence_repair", "operator", False, False,
        "same record_hash twice in the ledger; deduplicate "
        "the ledger copy, proof is unchanged"),
    "dead_letter_unexpected": (
        "dead_letter_triage", "operator", False, False,
        "dead-letter entry on a live record; retire the "
        "stale entry named, do not replay it"),
    "dead_letter_chunks_mismatch": (
        "dead_letter_triage", "breaker", False, False,
        "dead-letter failed_chunks disagree with the "
        "record; re-derive the replay set from receipts"),
    "partial_delivery": (
        "replay_failed_chunks", "sender", False, True,
        "replay only the failed chunks through the "
        "injected sender under a fresh grant with the "
        "same idempotency keys; never round partial up"),
    "stale_pending_ack": (
        "await_or_replay_ack", "sender", False, True,
        "ack pending past deadline; re-ask the peer or "
        "replay under a fresh grant, then re-reconcile -- "
        "the ack arriving is not itself the fix"),
    "envelope_expired_pending": (
        "re_encode_envelope", "sender", False, True,
        "envelope expired while pending; re-encode a "
        "fresh envelope and deliver under a fresh grant, "
        "never replay the expired envelope"),
    "chunk_coverage_incomplete": (
        "resend_missing_chunks", "sender", False, True,
        "resend the unreceipted chunks through the "
        "injected sender under a fresh grant"),
    "replay_chain": (
        "confirm_replay_chain", "operator", False, False,
        "replay chain is intact; confirm the peer applied "
        "each idempotency key once"),
    "unexpected_record": (
        "confirm_expected_set", "operator", False, False,
        "record outside the expected set; confirm it was "
        "intended or retire it named"),
}
_BOARD_REMEDIATION_ACTION_KINDS = tuple(sorted(
    {step[0] for step in _BOARD_REMEDIATION_MAP.values()}))


def _board_remediation_core(parsed: dict[str, Any],
                            max_steps: int) -> dict[str, Any]:
    reconcile = _board_delivery_reconcile_core(parsed)
    steps, seen = [], set()
    for finding in reconcile["findings"]:
        key = (finding["kind"], finding["record_hash"],
               finding["envelope_hash"],
               finding["recipient"], finding["channel"])
        if key in seen:
            continue
        seen.add(key)
        action_kind, owner, blocking, needs_auth, text = \
            _BOARD_REMEDIATION_MAP[finding["kind"]]
        steps.append({
            "step_id": f"R{len(steps) + 1}",
            "finding_kind": finding["kind"],
            "severity": finding["severity"],
            "action_kind": action_kind,
            "owner_role": owner,
            "blocking": blocking,
            "requires_strict_grant": needs_auth,
            "requires_injected_sender": needs_auth,
            "executes": False,
            "record_hash": finding["record_hash"],
            "envelope_hash": finding["envelope_hash"],
            "recipient": finding["recipient"],
            "channel": finding["channel"],
            "detail": finding["detail"],
            "instruction": text})
    truncated = max(0, len(steps) - max_steps)
    steps = steps[:max_steps]
    blocking = sum(1 for step in steps if step["blocking"])
    if not reconcile["findings"]:
        verdict = "remediation_none"
    elif blocking or reconcile["verdict"] == \
            "reconcile_broken":
        verdict = "remediation_blocking"
    else:
        verdict = "remediation_advisory"
    by_action: dict[str, int] = {}
    by_owner: dict[str, int] = {}
    for step in steps:
        by_action[step["action_kind"]] = \
            by_action.get(step["action_kind"], 0) + 1
        by_owner[step["owner_role"]] = \
            by_owner.get(step["owner_role"], 0) + 1
    return {
        "schema": _BOARD_REMEDIATION_SCHEMA,
        "planned_at": reconcile["audited_at"],
        "reconcile_hash": _hash(reconcile),
        "reconcile_verdict": reconcile["verdict"],
        "params": {"reconcile_params": reconcile["params"],
                   "max_steps": max_steps},
        "summary": {
            "findings": len(reconcile["findings"]),
            "steps": len(steps),
            "truncated_steps": truncated,
            "blocking_steps": blocking,
            "grant_steps": sum(
                1 for step in steps
                if step["requires_strict_grant"]),
            "by_action_kind": by_action,
            "by_owner_role": by_owner,
            "severity_counts":
                reconcile["summary"]["severity_counts"]},
        "steps": steps, "verdict": verdict}


def _board_remediation_inputs(spec: Any, clock: Any = None):
    parsed, problem = _reconcile_inputs(spec, clock)
    if problem:
        return None, None, problem
    assert parsed is not None
    coerced, problem = _coerce(spec, "transport", {})
    if problem or not isinstance(coerced, dict):
        return None, None, problem or \
            "transport must be an object"
    raw = coerced.get("max_steps")
    if raw is None or raw == 0:
        max_steps = 128
    elif isinstance(raw, int) and not isinstance(raw, bool) \
            and 1 <= raw <= _MAX_BOARD_REMEDIATION_STEPS:
        max_steps = raw
    else:
        return None, None, (
            f"max_steps must be an int "
            f"1..{_MAX_BOARD_REMEDIATION_STEPS}, refused not "
            "clamped")
    return parsed, max_steps, None


def board_delivery_remediation_plan(spec: Any,
                                    clock: Any = None
                                    ) -> dict[str, Any]:
    """Pure read: remediation plan over a delivery ledger.

    Reconcile findings become ordered, owned next actions in
    a closed vocabulary. Executes nothing, sends nothing,
    upgrades no proof; resend/replay steps still require
    strict authorization and a sender injected in code.
    """
    parsed, max_steps, problem = _board_remediation_inputs(
        spec, clock)
    if problem:
        return _err("bad_input", problem)
    assert parsed is not None and max_steps is not None
    core = _board_remediation_core(parsed, max_steps)
    plan_hash = _hash(core)
    lines = ["# Board delivery remediation plan", "",
             f"- verdict: `{core['verdict']}`",
             f"- reconcile_verdict: "
             f"`{core['reconcile_verdict']}`",
             f"- steps: {core['summary']['steps']}  "
             f"blocking: {core['summary']['blocking_steps']}",
             f"- plan_hash: `{plan_hash}`", ""]
    for step in core["steps"][:50]:
        lines.append(
            f"- [{step['severity']}] {step['step_id']} "
            f"{step['action_kind']} ({step['owner_role']}): "
            f"{_reconcile_escape(step['instruction'])}")
    if len(core["steps"]) > 50:
        lines.append(f"- ... {len(core['steps']) - 50} more "
                     "steps in JSON")
    if core["summary"]["truncated_steps"]:
        lines.append(
            f"- truncated_steps: "
            f"{core['summary']['truncated_steps']} "
            f"(cap {max_steps})")
    lines.append("")
    lines.append("Plan only: nothing was executed or sent, "
                 "no proof was upgraded and fixture evidence "
                 "is never live. Merge is not authorised.")
    return {"ok": True,
            "action": "board_delivery_remediation_plan",
            **core, "plan_hash": plan_hash,
            "digest_markdown": "\n".join(lines),
            "action_kinds_vocabulary": list(
                _BOARD_REMEDIATION_ACTION_KINDS),
            "external_send_performed": False,
            "summary_text": (
                f"Board delivery remediation "
                f"{core['verdict']}: "
                f"{core['summary']['steps']} step(s), "
                f"{core['summary']['blocking_steps']} "
                "blocking. Merge is not authorised."),
            "proof_note": "remediation planning upgrades no "
                          "proof and executes nothing; "
                          "fixture != live and an ack is "
                          "not the finding fixed until "
                          "re-reconciled",
            "merge_authorized": False, "gain_claimed": False}


def board_delivery_remediation_verify(spec: Any,
                                      clock: Any = None
                                      ) -> dict[str, Any]:
    """Pure read: re-derive a remediation plan, name drift."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input", "transport must be an object")
    supplied = coerced.get("remediation") or \
        coerced.get("plan")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_REMEDIATION_SCHEMA:
        return _err(
            "bad_input",
            f"remediation must be a "
            f"{_BOARD_REMEDIATION_SCHEMA} object from "
            "board_delivery_remediation_plan")
    core_fields = ("schema", "planned_at", "reconcile_hash",
                   "reconcile_verdict", "params", "summary",
                   "steps", "verdict")
    supplied_core = {field: supplied.get(field)
                     for field in core_fields}
    mismatches = []
    try:
        self_hash_ok = supplied.get("plan_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        self_hash_ok = False
    if not self_hash_ok:
        mismatches.append("plan_hash_mismatch")
    recorded = supplied.get("params") or {}
    reconcile_params = recorded.get("reconcile_params") or {}
    if not isinstance(recorded, dict) \
            or not isinstance(reconcile_params, dict) \
            or _parse_iso(supplied.get("planned_at")) is None:
        return _err("bad_input",
                    "remediation params/planned_at malformed")
    replay_spec = {
        "records": coerced.get("records"),
        "record": coerced.get("record"),
        "envelopes": coerced.get("envelopes"),
        "envelope": coerced.get("envelope"),
        "expected": reconcile_params.get("expected") or [],
        "stale_after_seconds": reconcile_params.get(
            "stale_after_seconds", 3600),
        "max_steps": recorded.get("max_steps") or 0,
        "now": supplied["planned_at"]}
    parsed, max_steps, problem = _board_remediation_inputs(
        replay_spec, clock)
    if problem:
        return _err("bad_input", problem)
    assert parsed is not None and max_steps is not None
    rederived = _board_remediation_core(parsed, max_steps)
    if rederived["reconcile_hash"] != supplied.get(
            "reconcile_hash"):
        mismatches.append("reconcile_changed_since_plan")
    if rederived["steps"] != supplied.get("steps"):
        mismatches.append("steps_mismatch")
    if rederived["verdict"] != supplied.get("verdict"):
        mismatches.append("verdict_mismatch")
    rederived_hash = _hash(rederived)
    if rederived_hash != supplied.get("plan_hash") \
            and "plan_hash_mismatch" not in mismatches:
        mismatches.append("plan_hash_mismatch")
    return {"ok": True,
            "action": "board_delivery_remediation_verify",
            "verified": not mismatches,
            "mismatches": mismatches,
            "plan_hash": supplied.get("plan_hash"),
            "rederived_plan_hash": rederived_hash,
            "verdict": supplied.get("verdict"),
            "rederived_verdict": rederived["verdict"],
            "reconcile_hash": supplied.get("reconcile_hash"),
            "rederived_reconcile_hash":
                rederived["reconcile_hash"],
            "external_send_performed": False,
            "summary": ("Remediation plan verifies against "
                        "the supplied records"
                        if not mismatches else
                        "Remediation plan does NOT verify: "
                        + ",".join(mismatches))
            + ". Merge is not authorised.",
            "merge_authorized": False, "gain_claimed": False}


# --- Board delivery remediation execute: successor to plan. ---
# Only plan steps marked requires_strict_grant whose action
# kind is replay/deliver-shaped execute, and only through
# board_delivery_deliver: strict-boolean authorization for
# the batch, a fresh grant bound to the envelope, sender/
# recipient/channel allowlists, and a sender callable
# injected in code (HTTP/plain words have no seam and can
# never authorize). A supplied plan must hash-verify and
# re-derive against current records before anything moves;
# execution runs the re-derived plan, never supplied steps.
# Every other step is skipped named with its record intact,
# never faked. An ack arriving during execution is ack
# evidence, never the finding fixed: the receipt carries a
# post-execution re-reconcile and fixed is never claimed.
# Verify re-derives the receipt hash and the post-execution
# reconcile from the records supplied again, naming drift.

_BOARD_REMEDIATION_EXECUTE_SCHEMA = \
    "experiment-board-delivery-remediation-execution/1"
_MAX_BOARD_REMEDIATION_EXECUTE_ATTEMPTS = 32
_BOARD_EXECUTABLE_ACTION_KINDS = (
    "replay_failed_chunks", "resend_missing_chunks",
    "await_or_replay_ack", "deliver_missing_target")
_BOARD_EXECUTE_OUTCOMES = (
    "executed_ack_verified_applied",
    "executed_ack_verified_received",
    "executed_fixture_not_live",
    "executed_handed_off_ack_pending",
    "executed_still_dead_lettered",
    "executed_status_named",
    "covered_by_prior_step",
    "skipped_not_executable_named",
    "skipped_record_not_found",
    "skipped_envelope_not_supplied",
    "skipped_grant_not_supplied",
    "skipped_sender_not_injected",
    "skipped_not_replayable_named",
    "skipped_attempt_cap",
    "failed_named")


def _board_execute_outcome(record: dict[str, Any]) -> str:
    status = record.get("status")
    proof = record.get("proof_level")
    if status == "applied" and proof == "applied":
        return "executed_ack_verified_applied"
    if status == "received" and proof == "received":
        return "executed_ack_verified_received"
    if str(status or "").startswith("fixture_"):
        return "executed_fixture_not_live"
    if status in ("handed_off", "pending_ack",
                  "ack_timeout_pending_retry"):
        return "executed_handed_off_ack_pending"
    if status in ("partial_delivery_dead_lettered",
                  "dead_lettered", "rejected_dead_lettered",
                  "ack_timeout_dead_lettered"):
        return "executed_still_dead_lettered"
    return "executed_status_named"


def _board_grant_for(spec: dict[str, Any],
                     envelope_hash: Any) -> dict[str, Any] | None:
    grants = spec.get("grants")
    if isinstance(grants, dict):
        grant = grants.get(envelope_hash)
        return grant if isinstance(grant, dict) else None
    if isinstance(grants, list):
        for grant in grants:
            if isinstance(grant, dict) and grant.get(
                    "envelope_hash") == envelope_hash:
                return grant
        return None
    grant = spec.get("grant")
    if isinstance(grant, dict) and grant.get(
            "envelope_hash") == envelope_hash:
        return grant
    return None


def board_delivery_remediation_execute(
        spec: Any, sender: Any = None,
        clock: Any = None) -> dict[str, Any]:
    """Execute authorized replay/deliver remediation steps.

    Strict-boolean ``authorized`` plus, per envelope, a
    fresh board_delivery grant and allowlists, all checked
    again inside board_delivery_deliver before any chunk
    moves; the sender is a callable injected in code only.
    Skipped steps keep their records; ack != fixed.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input", "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code as "
                    "a callable, never named in JSON data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "remediation execution requires strict-boolean "
            "authorized=true; plain words and HTTP callers "
            "can never authorize a send")
    supplied = spec.get("remediation") or spec.get("plan")
    if supplied is not None:
        check = board_delivery_remediation_verify(
            {"remediation": supplied,
             "records": spec.get("records"),
             "record": spec.get("record"),
             "envelopes": spec.get("envelopes"),
             "envelope": spec.get("envelope")}, clock)
        if not check.get("ok"):
            return check
        if not check.get("verified"):
            return _err(
                "refused",
                "supplied remediation plan does not verify "
                "against current records ("
                + ",".join(check.get("mismatches") or [])
                + "); nothing was executed")
    parsed, max_steps, problem = _board_remediation_inputs(
        spec, clock)
    if problem:
        return _err("bad_input", problem)
    assert parsed is not None and max_steps is not None
    # Execute the re-derived plan, never supplied step fields.
    plan = _board_remediation_core(parsed, max_steps)
    plan_hash = _hash(plan)
    if supplied is not None and supplied.get(
            "plan_hash") != plan_hash:
        return _err(
            "refused",
            "supplied remediation plan does not match the "
            "plan re-derived at execution time; nothing "
            "was executed")
    now = parsed["now"]
    records_after = list(parsed["records"])
    record_by_hash = {
        record.get("record_hash"): record
        for record in records_after
        if isinstance(record.get("record_hash"), str)}
    envelope_by_hash = {
        envelope.get("envelope_hash"): envelope
        for envelope in parsed["envelopes"]
        if isinstance(envelope.get("envelope_hash"), str)}
    outcomes: list[dict[str, Any]] = []
    executed_keys: dict[Any, dict[str, Any]] = {}
    attempts = 0
    for step in plan["steps"]:
        row: dict[str, Any] = {
            "step_id": step["step_id"],
            "finding_kind": step["finding_kind"],
            "action_kind": step["action_kind"],
            "record_hash": step["record_hash"],
            "envelope_hash": step["envelope_hash"],
            "recipient": step["recipient"],
            "channel": step["channel"],
            "outcome": None, "status": None,
            "proof_level": None, "evidence_class": None,
            "new_record_hash": None, "error_kind": None}
        key = (step["record_hash"], step["envelope_hash"],
               step["recipient"], step["channel"])
        if not step["requires_strict_grant"] or \
                step["action_kind"] not in \
                _BOARD_EXECUTABLE_ACTION_KINDS:
            row["outcome"] = "skipped_not_executable_named"
        elif key in executed_keys:
            row["outcome"] = "covered_by_prior_step"
            row.update(executed_keys[key])
        elif attempts >= \
                _MAX_BOARD_REMEDIATION_EXECUTE_ATTEMPTS:
            row["outcome"] = "skipped_attempt_cap"
        else:
            record = record_by_hash.get(step["record_hash"]) \
                if step["record_hash"] else None
            envelope = envelope_by_hash.get(
                step["envelope_hash"])
            if envelope is None and step["action_kind"] == \
                    "deliver_missing_target":
                for candidate in parsed["envelopes"]:
                    recipient = _identity(
                        candidate.get("recipient"))
                    if recipient and recipient["name"].lower(
                    ) == str(step["recipient"] or "").lower():
                        envelope = candidate
                        break
            seam = sender.get(step["channel"]) \
                if isinstance(sender, dict) else sender
            # Preflight record/envelope/grant/seam/replayable
            # so a step that cannot run is skipped named with
            # its original record intact, never half-sent.
            if step["action_kind"] != \
                    "deliver_missing_target" and record is None:
                row["outcome"] = "skipped_record_not_found"
            elif envelope is None:
                row["outcome"] = \
                    "skipped_envelope_not_supplied"
            elif _board_grant_for(
                    spec, envelope.get("envelope_hash")
                    ) is None:
                row["outcome"] = "skipped_grant_not_supplied"
            elif not callable(seam):
                row["outcome"] = "skipped_sender_not_injected"
            elif record is not None and not _replay_plan(
                    record, now, envelope)["replayable"]:
                row["outcome"] = \
                    "skipped_not_replayable_named"
            else:
                attempts += 1
                deliver_spec = {
                    "envelope": envelope,
                    "channel": step["channel"],
                    "grant": _board_grant_for(
                        spec, envelope.get("envelope_hash")),
                    "allowed_senders":
                        spec.get("allowed_senders"),
                    "allowed_recipients":
                        spec.get("allowed_recipients"),
                    "allowed_channels":
                        spec.get("allowed_channels"),
                    "policy": spec.get("policy"),
                    "chunk_size": spec.get("chunk_size"),
                    "now": _iso(now)}
                if record is not None:
                    deliver_spec["replay_of"] = record
                delivered = board_delivery_deliver(
                    deliver_spec, sender, clock)
                if not delivered.get("ok"):
                    row["outcome"] = "failed_named"
                    row["error_kind"] = (
                        delivered.get("error") or {}).get(
                        "kind") or "refused"
                else:
                    new_record = delivered["record"]
                    row["outcome"] = _board_execute_outcome(
                        new_record)
                    row["status"] = new_record.get("status")
                    row["proof_level"] = new_record.get(
                        "proof_level")
                    row["evidence_class"] = new_record.get(
                        "evidence_class")
                    row["new_record_hash"] = new_record.get(
                        "record_hash")
                    if record is not None:
                        records_after = [
                            new_record if item is record
                            else item
                            for item in records_after]
                    else:
                        records_after.append(new_record)
                    record_by_hash[
                        new_record.get("record_hash")
                    ] = new_record
                executed_keys[key] = {
                    "status": row["status"],
                    "proof_level": row["proof_level"],
                    "evidence_class": row["evidence_class"],
                    "new_record_hash": row["new_record_hash"],
                    "error_kind": row["error_kind"]}
        outcomes.append(row)
    post = _board_delivery_reconcile_core({
        **parsed, "records": records_after})
    counts: dict[str, int] = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    executed = sum(1 for row in outcomes
                   if row["outcome"].startswith("executed_"))
    skipped = sum(1 for row in outcomes
                  if row["outcome"].startswith("skipped_"))
    if not outcomes:
        verdict = "execution_none"
    elif executed and not skipped and not counts.get(
            "failed_named"):
        verdict = "execution_all_attempted"
    elif executed:
        verdict = "execution_partial"
    else:
        verdict = "execution_none_attempted"
    core = {
        "schema": _BOARD_REMEDIATION_EXECUTE_SCHEMA,
        "executed_at": _iso(now),
        "plan_hash": plan_hash,
        "plan_verdict": plan["verdict"],
        "reconcile_hash_before": plan["reconcile_hash"],
        "params": {"reconcile_params":
                   plan["params"]["reconcile_params"],
                   "max_steps": max_steps},
        "summary": {
            "steps": len(outcomes), "attempts": attempts,
            "executed": executed, "skipped": skipped,
            "failed": counts.get("failed_named", 0),
            "outcome_counts": counts,
            "post_reconcile_verdict": post["verdict"],
            "post_reconcile_findings":
                len(post["findings"])},
        "outcomes": outcomes, "verdict": verdict,
        "post_reconcile_hash": _hash(post),
        "fixed_claimed": False}
    execution_hash = _hash(core)
    lines = ["# Board delivery remediation execution", "",
             f"- verdict: `{verdict}`",
             f"- executed: {executed}  skipped: {skipped}  "
             f"failed: {counts.get('failed_named', 0)}",
             f"- post_reconcile_verdict: `{post['verdict']}` "
             f"({len(post['findings'])} finding(s))",
             f"- execution_hash: `{execution_hash}`", ""]
    for row in outcomes[:50]:
        lines.append(
            f"- {row['step_id']} {row['action_kind']} "
            f"{_reconcile_escape(row['recipient'] or '-')}/"
            f"{_reconcile_escape(row['channel'] or '-')}: "
            f"{row['outcome']}")
    if len(outcomes) > 50:
        lines.append(f"- ... {len(outcomes) - 50} more "
                     "outcomes in JSON")
    lines.append("")
    lines.append("Skipped steps were not faked and keep "
                 "their records; an ack is evidence, not "
                 "the finding fixed -- re-reconcile before "
                 "claiming remediation. Merge is not "
                 "authorised.")
    return {"ok": True,
            "action": "board_delivery_remediation_execute",
            **core, "execution_hash": execution_hash,
            "records_after": records_after,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam": bool(executed),
            "summary_text": (
                f"Board delivery remediation {verdict}: "
                f"{executed} executed, {skipped} skipped "
                "named. Merge is not authorised."),
            "proof_note": "execution proof follows the "
                          "delivery ladder; fixture != live, "
                          "handed_off != delivered, ack != "
                          "fixed, fixed requires a clean "
                          "re-reconcile",
            "merge_authorized": False, "gain_claimed": False}


def board_delivery_remediation_execute_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an execution receipt, name drift.

    The caller supplies the execution receipt and the
    records_after ledger again; verify recomputes the
    receipt hash and the post-execution reconcile at the
    recorded time/params. Executes and sends nothing.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input", "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("execution")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_REMEDIATION_EXECUTE_SCHEMA:
        return _err(
            "bad_input",
            f"execution must be a "
            f"{_BOARD_REMEDIATION_EXECUTE_SCHEMA} object from "
            "board_delivery_remediation_execute")
    core_fields = ("schema", "executed_at", "plan_hash",
                   "plan_verdict", "reconcile_hash_before",
                   "params", "summary", "outcomes",
                   "verdict", "post_reconcile_hash",
                   "fixed_claimed")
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
            or row.get("outcome") not in
            _BOARD_EXECUTE_OUTCOMES for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    recorded = supplied.get("params") or {}
    reconcile_params = recorded.get("reconcile_params") or {}
    if not isinstance(recorded, dict) \
            or not isinstance(reconcile_params, dict) \
            or _parse_iso(supplied.get("executed_at")) is None:
        return _err("bad_input",
                    "execution params/executed_at malformed")
    replay_spec = {
        "records": coerced.get("records_after")
        or coerced.get("records"),
        "envelopes": coerced.get("envelopes"),
        "envelope": coerced.get("envelope"),
        "expected": reconcile_params.get("expected") or [],
        "stale_after_seconds": reconcile_params.get(
            "stale_after_seconds", 3600),
        "now": supplied["executed_at"]}
    parsed, problem = _reconcile_inputs(replay_spec, clock)
    if problem:
        return _err("bad_input", problem)
    assert parsed is not None
    current = _board_delivery_reconcile_core(parsed)
    current_hash = _hash(current)
    if current_hash != supplied.get("post_reconcile_hash"):
        mismatches.append("reconcile_changed_since_execution")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_verify",
            "verified": not mismatches,
            "mismatches": mismatches,
            "execution_hash": supplied.get("execution_hash"),
            "verdict": supplied.get("verdict"),
            "post_reconcile_hash":
                supplied.get("post_reconcile_hash"),
            "current_reconcile_hash": current_hash,
            "current_reconcile_verdict": current["verdict"],
            "current_reconcile_findings":
                len(current["findings"]),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": ("Remediation execution verifies "
                        "against the supplied records"
                        if not mismatches else
                        "Remediation execution does NOT "
                        "verify: " + ",".join(mismatches))
            + ". Merge is not authorised.",
            "merge_authorized": False, "gain_claimed": False}


# --- Board remediation execute audit/watch: read-only successor.
# Audit re-derives everything an execution receipt claims:
# the unkeyed hash chain (consistency, never authenticity),
# outcome vocabulary and summary recount, verdict, the
# post-execution re-reconcile from records_after at the
# recorded time/params, and -- when authorization evidence
# is supplied again -- strict-boolean authorization, the
# grant bound to each executed envelope and the sender/
# recipient/channel allowlists. Fixture presented as live,
# ack presented as fixed and merge_authorized presented as
# true are critical findings in a closed vocabulary. Watch
# diffs a caller-owned previous audit receipt (hash-
# verified; secret-shaped refused without echo) against
# the audit re-derived now. Verify re-derives an audit
# receipt and names drift. None of the three executes,
# sends, authorizes or mutates anything; cleared findings
# are named, never claimed fixed.

_BOARD_EXECUTE_AUDIT_SCHEMA = \
    "experiment-board-delivery-remediation-execute-audit/1"
_BOARD_EXECUTE_WATCH_SCHEMA = \
    "experiment-board-delivery-remediation-execute-watch/1"
_BOARD_EXECUTE_AUDIT_SEVERITIES = ("critical", "warning",
                                   "info")
_BOARD_EXECUTE_AUDIT_FINDING_SEVERITY = {
    "execution_hash_mismatch": "critical",
    "hash_chain_malformed": "critical",
    "ack_claimed_fixed": "critical",
    "merge_authorized_claimed": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "fixture_as_live": "critical",
    "executed_without_strict_authorization": "critical",
    "executed_without_bound_grant": "critical",
    "executed_outside_allowlist": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "post_reconcile_drift": "warning",
    "executed_record_missing": "warning",
    "skipped_record_missing": "warning",
    "duplicate_step_id": "warning",
    "authorization_evidence_not_supplied": "warning",
    "post_reconcile_findings_remaining": "warning",
    "ack_evidence_not_fixed": "info",
    "skipped_steps_named": "info",
}
_BOARD_EXECUTE_WATCH_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "executed_increased",
    "executed_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_EXECUTE_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "execution_hash",
    "execution_verdict", "params", "summary", "findings",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_execute_audit_core(spec, clock):
    """(core, error) -- pure re-derivation, sends nothing."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return None, _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return None, _err("bad_input",
                          "transport must be an object")
    spec = coerced
    secret = _secret_value_scan(spec)
    if secret:
        return None, _err("bad_input", secret)
    supplied = spec.get("execution")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_REMEDIATION_EXECUTE_SCHEMA:
        return None, _err(
            "bad_input",
            f"execution must be a "
            f"{_BOARD_REMEDIATION_EXECUTE_SCHEMA} object from "
            "board_delivery_remediation_execute")
    findings = []

    def add(kind, detail, step_id=None, recipient=None,
            channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_EXECUTE_AUDIT_FINDING_SEVERITY[kind],
            "step_id": step_id if isinstance(step_id, str)
            else None,
            "recipient": recipient if isinstance(
                recipient, str) else None,
            "channel": channel if isinstance(channel, str)
            else None,
            "detail": detail})

    core_fields = ("schema", "executed_at", "plan_hash",
                   "plan_verdict", "reconcile_hash_before",
                   "params", "summary", "outcomes",
                   "verdict", "post_reconcile_hash",
                   "fixed_claimed")
    supplied_core = {field: supplied.get(field)
                     for field in core_fields}
    try:
        hash_ok = supplied.get("execution_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        add("execution_hash_mismatch",
            "execution receipt does not recompute to its "
            "execution_hash; unkeyed-hash consistency "
            "fails and its outcomes are not trusted")
    for field in ("plan_hash", "reconcile_hash_before",
                  "post_reconcile_hash", "execution_hash"):
        value = supplied.get(field)
        if not (isinstance(value, str)
                and _HASH.match(value)):
            add("hash_chain_malformed",
                f"{field} is not a 64-hex hash; the "
                "plan/reconcile/execution chain cannot "
                "be re-derived")
    if supplied.get("fixed_claimed") is not False:
        add("ack_claimed_fixed",
            "execution receipt claims fixed; an ack is "
            "evidence, never the finding fixed")
    if supplied.get("merge_authorized") is True:
        add("merge_authorized_claimed",
            "execution receipt claims merge_authorized; "
            "execution never authorizes a merge")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_OUTCOMES for row in outcomes):
        add("outcome_vocabulary_mismatch",
            "execution outcomes leave the closed "
            "vocabulary; named, not interpreted")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    rows = [row for row in outcomes
            if isinstance(row, dict)]
    counts = {}
    for row in rows:
        counts[row.get("outcome")] = \
            counts.get(row.get("outcome"), 0) + 1
    executed_rows = [row for row in rows if str(
        row.get("outcome") or "").startswith("executed_")]
    skipped_rows = [row for row in rows if str(
        row.get("outcome") or "").startswith("skipped_")]
    failed = counts.get("failed_named", 0)
    if not rows:
        derived_verdict = "execution_none"
    elif executed_rows and not skipped_rows and not failed:
        derived_verdict = "execution_all_attempted"
    elif executed_rows:
        derived_verdict = "execution_partial"
    else:
        derived_verdict = "execution_none_attempted"
    if supplied.get("verdict") != derived_verdict:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not re-derive from its outcomes "
            f"({derived_verdict})")
    summary = supplied.get("summary")
    if not isinstance(summary, dict):
        summary = {}
    recount = {
        "steps": len(rows),
        "attempts": len(executed_rows) + failed,
        "executed": len(executed_rows),
        "skipped": len(skipped_rows),
        "failed": failed,
        "outcome_counts": counts}
    for field, value in recount.items():
        if summary.get(field) != value:
            add("summary_recount_mismatch",
                f"summary.{field} does not recount from "
                "the outcome rows")
    seen_steps = set()
    for row in rows:
        step_id = row.get("step_id")
        if step_id in seen_steps:
            add("duplicate_step_id",
                "step_id repeats in the outcome rows",
                step_id, row.get("recipient"),
                row.get("channel"))
        seen_steps.add(step_id)
        status = str(row.get("status") or "")
        proof = row.get("proof_level")
        if row.get("outcome") in (
                "executed_ack_verified_applied",
                "executed_ack_verified_received") and (
                row.get("evidence_class") == "fixture"
                or status.startswith("fixture_")
                or proof == "encoded"):
            add("fixture_as_live",
                "ack-verified outcome rests on fixture "
                "evidence; fixture is never live",
                step_id, row.get("recipient"),
                row.get("channel"))
        if status.startswith("fixture_") and proof in (
                "applied", "received", "handed_off"):
            add("fixture_as_live",
                "fixture status carries a live proof "
                "level; fixture is never live",
                step_id, row.get("recipient"),
                row.get("channel"))
    if any(row.get("outcome") in (
            "executed_ack_verified_applied",
            "executed_ack_verified_received")
            for row in rows):
        add("ack_evidence_not_fixed",
            "ack evidence was recorded during execution; "
            "fixed requires the post-execution "
            "re-reconcile to clear, not the ack alone")
    if skipped_rows:
        add("skipped_steps_named",
            f"{len(skipped_rows)} step(s) were skipped "
            "named and not faked; audit executes none "
            "of them")
    # Authorization evidence re-derived, never assumed:
    # without it, executed steps are named unverifiable.
    evidence = spec.get("grant_evidence")
    if not isinstance(evidence, dict):
        evidence = {field: spec.get(field) for field in (
            "authorized", "grants", "grant",
            "allowed_senders", "allowed_recipients",
            "allowed_channels")
            if spec.get(field) is not None}
    envelopes = spec.get("envelopes")
    if envelopes is None and isinstance(
            spec.get("envelope"), dict):
        envelopes = [spec["envelope"]]
    if not isinstance(envelopes, list):
        envelopes = []
    envelope_by_hash = {
        env.get("envelope_hash"): env for env in envelopes
        if isinstance(env, dict)}
    if executed_rows and not evidence:
        add("authorization_evidence_not_supplied",
            "executed steps present but no authorization "
            "evidence supplied again; strict "
            "authorization, grants and allowlists "
            "cannot be re-derived and are not assumed")
    elif executed_rows:
        if evidence.get("authorized") is not True:
            add("executed_without_strict_authorization",
                "executed steps present but supplied "
                "authorization is not strict-boolean "
                "true; plain words/HTTP can never "
                "authorize a send")
        for row in executed_rows:
            grant = _board_grant_for(
                evidence, row.get("envelope_hash"))
            if grant is None:
                add("executed_without_bound_grant",
                    "no grant bound to the executed "
                    "envelope_hash in the supplied "
                    "evidence", row.get("step_id"),
                    row.get("recipient"),
                    row.get("channel"))
            else:
                grant_recipient = _identity(
                    grant.get("recipient"))
                if grant_recipient and str(
                        row.get("recipient") or "").lower(
                        ) != grant_recipient["name"].lower():
                    add("executed_outside_allowlist",
                        "executed recipient differs from "
                        "the grant recipient",
                        row.get("step_id"),
                        row.get("recipient"),
                        row.get("channel"))
                grant_channels = grant.get("channels")
                if isinstance(grant_channels, list) and \
                        row.get("channel") not in \
                        grant_channels:
                    add("executed_outside_allowlist",
                        "executed channel is outside the "
                        "grant channels",
                        row.get("step_id"),
                        row.get("recipient"),
                        row.get("channel"))
            for field, value in (
                    ("allowed_recipients",
                     row.get("recipient")),
                    ("allowed_channels",
                     row.get("channel"))):
                allowed = evidence.get(field)
                if isinstance(allowed, list) and value \
                        not in allowed:
                    add("executed_outside_allowlist",
                        f"executed {field[8:-1]} is not "
                        f"on the supplied {field} "
                        "allowlist", row.get("step_id"),
                        row.get("recipient"),
                        row.get("channel"))
            allowed_senders = evidence.get(
                "allowed_senders")
            envelope = envelope_by_hash.get(
                row.get("envelope_hash"))
            if isinstance(allowed_senders, list) \
                    and envelope is not None:
                sender = _identity(envelope.get("sender"))
                if sender and sender["name"] not in \
                        allowed_senders:
                    add("executed_outside_allowlist",
                        "envelope sender is not on the "
                        "supplied allowed_senders "
                        "allowlist", row.get("step_id"),
                        row.get("recipient"),
                        row.get("channel"))
    # Post-execution re-reconcile re-derived from the
    # records supplied again at the recorded time/params.
    recorded = supplied.get("params") or {}
    reconcile_params = recorded.get("reconcile_params") \
        if isinstance(recorded, dict) else None
    if not isinstance(reconcile_params, dict) \
            or _parse_iso(supplied.get("executed_at")) \
            is None:
        return None, _err(
            "bad_input",
            "execution params/executed_at malformed")
    replay_spec = {
        "records": spec.get("records_after")
        if spec.get("records_after") is not None
        else spec.get("records"),
        "envelopes": spec.get("envelopes"),
        "envelope": spec.get("envelope"),
        "expected": reconcile_params.get("expected") or [],
        "stale_after_seconds": reconcile_params.get(
            "stale_after_seconds", 3600),
        "now": supplied["executed_at"]}
    parsed, problem = _reconcile_inputs(replay_spec, clock)
    if problem:
        return None, _err("bad_input", problem)
    current = _board_delivery_reconcile_core(parsed)
    current_hash = _hash(current)
    if current_hash != supplied.get("post_reconcile_hash"):
        add("post_reconcile_drift",
            "records supplied again no longer re-derive "
            "the post-execution reconcile hash; state "
            "changed since execution or the receipt "
            "does not match its ledger")
    if summary.get("post_reconcile_verdict") != \
            current["verdict"] or summary.get(
            "post_reconcile_findings") != \
            len(current["findings"]):
        add("summary_recount_mismatch",
            "summary post_reconcile verdict/findings do "
            "not recount from the re-derived reconcile")
    if current["findings"]:
        add("post_reconcile_findings_remaining",
            f"{len(current['findings'])} reconcile "
            "finding(s) remain after execution; ack is "
            "not fixed while findings remain")
    record_hashes = {
        record.get("record_hash")
        for record in parsed["records"]}
    for row in executed_rows:
        if row.get("new_record_hash") not in record_hashes:
            add("executed_record_missing",
                "executed step's new_record_hash is "
                "absent from records_after supplied "
                "again", row.get("step_id"),
                row.get("recipient"), row.get("channel"))
    for row in skipped_rows:
        if row.get("record_hash") and row.get(
                "record_hash") not in record_hashes:
            add("skipped_record_missing",
                "skipped step's original record is "
                "absent from records_after; a skip must "
                "keep its record intact",
                row.get("step_id"), row.get("recipient"),
                row.get("channel"))
    findings.sort(key=lambda f: (
        _BOARD_EXECUTE_AUDIT_SEVERITIES.index(
            f["severity"]),
        f["kind"], str(f["step_id"] or ""), f["detail"]))
    severity_counts = {sev: 0 for sev in
                       _BOARD_EXECUTE_AUDIT_SEVERITIES}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    if severity_counts["critical"]:
        verdict = "execute_audit_alert"
    elif severity_counts["warning"]:
        verdict = "execute_audit_warning"
    else:
        verdict = "execute_audit_ok"
    now = _delivery_now(clock, spec)
    core = {
        "schema": _BOARD_EXECUTE_AUDIT_SCHEMA,
        "audited_at": _iso(now) if now else None,
        "execution_hash": supplied.get("execution_hash"),
        "execution_verdict": supplied.get("verdict"),
        "params": {
            "executed_at": supplied.get("executed_at"),
            "reconcile_params": reconcile_params,
            "evidence_supplied":
                bool(evidence)},
        "summary": {
            "steps": len(rows),
            "executed": len(executed_rows),
            "skipped": len(skipped_rows),
            "failed": failed,
            "severity_counts": severity_counts,
            "finding_kinds": sorted(
                {f["kind"] for f in findings}),
            "post_reconcile_verdict": current["verdict"],
            "post_reconcile_findings":
                len(current["findings"]),
            "current_reconcile_hash": current_hash},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    return core, None


def board_delivery_remediation_execute_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an execution receipt, send nothing.

    Re-derives the hash chain, recount, authorization
    evidence and post-execution reconcile; fixture-as-
    live, ack-as-fixed and merge-authorized are critical.
    """
    core, error = _board_execute_audit_core(spec, clock)
    if error:
        return error
    audit_hash = _hash(core)
    lines = ["# Board remediation execution audit", "",
             f"- verdict: `{core['verdict']}`",
             f"- executed: {core['summary']['executed']}  "
             f"skipped: {core['summary']['skipped']}  "
             f"findings: {len(core['findings'])}",
             f"- execute_audit_hash: `{audit_hash}`", ""]
    for finding in core["findings"][:50]:
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{_reconcile_escape(finding['step_id'] or '-')}"
            f": {_reconcile_escape(finding['detail'])}")
    if len(core["findings"]) > 50:
        lines.append(f"- ... {len(core['findings']) - 50} "
                     "more findings in JSON")
    lines.append("")
    lines.append("Audit is a pure read: it executes, "
                 "sends, authorizes and mutates nothing; "
                 "unkeyed-hash consistency is not "
                 "authenticity, fixture != live, ack != "
                 "fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_audit",
            **core, "execute_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": list(
                _BOARD_EXECUTE_AUDIT_SEVERITIES),
            "finding_kinds_vocabulary": list(
                _BOARD_EXECUTE_AUDIT_FINDING_SEVERITY),
            "external_send_performed": False,
            "summary_text": (
                f"Board remediation execution audit "
                f"{core['verdict']}: "
                f"{len(core['findings'])} finding(s). "
                "Merge is not authorised."),
            "proof_note": "audit re-derives hash chain, "
                          "recount, authorization evidence "
                          "and post-execution reconcile; "
                          "it upgrades no proof and fixed "
                          "is never claimed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff a previous audit vs audit now."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input", "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("previous")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_EXECUTE_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            f"previous must be a "
            f"{_BOARD_EXECUTE_AUDIT_SCHEMA} object from "
            "board_delivery_remediation_execute_audit")
    previous_core = {field: previous.get(field) for field
                     in _BOARD_EXECUTE_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get("execute_audit_hash") == \
            _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous execute audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, error = _board_execute_audit_core(
        coerced, clock)
    if error:
        return error
    current_hash = _hash(current)

    def finding_keys(rows):
        return {(row.get("kind"), row.get("step_id"),
                 row.get("recipient"), row.get("channel"))
                for row in rows or []
                if isinstance(row, dict)}

    before_keys = finding_keys(previous.get("findings"))
    after_keys = finding_keys(current["findings"])
    events = []
    for kind, step_id, recipient, channel in sorted(
            after_keys - before_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_appeared", "kind": kind,
            "step_id": step_id, "recipient": recipient,
            "channel": channel,
            "detail": "finding present now, absent in "
                      "the previous audit"})
    for kind, step_id, recipient, channel in sorted(
            before_keys - after_keys,
            key=lambda item: tuple(str(x or "")
                                   for x in item)):
        events.append({
            "event": "finding_cleared_named", "kind": kind,
            "step_id": step_id, "recipient": recipient,
            "channel": channel,
            "detail": "finding absent now; cleared is "
                      "named, never claimed fixed by "
                      "watch"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({
            "event": "verdict_changed", "kind": None,
            "step_id": None, "recipient": None,
            "channel": None,
            "detail": f"{previous.get('verdict')} -> "
                      f"{current['verdict']}"})
    for field, up, down in (
            ("executed", "executed_increased",
             "executed_decreased_named"),):
        before_n = prev_summary.get(field) or 0
        after_n = summary.get(field) or 0
        if after_n > before_n:
            events.append({
                "event": up, "kind": None, "step_id": None,
                "recipient": None, "channel": None,
                "detail": f"{field} {before_n} -> "
                          f"{after_n}"})
        elif after_n < before_n:
            events.append({
                "event": down, "kind": None,
                "step_id": None, "recipient": None,
                "channel": None,
                "detail": f"{field} {before_n} -> "
                          f"{after_n}; decrease named, "
                          "not a fixed claim"})
    before_findings = len(previous.get("findings") or [])
    after_findings = len(current["findings"])
    if after_findings > before_findings:
        events.append({
            "event": "findings_increased", "kind": None,
            "step_id": None, "recipient": None,
            "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}"})
    elif after_findings < before_findings:
        events.append({
            "event": "findings_decreased_named",
            "kind": None, "step_id": None,
            "recipient": None, "channel": None,
            "detail": f"findings {before_findings} -> "
                      f"{after_findings}; decrease named, "
                      "not a fixed claim"})
    before_critical = (prev_summary.get(
        "severity_counts") or {}).get("critical") or 0
    after_critical = summary["severity_counts"]["critical"]
    if after_critical and not before_critical:
        events.append({
            "event": "critical_findings_appeared",
            "kind": None, "step_id": None,
            "recipient": None, "channel": None,
            "detail": f"critical findings 0 -> "
                      f"{after_critical}"})
    elif before_critical and not after_critical:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "step_id": None,
            "recipient": None, "channel": None,
            "detail": f"critical findings "
                      f"{before_critical} -> 0; cleared "
                      "named, not fixed"})
    if current["verdict"] == "execute_audit_alert" or any(
            e["event"] in ("finding_appeared",
                           "critical_findings_appeared")
            for e in events):
        verdict = "execute_watch_alert"
    elif current["verdict"] == \
            "execute_audit_warning" or events:
        verdict = "execute_watch_warning"
    else:
        verdict = "execute_watch_ok"
    now = _delivery_now(clock, coerced)
    core = {
        "schema": _BOARD_EXECUTE_WATCH_SCHEMA,
        "watched_at": _iso(now) if now else None,
        "previous_audited_at": previous.get("audited_at"),
        "previous_execute_audit_hash":
            previous.get("execute_audit_hash"),
        "current_execute_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in _BOARD_EXECUTE_WATCH_EVENTS
                if any(e["event"] == name
                       for e in events)},
            "executed": summary["executed"],
            "findings": after_findings},
        "events": events, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execution watch", "",
             f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- execute_watch_hash: `{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(
            f"- {event['event']} {event['kind'] or '-'}: "
            f"{_reconcile_escape(event['detail'])}")
    if len(events) > 50:
        lines.append(f"- ... {len(events) - 50} more "
                     "events in JSON")
    lines.append("")
    lines.append("Watch is a pure read over a caller-owned "
                 "previous audit receipt: it executes, "
                 "sends and mutates nothing; a cleared "
                 "finding is named, never claimed fixed. "
                 "Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_watch",
            **core, "execute_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "execute_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_EXECUTE_WATCH_EVENTS),
            "external_send_performed": False,
            "proof_note": "watch diffs hash-verified audit "
                          "receipts re-derived now; "
                          "fixture != live, ack != fixed, "
                          "cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_audit_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit receipt, name drift."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input", "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            f"audit must be a {_BOARD_EXECUTE_AUDIT_SCHEMA} "
            "object from "
            "board_delivery_remediation_execute_audit")
    supplied_core = {field: supplied.get(field) for field
                     in _BOARD_EXECUTE_AUDIT_CORE_FIELDS}
    mismatches = []
    try:
        hash_ok = supplied.get("execute_audit_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("execute_audit_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    findings = supplied.get("findings")
    if not isinstance(findings, list) or any(
            not isinstance(row, dict)
            or row.get("kind") not in
            _BOARD_EXECUTE_AUDIT_FINDING_SEVERITY
            or row.get("severity") !=
            _BOARD_EXECUTE_AUDIT_FINDING_SEVERITY.get(
                row.get("kind")) for row in findings):
        mismatches.append("finding_vocabulary_mismatch")
    current, error = _board_execute_audit_core(
        coerced, clock)
    if error:
        return error
    # audited_at is wall-clock of the original audit; the
    # re-derivation compares every other core field.
    for field in _BOARD_EXECUTE_AUDIT_CORE_FIELDS:
        if field == "audited_at":
            continue
        if supplied.get(field) != current.get(field):
            mismatches.append(f"{field}_drift")
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_audit_verify",
            "verified": not mismatches,
            "mismatches": mismatches,
            "execute_audit_hash":
                supplied.get("execute_audit_hash"),
            "current_execute_audit_hash": _hash(current),
            "verdict": supplied.get("verdict"),
            "current_verdict": current["verdict"],
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": ("Execute audit verifies against "
                        "the supplied execution and records"
                        if not mismatches else
                        "Execute audit does NOT verify: "
                        + ",".join(mismatches))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}


# --- Board remediation execute watch delivery: delivery seam
# successor to audit/watch. The watch re-derived now (from
# the hash-verified previous audit and the execution
# supplied again; a supplied watch is never trusted) is
# handed as a summary payload -- hashes, verdicts, closed-
# vocabulary events and counts, never raw records -- to
# allowlisted recipient/channel targets only through a
# sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can
# never authorize or send: HTTP names sender_not_injected
# per target and fakes nothing. Dedupe and per-target
# cooldown are computed from caller-owned prior delivery
# receipts supplied again and hash-verified (this organ is
# stateless; it saves nothing), bounded retry records
# computed backoff (slept only via an injected sleeper),
# exhausted targets dead-letter named with a replay plan,
# and every outcome is hash-chained. Fixture evidence
# stays fixture, handed_off is not delivered, ack !=
# fixed, cleared != fixed, merge_authorized and
# fixed_claimed are always false. Verify is a pure read
# re-deriving the watch, payload and outcome chain.

_BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch",
        "watch_hash": watch["execute_watch_hash"],
        "previous_execute_audit_hash":
            watch["previous_execute_audit_hash"],
        "current_execute_audit_hash":
            watch["current_execute_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("watch_hash",
                       "previous_execute_audit_hash",
                       "current_execute_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit and execution "
                        "supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "watch_hash":
                         watch["execute_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "watch_delivery_complete"
    elif settled:
        verdict = "watch_delivery_partial"
    else:
        verdict = "watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "watch_hash": watch["execute_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Watch delivery hands the re-derived watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery",
            **core,
            "watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "watch delivery re-derives the watch from "
                "the hash-verified previous audit and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive a watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "watch_hash",
                "previous_execute_audit_hash",
                "current_execute_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_watch_hash = None
    if coerced.get("previous") is not None:
        watch = board_delivery_remediation_execute_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_watch_hash = watch["execute_watch_hash"]
        if supplied.get("watch_hash") != \
                current_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "watch_hash",
                    "previous_execute_audit_hash",
                    "current_execute_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "watch_delivery_hash":
                supplied.get("watch_delivery_hash"),
            "current_watch_hash": current_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}


# --- Board remediation execute watch delivery audit/watch:
# pure-read successor over watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome chain,
# recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims
# and raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named
# never upgraded. Watch diffs a caller-owned previous
# delivery-audit receipt (hash-verified; secret-shaped
# refused without echo) against the audit re-derived now
# from the watch delivery receipt supplied again. Neither
# sends, mutates or saves; cleared is named never fixed,
# ack != fixed, fixture != live, handed_off != delivered,
# merge_authorized/fixed_claimed always false. Unkeyed
# sha256 is consistency, not authenticity.

_BOARD_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit/1")
_BOARD_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch/1")
_BOARD_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_verify(
        spec, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "watch_delivery_complete"
    elif settled:
        expected = "watch_delivery_partial"
    else:
        expected = "watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "watch_delivery_hash":
            supplied.get("watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit a watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute watch delivery "
             "audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit",
            **core,
            "watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "watch_delivery_audit_warning" or events:
        verdict = "watch_delivery_audit_watch_warning"
    else:
        verdict = "watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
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
                _BOARD_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute watch delivery "
             "audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch",
            **core,
            "watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


# --- Board remediation execute audit audit watch delivery: delivery seam
# successor to audit/watch. The watch re-derived now (from
# the hash-verified previous audit and the execution
# supplied again; a supplied watch is never trusted) is
# handed as a summary payload -- hashes, verdicts, closed-
# vocabulary events and counts, never raw records -- to
# allowlisted recipient/channel targets only through a
# sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can
# never authorize or send: HTTP names sender_not_injected
# per target and fakes nothing. Dedupe and per-target
# cooldown are computed from caller-owned prior delivery
# receipts supplied again and hash-verified (this organ is
# stateless; it saves nothing), bounded retry records
# computed backoff (slept only via an injected sleeper),
# exhausted targets dead-letter named with a replay plan,
# and every outcome is hash-chained. Fixture evidence
# stays fixture, handed_off is not delivered, ack !=
# fixed, cleared != fixed, merge_authorized and
# fixed_claimed are always false. Verify is a pure read
# re-deriving the watch, payload and outcome chain.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch",
        "audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
        "previous_watch_delivery_audit_hash":
            watch["previous_watch_delivery_audit_hash"],
        "current_watch_delivery_audit_hash":
            watch["current_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_hash",
                       "previous_watch_delivery_audit_hash",
                       "current_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous delivery-audit receipt and "
                        "supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_hash":
                         watch["watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_hash": watch["watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit watch delivery hands the re-derived watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit watch delivery re-derives the audit watch from "
                "the hash-verified previous delivery-"
                "audit receipt and watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive a audit watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_hash",
                "previous_watch_delivery_audit_hash",
                "current_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_hash = None
    if coerced.get("previous") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_hash = watch["watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_hash") != \
                current_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_hash",
                    "previous_watch_delivery_audit_hash",
                    "current_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_hash"),
            "current_audit_watch_hash": current_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}


# --- Board remediation execute audit watch delivery audit/watch:
# pure-read successor over audit audit watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome chain,
# recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims
# and raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named
# never upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit receipt (hash-verified; secret-shaped
# refused without echo) against the audit re-derived now
# from the audit watch delivery receipt supplied again. Neither
# sends, mutates or saves; cleared is named never fixed,
# ack != fixed, fixture != live, handed_off != delivered,
# merge_authorized/fixed_claimed always false. Unkeyed
# sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify(
        spec, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit a audit watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery "
             "audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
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
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery "
             "audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery: delivery seam
# successor to audit/watch. The watch re-derived now (from
# the hash-verified previous audit-watch-delivery-
# audit and the audit watch delivery receipt supplied again; a supplied watch is never trusted) is
# handed as a summary payload -- hashes, verdicts, closed-
# vocabulary events and counts, never raw records -- to
# allowlisted recipient/channel targets only through a
# sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can
# never authorize or send: HTTP names sender_not_injected
# per target and fakes nothing. Dedupe and per-target
# cooldown are computed from caller-owned prior delivery
# receipts supplied again and hash-verified (this organ is
# stateless; it saves nothing), bounded retry records
# computed backoff (slept only via an injected sleeper),
# exhausted targets dead-letter named with a replay plan,
# and every outcome is hash-chained. Fixture evidence
# stays fixture, handed_off is not delivered, ack !=
# fixed, cleared != fixed, merge_authorized and
# fixed_claimed are always false. Verify is a pure read
# re-deriving the watch, payload and outcome chain.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit "
                        "receipt and audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery "
             "audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit/watch:
# pure-read successor over audit-watch-delivery audit-watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome chain,
# recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims
# and raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named
# never upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit receipt (hash-verified; secret-shaped
# refused without echo) against the audit re-derived now
# from the audit-watch-delivery audit-watch delivery receipt supplied again. Neither
# sends, mutates or saves; cleared is named never fixed,
# ack != fixed, fixture != live, handed_off != delivered,
# merge_authorized/fixed_claimed always false. Unkeyed
# sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery "
             "audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery "
             "audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery
# audit watch delivery: delivery seam successor to audit/watch. The audit
# watch re-derived now (from the hash-verified previous
# audit-watch-delivery-audit-watch-delivery-audit receipt and the
# audit-watch-delivery audit-watch delivery receipt supplied again;
# a supplied audit watch is never trusted) is handed as a summary
# payload -- hashes, verdicts, closed-vocabulary events and counts,
# never raw records -- to allowlisted recipient/channel targets only
# through a sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can never
# authorize or send: HTTP names sender_not_injected per target and
# fakes nothing. Dedupe/cooldown from hash-verified prior receipts,
# bounded retry, dead-letter named with replay plan, outcomes
# hash-chained. Fixture stays fixture, handed_off is not delivered,
# ack != fixed, cleared != fixed, merge_authorized/fixed_claimed
# always false. Verify is a pure read.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery-audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery-audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery-audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit-watch-delivery-audit "
                        "receipt and audit watch delivery audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery-audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery
# audit watch delivery audit/watch: pure-read successor over
# audit-watch-delivery audit-watch-delivery audit-watch delivery
# receipts. Audit re-derives the supplied receipt (hash, outcome
# chain, recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims and
# raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named never
# upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
# audit receipt (hash-verified; secret-shaped refused without
# echo) against the audit re-derived now from the
# audit-watch-delivery audit-watch-delivery audit-watch delivery
# receipt supplied again. Neither sends, mutates or saves;
# cleared is named never fixed, ack != fixed, fixture != live,
# handed_off != delivered, merge_authorized/fixed_claimed
# always false. Unkeyed sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery
# audit watch delivery: delivery seam successor to audit/watch. The audit
# watch re-derived now (from the hash-verified previous
# audit-watch-delivery-audit-watch-delivery-audit receipt and the
# audit-watch-delivery audit-watch delivery receipt supplied again;
# a supplied audit watch is never trusted) is handed as a summary
# payload -- hashes, verdicts, closed-vocabulary events and counts,
# never raw records -- to allowlisted recipient/channel targets only
# through a sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can never
# authorize or send: HTTP names sender_not_injected per target and
# fakes nothing. Dedupe/cooldown from hash-verified prior receipts,
# bounded retry, dead-letter named with replay plan, outcomes
# hash-chained. Fixture stays fixture, handed_off is not delivered,
# ack != fixed, cleared != fixed, merge_authorized/fixed_claimed
# always false. Verify is a pure read.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit "
                        "receipt and audit watch delivery audit watch delivery audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery audit watch delivery audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit/watch: pure-read
# successor over audit-watch-delivery audit-watch-delivery
# audit-watch-delivery audit-watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome
# chain, recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims and
# raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named never
# upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
# audit-watch-delivery-audit receipt (hash-verified; secret-
# shaped refused without echo) against the audit re-derived
# now from the audit-watch-delivery audit-watch-delivery
# audit-watch-delivery audit-watch delivery receipt supplied
# again. Neither sends, mutates or saves;
# cleared is named never fixed, ack != fixed, fixture != live,
# handed_off != delivered, merge_authorized/fixed_claimed
# always false. Unkeyed sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery
# audit watch delivery: delivery seam successor to audit/watch. The audit
# watch re-derived now (from the hash-verified previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-
# delivery-audit receipt and the
# audit-watch-delivery audit-watch-delivery audit-watch
# delivery receipt supplied again;
# a supplied audit watch is never trusted) is handed as a summary
# payload -- hashes, verdicts, closed-vocabulary events and counts,
# never raw records -- to allowlisted recipient/channel targets only
# through a sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can never
# authorize or send: HTTP names sender_not_injected per target and
# fakes nothing. Dedupe/cooldown from hash-verified prior receipts,
# bounded retry, dead-letter named with replay plan, outcomes
# hash-chained. Fixture stays fixture, handed_off is not delivered,
# ack != fixed, cleared != fixed, merge_authorized/fixed_claimed
# always false. Verify is a pure read.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit "
                        "receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit watch delivery audit/watch: pure-read
# successor over audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome
# chain, recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims and
# raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named never
# upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
# audit-watch-delivery-audit-watch-delivery-audit receipt (hash-verified; secret-
# shaped refused without echo) against the audit re-derived
# now from the audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied
# again. Neither sends, mutates or saves;
# cleared is named never fixed, ack != fixed, fixture != live,
# handed_off != delivered, merge_authorized/fixed_claimed
# always false. Unkeyed sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery: delivery seam successor to audit/watch. The audit
# watch re-derived now (from the hash-verified previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
# delivery-audit receipt and the
# audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery audit-watch
# delivery receipt supplied again;
# a supplied audit watch is never trusted) is handed as a summary
# payload -- hashes, verdicts, closed-vocabulary events and counts,
# never raw records -- to allowlisted recipient/channel targets only
# through a sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can never
# authorize or send: HTTP names sender_not_injected per target and
# fakes nothing. Dedupe/cooldown from hash-verified prior receipts,
# bounded retry, dead-letter named with replay plan, outcomes
# hash-chained. Fixture stays fixture, handed_off is not delivered,
# ack != fixed, cleared != fixed, merge_authorized/fixed_claimed
# always false. Verify is a pure read.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit "
                        "receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch: pure-read
# successor over audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome
# chain, recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims and
# raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named never
# upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt (hash-verified; secret-
# shaped refused without echo) against the audit re-derived
# now from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied
# again. Neither sends, mutates or saves;
# cleared is named never fixed, ack != fixed, fixture != live,
# handed_off != delivered, merge_authorized/fixed_claimed
# always false. Unkeyed sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit watch delivery: delivery seam successor to audit/watch. The audit
# watch re-derived now (from the hash-verified previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
# delivery-audit receipt and the
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch
# delivery receipt supplied again;
# a supplied audit watch is never trusted) is handed as a summary
# payload -- hashes, verdicts, closed-vocabulary events and counts,
# never raw records -- to allowlisted recipient/channel targets only
# through a sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can never
# authorize or send: HTTP names sender_not_injected per target and
# fakes nothing. Dedupe/cooldown from hash-verified prior receipts,
# bounded retry, dead-letter named with replay plan, outcomes
# hash-chained. Fixture stays fixture, handed_off is not delivered,
# ack != fixed, cleared != fixed, merge_authorized/fixed_claimed
# always false. Verify is a pure read.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit "
                        "receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch: pure-read
# successor over audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome
# chain, recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims and
# raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named never
# upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt (hash-verified; secret-
# shaped refused without echo) against the audit re-derived
# now from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied
# again. Neither sends, mutates or saves;
# cleared is named never fixed, ack != fixed, fixture != live,
# handed_off != delivered, merge_authorized/fixed_claimed
# always false. Unkeyed sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit watch delivery audit watch delivery: delivery seam successor to audit/watch. The audit
# watch re-derived now (from the hash-verified previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-
# delivery-audit receipt and the
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch
# delivery receipt supplied again;
# a supplied audit watch is never trusted) is handed as a summary
# payload -- hashes, verdicts, closed-vocabulary events and counts,
# never raw records -- to allowlisted recipient/channel targets only
# through a sender callable injected in code under strict-boolean
# authorization. Plain words and HTTP have no seam and can never
# authorize or send: HTTP names sender_not_injected per target and
# fakes nothing. Dedupe/cooldown from hash-verified prior receipts,
# bounded retry, dead-letter named with replay plan, outcomes
# hash-chained. Fixture stays fixture, handed_off is not delivered,
# ack != fixed, cleared != fixed, merge_authorized/fixed_claimed
# always false. Verify is a pure read.

_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery/1")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES = (
    "handed_off_live", "handed_off_fixture",
    "duplicate_suppressed", "cooldown_suppressed",
    "sender_not_injected", "dead_lettered")
_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS = (
    "schema", "delivered_at", "actor", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
    "payload_hash", "params", "summary", "outcomes",
    "verdict", "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch):
    events = [{
        "event": event.get("event"),
        "kind": event.get("kind"),
        "step_id": event.get("step_id"),
        "recipient": event.get("recipient"),
        "channel": event.get("channel"),
        "detail": event.get("detail")}
        for event in watch["events"][:50]]
    return {
        "kind": "board_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            watch["current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"],
        "previous_verdict": watch["previous_verdict"],
        "current_verdict": watch["current_verdict"],
        "watch_verdict": watch["verdict"],
        "summary": watch["summary"],
        "audit_summary":
            watch["current_audit"]["summary"],
        "events": events,
        "events_truncated": max(
            0, len(watch["events"]) - len(events)),
        "fixed_claimed": False,
        "merge_authorized": False,
        "honesty": "ack != fixed, cleared != fixed, "
                   "fixture != live; this payload is "
                   "watch evidence, not remediation and "
                   "not merge authorization"}


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec):
    """(priors, error): hash-verified prior receipts."""
    raw = spec.get("prior_deliveries") or []
    if not isinstance(raw, list) or len(raw) > 64:
        return None, _err(
            "bad_input",
            "prior_deliveries must be a list of at most "
            "64 audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts")
    priors = []
    for item in raw:
        if not isinstance(item, dict) or item.get(
                "schema") != \
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
            return None, _err(
                "bad_input",
                "prior_deliveries entries must be "
                f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
                "receipts")
        core = {field: item.get(field) for field in
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
        try:
            hash_ok = item.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
                _hash(core)
        except (TypeError, ValueError):
            hash_ok = False
        if not hash_ok:
            return None, _err(
                "conflict",
                "a prior audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt does not "
                "hash-verify; dedupe/cooldown refuse "
                "untrusted receipts")
        priors.append(item)
    return priors, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        spec: Any, sender: Any = None,
        clock: Any = None, sleeper: Any = None
        ) -> dict[str, Any]:
    """Deliver the re-derived watch via an injected seam.

    Strict-boolean ``authorized=true`` plus recipient and
    channel allowlists, checked before any target moves;
    the sender is a callable injected in code (one
    callable or a per-channel dict), called with the board
    delivery seam shape ``sender(channel, recipient,
    payload_text, 1, 1, payload_id)``. No seam names
    sender_not_injected per target; nothing is faked.
    """
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    spec = coerced
    if "sender" in spec or "sender_seam" in spec:
        return _err("bad_input",
                    "sender seam must be injected in code "
                    "as a callable, never named in JSON "
                    "data")
    secret = _secret_value_scan(spec)
    if secret:
        return _err("bad_input", secret)
    if spec.get("authorized") is not True:
        return _err(
            "refused",
            "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery requires strict-boolean "
            "authorized=true; plain words and HTTP "
            "callers can never authorize a send")
    actor = _identity(spec.get("actor")
                      or spec.get("sender_name"))
    if actor is None:
        return _err("bad_input",
                    "actor must be a valid identity")
    allowed_recipients = _allowlist(
        spec.get("allowed_recipients"))
    allowed_channels = spec.get("allowed_channels")
    if allowed_recipients is None or not isinstance(
            allowed_channels, list) or not allowed_channels \
            or any(not isinstance(c, str)
                   or c.lower() not in _TRANSPORT_CHANNELS
                   for c in allowed_channels):
        return _err(
            "bad_input",
            "allowed_recipients and allowed_channels "
            "allowlists are required (channels "
            "file|http|telegram|whatsapp)")
    allowed_channels = [c.lower()
                        for c in allowed_channels]
    raw_targets = spec.get("recipients")
    if raw_targets is None and spec.get("recipient"):
        raw_targets = [{
            "recipient": spec.get("recipient"),
            "channel": spec.get("channel") or "file"}]
    if isinstance(raw_targets, dict):
        raw_targets = [raw_targets]
    if not isinstance(raw_targets, list) \
            or not 1 <= len(raw_targets) <= 32:
        return _err(
            "bad_input",
            "recipients must be a list of 1..32 "
            "{recipient, channel} targets")
    targets, seen = [], set()
    for item in raw_targets:
        if not isinstance(item, dict):
            return _err("bad_input",
                        "each recipient target must be "
                        "{recipient, channel}")
        recipient = _identity(item.get("recipient"))
        channel = str(item.get("channel")
                      or spec.get("channel")
                      or "file").lower()
        if recipient is None:
            return _err("bad_input",
                        "recipient must be a valid "
                        "identity")
        if channel not in _TRANSPORT_CHANNELS:
            return _err("bad_input",
                        "channel must be "
                        "file|http|telegram|whatsapp")
        if recipient["name"].lower() not in {
                n.lower() for n in allowed_recipients}:
            return _err(
                "refused",
                "recipient is not in allowed_recipients")
        if channel not in allowed_channels:
            return _err(
                "refused",
                "channel is not in allowed_channels")
        if recipient["name"].lower() == \
                actor["name"].lower():
            return _err(
                "bad_input",
                "recipient must differ from the actor; "
                "self-delivery proves nothing")
        key = (recipient["name"].lower(), channel)
        if key in seen:
            return _err(
                "conflict",
                "duplicate audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery target in one "
                "batch")
        seen.add(key)
        targets.append({"recipient": recipient,
                        "channel": channel})
    max_attempts = spec.get("max_attempts", 3)
    cooldown = spec.get("cooldown_seconds", 3600)
    base_delay = spec.get("base_delay_seconds", 5)
    max_delay = spec.get("max_delay_seconds", 300)
    for label, value, low, high in (
            ("max_attempts", max_attempts, 1, 8),
            ("cooldown_seconds", cooldown, 0, 2592000),
            ("base_delay_seconds", base_delay, 1, 3600),
            ("max_delay_seconds", max_delay, 1, 86400)):
        if isinstance(value, bool) or not isinstance(
                value, int) or not low <= value <= high:
            return _err(
                "bad_input",
                f"{label} must be an int {low}..{high}, "
                "refused not clamped")
    if max_delay < base_delay:
        return _err("bad_input",
                    "max_delay_seconds must be >= "
                    "base_delay_seconds")
    priors, error = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_priors(spec)
    if error:
        return error
    # Re-derive the watch now; a supplied watch is never
    # trusted and never read.
    watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec, clock)
    if not watch.get("ok"):
        return watch
    payload = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
    secret = _secret_value_scan(payload)
    if secret:
        return _err("bad_input", secret)
    # Dedupe hash over the stable payload subset: watch/
    # audit hashes embed watched/audited time, so hashing
    # them would defeat dedupe of the same watch content.
    payload_hash = _hash({
        key: value for key, value in payload.items()
        if key not in ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                       "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                       "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")})
    now = _delivery_now(clock, spec)
    if now is None:
        return _err("bad_input",
                    "clock/now must be ISO-8601")
    payload_text = json.dumps(payload, sort_keys=True)
    prior_rows = []
    for prior in priors:
        for row in prior.get("outcomes") or []:
            if isinstance(row, dict):
                prior_rows.append(
                    (prior, row))
    outcomes = []
    prev = "0" * 64
    genesis = prev
    for target in targets:
        recipient, channel = target["recipient"], \
            target["channel"]
        dedupe_key = (f"{payload_hash}|"
                      f"{recipient['name']}|{channel}")
        row = {"recipient": recipient["name"],
               "channel": channel,
               "dedupe_key": dedupe_key,
               "outcome": None, "attempts": 0,
               "evidence_class": None,
               "sender_receipt_id": None,
               "last_error": None, "delays_seconds": [],
               "prev": prev, "receipt_hash": None}
        duplicate = next(
            (r for p, r in prior_rows
             if p.get("payload_hash") == payload_hash
             and r.get("recipient") == recipient["name"]
             and r.get("channel") == channel
             and r.get("outcome") in (
                 "handed_off_live",
                 "handed_off_fixture")), None)
        last_sent = None
        for prior, prior_row in prior_rows:
            if prior_row.get("recipient") == \
                    recipient["name"] and prior_row.get(
                    "channel") == channel and prior_row.get(
                    "outcome") in ("handed_off_live",
                                   "handed_off_fixture"):
                sent = _parse_iso(
                    prior.get("delivered_at"))
                if sent is not None and (
                        last_sent is None
                        or sent > last_sent):
                    last_sent = sent
        seam = sender.get(channel) \
            if isinstance(sender, dict) else sender
        if duplicate is not None:
            row["outcome"] = "duplicate_suppressed"
            row["evidence_class"] = duplicate.get(
                "evidence_class")
            row["sender_receipt_id"] = duplicate.get(
                "sender_receipt_id")
        elif cooldown and last_sent is not None and \
                0 <= (now - last_sent).total_seconds() \
                < cooldown:
            row["outcome"] = "cooldown_suppressed"
            row["last_error"] = (
                "last audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery to this recipient "
                f"via {channel} was "
                f"{int((now - last_sent).total_seconds())}"
                f"s ago, inside the {cooldown}s "
                "cooldown; suppressed named, not sent")
        elif not callable(seam):
            row["outcome"] = "sender_not_injected"
            row["last_error"] = (
                "sender_not_injected: no sender seam "
                f"for channel {channel!r}; nothing was "
                "sent and no proof advanced (HTTP/plain "
                "words have no seam)")
        else:
            evidence = "live" if getattr(
                seam, "evidence_class", None) == "live" \
                else "fixture"
            row["evidence_class"] = evidence
            failure = None
            for attempt in range(1, max_attempts + 1):
                row["attempts"] = attempt
                try:
                    result = seam(
                        channel, recipient, payload_text,
                        1, 1, payload_hash[:16])
                except Exception as exc:
                    failure = ("sender_error:"
                               f"{type(exc).__name__}")
                    result = None
                if result is not None:
                    if not isinstance(result, dict) \
                            or result.get("ok") is not True:
                        failure = (
                            "sender_rejected: sender seam "
                            "did not return {ok: true}")
                    elif _secret_value_scan(result):
                        failure = \
                            "secret_refused_from_sender"
                    else:
                        failure = None
                        if result.get(
                                "evidence_class") != "live":
                            evidence = "fixture"
                            row["evidence_class"] = evidence
                        receipt_id = result.get(
                            "external_ref") or result.get(
                            "receipt_id")
                        if not isinstance(receipt_id, str) \
                                or not receipt_id or len(
                                receipt_id) > 200 or \
                                _secret_value_scan(
                                    receipt_id):
                            receipt_id = _hash({
                                "packet": dedupe_key,
                                "attempt": attempt})[:16]
                        row["sender_receipt_id"] = receipt_id
                        break
                if attempt < max_attempts:
                    delay = min(
                        max_delay,
                        base_delay * (2 ** (attempt - 1)))
                    row["delays_seconds"].append(delay)
                    if callable(sleeper):
                        try:
                            sleeper(delay)
                        except Exception as exc:
                            failure = (
                                "sleeper_error:"
                                f"{type(exc).__name__}; "
                                "retry stopped named")
                            break
            if failure is None:
                row["outcome"] = (
                    "handed_off_live"
                    if evidence == "live"
                    else "handed_off_fixture")
            else:
                row["outcome"] = "dead_lettered"
                row["last_error"] = (
                    f"{failure} (attempts exhausted: "
                    f"{row['attempts']} bounded attempts)")
                row["replay_plan"] = {
                    "action":
                        "board_delivery_remediation_"
                        "execute_watch_delivery_audit_"
                        "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                    "requires":
                        "strict-boolean authorized=true, "
                        "the previous audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit "
                        "receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt supplied again, allowlists, and "
                        "an injected sender seam for the "
                        "channel",
                    "idempotency":
                        "same payload hash+recipient+"
                        "channel dedupe key",
                    "merge_authorized": False}
        body = {field: row[field] for field in (
            "recipient", "channel", "dedupe_key",
            "outcome", "attempts", "evidence_class",
            "sender_receipt_id", "prev")}
        body.update({"payload_hash": payload_hash,
                     "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash":
                         watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
                     "at": _iso(now)})
        row["receipt_hash"] = _hash(body)
        prev = row["receipt_hash"]
        outcomes.append(row)
    counts = {}
    for row in outcomes:
        counts[row["outcome"]] = \
            counts.get(row["outcome"], 0) + 1
    handed = counts.get("handed_off_live", 0) + \
        counts.get("handed_off_fixture", 0)
    settled = handed + counts.get(
        "duplicate_suppressed", 0)
    if settled == len(outcomes):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    core = {
        "schema": _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA,
        "delivered_at": _iso(now),
        "actor": actor["name"],
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"],
        "payload_hash": payload_hash,
        "params": {"max_attempts": max_attempts,
                   "base_delay_seconds": base_delay,
                   "max_delay_seconds": max_delay,
                   "cooldown_seconds": cooldown,
                   "chain_genesis": genesis,
                   "prior_receipts": len(priors)},
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "watch_verdict": watch["verdict"],
                    "events": len(watch["events"])},
        "outcomes": outcomes, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}
    delivery_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",
             "", f"- verdict: `{verdict}`",
             f"- handed_off: {handed}  targets: "
             f"{len(outcomes)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash: `{delivery_hash}`",
             ""]
    for row in outcomes[:50]:
        lines.append(
            "- {who}/{channel}: {outcome}".format(
                who=_reconcile_escape(row["recipient"]),
                channel=row["channel"],
                outcome=row["outcome"]))
    lines.append("")
    lines.append(
        "Audit-watch-delivery audit-watch delivery hands the re-derived audit watch "
        "summary to the injected seam only; fixture != "
        "live, handed_off != delivered, ack != fixed, "
        "cleared != fixed. Merge is not authorised.")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash": delivery_hash,
            "payload": payload,
            "digest_markdown": "\n".join(lines),
            "outcome_vocabulary": list(
                _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES),
            "external_send_performed_by_organ": False,
            "send_performed_by_injected_seam":
                bool(handed),
            "proof_note":
                "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery re-derives the audit watch from "
                "the hash-verified previous audit-watch-"
                "delivery-audit receipt and audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery receipt "
                "supplied again and "
                "hands its summary to an injected sender "
                "under strict authorization; dedupe/"
                "cooldown from hash-verified prior "
                "receipts suppress repeats named, bounded "
                "retry dead-letters named, fixture != "
                "live, ack != fixed, cleared != fixed",
            "merge_authorized": False,
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: re-derive an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    supplied = coerced.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != \
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} "
            "object from board_delivery_remediation_"
            "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    mismatches = []
    supplied_core = {
        field: supplied.get(field) for field in
        _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_CORE_FIELDS}
    try:
        hash_ok = supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash") == \
            _hash(supplied_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch")
    if supplied.get("fixed_claimed") is not False:
        mismatches.append("fixed_claimed_mismatch")
    if supplied.get("merge_authorized") is not False:
        mismatches.append("merge_authorized_mismatch")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        stable = {
            key: value for key, value in payload.items()
            if key not in (
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
        if _hash(stable) != supplied.get("payload_hash"):
            mismatches.append("payload_hash_mismatch")
        if payload.get("fixed_claimed") is not False:
            mismatches.append(
                "payload_fixed_claimed_mismatch")
        if payload.get("merge_authorized") is not False:
            mismatches.append(
                "payload_merge_authorized_mismatch")
    outcomes = supplied.get("outcomes")
    if not isinstance(outcomes, list) or any(
            not isinstance(row, dict)
            or row.get("outcome") not in
            _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_OUTCOMES
            for row in outcomes):
        mismatches.append("outcome_vocabulary_mismatch")
        outcomes = outcomes if isinstance(outcomes, list) \
            else []
    params_in = supplied.get("params") or {}
    prev = params_in.get("chain_genesis") \
        if isinstance(params_in, dict) else None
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
        if row.get("outcome") == "handed_off_live" and \
                row.get("evidence_class") != "live":
            mismatches.append("fixture_as_live")
        if row.get("outcome") == "handed_off_fixture" \
                and row.get("evidence_class") == "live":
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
    # When the watch inputs are supplied again, re-derive
    # the watch and bind the receipt to it.
    current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = None
    if coerced.get("audit") is not None:
        watch = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            coerced, clock)
        if not watch.get("ok"):
            return watch
        current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash = watch["audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash"]
        if supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash") != \
                current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash:
            # watched_at is wall-clock; compare the
            # stable payload instead of the watch hash.
            current_payload = \
                _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_payload(watch)
            stable = {
                key: value for key, value in
                current_payload.items()
                if key not in (
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash",
                    "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash",
                    "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash")}
            if _hash(stable) != supplied.get(
                    "payload_hash"):
                mismatches.append("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift")
    return {"ok": True,
            "action":
                "board_delivery_remediation_execute_"
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
            "verified": not mismatches,
            "mismatches": sorted(set(mismatches)),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
                supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
            "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash,
            "verdict": supplied.get("verdict"),
            "fixed_claimed": False,
            "external_send_performed": False,
            "summary": (
                "Audit-watch-delivery audit-watch delivery verifies against the "
                "re-derived watch and outcome chain"
                if not mismatches else
                "Audit-watch-delivery audit-watch delivery does NOT verify: "
                + ",".join(sorted(set(mismatches))))
            + ". Merge is not authorised.",
            "merge_authorized": False,
            "gain_claimed": False}

# --- Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery
# audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch: pure-read
# successor over audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipts. Audit
# re-derives the supplied receipt (hash, outcome
# chain, recount, verdict, payload summary-only) naming closed-
# vocabulary findings; fixture-as-live, fixed/merge claims and
# raw-record payload leaks are critical, dead letters,
# sender_not_injected and suppressed repeats are named never
# upgraded. Watch diffs a caller-owned previous
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipt (hash-verified; secret-
# shaped refused without echo) against the audit re-derived
# now from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery
# audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt supplied
# again. Neither sends, mutates or saves;
# cleared is named never fixed, ack != fixed, fixture != live,
# handed_off != delivered, merge_authorized/fixed_claimed
# always false. Unkeyed sha256 is consistency, not authenticity.

_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA = (
    "experiment-board-delivery-remediation-execute-"
    "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch/1")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY = {
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash_mismatch": "critical",
    "payload_hash_mismatch": "critical",
    "payload_raw_leak": "critical",
    "fixture_as_live": "critical",
    "fixed_claimed_mismatch": "critical",
    "payload_fixed_claimed_mismatch": "critical",
    "merge_authorized_mismatch": "critical",
    "payload_merge_authorized_mismatch": "critical",
    "outcome_vocabulary_mismatch": "critical",
    "receipt_chain_break": "critical",
    "outcome_receipt_mismatch": "critical",
    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_payload_drift": "critical",
    "summary_recount_mismatch": "warning",
    "verdict_mismatch": "warning",
    "live_as_fixture": "warning",
    "dead_lettered_named": "warning",
    "dead_letter_without_replay_plan": "warning",
    "sender_not_injected_named": "info",
    "duplicate_suppressed_named": "info",
    "cooldown_suppressed_named": "info",
    "fixture_handed_off_not_live": "info",
}
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS = (
    "finding_appeared", "finding_cleared_named",
    "verdict_changed", "handed_off_increased",
    "handed_off_decreased_named", "findings_increased",
    "findings_decreased_named",
    "critical_findings_appeared",
    "critical_findings_cleared_named")
_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS = (
    "schema", "audited_at", "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash",
    "delivery_verdict", "summary", "findings", "verdict",
    "fixed_claimed", "merge_authorized")


def _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(spec, clock):
    supplied = spec.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    if not isinstance(supplied, dict) or supplied.get(
            "schema") != _BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery must be a "
            f"{_BOARD_EXECUTE_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
    secret = _secret_value_scan(supplied)
    if secret:
        return None, _err("bad_input", secret)
    outcomes = supplied.get("outcomes")
    if isinstance(outcomes, list) and len(outcomes) > 512:
        return None, _err(
            "bad_input",
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery outcomes cap 512 refused, "
            "not truncated")
    findings = []

    def add(kind, detail, recipient=None, channel=None):
        findings.append({
            "kind": kind,
            "severity":
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY[kind],
            "recipient": recipient
            if isinstance(recipient, str) else None,
            "channel": channel
            if isinstance(channel, str) else None,
            "detail": detail})

    verify = board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
        {k: v for k, v in spec.items() if k != "audit"}, clock)
    if not verify.get("ok"):
        return None, verify
    for mismatch in verify["mismatches"]:
        kind = mismatch if mismatch in \
            _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY \
            else "outcome_receipt_mismatch"
        add(kind, f"verify re-derivation named {mismatch}; "
                  "unkeyed-hash consistency is not "
                  "authenticity")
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
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_complete"
    elif settled:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_partial"
    else:
        expected = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_none_sent"
    if supplied.get("verdict") != expected:
        add("verdict_mismatch",
            f"receipt verdict {supplied.get('verdict')!r} "
            f"does not recount to {expected!r}")
    payload = supplied.get("payload")
    if isinstance(payload, dict):
        leaked = []

        def scan(value, path="payload"):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key in ("delivery_key", "record_hash",
                               "records_after") or (
                            key in ("records", "envelope",
                                    "tombstones")
                            and isinstance(item, (list, dict))):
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
    for row in outcomes:
        if not isinstance(row, dict):
            continue
        outcome, recipient, channel = (
            row.get("outcome"), row.get("recipient"),
            row.get("channel"))
        if outcome == "dead_lettered":
            add("dead_lettered_named",
                "target dead-lettered after bounded "
                "attempts; named, not delivered",
                recipient, channel)
            plan = row.get("replay_plan")
            if not (isinstance(plan, dict)
                    and plan.get("action")):
                add("dead_letter_without_replay_plan",
                    "dead-letter outcome carries no "
                    "replay plan", recipient, channel)
        elif outcome == "sender_not_injected":
            add("sender_not_injected_named",
                "no injected sender seam; nothing sent, "
                "no proof advanced", recipient, channel)
        elif outcome == "duplicate_suppressed":
            add("duplicate_suppressed_named",
                "same payload hash already handed off; "
                "suppressed named, not resent",
                recipient, channel)
        elif outcome == "cooldown_suppressed":
            add("cooldown_suppressed_named",
                "inside per-target cooldown; suppressed "
                "named, not sent", recipient, channel)
        elif outcome == "handed_off_fixture":
            add("fixture_handed_off_not_live",
                "fixture seam handed off; fixture is "
                "never live proof", recipient, channel)
    severity_counts = {"critical": 0, "warning": 0,
                       "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    verdict = ("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert"
               if severity_counts["critical"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning"
               if severity_counts["warning"] else
               "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_ok")
    now = spec.get("now") or _now_iso()
    if not isinstance(now, str):
        return None, _err("bad_input", "now must be text")
    return {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA,
        "audited_at": now,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash":
            supplied.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_hash"),
        "delivery_verdict": supplied.get("verdict"),
        "summary": {"targets": len(outcomes),
                    "handed_off": handed,
                    "outcome_counts": counts,
                    "severity_counts": severity_counts,
                    "finding_kinds": sorted(
                        {f["kind"] for f in findings})},
        "findings": findings, "verdict": verdict,
        "fixed_claimed": False,
        "merge_authorized": False}, None


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: audit an audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    core, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    audit_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit/watch", "",
             f"- verdict: `{core['verdict']}`",
             f"- handed_off: {core['summary']['handed_off']}"
             f"  targets: {core['summary']['targets']}"
             f"  findings: {len(core['findings'])}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash: `{audit_hash}`",
             ""]
    for finding in core["findings"][:50]:
        who = finding["recipient"] or "-"
        lines.append(
            f"- [{finding['severity']}] {finding['kind']} "
            f"{who}: {finding['detail']}")
    lines += ["", "Delivery audit is a pure read: it "
              "sends, mutates and saves nothing; ack != "
              "fixed, cleared != fixed, fixture != live, "
              "handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": audit_hash,
            "digest_markdown": "\n".join(lines),
            "severities": ["critical", "warning", "info"],
            "finding_kinds_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SEVERITY),
            "external_send_performed": False,
            "proof_note": "delivery audit re-derives the "
                          "audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit-watch delivery receipt, outcome "
                          "chain and recount; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}


def board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        spec: Any, clock: Any = None) -> dict[str, Any]:
    """Pure read: diff successive delivery audits."""
    coerced, problem = _coerce(spec, "transport", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(coerced, dict):
        return _err("bad_input",
                    "transport must be an object")
    secret = _secret_value_scan(coerced)
    if secret:
        return _err("bad_input", secret)
    previous = coerced.get("audit")
    if not isinstance(previous, dict) or previous.get(
            "schema") != _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA:
        return _err(
            "bad_input",
            "audit must be a "
            f"{_BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_SCHEMA} object "
            "from board_delivery_remediation_execute_"
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
    previous_core = {
        field: previous.get(field) for field in
        _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_CORE_FIELDS}
    try:
        hash_ok = previous.get(
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash") == _hash(previous_core)
    except (TypeError, ValueError):
        hash_ok = False
    if not hash_ok:
        return _err(
            "conflict",
            "previous delivery audit does not hash-verify; "
            "watch refuses to diff untrusted receipts")
    current, problem = _board_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_core(
        coerced, clock)
    if problem:
        return problem
    current_hash = _hash(current)

    def keys(rows):
        return {(r.get("kind"), r.get("recipient"),
                 r.get("channel")) for r in rows or []
                if isinstance(r, dict)}
    before, after = keys(previous.get("findings")), \
        keys(current["findings"])
    events = []
    sort_key = lambda item: tuple(str(x or "") for x in item)
    for kind, recipient, channel in sorted(after - before,
                                           key=sort_key):
        events.append({"event": "finding_appeared",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding present now, "
                                 "absent previously"})
    for kind, recipient, channel in sorted(before - after,
                                           key=sort_key):
        events.append({"event": "finding_cleared_named",
                       "kind": kind, "recipient": recipient,
                       "channel": channel,
                       "detail": "finding absent now; "
                                 "cleared named, never "
                                 "claimed fixed"})
    prev_summary = previous.get("summary") or {}
    summary = current["summary"]
    if previous.get("verdict") != current["verdict"]:
        events.append({"event": "verdict_changed",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"{previous.get('verdict')}"
                                 f" -> {current['verdict']}"})
    before_handed = prev_summary.get("handed_off") or 0
    after_handed = summary["handed_off"]
    if after_handed != before_handed:
        events.append({
            "event": "handed_off_increased"
                     if after_handed > before_handed
                     else "handed_off_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"handed_off {before_handed} -> "
                      f"{after_handed}; handed_off is not "
                      "delivered"})
    before_n = len(previous.get("findings") or [])
    after_n = len(current["findings"])
    if after_n != before_n:
        events.append({
            "event": "findings_increased"
                     if after_n > before_n
                     else "findings_decreased_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"findings {before_n} -> {after_n}; "
                      "decrease named, not a fixed claim"})
    before_crit = (prev_summary.get("severity_counts")
                   or {}).get("critical") or 0
    after_crit = summary["severity_counts"]["critical"]
    if after_crit and not before_crit:
        events.append({"event": "critical_findings_appeared",
                       "kind": None, "recipient": None,
                       "channel": None,
                       "detail": f"critical 0 -> {after_crit}"})
    elif before_crit and not after_crit:
        events.append({
            "event": "critical_findings_cleared_named",
            "kind": None, "recipient": None, "channel": None,
            "detail": f"critical {before_crit} -> 0; "
                      "cleared named, not fixed"})
    if current["verdict"] == "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_alert" \
            or any(e["event"] in (
                "finding_appeared",
                "critical_findings_appeared") for e in events):
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_alert"
    elif current["verdict"] == \
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_warning" or events:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_warning"
    else:
        verdict = "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_ok"
    core = {
        "schema": _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_SCHEMA,
        "watched_at": current["audited_at"],
        "previous_audited_at": previous.get("audited_at"),
        "previous_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash":
            previous.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash"),
        "current_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash,
        "previous_verdict": previous.get("verdict"),
        "current_verdict": current["verdict"],
        "summary": {
            "events": len(events),
            "event_counts": {
                name: sum(1 for e in events
                          if e["event"] == name)
                for name in
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS
                if any(e["event"] == name for e in events)},
            "handed_off": after_handed,
            "findings": after_n},
        "events": events, "verdict": verdict,
        "fixed_claimed": False, "merge_authorized": False}
    watch_hash = _hash(core)
    lines = ["# Board remediation execute audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
             "audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch", "", f"- verdict: `{verdict}`",
             f"- events: {len(events)}",
             f"- audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash: "
             f"`{watch_hash}`", ""]
    for event in events[:50]:
        lines.append(f"- {event['event']} "
                     f"{event['kind'] or '-'}: "
                     f"{event['detail']}")
    lines += ["", "Delivery audit watch is a pure read: "
              "it sends, mutates and saves nothing; cleared "
              "named never fixed; ack != fixed, fixture != "
              "live, handed_off != delivered, merge not "
              "authorized."]
    return {"ok": True,
            "action": "board_delivery_remediation_"
                      "execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **core,
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_hash": watch_hash,
            "current_audit": {
                **current,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_hash": current_hash},
            "digest_markdown": "\n".join(lines),
            "event_vocabulary": list(
                _BOARD_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_EVENTS),
            "external_send_performed": False,
            "proof_note": "delivery audit watch diffs "
                          "hash-verified audit receipts "
                          "re-derived now; unkeyed-hash "
                          "consistency is not authenticity; "
                          "ack != fixed, cleared != fixed, "
                          "fixture != live, handed_off != "
                          "delivered",
            "gain_claimed": False}

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _memory_list(memory: Any) -> tuple[list[dict[str, Any]] | None,
                                       str | None]:
    value, problem = _coerce(memory, "memory", [])
    if problem:
        return None, problem
    if isinstance(value, dict):
        value = value.get("lessons", [])
    if not isinstance(value, list) or len(value) > _MAX_MEMORY:
        return None, f"memory must be a list of <= {_MAX_MEMORY} lessons"
    if any(not isinstance(item, dict) for item in value):
        return None, "every lesson must be an object"
    return value, None


def _chain_problem(lessons: list[dict[str, Any]]) -> str | None:
    """Validate the full hash chain; malformed lessons refuse named."""
    previous = ""
    for index, lesson in enumerate(lessons):
        lesson_hash = lesson.get("lesson_hash")
        if not isinstance(lesson_hash, str) or not _HASH.match(lesson_hash):
            return (f"memory lesson {index} is malformed: "
                    "lesson_hash must be a sha256 hash")
        if lesson.get("previous") != previous:
            return (f"memory lesson {index} breaks the chain: "
                    "previous does not match the prior lesson_hash")
        proposal_id = lesson.get("proposal_id")
        if not isinstance(proposal_id, str) or not proposal_id \
                or len(proposal_id) > 160:
            return f"memory lesson {index} is malformed: proposal_id"
        if lesson.get("verdict") not in _VERDICTS:
            return f"memory lesson {index} is malformed: verdict"
        body = {k: v for k, v in lesson.items() if k != "lesson_hash"}
        if _hash(body) != lesson_hash:
            return (f"memory lesson {index} is tampered: "
                    "lesson_hash does not match its contents")
        previous = lesson_hash
    return None


def remember_lesson(memory: Any, lesson: Any) -> dict[str, Any]:
    """Append one evaluated lesson to caller-owned learned memory.

    The lesson must carry the evaluation object and its receipt;
    verdict, proposal, head, proof, delta and findings are taken
    from that bound evaluation, never from free-standing caller
    claims. The existing chain is validated before append, and a
    full memory refuses instead of growing past the cap.
    """
    lessons, problem = _memory_list(memory)
    if problem:
        return _err("bad_input", problem)
    assert lessons is not None
    problem = _chain_problem(lessons)
    if problem:
        return _err("bad_input", problem)
    item, problem = _coerce(lesson, "lesson", {})
    if problem:
        return _err("bad_input", problem)
    if not isinstance(item, dict):
        return _err("bad_input", "lesson must be an object")
    evaluation = item.get("evaluation")
    receipt = item.get("evaluation_receipt")
    if not isinstance(evaluation, dict) or receipt is None:
        return _err(
            "bad_input",
            "lesson must carry evaluation and evaluation_receipt; "
            "a bare verdict is not remembered")
    checked = verify_receipt(receipt, evaluation)
    if not checked.get("valid") or not isinstance(receipt, dict) \
            or receipt.get("kind") != "candidate-evaluation":
        return _err(
            "bad_input",
            "evaluation_receipt does not bind the evaluation "
            "(tamper-evidence check failed)")
    verdict = evaluation.get("verdict")
    if verdict not in _VERDICTS:
        return _err("bad_input", "evaluation verdict is invalid")
    proposal_id, problem = _bounded_str(
        evaluation.get("proposal_id"), "evaluation proposal_id",
        160, _NAME)
    if problem:
        return _err("bad_input", problem)
    proof, problem = _proof(evaluation.get("proof_level", "unknown"),
                            "evaluation proof_level")
    if problem:
        return _err("bad_input", problem)
    head_sha, problem = _head_sha(evaluation.get("head_sha"),
                                  "evaluation head_sha")
    if problem:
        return _err("bad_input", problem)
    delta = evaluation.get("success_rate_delta")
    if delta is not None and (isinstance(delta, bool)
                              or not isinstance(delta, (int, float))
                              or not math.isfinite(delta)
                              or not -1.0 <= float(delta) <= 1.0):
        return _err("bad_input",
                    "evaluation success_rate_delta must be -1..1")
    findings, problem = _strings(evaluation.get("findings"),
                                 "evaluation findings")
    if problem:
        return _err("bad_input", problem)
    # Legacy free-standing fields, when supplied, must agree with
    # the bound evaluation instead of overriding it.
    for field, bound in (("verdict", verdict),
                         ("proposal_id", proposal_id),
                         ("proof_level", proof),
                         ("success_rate_delta", delta)):
        if field in item and item[field] != bound:
            return _err(
                "bad_input",
                f"lesson {field} disagrees with the bound evaluation")
    gap_kind, problem = _bounded_str(
        item.get("gap_kind", "unknown"), "lesson gap_kind", 64, _KIND)
    if problem:
        return _err("bad_input", problem)
    subject, problem = _bounded_str(
        item.get("subject", "unknown"), "lesson subject", 240)
    if problem:
        return _err("bad_input", problem)
    capabilities, problem = _strings(item.get("capabilities"),
                                     "lesson capabilities", cap=50,
                                     cap_len=160)
    if problem:
        return _err("bad_input", problem)
    core = {
        "proposal_id": proposal_id,
        "gap_kind": gap_kind,
        "subject": subject,
        "capabilities": capabilities,
        "verdict": verdict,
        "success_rate_delta": delta,
        "proof_level": proof,
        "head_sha": head_sha,
        "findings": findings,
        "evaluation_receipt_hash": receipt.get("receipt_hash"),
    }
    previous = lessons[-1]["lesson_hash"] if lessons else ""
    entry = {**core, "previous": previous}
    entry["lesson_hash"] = _hash(entry)
    if any(old.get("lesson_hash") == entry["lesson_hash"]
           for old in lessons):
        return {"ok": True, "action": "remember", "added": False,
                "reason": "identical lesson already remembered",
                "memory": lessons, "provenance": dict(_PROVENANCE),
                "merge_authorized": False}
    if len(lessons) >= _MAX_MEMORY:
        return _err(
            "bad_input",
            f"memory is full at {_MAX_MEMORY} lessons; archive "
            "before remembering more, refused not truncated")
    updated = [*lessons, entry]
    return {"ok": True, "action": "remember", "added": True,
            "lesson": entry, "memory": updated,
            "receipt": _receipt("learned-lesson", entry, previous),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False, "gain_claimed": False}


def recall_lessons(memory: Any, query: str = "",
                   limit: int = 10) -> dict[str, Any]:
    """Recall hash-verified lessons relevant to a query."""
    limit_i, problem = _limit(limit)
    if problem:
        return _err("bad_input", problem)
    if not isinstance(query, str) or len(query) > _MAX_TEXT:
        return _err("bad_input",
                    f"query must be a string of <= {_MAX_TEXT} chars")
    lessons, problem = _memory_list(memory)
    if problem:
        return _err("bad_input", problem)
    assert lessons is not None and limit_i is not None
    terms = set(re.findall(r"[a-z0-9_.:/-]+", query.lower()))
    ranked: list[tuple[int, dict[str, Any]]] = []
    invalid: list[str] = []
    previous = ""
    for lesson in lessons:
        body = {k: v for k, v in lesson.items() if k != "lesson_hash"}
        lesson_hash = lesson.get("lesson_hash")
        valid = (isinstance(lesson_hash, str)
                 and bool(_HASH.match(lesson_hash))
                 and lesson_hash == _hash(body)
                 and lesson.get("previous") == previous
                 and lesson.get("verdict") in _VERDICTS)
        if not valid:
            proposal_id = lesson.get("proposal_id")
            invalid.append(proposal_id if isinstance(proposal_id, str)
                           and len(proposal_id) <= 160 else "unknown")
            continue
        previous = str(lesson_hash)
        haystack = _canonical(lesson).lower()
        score = sum(1 for term in terms if term in haystack)
        ranked.append((score, lesson))
    ranked.sort(key=lambda pair: -pair[0])
    selected = [lesson for score, lesson in ranked
                if not terms or score > 0][:limit_i]
    return {"ok": True, "action": "recall", "lessons": selected,
            "invalid_lessons": invalid,
            "memory_total": len(lessons),
            "provenance": dict(_PROVENANCE),
            "merge_authorized": False, "gain_claimed": False}


#: Plain-word intents, matched on word boundaries in order. Gaps
#: precedes propose so "what capability gaps should we fix next"
#: discovers gaps, and "prefix gaps" cannot route to propose via
#: the "fix" substring inside "prefix".
_ASK_ROUTES = (
    ("remember", re.compile(r"\bremember\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(r"^(?:audit (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(r"^(?:watch (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$")),
    ("recall", re.compile(
        r"\b(recall|remembered|learned|last time|"
        r"what did we learn)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery|verify board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch|deliver board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch "
        r"delivery audit watch delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(r"^(?:audit (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery audit watch delivery|board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery audit watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(r"^(?:audit (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery audit watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery audit watch delivery audit watch delivery|board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery audit watch delivery audit watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery audit watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(r"^(?:audit (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery|board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(r"^(?:watch (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(r"^(?:watch (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit "
        r"watch|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(r"^(?:watch (?:the )?board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit|board delivery remediation execution watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch)$")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(
        r"\b(watch (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch delivery audit watch)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(
        r"\b(audit (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery|board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit watch delivery audit)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch delivery|board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch|board delivery remediation execution watch "
        r"delivery audit watch delivery audit watch "
        r"delivery audit watch delivery audit watch "
        r"delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(
        r"\b(watch (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch delivery audit watch)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(
        r"\b(audit (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery|board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery audit)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch delivery|board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery audit watch delivery audit "
        r"watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit watch|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch "
        r"delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(
        r"\b(watch (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit|board delivery "
        r"remediation execution watch delivery audit watch "
        r"delivery audit watch delivery audit watch)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
     re.compile(
        r"\b(audit (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery|board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery audit)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery|board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit watch|board delivery remediation execution "
        r"watch delivery audit watch delivery audit watch "
        r"delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
     re.compile(
        r"\b(watch (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery "
        r"audit|board delivery remediation execution watch "
        r"delivery audit watch delivery audit watch)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit",
     re.compile(
        r"\b(audit (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery|"
        r"board delivery remediation execution watch "
        r"delivery audit watch delivery audit)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery audit watch delivery|"
        r"board delivery remediation execution watch "
        r"delivery audit watch delivery verify)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch delivery audit watch|board "
        r"delivery remediation execution watch delivery "
        r"audit watch delivery)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit_watch",
     re.compile(
        r"\b(board delivery remediation execution watch "
        r"delivery audit watch|watch (the )?board delivery "
        r"remediation execution watch delivery audit)\b")),
    ("board_delivery_remediation_execute_watch_delivery_audit",
     re.compile(
        r"\b(audit (the )?board delivery remediation "
        r"execution watch delivery|board delivery "
        r"remediation execution watch delivery audit)\b")),
    ("board_delivery_remediation_execute_watch_delivery_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution watch delivery|verify (the )?delivery "
        r"remediation execution watch delivery)\b")),
    # Plain words can never authorize a watch send either.
    ("board_delivery_remediation_execute_watch_delivery",
     re.compile(
        r"\b(deliver (the )?board delivery remediation "
        r"execution watch|deliver (the )?delivery "
        r"remediation execution watch)\b")),
    ("board_delivery_remediation_execute_audit_verify",
     re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution audit|verify (the )?delivery "
        r"remediation execution audit)\b")),
    ("board_delivery_remediation_execute_watch", re.compile(
        r"\b(watch (the )?board delivery remediation "
        r"execution|board delivery remediation execution "
        r"watch)\b")),
    ("board_delivery_remediation_execute_audit", re.compile(
        r"\b(audit (the )?board delivery remediation "
        r"execution|board delivery remediation execution "
        r"audit)\b")),
    ("board_delivery_remediation_execute_verify", re.compile(
        r"\b(verify (the )?board delivery remediation "
        r"execution|verify (the )?delivery remediation "
        r"execution)\b")),
    ("board_delivery_remediation_execute", re.compile(
        r"\b(execute (the )?board delivery remediation|"
        r"execute (the )?delivery remediation|"
        r"run (the )?board delivery remediation)\b")),
    ("board_delivery_remediation_verify", re.compile(
        r"\b(verify (the )?board delivery remediation|"
        r"verify (the )?delivery remediation)\b")),
    ("board_delivery_remediation_plan", re.compile(
        r"\b(board delivery remediation|"
        r"delivery remediation plan|"
        r"remediation plan for (the )?board delivery)\b")),
    ("board_delivery_reconcile_verify", re.compile(
        r"\b(verify (the )?board delivery reconcile|"
        r"verify (the )?delivery reconcile)\b")),
    ("board_delivery_reconcile", re.compile(
        r"\b(reconcile (the )?board delivery|"
        r"board delivery reconcile|"
        r"delivery reconcile|board delivery "
        r"observability)\b")),
    ("board_delivery_replay_plan", re.compile(
        r"\b(board delivery replay|delivery replay plan|"
        r"replay plan for (the )?board|dead[- ]letter replay)\b")),
    ("board_delivery_status", re.compile(
        r"\b(board delivery status|delivery status|"
        r"board dead[- ]letters?)\b")),
    ("board_delivery_ack", re.compile(
        r"\b(board delivery ack|ack(nowl)?edge (the )?board "
        r"delivery)\b")),
    ("board_delivery_deliver", re.compile(
        r"\b(deliver (the )?board|board delivery|"
        r"deliver (the )?envelope)\b")),
    ("board_transport_receipt", re.compile(
        r"\b(transport|envelope)\b[^.]*"
        r"\b(receipt|handed off|handoff)\b|"
        r"\b(receipt|handed off|handoff)\b[^.]*"
        r"\b(transport|envelope)\b")),
    ("board_transport_decode", re.compile(
        r"\b(receive|decode|import|apply)\b[^.]*"
        r"\b(transport|envelope)\b|"
        r"\b(transport|envelope)\b[^.]*"
        r"\b(receive|decode|import|apply)\b")),
    ("board_transport_encode", re.compile(
        r"\b(transport|envelope)\b")),
    ("review_board", re.compile(
        r"\breview board\b|\bboard decision\b")),
    ("review_board", re.compile(
        r"\breview board\b|\bboard decision\b")),
    ("promotion_packet", re.compile(
        r"\bpromotion packet\b|\bpacket for review\b")),
    ("evaluate", re.compile(
        r"\b(evaluate|verdict|promote|did it work)\b")),
    ("live_run", re.compile(
        r"\blive\b[^.]*\bexperiment\b|"
        r"\bexperiment\b[^.]*\blive\b")),
    ("run", re.compile(
        r"\brun\b[^.]*\bexperiment\b|"
        r"\bexperiment\b[^.]*\btrials\b")),
    ("experiment", re.compile(
        r"\b(experiment|prove|test whether)\b")),
    ("gaps", re.compile(
        r"\b(capability gaps|gaps|weak|weakness|"
        r"missing capabilities)\b")),
    ("propose", re.compile(r"\b(propose|candidate|fix|improve)\b")),
)
_GET_ACTIONS = ("status", "ask", "recall")
_GET_ASK_ROUTES = ("recall", "gaps")


def _ask(text: str, snapshot: Any, gap: Any, evidence: Any,
         memory: Any, lesson: Any, receipt: Any, limit: int,
         surface: str, runner: Any = None,
         board: Any = None,
         transport: Any = None,
         sender: Any = None,
         clock: Any = None) -> dict[str, Any]:
    words = text.strip()
    if not words or len(words) > _MAX_TEXT:
        return _err("bad_input", f"text must be 1..{_MAX_TEXT} chars")
    low = words.lower()
    route = next((name for name, pattern in _ASK_ROUTES
                  if pattern.search(low)), None)
    if route is None:
        return _err(
            "bad_input",
            "unrecognised request; try 'what capability gaps should "
            "we fix next', 'design an experiment for this gap', "
            "'propose a candidate fix', 'evaluate this evidence' or "
            "'what did we learn last time'")
    if surface == "get" and route not in _GET_ASK_ROUTES:
        return _err(
            "bad_input",
            f"'{route}' requires POST; GET carries status/ask/recall "
            "with gap discovery and recall only, so structured "
            "evidence never rides a query string")
    if route == "remember":
        return remember_lesson(memory, lesson)
    if route == "recall":
        return recall_lessons(memory, words, limit)
    if route == "live_run":
        return run_live_experiment(
            runner if runner is not None else evidence)
    if route == "run":
        return run_experiment(runner if runner is not None
                              else evidence)
    if route in ("board_delivery_deliver",
                 "board_delivery_status",
                 "board_delivery_replay_plan",
                 "board_delivery_ack",
                 "board_delivery_reconcile",
                 "board_delivery_reconcile_verify",
                 "board_delivery_remediation_plan",
                 "board_delivery_remediation_verify",
                 "board_delivery_remediation_execute",
                 "board_delivery_remediation_execute_verify",
                 "board_delivery_remediation_execute_audit",
                 "board_delivery_remediation_execute_watch",
                 "board_delivery_remediation_execute_audit_verify",
                 "board_delivery_remediation_execute_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                 "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"):
        payload = transport if transport is not None \
            else evidence
        if route == "board_delivery_deliver":
            return board_delivery_deliver(payload, sender, clock)
        if route == "board_delivery_ack":
            return board_delivery_ack(payload, clock)
        if route == "board_delivery_replay_plan":
            return board_delivery_replay_plan(payload, clock)
        if route == "board_delivery_reconcile":
            return board_delivery_reconcile(payload, clock)
        if route == "board_delivery_reconcile_verify":
            return board_delivery_reconcile_verify(
                payload, clock)
        if route == "board_delivery_remediation_plan":
            return board_delivery_remediation_plan(
                payload, clock)
        if route == "board_delivery_remediation_verify":
            return board_delivery_remediation_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute":
            return board_delivery_remediation_execute(
                payload, sender, clock)
        if route == \
                "board_delivery_remediation_execute_verify":
            return board_delivery_remediation_execute_verify(
                payload, clock)
        if route == \
                "board_delivery_remediation_execute_audit":
            return board_delivery_remediation_execute_audit(
                payload, clock)
        if route == \
                "board_delivery_remediation_execute_watch":
            return board_delivery_remediation_execute_watch(
                payload, clock)
        if route == "board_delivery_remediation_" \
                "execute_audit_verify":
            return board_delivery_remediation_execute_audit_verify(
                payload, clock)
        if route == \
                "board_delivery_remediation_execute_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery(
                payload, sender, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
                payload, sender=sender, clock=clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                payload, clock)
        if route == "board_delivery_remediation_execute_" \
                "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
            return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
                payload, clock)
        return board_delivery_status(payload, clock)
    if route in ("board_transport_encode",
                 "board_transport_decode",
                 "board_transport_receipt"):
        payload = transport if transport is not None \
            else evidence
        return {"board_transport_encode":
                board_transport_encode,
                "board_transport_decode":
                board_transport_decode,
                "board_transport_receipt":
                board_transport_receipt}[route](payload)
    if route == "review_board":
        return review_board(
            board if board is not None else evidence)
    if route == "promotion_packet":
        return promotion_packet(evidence)
    if route == "evaluate":
        return evaluate_candidate(evidence)
    if route == "experiment":
        return design_experiment(gap)
    if route == "gaps":
        return discover_gaps(snapshot, limit)
    return propose_candidate(gap)


def self_evolving_dev(action: str = "status", text: str = "",
                      snapshot: Any = None, gap: Any = None,
                      evidence: Any = None, memory: Any = None,
                      lesson: Any = None, receipt: Any = None,
                      runner: Any = None, packet: Any = None,
                      board: Any = None,
                      transport: Any = None,
                      limit: int = 20, sender: Any = None,
                      clock: Any = None, *,
                      surface: str = "full") -> dict[str, Any]:
    """Plain-word self-evolving Dev surface.

    Actions: status|gaps|experiment|run|live_run|propose|evaluate|
    promotion_packet|review_board|review_board_import|
    board_transport_encode|board_transport_decode|
    board_transport_receipt|board_delivery_deliver|
    board_delivery_status|board_delivery_replay_plan|
    board_delivery_ack|board_delivery_reconcile|
    board_delivery_reconcile_verify|board_delivery_remediation_plan|board_delivery_remediation_verify|board_delivery_remediation_execute|board_delivery_remediation_execute_verify|board_delivery_remediation_execute_audit|board_delivery_remediation_execute_watch|board_delivery_remediation_execute_audit_verify|board_delivery_remediation_execute_watch_delivery|board_delivery_remediation_execute_watch_delivery_verify|board_delivery_remediation_execute_watch_delivery_audit|board_delivery_remediation_execute_watch_delivery_audit_watch|board_delivery_remediation_execute_watch_delivery_audit_watch_delivery|board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify|verify|remember|recall|
    ask.
    ``sender``/``clock`` are code-injected seams for board
    delivery only; they are never accepted from JSON data.
    Structured
    inputs accept objects
    or JSON
    strings so brain, HTTP and plain-word callers share one organ.
    ``surface="get"`` (the HTTP GET route) carries only
    status/ask/recall, and its ask routes only to gap discovery
    and recall; everything structured requires POST.
    """
    if not isinstance(action, str):
        return _err("bad_input", "action must be a string")
    if not isinstance(text, str) or len(text) > _MAX_TEXT:
        return _err("bad_input",
                    f"text must be a string of <= {_MAX_TEXT} chars")
    if surface not in ("full", "get"):
        return _err("bad_input", "surface must be full|get")
    action = action.strip().lower().replace("-", "_") or "status"
    limit_i, problem = _limit(limit)
    if problem:
        return _err("bad_input", problem)
    assert limit_i is not None
    if surface == "get" and action not in _GET_ACTIONS:
        return _err(
            "bad_input",
            "GET carries status/ask/recall only; "
            f"'{action}' requires POST so structured evidence "
            "never rides a query string")
    if action == "status":
        return {"ok": True, "action": "status",
                "organ": "self_evolving_dev",
                "actions": ["gaps", "experiment", "run", "live_run",
                            "propose", "evaluate",
                            "promotion_packet", "review_board",
                            "review_board_import",
                            "board_transport_encode",
                            "board_transport_decode",
                            "board_transport_receipt",
                            "board_delivery_deliver",
                            "board_delivery_status",
                            "board_delivery_replay_plan",
                            "board_delivery_ack",
                            "board_delivery_reconcile",
                            "board_delivery_reconcile_verify",
                            "board_delivery_remediation_plan",
                            "board_delivery_remediation_verify",
                            "board_delivery_remediation_execute",
                            "board_delivery_remediation_execute_verify",
                            "board_delivery_remediation_execute_audit",
                            "board_delivery_remediation_execute_watch",
                            "board_delivery_remediation_execute_audit_verify",
                            "board_delivery_remediation_execute_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                            "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                            "verify",
                            "remember", "recall", "ask"],
                "live_sources": sorted(_LIVE_TEMPLATES),
                "get_actions": list(_GET_ACTIONS),
                "inputs": ["registry/graph/proof snapshot",
                           "gap", "baseline+candidate evidence",
                           "promotion packet spec",
                           "review board spec/bundle",
                           "board transport envelope/chunks",
                           "board delivery grant/allowlists/"
                           "record (sender seam injected in "
                           "code, never JSON)",
                           "caller-owned learned memory"],
                "bounds": {"max_tools": _MAX_TOOLS,
                           "max_goals": _MAX_GOALS,
                           "max_failures": _MAX_FAILURES,
                           "max_memory": _MAX_MEMORY,
                           "max_depth": _MAX_DEPTH,
                           "minimum_trials_floor": dict(_TRIAL_FLOOR),
                           "max_cases": _MAX_CASES,
                           "max_variant_trials":
                               _MAX_VARIANT_TRIALS,
                           "live_max_bytes": _LIVE_MAX_BYTES,
                           "live_max_timeout_seconds":
                               _LIVE_MAX_TIMEOUT},
                "provenance": dict(_PROVENANCE),
                "merge_policy": "manual_review_only",
                "silent_merge": False, "gain_claimed": False}
    if action == "gaps":
        return discover_gaps(snapshot, limit_i)
    if action == "experiment":
        return design_experiment(gap)
    if action == "run":
        return run_experiment(runner if runner is not None
                              else evidence)
    if action == "live_run":
        return run_live_experiment(runner if runner is not None
                                   else evidence)
    if action == "propose":
        return propose_candidate(gap)
    if action == "evaluate":
        return evaluate_candidate(evidence)
    if action == "promotion_packet":
        return promotion_packet(
            packet if packet is not None else evidence)
    if action == "review_board":
        return review_board(
            board if board is not None else evidence)
    if action == "review_board_import":
        return review_board_import(
            board if board is not None else evidence)
    if action == "board_transport_encode":
        return board_transport_encode(
            transport if transport is not None else evidence)
    if action == "board_transport_decode":
        return board_transport_decode(
            transport if transport is not None else evidence)
    if action == "board_transport_receipt":
        return board_transport_receipt(
            transport if transport is not None else evidence)
    if action == "board_delivery_deliver":
        return board_delivery_deliver(
            transport if transport is not None else evidence,
            sender, clock)
    if action == "board_delivery_status":
        return board_delivery_status(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_replay_plan":
        return board_delivery_replay_plan(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_ack":
        return board_delivery_ack(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_reconcile":
        return board_delivery_reconcile(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_reconcile_verify":
        return board_delivery_reconcile_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_plan":
        return board_delivery_remediation_plan(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_verify":
        return board_delivery_remediation_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute":
        return board_delivery_remediation_execute(
            transport if transport is not None else evidence,
            sender, clock)
    if action == "board_delivery_remediation_execute_verify":
        return board_delivery_remediation_execute_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_audit":
        return board_delivery_remediation_execute_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_watch":
        return board_delivery_remediation_execute_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_audit_verify":
        return board_delivery_remediation_execute_audit_verify(
            transport if transport is not None else evidence,
            clock)
    if action == \
            "board_delivery_remediation_execute_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery(
            transport if transport is not None else evidence,
            sender, clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            transport if transport is not None else evidence,
            sender=sender, clock=clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            transport if transport is not None else evidence,
            clock)
    if action == "board_delivery_remediation_execute_" \
            "watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch":
        return board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            transport if transport is not None else evidence,
            clock)
    if action == "verify":
        receipt_value, problem = _coerce(receipt, "receipt", {})
        if problem:
            return _err("bad_input", problem)
        payload = None
        if evidence is not None:
            payload, problem = _coerce(evidence, "evidence", None)
            if problem:
                return _err("bad_input", problem)
        return verify_receipt(receipt_value, payload)
    if action == "remember":
        return remember_lesson(memory, lesson)
    if action == "recall":
        return recall_lessons(memory, text, limit_i)
    if action == "ask":
        return _ask(text, snapshot, gap, evidence, memory, lesson,
                    receipt, limit_i, surface, runner, board,
                    transport, sender, clock)
    return _err("bad_input",
                "action must be status|gaps|experiment|run|live_run|"
                "propose|evaluate|promotion_packet|"
                "review_board|review_board_import|"
                "board_transport_encode|"
                "board_transport_decode|"
                "board_transport_receipt|"
                "board_delivery_deliver|board_delivery_status|"
                "board_delivery_replay_plan|board_delivery_ack|"
                "board_delivery_reconcile|"
                "board_delivery_reconcile_verify|"
                "board_delivery_remediation_plan|"
                "board_delivery_remediation_verify|"
                "board_delivery_remediation_execute|"
                "board_delivery_remediation_execute_verify|"
                "board_delivery_remediation_execute_audit|"
                "board_delivery_remediation_execute_watch|"
                "board_delivery_remediation_execute_audit_verify|"
                "board_delivery_remediation_execute_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "verify|remember|recall|ask")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "self_evolving_dev",
        description=(
            "Self-evolving Dev: discover capability gaps from a "
            "registry/graph/proof snapshot, design falsifiable "
            "experiments, run bounded deterministic baseline-vs-"
            "candidate trials, run live experiments whose cases "
            "are derived from an allowlisted public JSON source "
            "(PyPI package or GitHub repo; proof_level=live only "
            "on a successful real fetch, rung-down inconclusive "
            "otherwise), propose candidate changes, evaluate "
            "baseline-vs-candidate integer trial evidence (hard "
            "minimum-trials floor, proposal-receipt and exact-head "
            "SHA binding) with regression/breaker/proof gates, "
            "assemble a promotion packet (evaluator evidence, "
            "live/fixture proof level, exact-head measurement "
            "requirement, breaker cases, census recount, "
            "risk/rollback, reviewer checklist; missing evidence "
            "named inconclusive), convene a review board over a packet "
            "(Author/Reviewer/Breaker seats, per-requirement "
            "verdicts bound to packet hash and exact head, quorum "
            "floor of two non-author approvals incl. one breaker, "
            "author never breaks their own packet, dissent "
            "hash-chained and blocking, stale-head verdicts "
            "invalidated, tamper-evident export/import verified "
            "by recomputation; strongest decision "
            "promote_to_review), transport that board between "
            "hosts as a hash-verified envelope (packet hash, "
            "exact head, board-state hash, sender, sequence "
            "chain, expiry; chunk codecs for file/http/"
            "telegram/whatsapp-sized messages; decode re-runs "
            "board rules before applying, duplicate/replay/"
            "out-of-order/expired/stale named, ack/nack "
            "receipts, dissent preserved; codec and plan only, "
            "no external send, encoded is not handed off is "
            "not received is not applied), deliver that board "
            "only through a sender callable injected in code "
            "per channel under a grant bound to envelope hash/"
            "recipient/channel plus sender/recipient/channel "
            "allowlists (hash-chained chunk receipts, ack "
            "timeout and bounded retry on an injected clock, "
            "partial delivery and dead letters named with a "
            "replay plan, fixture evidence never advances "
            "proof past encoded; status/replay-plan pure "
            "reads over POST, deliver/ack POST writes), "
            "reconcile a whole board delivery ledger as a "
            "pure read (every record re-verified by "
            "recomputation; duplicate identities, sequence "
            "conflicts, fixture proof claims, proof without "
            "a verified ack, dead-letter pairing, stale "
            "pending acks and expected-target gaps named in "
            "a closed vocabulary; verify re-derives and "
            "names drift; observation upgrades no proof), plan remediation for reconcile findings as a pure read (ordered owned steps in a closed vocabulary; resend/replay steps still require strict authorization and a sender injected in code; an ack is not the finding fixed until re-reconciled; verify re-derives and names drift), execute only the authorized replay/deliver remediation steps through the injected sender under strict-boolean authorization plus a fresh grant/allowlists (supplied plan hash-verified and re-derived first, other steps skipped named with records intact, plain words/HTTP cannot authorize or send, ack is evidence never the finding fixed, post-execution re-reconcile in the receipt), "
            "verify unsigned tamper-evidence receipts, and "
            "recall hash-chained "
            "learned lessons. Plain words: 'what capability gaps "
            "should we fix next', 'design an experiment for this "
            "gap', 'run the experiment trials', 'run a live "
            "experiment on this package', 'propose a candidate "
            "fix', 'transport the review board envelope', "
            "'receive the board transport envelope', "
            "'evaluate this "

            "evidence', 'assemble the promotion packet', 'convene the review "
            "board', 'what "
            "did we learn last time'. Proposes, runs bounded "
            "trials and evaluates only -- never silently merges "
            "and never claims unproven gains; strongest verdict is "
            "promote_to_review."),
        capability=Capability.AGENT_PLAN,
        action_capabilities={
            name: Capability.AGENT_PLAN for name in (
                "status", "gaps", "experiment", "run", "live_run",
                "propose", "evaluate", "promotion_packet",
                "review_board", "review_board_import",
                "board_transport_encode",
                "board_transport_decode",
                "board_transport_receipt",
                "board_delivery_deliver",
                "board_delivery_status",
                "board_delivery_replay_plan",
                "board_delivery_ack",
                "board_delivery_reconcile",
                "board_delivery_reconcile_verify",
                "board_delivery_remediation_plan",
                "board_delivery_remediation_verify",
                "board_delivery_remediation_execute",
                "board_delivery_remediation_execute_verify",
                "board_delivery_remediation_execute_audit",
                "board_delivery_remediation_execute_watch",
                "board_delivery_remediation_execute_audit_verify",
                "board_delivery_remediation_execute_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
                "verify", "remember", "recall", "ask")
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["registry.snapshot", "graph.declarations",
                       "experiment.spec", "live.public-json",
                       "proof.evidence", "promotion.packet-spec",
                       "review.board-spec",
                       "review.board-bundle",
                       "review.board-envelope",
                       "review.board-chunks",
                       "review.board-ledger",
                       "review.board-delivery-grant",
                       "review.board-delivery-record",
                       "memory.lessons"],
            "outputs": ["capability.gap-report",
                        "experiment.design",
                        "experiment.run-receipt",
                        "experiment.live-run-receipt",
                        "candidate.proposal",
                        "evaluation.receipt",
                        "promotion.packet",
                        "review.board-decision",
                        "review.board-bundle",
                        "review.board-envelope",
                        "review.board-chunks",
                        "review.board-transport-receipt",
                        "review.board-delivery-record",
                        "review.board-delivery-receipts",
                        "review.board-dead-letter",
                        "review.board-delivery-reconcile",
                        "review.board-delivery-remediation",
                        "review.board-delivery-remediation-execution",
                        "review.board-delivery-remediation-execute-audit",
                        "review.board-delivery-remediation-execute-watch",
                        "review.board-delivery-remediation-execute-watch-delivery",
                        "review.board-delivery-remediation-execute-watch-delivery-audit",
                        "memory.lessons"],
            "cost": ["local", "net.out"],
            "latency": ["local", "network"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|gaps|experiment|run|live_run|"
                      "propose|evaluate|promotion_packet|"
                      "review_board|review_board_import|"
                      "board_transport_encode|"
                      "board_transport_decode|"
                      "board_transport_receipt|"
                      "board_delivery_deliver|"
                      "board_delivery_status|"
                      "board_delivery_replay_plan|"
                      "board_delivery_ack|"
                      "board_delivery_reconcile|"
                      "board_delivery_reconcile_verify|"
                      "board_delivery_remediation_plan|"
                      "board_delivery_remediation_verify|"
                      "board_delivery_remediation_execute|"
                      "board_delivery_remediation_execute_verify|"
                      "board_delivery_remediation_execute_audit|"
                      "board_delivery_remediation_execute_watch|"
                      "board_delivery_remediation_execute_audit_verify|"
                      "board_delivery_remediation_execute_watch_delivery|"
                      "board_delivery_remediation_execute_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit|"
                      "board_delivery_remediation_execute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch|"
                      "verify|"
                      "remember|recall|ask",
            "text": "str — plain-word request or recall query",
            "snapshot": "object|JSON — {tools, goals, "
                        "failed_requests} registry/graph/proof "
                        "snapshot",
            "gap": "object|JSON — one gap from the gaps action",
            "evidence": "object|JSON — {proposal_id, proposal, "
                        "proposal_receipt, head_sha, baseline"
                        "{successes,trials}, candidate{successes,"
                        "trials,head_sha,proof_level,"
                        "regression_failures,breaker_failures}, "
                        "proof_required, minimum_trials>=floor}",
            "memory": "list|JSON — caller-owned learned lessons",
            "lesson": "object|JSON — {evaluation, "
                      "evaluation_receipt, gap_kind, subject, "
                      "capabilities}",
            "receipt": "object|JSON — receipt to verify",
            "runner": "object|JSON — run: {proposal_id, proposal, "
                      "proposal_receipt, head_sha, baseline, "
                      "candidate, cases, rounds, seed, "
                      "proof_required, minimum_trials>=floor, "
                      "candidate_head_sha}; live_run: {source: "
                      "{kind: pypi_package, package} | {kind: "
                      "github_repo, owner, repo}, checks, baseline, "
                      "candidate, timeout_seconds, max_bytes, "
                      "proposal binding as run} allowlisted "
                      "templates only, never a caller URL or "
                      "caller code",
            "packet": "object|JSON — promotion_packet spec: "
                      "{proposal_id, gap, evidence (recomputed; "
                      "supplied evaluation alone cannot promote), "
                      "run, receipt, source, proof_required, "
                      "exact_head {candidate_head_sha, base_sha, "
                      "measured_head_sha, measurement_ref}, "
                      "census {before, after, "
                      "recount_head_sha, expected_tool_delta}, "
                      "breaker_cases, changed_files, tests, "
                      "risk {level, blast_radius, surfaces, "
                      "rollback, mitigation}}; missing evidence "
                      "is named inconclusive, merge is never "
                      "authorised",
            "board": "object|JSON — review_board spec: "
                     "{packet|packet_spec, packet_receipt, "
                     "author, roster [{name, role author|"
                     "reviewer|breaker}], quorum "
                     "{min_approvals>=2, "
                     "min_breaker_approvals>=1}, verdicts "
                     "[{reviewer, decision approve|"
                     "changes_requested|reject|abstain, "
                     "head_sha, packet_hash|packet_id, "
                     "requirements {id: pass|fail|abstain}, "
                     "note}], current_head_sha}; "
                     "review_board_import: {bundle, "
                     "current_head_sha} verified by "
                     "recomputation; merge never authorised",
            "transport": "object|JSON — board_transport_encode: "
                         "{bundle|board, sender {name, host?}, "
                         "recipient?, sequence, "
                         "previous_envelope_hash (required "
                         "sequence>1), issued_at?, expires_at?|"
                         "ttl_seconds, channels [file|http|"
                         "telegram|whatsapp], chunk_size?} "
                         "hash-verified envelope + chunk "
                         "codecs + plan, no external send, "
                         "proof encoded only; "
                         "board_transport_decode: {envelope|"
                         "chunks|chunk_text, receiver, "
                         "received_at?, current_head_sha?, "
                         "ledger {last_sequence, "
                         "seen_envelope_hashes, applied, "
                         "last_envelope_hash}} re-runs board "
                         "rules, named duplicate/replay/"
                         "out-of-order/expired/stale outcomes, "
                         "ack/nack receipt, proof received "
                         "until accepted=applied; "
                         "board_transport_receipt: {envelope, "
                         "handoff {channel, external_ref, at, "
                         "by} claim-unverified | receipt} "
                         "proof handed_off/received/applied "
                         "never blurred; "
                         "board_delivery_deliver: {envelope, "
                         "channel file|http|telegram|whatsapp, "
                         "grant {granted_by=sender, scope "
                         "board_delivery, envelope_hash, "
                         "recipient, channels, expires_at}, "
                         "allowed_senders, allowed_recipients, "
                         "allowed_channels, policy "
                         "{max_attempts 1..5, "
                         "ack_timeout_seconds, backoff bounds, "
                         "require_ack}, replay_of?} with sender "
                         "seam and clock injected in code only, "
                         "never JSON; hash-chained chunk "
                         "receipts, partial/dead-letter named, "
                         "fixture never advances proof; "
                         "board_delivery_status/"
                         "board_delivery_replay_plan: {record, "
                         "envelope?, now?} pure reads; "
                         "board_delivery_ack: {record, "
                         "envelope, ack} verified ack, late "
                         "ack named ack_timeout; "
                         "board_delivery_reconcile: {records "
                         "[<=256], envelopes?, expected? "
                         "[{recipient, channel, "
                         "envelope_hash?}], "
                         "stale_after_seconds?, now?} pure "
                         "read over POST, closed-vocabulary "
                         "findings, hash receipt + escaped "
                         "digest; "
                         "board_delivery_reconcile_verify: "
                         "{reconcile, records, envelopes?} "
                         "re-derives and names drift; board_delivery_remediation_plan: {records [<=256], envelopes?, expected?, stale_after_seconds?, max_steps? 1..512, now?} pure read over POST, closed-vocabulary steps, hash receipt + escaped digest, executes nothing; board_delivery_remediation_verify: {remediation, records, envelopes?} re-derives and names drift; board_delivery_remediation_execute: {records, envelopes, expected?, remediation?, authorized=true (strict boolean), grants, allowed_senders/recipients/channels, policy?, chunk_size?, now?} POST-only write, sender injected in code only, hash receipt + records_after; board_delivery_remediation_execute_verify: {execution, records_after, envelopes?} pure read re-deriving receipt + post-execution reconcile; board_delivery_remediation_execute_audit: {execution, records_after, envelopes?, grant_evidence?} pure read re-deriving hash chain/recount/grant-allowlist evidence/post-reconcile, closed findings; board_delivery_remediation_execute_watch: {previous, execution, records_after, envelopes?, grant_evidence?} pure read diffing a hash-verified previous audit; board_delivery_remediation_execute_audit_verify: {audit, execution, records_after, envelopes?, grant_evidence?} pure read re-deriving the audit; board_delivery_remediation_execute_watch_delivery: {previous, execution, records_after, envelopes?, grant_evidence?, authorized=true (strict boolean), actor, recipients, allowed_recipients/channels, prior_deliveries?, cooldown_seconds?, max_attempts?, now?} POST-only write, sender injected in code only, summary payload only; board_delivery_remediation_execute_watch_delivery_verify: {watch_delivery, previous?, execution?, records_after?, envelopes?, grant_evidence?} pure read re-deriving the delivery receipt; board_delivery_remediation_execute_watch_delivery_audit: {watch_delivery, previous?, execution?, records_after?, envelopes?, grant_evidence?, now?} pure read; board_delivery_remediation_execute_watch_delivery_audit_watch: {audit, watch_delivery, ...} pure read diffing hash-verified previous delivery audit; merge "
                         "never authorised",
            "limit": "int — gaps/lessons returned, 1..50",
        },
        examples=[
            "what capability gaps should we fix next",
            "design an experiment for this gap",
            "run the experiment trials",
            "run a live experiment on this package",
            "propose a candidate fix",
            "evaluate this evidence",
            "assemble the promotion packet",
            "convene the review board",
            "transport the review board envelope",
            "receive the board transport envelope",
            "deliver the board envelope",
            "board delivery status",
            "board delivery replay plan",
            "reconcile board delivery",
            "verify board delivery reconcile",
            "board delivery remediation plan",
            "verify board delivery remediation plan",
            "execute board delivery remediation",
            "verify board delivery remediation execution",
            "audit board delivery remediation execution",
            "watch board delivery remediation execution",
            "what did we learn last time",
        ],
    )
    def self_evolving_dev_tool(action: str = "status", text: str = "",
                               snapshot: Any = None, gap: Any = None,
                               evidence: Any = None,
                               memory: Any = None,
                               lesson: Any = None,
                               receipt: Any = None,
                               runner: Any = None,
                               packet: Any = None,
                               board: Any = None,
                               transport: Any = None,
                               limit: int = 20,
                               sender: Any = None,
                               clock: Any = None) -> dict[str, Any]:
        return self_evolving_dev(
            action=action, text=text, snapshot=snapshot, gap=gap,
            evidence=evidence, memory=memory, lesson=lesson,
            receipt=receipt, runner=runner, packet=packet,
            board=board, transport=transport, limit=limit,
            sender=sender, clock=clock)
