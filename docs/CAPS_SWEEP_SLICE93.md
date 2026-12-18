# Slice 93: re-pin the owner-role test to the M-9 enumerated contract — owner has no `*`

## What the test pins

`tests/test_policy_grant_h3.py::TestGrantForRole::test_owner_role_is_pinned_full_power`
(Wave H3, `Policy.grant_for_role`) pinned the pre-audit owner semantics:

* `"*" in CapabilitySet.role("owner").patterns`
* under a tight `default_grant` ceiling (`fs.read` only) the owner still
  grants every capability in `Capability.ALL`
* `grant.grants("future.new.capability")` — the wildcard covers extension
  capabilities not in `Capability.ALL`

## Baseline failure (pristine base 6841073, slice-92 head)

```
FAILED tests/test_policy_grant_h3.py::TestGrantForRole::test_owner_role_is_pinned_full_power
    def test_owner_role_is_pinned_full_power(self) -> None:
        self.assertIn("owner", ROLE_PRESETS)
>       self.assertIn("*", CapabilitySet.role("owner").patterns)
E       AssertionError: '*' not found in frozenset({'model.download', 'media.gen',
        'db.admin', 'exec.code', 'sched.write', 'net.out', 'fs.read',
        'social.bulk', 'mem.write', 'social.read', 'sched.read', 'train.gpu',
        'fs.write', 'fs.delete', 'mem.read', 'model.call', 'net.browser',
        'social.dm', 'exec.install', 'train.run', 'db.write', 'agent.spawn',
        'sys.config', 'net.download', 'sys.shutdown', 'mission.start',
        'exec.shell', 'sys.backup', 'social.post', 'db.read'})
tests/test_policy_grant_h3.py:81: AssertionError
```

Full output: `~/workspace/cap-sweep-scratch/s93/baseline_target.txt`.
Production returns the enumerated set `tuple(Capability.ALL)` — 30
capabilities, no `"*"` — so the first assertion fails before the ceiling
and future-capability assertions are even reached.

## The role-model contract evidence (the test is the wrong side)

Production is correct; the test is stale. The M-9 audit fix
(commit `73e1daf`, "Fix audit 2026-12-09", 2026-12-10) deliberately
removed the wildcard from the owner preset:

* `nomorals/core/policy.py`, `ROLE_PRESETS` comment (M-9):
  > Enumerated explicitly (M-9): no `"*"` wildcard. A future extension
  > capability is NOT granted to either role until it is added to
  > `Capability.ALL` and re-audited here. Owner and orchestrator hold
  > exactly the same enumerated set; they differ in provenance (the
  > owner is the operator; the orchestrator is a delegated role) and
  > in that `grant_for_role()` may narrow the orchestrator under a
  > `default_grant` ceiling.
* Same commit changed `"owner": ("*",)` to `"owner": tuple(Capability.ALL)`.
* `Policy.grant_for_role` docstring (same commit):
  > `owner` and `orchestrator` are enumerated explicitly in
  > `ROLE_PRESETS` (M-9) — no `"*"` wildcard, so a future extension
  > capability is not granted until it is added to `Capability.ALL`
  > and re-audited. With no ceiling configured the preset passes
  > through unchanged. With a non-empty ceiling configured, the result
  > is `preset ∩ default_grant`: the ceiling actually narrows the
  > role grant... (The old `"*"` special case that returned the owner
  > preset unchanged is gone with the wildcard itself.)

The H3 test predates that fix and was never updated: its last change is
`e6a9545` (2026-12-08), which is an ancestor of `73e1daf`, and
`73e1daf` does not touch `tests/test_policy_grant_h3.py` at all (its
stat has 0 matches for that file). The new contract is independently
pinned by a passing test from the same audit-fix commit:
`tests/test_audit_fix_policy.py::TestRolePresetsEnumerated::test_owner_and_orchestrator_have_no_wildcard`
(`assertNotIn("*", preset)`, `set(preset) == set(Capability.ALL)`).
Two tests in the repo directly contradicted each other; the M-9 one is
the deliberate, documented, security-audit decision.

## Root cause

