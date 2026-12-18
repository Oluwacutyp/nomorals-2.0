# Slice 86 — `test_store_concurrent_saves_never_raise_and_never_tear` (test_llm_router_failures)

Base: `314d4ef` (slice 85 head), branch `feat/games-classes-improve-slice86`.
Worktree: `~/workspace/nomorals-2.0-gc-s86`. Scratch/probes/logs:
`~/workspace/cap-sweep-scratch/s86/`.

## What the test pins

`tests/test_llm_router_failures.py::test_store_concurrent_saves_never_raise_and_never_tear`
exercises the durable failure store directly (`nomorals.core.failure_store.Store`,
namespace `"llm"`): 8 threads each `save()` a distinct 50-entry batch
(sites `w{k}-0 … w{k}-49`, `k = 0..7`), then asserts no save raised and the
on-disk document is not torn. "Never tear" = no lost entries, no duplicated
entries, no partial/interleaved rows.

## Baseline failure (pristine base, exact output)

```
tests/test_llm_router_failures.py:148: AssertionError
E       AssertionError: assert 400 == 50
```

Full file on the pristine base: **38 passed, 1 failed**
(`tests/test_llm_router_failures.py`, 39 tests).
Reproduced on first run and on the full-file run; the single target test
fails deterministically (`400 == 50` every run).

## Store semantics found (the diagnosis)

`Store.save()` in `nomorals/core/failure_store.py` is **reload-merge-write by
design**, since its first version (slice 7, commit `ad4a40b` — the same commit
that introduced this test):

- under a cross-process file lock it reloads the on-disk document, unions the
  caller's entries with the entries already on disk (dedup by the full
  `(ts, site, exc_type, message)` tuple), sorts by `ts`, prunes to the ring
  cap (default unlimited, `NM_CORE_FAILURES_MAX_ENTRIES` opt-in), and writes
  atomically via temp file + `os.replace`.
- Module docstring / code comment: *"merge any entries a sibling process wrote
  since this process loaded — the caller's ring alone would silently erase them."*

So the store's real contract is **append-per-save with merge, not
last-writer-wins overwrite**. 8 workers × 50 distinct entries = **400 entries
is correct**; 50 would mean 350 entries silently erased — exactly the
lost-update the merge guard exists to prevent.

Corroborating evidence the old `== 50` was never a real guarantee:

1. The merge guard predates the test: both landed in slice 7 (`ad4a40b`);
   the test's expectation contradicted the store from day one.
2. The sibling ledger test in the same file,
   `test_ledger_concurrent_records_no_loss_beyond_cap`, pins the *same* 8×50
   shape as **400 total / 400 records** — the store-level `== 50` contradicted
   the ledger-level pin in its own file.
3. Precedent in the repo: slice 32 (`bf00034`) already fixed this exact test
   in `tests/test_core_error_system_failures.py` with the comment *"Slice 32:
   400, not 50 — Store.save() merges (it never drops a sibling process's
   entries …). The pin is 'never raise and never tear': no errors, no lost or
   duplicated entries. (The 50 this asserted before the merge guard existed
   was last-writer-wins; that semantics is gone.)"* — but the fix was never
   propagated to the mirrored copies (this file, the voice file, and the
   other `*_failures.py` mirrors — see Leftovers).

## Root cause

**The test was wrong, production was right.** No tearing occurs: the flock
serialises the reload-merge-write across threads (each thread opens its own
lock-file handle, so `flock` conflicts even in-process), the merge dedups
identical rows, and the atomic rename means a reader never sees a torn
document.

## The fix (test side, strengthened — not weakened)

`tests/test_llm_router_failures.py`, only the one test changed (no production
code touched, no cap/limit involved):

- Expectation corrected to the real contract: `len(entries) == 400` and
  `total == 400`, with a comment citing the evidence above (merge semantics
  since slice 7, the ledger-level 400 pin, the slice-32 precedent).
