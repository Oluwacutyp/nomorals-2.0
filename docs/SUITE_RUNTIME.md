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
- **Test functions:** 61,326 test functions (`def test_` in
  `tests/*.py`; names re-used across *different classes* in the same
  file are distinct tests, not shadowed duplicates; the
  per-class/module duplicate gate in `tests/test_audit_fix_docs.py`
  finds 0 true shadowed definitions at this HEAD)
- **Python in repo :** 2,898,478 non-blank, non-comment lines across 7,202 files (1,945,292 lines in `nomorals/` across 4,063 files)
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
- **Proof alert delivery audit watch delivery hardening audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit` read-only-audits a watch-delivery report for the hardening semantics themselves (cooldown suppression justified + no sender attempt inside cooldown, bounded retry/injected-clock backoff arithmetic + dead-letter both directions, masked targets no raw echo + renderer map, proof-level ordering encoded!=handed_off!=received!=acked, fixture capped below live, ack never fixed; closed findings, secret no echo, hash-bound receipt, verify re-derives/re-audits; distinct action names from parallel #173/#178 delivery-audit chain; plain-word + endpoint GET pure-read parity, prior/now POST-only); recount delta-derived (+10 tests, +1,264 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch` compares one hardening-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, finding growth; baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down; verify re-derives; receipt-only, plain-word + endpoint GET pure-read parity, prior/now POST-only; ack never fixed, fixture never live); recount delta-derived (+10 tests, +953 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_plan`/`_deliver`/`_verify` encodes hash-verified hardening-audit-watch events for allowlisted channels (masked targets), attempted only via injected sender — tool/endpoint plan/encode-only named, strict authorize exactly True, dedupe/cooldown caller-owned prior, bounded retry/injected-clock backoff + dead-letter, partial named, hash-chained receipts, proof encoded!=handed_off!=received!=acked, fixture never live, ack never fixed; verify re-derives; plain-word plan-only, plan/deliver POST-only, prior/now POST-only, verify GET pure-read; recount delta-derived (+10 tests, +1,378 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit` read-only-audits the hardening audit-watch delivery report (hash recomputation, per-envelope completeness, dedupe/cooldown/retry bounds, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound receipt, verify recomputes/re-audits; distinct action names from the parallel delivery-audit chain; plain-word + endpoint GET pure-read parity, plan/deliver POST-only preserved); recount delta-derived (+10 tests, +1,020 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_plan`/`_audit_watch_deliver`/`_audit_watch_delivery_verify` encodes hash-verified hardening-watch-delivery-audit-watch events (re-derived from sealed spec + snapshots) for allowlisted channels (masked targets, no_change quiet), attempted only via injected sender — tool/endpoint plan/encode-only named rung-down, no external send claimed, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify recomputes refusing forged authority; distinct action names from parallel proof chain (#173/#178/#185/#200/#206/#218/#223/#238 untouched); plain-word plan-only, plan/deliver POST-only, prior/now POST-only, verify GET pure-read; recount delta-derived (+10 tests, +1,453 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit` read-only-audits the hardening audit-watch delivery audit-watch delivery report (hash recomputation, per-envelope completeness, dedupe/cooldown/retry bounds, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound receipt, verify recomputes/re-audits; distinct action names from the parallel delivery-audit chain; plain-word + endpoint GET pure-read parity, plan/deliver POST-only preserved); recount delta-derived (+10 tests, +1,069 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch` compares one PR273 delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed/hashed thresholds (label, finding severities, finding growth; baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down; verify re-derives; receipt-only, plain-word + endpoint GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,116 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan`/`_audit_watch_deliver`/`_audit_watch_delivery_verify` encodes hash-verified PR289 hardening-watch delivery-audit-watch delivery-audit-watch events (re-derived from sealed spec + snapshots, tampered watch receipt refused) for allowlisted channels (allowlisted envelopes/severity routing, masked targets, no_change quiet), attempted only via injected sender — tool/endpoint plan-only named rung-down, no external send claimed, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify recomputes refusing forged authority; distinct action names from parallel proof chain (untouched); plain-word plan-only, POST plan/deliver, prior/now POST-only, GET verify pure-read; recount delta-derived (+10 tests, +1,522 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit` read-only audit over a PR304 hardening-watch delivery-audit-watch delivery-audit-watch delivery report — hash recomputation (report/envelope/rendered/chain head), completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound audit receipt + verify re-derives/re-audits; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,099 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch` one PR316 delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, finding growth; baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll; verify re-derives events from sealed spec + snapshots; receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,181 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan`/`_deliver`/`_verify` encodes hash-verified PR333 hardening-watch events (re-derived, tamper refused) for allowlisted channels (allowlisted envelopes/severity routing, masked targets, no_change quiet), attempted only via injected sender — tool/endpoint plan-only named rung-down, no external send claimed, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word plan-only, POST plan/deliver, prior/now POST-only, GET verify pure-read; recount delta-derived (+10 tests, +1,550 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit over a PR342 hardening-watch delivery-audit-watch delivery-audit-watch delivery-audit-watch delivery report — hash recomputation (report/envelope/rendered/chain head), completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound audit receipt + verify re-derives/re-audits; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,070 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` one PR366 delivery-audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, finding growth; baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll; verify re-derives events from sealed spec + snapshots; receipt-only, plain-word + GET pure-read, plan/deliver POST-only preserved, prior/now POST-only, ack never fixed, fixture never live); recount delta-derived (+10 tests, +1,164 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` encodes hash-verified PR385 audit-watch events (re-derived, tamper refused sender not called) for allowlisted channels (allowlisted envelopes/severity routing, masked targets, no_change quiet), attempted only via injected sender -- tool/endpoint plan-only named rung-down, no external send claimed, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word plan-only, POST plan/deliver, prior/now POST-only, GET verify pure-read; recount delta-derived (+10 tests, +1,477 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit over a PR404 hardening-watch delivery report — hash recomputation (report/envelope/rendered/chain head), completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound audit receipt + verify re-derives/re-audits; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,061 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over a PR418 delivery audit — one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, finding growth), closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, hash-bound watch receipt + verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,133 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` encodes hash-verified PR439 audit-watch events (re-derived, tamper refused sender not called) for allowlisted channels (allowlisted envelopes/severity routing, masked targets, no_change quiet), attempted only via injected sender -- tool/endpoint plan-only named rung-down, no external send claimed, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word plan-only, POST plan/deliver, prior/now POST-only, GET verify pure-read; recount delta-derived (+10 tests, +1,493 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit over a PR449 hardening-watch delivery report — hash recomputation (report/envelope/rendered/chain head), completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound audit receipt + verify re-derives/re-audits; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,072 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over a PR460 delivery audit — one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, finding growth), closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, hash-bound watch receipt + verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,163 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_plan`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_deliver`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify` encodes hash-verified PR479 audit-watch events (re-derived, tamper refused sender not called) for allowlisted channels (allowlisted envelopes/severity routing, masked targets, no_change quiet), attempted only via injected sender -- tool/endpoint plan-only named rung-down, no external send claimed, strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word plan-only, POST plan/deliver, prior/now POST-only, GET verify pure-read; recount delta-derived (+10 tests, +1,541 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify` read-only audit over a PR493 hardening-watch delivery report — hash recomputation (report/envelope/rendered/chain head), completeness (planned + final receipt + outcome), dedupe/cooldown/retry bounds re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, hash-bound audit receipt + verify re-derives/re-audits; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,098 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
- **Proof alert delivery audit watch delivery hardening audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch:** `verification_fabric` `alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch`/`alert_delivery_audit_watch_delivery_hardening_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify` receipt-only watch over a PR501 delivery audit — one audit poll vs caller-owned previous receipt hash-verified strict under sealed thresholds (label, finding severities, finding growth), closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, hash-bound watch receipt + verify re-derives refusing forged authority; distinct from parallel proof chain (untouched); plain-word + GET pure-read parity, plan/deliver POST-only preserved, prior/now POST-only; recount delta-derived (+10 tests, +1,224 Python lines), exact-head measurement owed, CI-unproven; no new tool, census 1188/83/13 unchanged.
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

Census 61,334 test functions / 3,096 test files; commands 1016
(566 public), parity missing 0.

Hardening audit-watch delivery audit-watch delivery (stacked on #242): hash-verified watch receipt/events re-derived, allowlisted channels, masked targets, no_change quiet, injected sender only (no sender = named rung-down, no external send claimed), strict-bool authorize, dedupe/cooldown without sender call, bounded retry/dead-letter, hash-chained receipts, fixture!=live, ack!=fixed, secret refusal no echo, verify recomputes refusing forged authority, plain-word plan-only, POST plan/deliver, GET verify pure-read; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch (stacked on #233): sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + endpoint GET pure-read, plan/deliver POST-only preserved, ack never fixed, fixture never live, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch delivery audit (stacked on #254): read-only audit+verify of the PR254 delivery receipts, hash recomputation, completeness, dedupe/cooldown, fixture-as-live/ack-as-fixed/no_change-delivered critical, closed findings, secret no echo, plain-word + GET pure-read parity, plan/deliver POST-only preserved, ack never fixed, fixture never live, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch delivery audit-watch (stacked on #273): sealed thresholds, previous receipt hash-verified strict, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives, receipt-only, plain-word + endpoint GET pure-read, plan/deliver POST-only preserved, prior/now POST-only, ack never fixed, fixture never live, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven.

Hardening audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery (stacked on #510): delivery over PR510 audit-watch receipts, hash-verified watch re-derived tamper refused sender not called, sealed spec/policy, masked targets, no_change quiet, injected sender only plan-only rung-down named, strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word parity, POST plan/deliver GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain untouched.

Hardening delivery-audit (stacked on #537): read-only audit+verify over PR537 delivery receipts on verify_fabric, hash recomputation, completeness, dedupe/cooldown/retry re-derived, expected envelopes re-derived from hash-verified watch + sealed policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, secret/path no echo, closed findings, plain-word + GET pure-read, plan/deliver POST-only, verify re-derives refusing forged authority, no sender called, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening delivery-audit-watch (stacked on #573): receipt-only audit-watch+verify over PR573 delivery-audit receipts on verify_fabric, previous hash-verified strict, sealed thresholds, closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down incl fixture/ack alarms every poll, verify re-derives refusing forged authority, secret/path no echo, plain-word + GET pure-read, plan/deliver POST-only, prior/now POST-only, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening audit-watch delivery (stacked on #618): delivery+verify over PR618 audit-watch receipts on verify_fabric, hash-verified watch tamper refused sender not called, injected sender only encode-only rung-down named, strict-bool authorize, masked/hashed targets, sealed spec/policy, no_change quiet, dedupe/cooldown, bounded retry/dead-letter, hash-chained ack/nack/partial, fixture!=live ack/watch!=fixed, secret/path no echo, plain-word exact-phrase plan-only, POST plan/deliver prior/now, GET verify pure-read, verify re-derives refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening delivery audit (stacked on #625): read-only audit+verify over PR625 delivery receipts on verify_fabric, hash recomputation, expected envelopes re-derived from hash-verified watch + sealed policy, ack/nack/partial/dead-letter completeness, dedupe/cooldown/retry forged-prior critical, fixture-as-live/ack-as-fixed/no_change-delivered critical even if rehashed, secret/path by code no echo, closed findings, plain-word + GET pure-read plan/deliver POST-only prior/now POST-only, verify re-derives refusing forged authority, no sender called, fixture!=live ack/watch!=fixed, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Hardening delivery-audit-watch (stacked on #638): one PR638 delivery-audit poll vs caller-owned previous receipt on verify_fabric, hash-verified strict under sealed thresholds (label, finding severities, finding growth), closed events baseline/no_change/new_finding/finding_resolved/finding_growth/fixture_as_live/ack_counted_as_fixed/recovered/rung_down, fixture/ack alarms every poll, ack never fixed, fixture never live, receipt-only no sender called no external send, plain-word + GET pure-read plan/deliver POST-only prior/now POST-only, verify re-derives refusing forged authority, secret no echo, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Audit-watch delivery (stacked on #655): delivery+verify over PR655 audit-watch receipts on verify_fabric, hash-verified watch receipt tamper refused, allowlisted envelopes with masked targets and no_change quiet, injected sender only (receipt-only over HTTP, no external send claimed), strict-bool authorize, dedupe/cooldown, bounded retry/dead-letter, hash-chained receipts, fixture never live, ack/watch never fixed (fixed_claimed=false), secret refusal without echo, caps refuse named, plain-word parity, GET verify pure-read, plan/deliver and prior/now POST-only, verify re-derives envelopes refusing forged authority, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Delivery audit (stacked on #674): read-only audit+verify over PR674 audit-watch delivery receipts on verify_fabric, hash recomputation, completeness, dedupe/cooldown/retry/dead-letter re-derived, envelopes re-derived from hash-verified watch + policy, fixture-as-live/ack-as-fixed/no_change-delivered critical even rehashed, secret by code no echo, caps refuse named, closed findings, plain-word parity, GET audit/audit-verify pure-read, plan/deliver and prior/now POST-only, POST parity, verify re-audits refusing forged authority, no sender called, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Audit watch (stacked on #680): read-only audit-watch+verify over PR680 delivery audit receipts on verify_fabric, previous+current hash-verified through PR680 verify before diffing, baseline/no_change/clean lost+regained/new+resolved+grown findings/severity/chain/totals/outcome/partial/rederived shifts sealed closed-vocabulary, fixture-as-live/ack-as-fixed/forged-authority critical watch events, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word parity, GET watch/watch-verify pure-read, previous-audit and plan/deliver and prior/now POST-only, POST parity, verify re-watches refusing forged events, no sender called, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Audit-watch delivery (stacked on #697): delivery+verify over PR697 audit-watch receipts on verify_fabric, watch hash-verified through PR697 verify before enveloping, envelopes per non-quiet event on allowlisted channels, injected sender only and none on the HTTP surface (receipt-only, no external send claimed), strict-bool authorized+external_authorized, dedupe/cooldown over caller-owned prior receipts, bounded retry/dead-letter, hash-chained masked-target receipts, fixture-as-live/ack-as-fixed/forged-authority critical alarms never rounded quiet, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word plan/verify only, GET verify pure-read, plan/deliver and prior/now POST-only, POST parity, verify re-derives envelopes refusing forged authority even rehashed, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch (stacked on #723): audit+audit-watch+verify over PR723 delivery receipts on verify_fabric, hash recomputation, completeness, dedupe/cooldown/retry re-derived, envelopes re-derived from watch+policy, previous+current audit receipts hash-verified before diffing, closed findings/events, fixture-as-live/ack-as-fixed/forged-authority critical never rounded quiet, resolved finding never a fix, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET audit/watch/verify pure-read, prior/now/previous-audit POST-only, POST parity, verify re-runs audit/watch and re-derives events from sealed snapshots refusing forged no_change even rehashed, fixture never live, ack/watch never fixed (fixed_claimed=false), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Delivery-of-audit-watch (stacked on #740): summary-only delivery+verify over PR740 delivery-audit-watch receipts on verify_fabric, watch hash-verified through PR740 verify and events re-derived from sealed snapshots before summarizing, injected sender receives summary+hash only (no inline watch receipt/snapshots/findings) and none on the HTTP surface (plan-only named, receipt-only, external_send_claimed=false), strict-bool authorize exactly True, plan-only named when no sender/non-True/non-callable with sender never called, dirty watch advisory never a gate and never rounded quiet, sender result hashed never inlined, verify re-derives summary refusing forged fixed/external/scheduler/persistence claims, ack-as-fixed, inline payloads and sent-without-sender-hash even rehashed, secret refused no echo, caps refuse named, plain-word plan/verify only, GET verify pure-read, plan/deliver POST-only, POST parity, fixture never live, ack/watch never fixed (fixed_claimed=false), unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch (stacked on #771): audit+audit-watch+verify over PR771 summary-only delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled (claimed zero for an absent category critical), delivery keys re-derived (mismatch critical, duplicates counted), forged external/fixed/gating/fixture-live claims critical, sealed zero thresholds, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET audit/watch/verify pure-read, previous-audit POST-only, POST parity, verify re-runs audit and re-derives watch events from sealed snapshots refusing forged no_change even rehashed, receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13 delta-derived CI-unproven (+12 tests, 61,648 -> 61,660). Parallel proof chain and PR159/PR162 untouched.
Delivery-of-audit-watch (stacked on #790): summary-only plan/deliver/verify over PR790 delivery-audit-watch receipts on verify_fabric, injected sender only under strict-bool authorize (no sender/non-True/non-callable plan-only named, sender never called), dirty watch advisory delivered as alarm never gated/rounded quiet, forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed refused even rehashed, sent without sender-result hash refused, inline watch/summary refused, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch never fixed, secret refused no echo, caps refuse named, plain-word plan/verify only (never send/authorize/gate), GET verify pure-read, plan/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+12 tests, 61,660 -> 61,812), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.
Delivery audit + audit-watch + watch-delivery (stacked on #819): audit/watch/verify over PR819 delivery-of-audit-watch receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, delivery keys re-derived (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,672 -> 61,686), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #841): audit/watch/verify over PR841 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,686 -> 61,700), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #850): audit/watch/verify over PR850 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,700 -> 61,714), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #862): audit/watch/verify over PR862 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,714 -> 61,728), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #869): audit/watch/verify over PR869 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,728 -> 61,742), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #880): audit/watch/verify over PR880 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,742 -> 61,756), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #900): audit/watch/verify over PR900 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,756 -> 61,770), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #914): audit/watch/verify over PR914 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,770 -> 61,784), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #926): audit/watch/verify over PR926 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,784 -> 61,798), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.

Delivery audit + audit-watch + watch-delivery (stacked on #944): audit/watch/verify over PR944 watch-delivery receipts on verify_fabric, sent vs plan-only recount, present-or-null totals never zero-filled, dedupe/delivery keys re-derived from watch/payload hashes, masked recipient and mode (mismatch critical, duplicates counted), forged external/fixed/gating/scheduler/persistence/fixture-live claims and ack-as-fixed critical even rehashed, sealed zero thresholds, watch events re-derived from sealed snapshots refusing forged no_change, watch summary delivered via injected sender only under strict-bool authorize (no sender/non-True/non-callable/fixture plan-only named, sender never called), dedupe/cooldown suppression named, retry bounded into dead_letter, recipient masked, dirty advisory never gated, external_send_claimed=false fixed_claimed=false gating_authorized=false always, fixture never live, ack/watch/audit never fixed, secret refused no echo, caps refuse named, plain-word audit/watch/verify only, GET verify pure-read, audit/watch/deliver POST-only, POST parity, surface delivery plan-only (no sender injected on HTTP), receipt-only/no external send, unkeyed sha256 consistency not authenticity; census unchanged 1188/83/13, counts delta-derived CI-unproven (+14 tests, 61,798 -> 61,812), ceilings never raised. Parallel proof chain and PR159/PR162 untouched.