Stale test, not a production bug. The H3 test was written when the owner
preset was `("*",)` and `grant_for_role` had a `"*"` special case that
returned the owner preset unchanged under any ceiling. Audit M-9 removed
both — a future capability must not be auto-granted to the most powerful
role until it is added to `Capability.ALL` and re-audited — but the H3
test kept pinning the removed semantics. No production code was changed
in this slice.

## The fix (test side, re-pin — not a weakening)

`tests/test_policy_grant_h3.py` only; production untouched. The old
expectation was never a live guarantee after the audit fix, so the
replacement assertions are the contract's own assertions, with a comment
in the test citing the evidence above:

* Module docstring bullet updated: owner is full *enumerated* power
  (M-9) — no wildcard, narrowed by a ceiling like every role, future
  capabilities not granted until added and re-audited.
* `test_owner_role_is_pinned_full_power` (name kept for traceability to
  the slice-69 record) now pins M-9:
  * `"*" not in CapabilitySet.role("owner").patterns`
  * `set(patterns) == set(Capability.ALL)`
  * with no ceiling, the owner still grants every capability in
    `Capability.ALL` (full power preserved)
  * under a tight `fs.read` ceiling the owner is narrowed to the ceiling
    (`fs.read` granted; `exec.shell` and `sys.shutdown` denied)
  * `grant.grants("future.new.capability")` is `False` — the deliberate
    M-9 denial, not an oversight
* `test_ceiling_applies_to_every_known_role`: removed the now-dead
  `if "*" in ...: continue` skip (no role carries `"*"` since M-9), so
  the ceiling-escape check now covers owner too. This strengthens the
  test; it was already passing before.

No cap/limit was touched. No assertion was deleted to make the test
pass: each old assertion is replaced by the corresponding M-9 assertion
(`assertIn("*")` → `assertNotIn("*")` + enumerated-set equality;
"never narrowed" → "narrowed to the ceiling"; "future capability
granted" → "future capability denied until re-audited").

## Before / after test numbers

Neighbour set (slice 69's 9 routine/policy/clock files, 193 tests
collected): `test_tool_registry_routine.py`, `test_routines.py`,
`test_audit_fix_policy.py`, `test_core_policy_failures.py`,
`test_policy_grant_h3.py`, `test_pass84_routine_flag.py`,
`test_argument_bound_policy.py`, `test_no_direct_clock.py`,
`test_audit_fix_docs.py`.

| Suite | Before (base 6841073) | After |
|---|---|---|
| `test_owner_role_is_pinned_full_power` | FAIL (`'*' not found in ...`) | PASS |
| `tests/test_policy_grant_h3.py` (27 tests) | 26 passed, 1 failed | 26 passed, 1 failed (only the other slice's explicit-override failure remains) |
| Neighbours (9 files, 193 tests) | 190 passed, 3 failed | 191 passed, 2 failed |

The 2 remaining neighbour failures are the other slices' work,
unchanged by this slice (they failed identically at baseline):

* `test_policy_grant_h3.py::TestPermissionGradient::test_explicit_override_bypasses_confirmation_gate`
  — explicit override does not bypass the confirmation gate.
* `test_no_direct_clock.py::test_no_direct_clock_reads_grow` — the
  tests-only clock ratchet fails on test files outside its baseline.

Note: slice 69 recorded a fourth failure,
`test_store_concurrent_saves_never_raise_and_never_tear`, at its base
`b88cb6e`; on this base it passes (slices 86–88 fixed it), so the
baseline here is 190/3, not 189/4.

Logs: `~/workspace/cap-sweep-scratch/s93/baseline_neighbours_summary.txt`
(baseline FAILED lines),
`~/workspace/cap-sweep-scratch/s93/after_neighbours_full.txt`
(after: `2 failed, 191 passed`),
`~/workspace/cap-sweep-scratch/s93/after_target_full.txt`.

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp dir
`~/workspace/cap-sweep-scratch/s93/nm_home`): **exit code 0**.
Full output: `~/workspace/cap-sweep-scratch/s93/doctor.txt`.
What it actually printed (no "Devon: ready" — `doctor` does not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96 pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 95.1 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft).

## Ruff

`ruff check tests/test_policy_grant_h3.py`: all checks passed, before
(checked against the base file content) and after. No production file
touched.

## Leftovers

* The 2 remaining neighbour failures above belong to other slices
  (explicit-override confirmation bypass; tests-only clock ratchet
  drift) — out of scope here.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
