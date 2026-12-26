# Suite runtime (measured, not guessed)

## Runner (Reliability Batch A)

The canonical runner is **pytest** over `tests/`, sharded
deterministically by file in CI (2 shards). `unittest discover` only
executed `TestCase` classes and silently never ran ~15k collected
plain-function tests; pytest executes both populations, and each CI
shard records its executed-vs-collected counts.

## Current measured shape

- **Date:** 2026-12-24, wave-76 working tree
- **Test files:** 3,096 (`tests/test_*.py`)
- **Test functions:** 61,667 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo :** 2,935,525 non-blank, non-comment lines across 7,202 files (1,967,498 lines in `nomorals/` across 4,063 files)
- **Tool census:** 1188 tools (measured live 2026-12-23 wave-29
  integrator, isolated venv): 1188 names, 0 failed
  modules, 83 needs-brain; 254 `nm` CLI
  commands / 131 aliases; 1016 chat commands (566 public) — pinned in
  `tests/registry_census.py`, proven live by
  `tests/test_audit_fix_policy.py`, and every count on this page is
  re-derived by `tests/test_stale_numbers.py`. (History: 814 on
  2026-11-29, 820 on 2026-12-10 at `e6a9545`; a bare venv without
  numpy/Pillow reads low — 789 names with 19 failed modules measured
  2026-12-09.)
