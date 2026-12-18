# Slice 69: fix `test_no_direct_time_calls_in_wired_files` — remove direct `time.time()` from `nomorals/core/policy.py`

## What the test pins

`tests/test_audit_fix_docs.py::TestInjectableClockInventory::test_no_direct_time_calls_in_wired_files`
(M-7, injectable-clock inventory) reads `nomorals/core/policy.py` and
`nomorals/core/process_isolation.py` as raw text and asserts neither
contains `time.time(` nor `time.monotonic(`, and that each contains
`clock`. The wired files must get time from the injected clock
(`nomorals/core/clock.py`: `SystemClock` / `FakeClock` / any `Clock`
protocol object), never from the wall clock directly — so TTLs, backoffs
and decays are unit-testable at arbitrary speed without patching `time`
globally. No exclusion/allow-list was added and the test was not weakened.

## Baseline failure (pristine base b88cb6e)

```
FAILED tests/test_audit_fix_docs.py::TestInjectableClockInventory::test_no_direct_time_calls_in_wired_files
AssertionError: 'time.time(' unexpectedly found in ... : nomorals/core/policy.py
```

Full output saved at `~/workspace/cap-sweep-scratch/s69/baseline_test.txt`.
`process_isolation.py` already passed (it uses `self._clock` / `_clock.monotonic()`).

## Call sites found in `nomorals/core/policy.py`

Exactly two direct calls, both in the `RoutineGrant` dataclass
(`nomorals/core/policy.py:628,633` at base):

1. `RoutineGrant.__post_init__`: `self.issued_at = time.time()`
2. `RoutineGrant.expired` property: `time.time() > self.issued_at + float(self.ttl_s)`

No other direct time calls exist in this file: no `time.monotonic(`,
no `datetime.now` / `datetime.today` (no `datetime` import at all), no
other `time.` use. The rest of the file already used the injected clock
(`Policy._clock.now()`, `TimedGrant._clock.now()`,
`ExplicitOverride`/`PolicyAuditLog` via `self._clock`).

## Mechanism used (convention followed)

The file's own convention, as used by `Policy.__init__`
(`clock: Any = None` → `self._clock = clock if clock is not None else
SystemClock()`) and by `TimedGrant.__init__`
(`clock: Any = None` → `self._clock = clock or _DefaultClock()`,
where `_DefaultClock = SystemClock`), both reading time via
`self._clock.now()`:

* `RoutineGrant` gained a `clock` field:
  `clock: Any = field(default_factory=SystemClock, repr=False, compare=False)`
  — same `clock=` kwarg name, `SystemClock` default, excluded from
  repr/compare so a grant's value and repr are unchanged by which clock
  object it holds (a `SystemClock` has identity equality, so including it
  in `compare` would have broken grant equality).
* `__post_init__` now sets `self.issued_at = self.clock.now()`; `expired`
  now compares `self.clock.now() > self.issued_at + float(self.ttl_s)`.
* `Policy.mint_routine_grant` now passes `clock=self._clock`, so grants
  minted by a `Policy` share that policy's injected clock (a `FakeClock`
  policy's grants now expire on fake time — previously they silently
  ticked on real time even under a frozen clock). This is the root fix:
  the grant's TTL is now governed by the same clock as the policy that
  minted it.
* `import time` removed — it became unused (ruff clean on the touched
  lines; see below).
* The new comment deliberately avoids writing the literal `time.time(`
  substring: the test is a raw-substring scan of the whole file, so even
  a comment mentioning it would re-fail the test.

Scope stayed at `policy.py` only. `nomorals/tools/registry.py:5495`
constructs a `RoutineGrant` for a dry-run simulation without a clock;
it now simply gets the `SystemClock` default — same behaviour as before
— and was left untouched (out of scope for this slice). No cap/limit was
touched (`ttl_s`/`max_uses` remain `None` = unlimited by default).

## Before / after test numbers