- The "never raise and never tear" pins are **stronger than before**:
  - `errors == []` (unchanged),
  - all 400 entries present and unique (`len({site}) == len(entries)`),
  - the exact expected site set (`{w{k}-{i} for k in 0..7, i in 0..49}`) —
    proves no worker's batch was lost and nothing extra appeared,
  - every row intact: each entry's `message` is `boom<i>` matching its site
    suffix and `exc_type` is `ValueError` — proves no partial/interleaved rows.

## Verification

Heavier concurrency probe (scratch, not committed):
`~/workspace/cap-sweep-scratch/s86/probe_concurrency.py` — fresh `NM_HOME`,
direct `Store("llm")` use:

| Probe | Shape | Result |
|---|---|---|
| A | 16 threads × 50 distinct entries | 800 entries, total 800, 800 unique — OK |
| B | 8 threads saving the *identical* 50 entries | 50 entries, total 50, dedup exact — OK |
| C | 8 threads × 20 sequential saves of 25-entry batches overlapping by 5 rows | 3240 entries, total 3240, 3240 unique, no torn rows — OK |

All three probes pass: no loss, no duplicates, no torn rows under heavier
concurrency than the test itself. Production needed no fix.

Target test after the fix: **5/5 passes**.
Full file after the fix: **39 passed, 0 failed** (exit 0), vs 38/39 on baseline.

Neighbours (same 4 files, pristine base vs after fix):

| File | Baseline (base `314d4ef`) | After fix |
|---|---|---|
| `tests/test_llm_router_failures.py` | 38 passed, 1 failed (this test) | 39 passed |
| `tests/test_failures_persistence.py` | 1 failed (`test_store_concurrent_saves_never_raise_and_never_tear`, voice namespace, same `assert 400 == 50` at line 146) | 1 failed — unchanged, pre-existing, out of scope (see Leftovers) |
| `tests/test_slice7_error_system_unification.py` | pass | pass |
| `tests/test_core_error_system_failures.py` | pass (already fixed in slice 32) | pass |

Total across the 4 files: baseline 2 failed / 106 passed; after fix 1 failed
(the pre-existing voice mirror) / 107 passed.

`ruff check tests/test_llm_router_failures.py`: **6 errors before, 6 errors
after — unchanged, all pre-existing** (E402/I001 on the import block at
lines 27–39, untouched by this slice).

Boot check: `NM_HOME=<fresh temp dir> python -m nomorals doctor` —
**exit 0** (~4.5 min wall time; it spends most of it CPU-bound during startup
checks). It prints the `NoMorals Core 0.1.0 profile=workstation` report
(schema v0, 96 pending, read-only; disk ok; native accelerators missing with
pure-Python fallback; no LLM provider configured → scripted mock warning).
`doctor` does **not** print "Devon: ready" and none is claimed here.

## Leftovers

- `tests/test_failures_persistence.py::test_store_concurrent_saves_never_raise_and_never_tear`
  (voice namespace) fails identically on the pristine base (`assert 400 == 50`,
  line 146) with a stale comment claiming "exactly one worker's complete
  snapshot". Same one-test fix as this slice; left for a follow-up slice
  because this slice's scope is the llm file.
- The same stale `assert len(entries) == 50` in
  `test_store_concurrent_saves_never_raise_and_never_tear` exists in ~60
  `tests/test_*_failures.py` mirrors (grep `len(entries) == 50` across
  `tests/`; e.g. `test_llm_brain_failures.py:148`,
  `test_chat_failures.py:143`, `test_arena_failures.py:144`). Slice 32 fixed
  only the core copy; the mirrors were never swept. Each is the same
  evidence-backed test-side fix (400, not 50), but sweeping all of them is a
  separate slice (or several), not this one — and parallel slices may own
  some of those files, so coordinate before sweeping.
- No live-box proof (Telegram/WhatsApp taps, user's Windows box) — VM only,
  as always.