- **Proof alert delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch` compares one audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; verify re-derives; receipt-only no external send, ack never a fix, fixture never live; plain-word + endpoint GET pure-read parity); recount delta-derived (+8 tests, +874 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit` read-only audits watch-delivery receipts/chains (hash-chain + envelope recomputation, expected envelopes/severity routing re-derived from the hash-verified watch receipt + allowlist policy, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown, channel allowlist, no_change-quiet, fixture-as-live and ack-as-fixed critical findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped digest, unkeyed hash receipt + verify re-derives and refuses forged authority; plain-word + endpoint GET pure-read parity, audit sends/appends nothing, ack never a fix, fixture never live); recount delta-derived (+10 tests, +1,385 net Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch` compares one watch-delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; current audit hash-verified or re-derived, verify re-derives events from bound snapshots, receipt-only no external send, ack never a fix, fixture never live; plain-word + endpoint GET pure-read parity); recount delta-derived (+11 tests, +928 counted Python lines, +556 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,265 counted Python lines, +728 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audits audit-watch-delivery receipts/chains (hash-chain + envelope recomputation, expected envelopes/severity routing re-derived from the hash-verified audit-watch receipt + allowlist policy, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown incl. cooldown-skip-without-attempt, channel allowlist, no_change-quiet, fixture-as-live and ack-as-fixed critical findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped digest, unkeyed hash receipt + verify re-derives and refuses forged authority; plain-word + endpoint GET pure-read parity, plan/deliver POST-only preserved, audit sends/appends nothing, ack never a fix, fixture never live); recount delta-derived (+10 tests, +1,410 counted Python lines, +877 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` compare one audit-watch-delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; current audit hash-verified or re-derived from the audit-watch receipt + allowlist policy + delivery receipts else named rung_down with comparison not claimed, verify re-derives events from bound snapshots and refuses forged authority, receipt-only no external send, ack never a fix, fixture never live, unkeyed sha256 consistency not authenticity; plain-word + endpoint GET pure-read parity, plan/deliver POST-only preserved); recount delta-derived (+11 tests, +979 counted Python lines, +567 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` compare one audit-watch-delivery-audit-watch-delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down; current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else named rung_down with comparison not claimed, verify re-derives events from bound snapshots and refuses forged authority, receipt-only no external send, ack never a fix, fixture never live, unkeyed sha256 consistency not authenticity; plain-word + endpoint GET pure-read parity, plan/deliver POST-only preserved); recount delta-derived (+11 tests, +1,041 counted Python lines, +596 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,266 counted Python lines, +788 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of the audit-watch-delivery-audit-watch-delivery-audit-watch delivery receipts: every receipt hash/chain link and envelope hash recomputed, expected envelopes/severity routing re-derived from the hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, channel allowlist, no_change quiet, fixture-as-live and ack-as-fixed critical findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped digest rendering, unkeyed sha256 audit receipt (consistency, not authenticity) with verify re-deriving counts and refusing forged authority; audit sends/appends nothing, plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+10 tests, +1,475 counted Python lines, +897 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, receipt-only, no scheduler/persistence/external send, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +1,070 counted Python lines, +605 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,299 counted Python lines, +818 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch delivery receipts: every receipt hash/chain link and envelope hash recomputed, expected envelopes/severity routing re-derived from the hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, channel allowlist, no_change quiet, fixture-as-live and ack-as-fixed critical findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped digest rendering, unkeyed sha256 audit receipt (consistency, not authenticity) with verify re-deriving counts and refusing forged authority; audit sends/appends nothing, plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+10 tests, +1,521 counted Python lines, +916 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, receipt-only, no scheduler/persistence/external send, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +985 counted Python lines, +568 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named, bounded retry after cooldown) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,228 counted Python lines, +726 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch delivery receipts: every receipt hash/chain link and envelope hash recomputed, expected envelopes/severity routing re-derived from the hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, channel allowlist, no_change quiet, fixture-as-live and ack-as-fixed critical findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped digest rendering, unkeyed sha256 audit receipt (consistency, not authenticity) with verify re-deriving counts and refusing forged authority; audit sends/appends nothing, plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+10 tests, +1,484 counted Python lines, +863 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, receipt-only, no scheduler/persistence/external send, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +992 counted Python lines, +571 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named, bounded retry after cooldown) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,207 counted Python lines, +733 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch delivery receipts: every receipt hash/chain link and envelope hash recomputed, expected envelopes/severity routing re-derived from the hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, channel allowlist, no_change quiet, fixture-as-live and ack-as-fixed critical findings in a closed vocabulary, secret-shaped evidence refused without echo, escaped digest rendering, unkeyed sha256 audit receipt (consistency, not authenticity) with verify re-deriving counts and refusing forged authority; audit sends/appends nothing and no sender is called, plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+10 tests, +1,374 counted Python lines, +840 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, receipt-only, no scheduler/persistence/external send, no sender called, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +1,006 counted Python lines, +582 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named, bounded retry after cooldown) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,218 counted Python lines, +740 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch delivery receipts: hash-chain/envelope recomputation, expected envelopes/severity routing re-derived from the hash-verified watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings vocabulary, secret-shaped evidence refused without echo, escaped digest, unkeyed sha256 audit receipt (consistency, not authenticity), verify re-derives counts refusing forged authority/vocabulary; audit sends nothing, no sender called, fixture never live, ack never a fix; plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence, POST parity, GET text/plan/deliver 405 every casing, plan/deliver POST-only preserved; recount delta-derived (+10 tests, +1,405 counted Python lines, +870 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, receipt-only, no scheduler/persistence/external send, no sender called, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +1,023 counted Python lines, +594 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named, bounded retry after cooldown) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,226 counted Python lines, +746 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery delivery receipts: hash-chain/envelope recomputation, expected envelopes/severity routing re-derived from the hash-verified watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings vocabulary, secret-shaped evidence refused without echo, escaped digest, unkeyed sha256 audit receipt (consistency, not authenticity), verify re-derives counts refusing forged authority/vocabulary; audit sends nothing, no sender called, fixture never live, ack never a fix; plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence, POST parity, GET text/plan/deliver 405 every casing, plan/deliver POST-only preserved; recount delta-derived (+10 tests, +1,423 counted Python lines, +879 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only audit-watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, secret-shaped evidence refused without echo, caps refuse named, receipt-only, no scheduler/persistence/external send, no sender called, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +1,032 counted Python lines, +605 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named, bounded retry after cooldown) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,239 counted Python lines, +754 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery delivery receipts: hash-chain/envelope recomputation, expected envelopes/severity routing re-derived from the hash-verified watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings vocabulary, secret-shaped evidence refused without echo, escaped digest, unkeyed sha256 audit receipt (consistency, not authenticity), verify re-derives counts refusing forged authority/vocabulary; audit sends nothing, no sender called, fixture never live, ack never a fix; plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence, POST parity, GET text/plan/deliver 405 every casing, plan/deliver POST-only preserved; recount delta-derived (+10 tests, +1,430 counted Python lines, +886 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only audit-watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, secret-shaped evidence refused without echo, caps refuse named, receipt-only, no scheduler/persistence/external send, no sender called, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +1,042 counted Python lines, +615 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` turn a hash-verified audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt's events into allowlisted-channel envelopes (severity routing, no_change quiet, below-minimum named) and attempt delivery only through an operator-injected sender: strict-bool authorized/external_authorized, no sender on the tool/endpoint surface so surface deliver is a named rung-down and no external send is claimed, dedupe (delivered envelope never re-sent) and cooldown (recent attempt skipped named, bounded retry after cooldown) without calling the sender, sender exception/invalid named, fixture never live, ack never a fix, hash-chained receipts binding target hash only, verify recomputes chain/envelopes/counts refusing fixture-as-live/ack-as-fixed/forged authority, secret-shaped evidence refused without echo; plain words plan only, plan/deliver POST-only, delivery-verify GET pure-read with capped strict-JSON evidence, POST parity, GET plan/deliver/text 405 every casing); recount delta-derived (+12 tests, +1,250 counted Python lines, +764 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit of audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery delivery receipts: hash-chain/envelope recomputation, expected envelopes/severity routing re-derived from the hash-verified watch receipt + allowlist policy alone, ack/nack/partial/retry/dead-letter completeness, dedupe/cooldown justification, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings vocabulary, secret-shaped evidence refused without echo, escaped digest, unkeyed sha256 audit receipt (consistency, not authenticity), verify re-derives counts refusing forged authority/vocabulary; audit sends nothing, no sender called, fixture never live, ack never a fix; plain words audit/verify only, audit/audit-verify GET pure-read with capped strict-JSON evidence, POST parity, GET text/plan/deliver 405 every casing, plan/deliver POST-only preserved; recount delta-derived (+10 tests, +1,446 counted Python lines, +892 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` + `alert_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only audit-watch over the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit receipts: previous receipt hash-verified strict (tampered state refused named, never compared unverified), thresholds sealed into a hashed spec, closed events baseline/no_change/new_finding/finding_resolved/dead_letter_growth/ack_rate_drop/fixture_as_live/recovered/rung_down, current audit hash-verified or re-derived from the audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch-delivery-audit-watch receipt + allowlist policy + delivery receipts else a named rung_down with comparison not claimed, verify re-derives hash/spec seal/snapshot/events and refuses forged authority; fixture≠live, ack≠fixed, unkeyed sha256 consistency not authenticity, secret-shaped evidence refused without echo, caps refuse named, receipt-only, no scheduler/persistence/external send, no sender called, plain words watch/verify only, watch/watch-verify GET pure-read with capped strict-JSON evidence and POST parity, plan/deliver POST-only preserved, GET text/plan/deliver 405 every casing); recount delta-derived (+11 tests, +1,057 counted Python lines, +624 in `nomorals/`), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **How counted:** `scripts/count_lines.py` for lines and
  `grep -rhE '^\s*(async )?def test_' tests | wc -l` for test
  functions — same method `scripts/count_claims.py` uses for the
  README numbers, and `tests/test_stale_numbers.py` asserts the docs
  equal the derived counts, so they cannot drift silently.

## Retired measurement — do not carry forward

The 2026-10-14 run below is retired. It measured the unittest era
(13,279 tests in ~59 minutes, 70 failures/errors) on a tree two months
older than this one. It is kept here as history, not as the current
state:

- **Date:** 2026-10-14
- **Command:** `python3 -u -m unittest discover -s tests -t .`
- **Result:** `Ran 13279 tests in 3524.894s` — **~59 minutes**,
  `FAILED (failures=56, errors=14, skipped=153)`
- **Tree:** T0.1–T0.3 + T0.4's `test_finance_commands` fixes, on the
  `main` branch of this clone. Full log:
  `~/workspace/suite-runs-t04/suite_t04b.log` (kept outside the repo).

The suite was **not green** then: 70 failures/errors were pre-existing
on that tree and unrelated to T0.4 (scattered across routing,
presence/typing, decoder, exporter, and other areas; the two layering
failures are the 226 known violations T1.5/T1.6 will remove, and the two
docs failures were fixed by the T0.3-gap commit). T0.4 records the
runtime honestly rather than claiming green.

## Owed — full sharded pytest run (CR-14)

A full sharded pytest run of the current suite has still never been
recorded green. It is owed, with the exact command below. Do NOT claim
the suite is "tested" (in README, ARCHITECTURE.md, or anywhere else)
until this run lands here with executed/collected/passed/failed/skipped
+ wall time. Until then, do not quote the 59-minute figure or the
70-failure count as the current state; both belong to the retired
measurement above.

Exact command (from the repo root; the suite needs a large TMPDIR —
see "Temp-disk requirement" below — and the optional deps numpy/Pillow
for the full tool census):

```bash
mkdir -p ~/workspace/suite-runs/tmpdir
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest tests -q \
  --junitxml=/tmp/junit-full.xml > ~/workspace/suite-runs/full-run.log 2>&1
echo "exit=$?"
# Sharded form (the CI shape, 2 shards):
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest tests --collect-only -q \
  | grep -oE '^tests/[^:]+\.py' | sort -u > /tmp/all_files.txt
awk 'NR % 2 == 0' /tmp/all_files.txt > /tmp/shard0.txt
awk 'NR % 2 == 1' /tmp/all_files.txt > /tmp/shard1.txt
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest $(cat /tmp/shard0.txt) -q --junitxml=/tmp/junit-s0.xml
TMPDIR=~/workspace/suite-runs/tmpdir python3 -m pytest $(cat /tmp/shard1.txt) -q --junitxml=/tmp/junit-s1.xml
```

Record here when it lands: date, HEAD, executed, collected, passed,
failed, errors, skipped, wall time per shard, and the log path. The
duplicate-definition gate and the tool-census pin added 2026-12-09
(`tests/test_audit_fix_docs.py`, `tests/test_audit_fix_policy.py`) are
part of the suite that run must execute.

## Migration repair — blessing an edited migration (CR-12 follow-up)

The runner refuses to boot when an already-applied migration was edited.
The CR-12 fix itself rewrote migration 0011 in place, so every database
that applied the old v11 (stored legacy hash `5e780202d4110b9e`) refused
to migrate at all. Two repair paths exist; both record reason + operator
in `schema_migrations_audit` and neither weakens the guard generally:

- **Automatic, v11 only:** `MigrationRunner.apply_all` blesses exactly
  the known CR-12 edit (verified old-v11 hash, repaired copy-across fn,
  `achievements` / `game_stats` already in the new schema) via the
  audited `repair()` path. Any other mismatch still refuses loudly.
  The old v11 already dropped those rows when it first ran, so this
  un-bricks boot — it does not recover the dropped rows.
- **Explicit, any migration:** `scripts/migrate_repair.py --db <path>
  --reason <why> [--operator <who>]` calls
  `MigrationRunner.repair(MIGRATIONS, reason=..., operator=...)` and then
  runs the pending migrations. `--db` defaults to `NM_DB_PATH`, else
  `~/.nomorals/data/nomorals.db`, else `<repo>/data/nomorals.db`.
  On Windows, for the default database:

  ```powershell
  .\venv\Scripts\python.exe scripts\migrate_repair.py --reason "CR-12 v11 rewrite"
  ```

  Stop the bot first, and back the `.db` file up (plus `-wal`/`-shm`
  sidecars) before running it.

## Stated budget

**90 minutes.** Enforced by `timeout-minutes: 90` on the CI suite step
(`.github/workflows/ci.yml`). A run exceeding 90 minutes fails the
budget — it is not merely slow. Measured 59 minutes on 2026-10-14
leaves ~50% headroom — against the retired population, not the current
one.

## Temp-disk requirement

The suite writes a lot of temp files (~175 MB during the measured run).
On machines where `/tmp` is a small tmpfs (this dev box: 512 MB), the
first full-suite attempt died from `/tmp` exhaustion with no summary
line (`database or disk is full`, log ending mid-line). Run with
`TMPDIR` pointed at a large disk:

```bash
mkdir -p ~/workspace/suite-runs-t04/tmpdir
TMPDIR=~/workspace/suite-runs-t04/tmpdir python3 -m pytest tests
```

## What T0.4 actually found

The brief's assumed cause — "minutes-long ML training" in the finance
tests — did **not** reproduce in this tree: `tests/test_finance_commands.py`
runs in ~7 s. What was actually stale was the strategy registry: the
strategy zoo grew 9 → 16, so two tests asserting the old count failed.
T0.4 fixed the tests to derive from `list_strategies()` (set-based),
added the 7 missing strategy blurbs, and recorded this measured
runtime instead of inventing a "minutes" claim.


## Campaign — current state (2026-12-25, wave 75)

Status: **NOT GREEN — extended campaign complete 204/204 chunks.**
Per-wave reports are not kept in the repo; this is the living record.

Extended campaign (`--extend-plan`, coverage 2,947/2,947 files
exactly once): **204/204 chunks, 2,947/2,947 files, executed
61,831, passed 60,016, failed 709, errors 44, skipped 1,062**
at wave-71 close (failure nodes 753, 114 failed chunks).
Wave 72: targeted audit of the 111 recorded nodes in the 48
smallest-failure chunks — 104 already pass isolated, 1 skipped
(optional dep), 6 root-fixed in tree. In-campaign re-run of 11
of those chunks (base `a9a6826b` + wave-72 fixes snapshot):
5 passed, 6 failed, failure nodes 24 -> 10 in those chunks.
Remaining 37 selected chunks are queued for resume re-run;
recorded totals above still carry pre-fix classes until they
land. Full-suite green still owed, not claimed.
Wave 73: targeted audit of the 87 recorded nodes in the 37
queued chunks — 86 pass isolated, 1 renamed/fixed since
recording. In-campaign re-run of 18 of those chunks (base
`8c2efa93` snapshot, parallel 3): 14 passed, 4 failed,
failure nodes 30 -> 16 in those chunks (system-profile lane
budget reclassification 11, confidence 3, buttons 1,
coremind fastpath 1 — all root-fixed in tree, verified
targeted under `NM_CPU_BUDGET=1`, not yet re-run
in-campaign). Remaining 19 selected chunks queued for
resume re-run. Full-suite green still owed, not claimed.
Wave 74: targeted audit of the 57 recorded nodes in the 19
queued chunks — 56 pass isolated, 1 skipped (optional
cryptography extra). In-campaign re-run of those 19 chunks
(base `9d6bf8ab` snapshot, parallel 3): 15 passed, 4 failed
1 node each (caps registry import-order, cognition copyable
verbs, bridge Go-toolchain probe, browser relaunch race —
all root-fixed in tree, verified targeted, not yet re-run
in-campaign). Campaign totals now: executed 61,832, passed
60,095, failed 628, errors 44, skipped 1,065. Remaining
failed chunks/nodes beyond the selected set still queued
for resume. Full-suite green still owed, not claimed.

Wave 75: targeted audit of the 44 recorded nodes in the 20
smallest-failure remaining chunks (<=4 nodes each) — 40 pass
isolated, 4 root-fixed in tree (curator commit-marker ordering
+ responder/tool-loop siblings, edit_engine export pin, silent
cpu_count sizing fallbacks now ledger-recorded). In-campaign
re-run of those 20 chunks (base `c9ab12a7` + wave-75 fixes
snapshot, parallel 3): 17 passed, 3 failed 1 node each
(context data-dir teardown, browser owner/agent state,
sandbox kill-switch count — all 3 pass isolated, chunk-order
pollution queued), failure nodes 44 -> 3 in those chunks.
Campaign totals now: executed 61,840, passed 60,144,
failed 587, errors 44, skipped 1,065. Synced disjoint onto
team main `5a25039d` (PR #2 registry measurement) before push;
its new test file is post-campaign-plan. Remaining failed
chunks/nodes still queued for resume. Full-suite green still
owed, not claimed.

Drill guards: 27 mechanisms, D0 ladder histogram **0 proven
(reference+guard+wiring) / 26 guard_probe_passed /
1 proven-with-gap / 0 failed** fake legs — proven is reserved
for reference+guard+wiring (wiring leg D2, live proof owed),
proofs bound to a per-guard-module build digest (provisional
scope until D1 census identity; digest mismatch/missing =
invalidated_by_build_change, future-dated = unproven_record;
health ok requires proven-or-gap for the current build, so
guard-probe-only reads not-ok) (deploy handshake closed wave 64; clock:
duration-shaped time.time() sites tree-wide 420 -> 182 (wave 65)
-> **0 (wave 66)**, wall-unshaped 1,063 -> 530 ratcheted — mostly
SQL tuple params with no provable column; remaining gap is those
530 unshaped sites, not proven). Wave 87: 1 duration_anchor
crept back — migrated to `time.monotonic()`, back to **0**.
Wave 88 AST context proof (SQL write/read bind params,
epoch-keyed writes, elapsed-vs-stored-epoch — proven from the
syntax tree, never relabelled): wall-unshaped 530 -> **104** -> **94** -> **81** (wave 107:
getattr/IfExp epoch fallbacks, fromtimestamp, params-list,
setdefault-epoch, meta setter, day0), census 8,572 sites —
3,699 monotonic, 4,602 wall-timestamp, 190 wall-datetime,
81 wall-unshaped. Wave 111: epoch containers/tagged stamps/
event epochs/_now proven, in-process TTLs monotonic, slug
uniqueness via uuid — wall-unshaped **0**, duration **0**.

Docs compaction wave 62: `docs/*.md` 536 files/6.80 MB -> 111/1.049 MB;
`docs/` 50.96 MB -> 1.354 MB (benchmark videos deleted, history keeps).
Disk resilience: whole-update preflight (pack+checkout+snapshot+
headroom), own-consumer quotas/cleanup, partial-pull recovery,
low-disk watcher, sparse/shallow route — `/storage disk`. Repo audit:
tracked 384.7 MB, `.git` pack 742 MB (bridge binary churn in history;
history rewrite is an owner decision, not done).

Wave 76 (Stephanie priority pivot: WhatsApp bridge currency):
Baileys 6.7.24 (legacy) -> 7.3.0 exact, whatsmeow
20261102 -> v0.0.0-20261222190848-64f7de68a738, sqlite
v1.64.0; Go biz-node root-fix (whatsmeow adds none for
interactive/native_flow; list product_list not single_select),
plain-word "update" now runs bridge currency + rebuild.
Suite slice: 16 chunks / 68 nodes audited, 10 root-fixed, all
pass isolated (67 passed, 1 skipped); in-campaign re-run of
those chunks paused for the pivot, resume next wave. Campaign
totals unchanged: failed 587, errors 44 — NOT GREEN.

Wave 77: resumed the 16 paused wave-76 chunks in-campaign
(base `3017c641` snapshot, parallel 3): 12 passed, 4 failed
5 nodes; campaign failed 587 -> 524. Then targeted audit of
the 98 recorded nodes in the 18 smallest-failure remaining
chunks (4 residual + 6/7-node chunks) — 90 pass isolated,
8 root-fixed in tree (STT host-state fake leg, Playwright
provision guard/output contract, CDP launch-arg pin, menu
session text-edit gate, peer-bot deferral, media-convert
owner cap seam, observe-mode delivery identity). In-campaign
re-run of those 18 chunks (base + wave-77 fixes snapshot,
parallel 3): 14 passed, 4 failed 5 nodes (chunk-order
pollution class), failure nodes 98 -> 5 in those chunks.
Campaign totals now: executed 61,845, passed 60,303,
failed 431, errors 44, skipped 1,067; 37 failed chunks
remain queued. Node fake leg `TestNodeFakeLeg` (Baileys
7.3.0 builders, offline): 2 passed. Full-suite green still
owed, not claimed.

Wave 78: audited all 475 recorded failing nodes in 3 parallel
isolated groups (~429 pass-equivalent, 8 stale/renamed, ~14
distinct real failures root-fixed in tree: `/ticket` room-reply
lane, menu compact caption budget, pollres self-seeding,
doc20p8 capability registration, browser real-launch skip,
autopost owner-cap seam (default unlimited), community
MODULES 44->45 + `sparks_proof` export, workkind census
remainder, duplicate-class allowlist drift, help menu re-pins).
In-campaign re-run of all 37 bad chunks (snapshot, parallel 3):
25 passed, 12 failed 34 nodes. Campaign totals now: executed
61,848, passed 60,723, failed 34, errors 0, skipped 1,091;
coverage 2,947/2,951 files (4 post-plan files excluded).
Remaining 12 chunks queued (chunk-order pollution, snapshot-env
artifacts, registry `_failed_modules` drift; `shard1-chunk020`
hung and was killed, needs clean re-run). Synced onto team
main `7da24ed5` (PR #11) before push. NOT GREEN, incomplete.

Wave 79 re-run: the remaining 12 chunks re-run in-campaign on
the pushed wave-78 tree (snapshot `9bf27ce0`, parallel 3):
1 passed (`shard4-chunk002`, 9 -> 0), 11 failed 18 nodes.
Campaign totals now: executed 61,848, passed 60,739,
failed 18, errors 0, skipped 1,091; coverage 2,947/2,956
files (9 post-plan files excluded, `--extend-plan` owed).
Residual classes: ci_contract snapshot-env (3), chunk-order
pollution (menus/channels/download/fontstock), registry
`_failed_modules` drift (ws3p1/i18n), vault converge (2),
wave26 JS dedupe, codevideo typography, captcha binder,
provider fallback, computer surface, source growth (2).
NOT GREEN, incomplete.

Wave 80: breaker lanes root-fixed all 18 residual nodes
(ci_contract workflow set + git-absence pin, codevideo small-text
glyph components, wave26 proto field metadata, WA channel note
synchronous, download/vault/menu/captcha/provider seams,
registry failed-module ledger door, computer Go discovery,
fontstock margin/autostock, per-home download-failure ledger
+ legacy `_ledger` live view). `--extend-plan` appended 10
post-plan files as 1 new chunk; in-campaign re-run of the 11
failed chunks + new chunk (snapshot, parallel 3):
**VERDICT GREEN — 205/205 chunks, 2,958/2,958 files,
executed 61,972, passed 60,881, failed 0, errors 0,
skipped 1,091.** Recorded green at wave-80 tree; live proof
with Stephanie still owed (WA buttons tap, sparks, arena).

Census 61,667 test functions / 3,096 test files; commands 1016
(566 public), parity missing 0.