| Suite | Before (base b88cb6e) | After |
|---|---|---|
| `test_no_direct_time_calls_in_wired_files` | FAIL (`time.time(` in `policy.py`) | PASS |
| `tests/test_audit_fix_docs.py` (full file) | 14 passed, 1 failed | 15 passed |
| Neighbours (routine/policy/clock, 9 files, 193 tests collected): `test_tool_registry_routine.py`, `test_routines.py`, `test_audit_fix_policy.py`, `test_core_policy_failures.py`, `test_policy_grant_h3.py`, `test_pass84_routine_flag.py`, `test_argument_bound_policy.py`, `test_no_direct_clock.py` | 188 passed, 5 failed (target test + 4 neighbours below) | 189 passed, 4 failed — the same 4 pre-existing neighbour failures, unchanged |

The 4 neighbour failures are identical before and after (proven by
running the same 9 files in a pristine `b88cb6e` worktree,
`~/workspace/cap-sweep-scratch/s69/base-wt`, baseline log
`~/workspace/cap-sweep-scratch/s69/baseline_neighbours.txt`); none is
caused by this slice:

* `test_core_policy_failures.py::test_store_concurrent_saves_never_raise_and_never_tear` —
  400 entries vs 50 expected (failure-store concurrency/count issue).
* `test_policy_grant_h3.py::TestGrantForRole::test_owner_role_is_pinned_full_power` —
  owner role preset lacks `*` in its patterns.
* `test_policy_grant_h3.py::TestPermissionGradient::test_explicit_override_bypasses_confirmation_gate` —
  explicit override does not bypass the confirmation gate.
* `test_no_direct_clock.py::test_no_direct_clock_reads_grow` — the
  tests-only clock ratchet fails on dozens of test files not in its
  baseline (e.g. `tests/test_agency_expansion.py`, `tests/photo_testkit.py`);
  this slice changed no test files. These are pre-existing leftovers for
  other slices, out of scope here (`policy.py` only).

Neighbour after-run output:
`~/workspace/cap-sweep-scratch/s69/after_neighbours.txt`

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp dir
`~/workspace/cap-sweep-scratch/s69/nm_home`): **exit code 0**.
Full output: `~/workspace/cap-sweep-scratch/s69/doctor.txt`.
What it actually printed (no "Devon: ready" — `doctor` does not print that):

* `NoMorals Core 0.1.0  profile=workstation`
* database: fresh `nm_home/data/nomorals.db`, schema v0 (latest v96, 96 pending, read-only), 0 tables, integrity ok
* executor: 3 process workers, pools on; disk 100.7 GB free, ok
* python 3.12.3, Linux
* Warnings (pre-existing environment notes, not caused by this slice):
  no LLM provider configured — running on the scripted mock provider;
  native accelerators (vecsim/mlptrain/bpe/memextract) not built —
  pure-Python fallback; optional packages missing (yt_dlp, torch,
  transformers, huggingface_hub, peft); pairing php-web rung unavailable;
  several reverse-engineering engines not provisioned on this VM
  (temurin-jdk, ghidra, unblob, binwalk, tshark, frida, gdb).

## Ruff

`ruff check nomorals/core/policy.py` reports one pre-existing SIM103
at line 1255 (`require_bound` early-return in `Policy.check` — outside
this slice's diff hunks, present at base, untouched). No ruff finding on
any line this slice changed.

## Leftovers

* The 4 pre-existing neighbour failures listed above (failure-store
  concurrency count, owner-role `*` pin, explicit-override confirmation
  bypass, tests-only clock ratchet drift) fail identically at base
  b88cb6e — out of scope for this slice (`policy.py` only); each belongs
  to a follow-up slice of its own.
* `registry.py:5495`'s dry-run `RoutineGrant` has no clock to inject
  (the registry has no clock of its own); if the registry ever gains an
  injected clock, pass it there — a follow-up, not this slice.
* Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.
