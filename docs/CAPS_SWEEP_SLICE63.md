# CAPS sweep — slice 63: slice-62 leftovers (two `test_storage_failures.py` failures)

Branch: `feat/games-classes-improve-slice63`, base `f13012a` (slice 62 head).
Worktree: `~/workspace/nomorals-2.0-gc-s63`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s63/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_ledger_bounded` (`len(recent_failures(1000)) == 250`, expected 200) | Fixed — **test-side, stale hardcoded cap** (proven by probe). The ledger is unlimited by default since the caps round; the 200 the test asserts is the `NM_CORE_FAILURES_MAX_ENTRIES` knob's value, not a default. Same staleness slice 49 fixed in the three agents failure-ledger files. |
| 2 | `test_scan_storage_subsystem_clean` (6 extra scan findings) | Fixed — **production, 3 real defects + 3 reviewed catches**. Two silent swallows now record to the failure ledger (corrupt backup manifest, vectors fingerprint); `db.fsync_dir`'s close leg was a genuine slice-62-class bug (unwrapped `os.close` failed durable writes); the three cleanup-then-reraise / liveness-probe catches carry the scanner's own reviewed-catch marker. |

Both failures were reproduced on the pristine base first, exactly as
slice 62 left them.

## 1. test_ledger_bounded — the test assumed a hardcoded cap of 200

Baseline (pristine base, alone): **2 failed** in the file
(`test_ledger_bounded`: `len(recent_failures(1000)) == 250`, expected
200; `test_scan_storage_subsystem_clean` — see item 2).
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s63/tmp ~/.venv-s10/bin/python -m pytest tests/test_storage_failures.py -p no:cacheprovider`
(log `logs/baseline_storage_failures.log`).

Root cause, traced with a probe
(`~/workspace/cap-sweep-scratch/s63/probes/probe_s63_ledger_scan.py`,
log `logs/probe_s63.log`):

- Knob unset (the test's environment): `failure_count()=250`,
  `len(recent_failures(1000))=250`, `_max_failures()=0` — the ledger
  keeps everything, by design.
- Knob `NM_CORE_FAILURES_MAX_ENTRIES=200`: `failure_count()=250`
  (the total is preserved), `len(recent_failures(1000))=200` — the
  trim works exactly as specified.
- Knob `=200` with only 50 records: 50 kept, nothing trimmed.

So the production code is correct and the test is stale: it was
written when the ring cap was a hardcoded 200, but the caps round
made the store unlimited by default (`MAX_ENTRIES = 0`) with
`NM_CORE_FAILURES_MAX_ENTRIES` as the user-configurable knob
(`nomorals/storage/failures.py` docstring: "Ring size: unlimited by
default (core round — no silent drop); NM_CORE_FAILURES_MAX_ENTRIES
caps it when set (>0)"; `nomorals/core/limits.py::env_limit` reads
the env fresh on every call, `<= 0` normalizes to unlimited).
Restoring a hardcoded 200 would violate the standing user rule (no
hard caps; any limit user-configurable with unlimited as the
default). Slice 49 already fixed this exact staleness the same way
in `test_agents_cognition_failures.py`,
`test_agents_coremind_failures.py`, and
`test_agents_reasoning_failures.py`.

**Fix (test-side):** `test_ledger_bounded` now takes `monkeypatch`
and pins `NM_CORE_FAILURES_MAX_ENTRIES=200`, with a comment citing
the caps round and slice 49. No production change: the ledger's
unlimited default and the knob behaviour are both proven by the
probe above.

## 2. test_scan_storage_subsystem_clean — six findings, three real defects

Baseline (pristine base, alone): **2 failed** in the file (same run
as item 1). The probe (`probes/probe_s63_ledger_scan.py`, log
`logs/probe_s63.log`) ran the scan and printed exactly what it
flags — the scan list does not include `atomic_write.py`, as slice
62 noted; what it does include, and flags:

| Site | Rule | What it is |
|---|---|---|
| `nomorals/storage/backup.py:670` | E103 | `except (JSONDecodeError, OSError, ValueError): pass` in `BackupManager._recover_manifest` |
| `nomorals/storage/backup.py:819` | E103 | `except (PermissionError, OSError): pass` in `_break_stale_manifest_lock` |
| `nomorals/storage/blob.py:130` | E102 | `except BaseException:` in `BlobStore._atomic_write` |
| `nomorals/storage/db.py:324` | E103 | `except OSError: pass` on the `os.fsync` leg in `fsync_dir` |
| `nomorals/storage/db.py:348` | E102 | `except BaseException:` in `atomic_write_bytes` |
| `nomorals/storage/vectors.py:423` | E104 | `except Exception:` (value never used) in `VectorStore._table_fingerprint` |

Each was traced with a before-probe
(`probes/probe_s63_before.py`, log `logs/probe_s63_before.log`) and
re-run after the fix (log `logs/probe_s63_after.log`).

### 2a. backup.py:670 — corrupt manifest vanished silently (real defect, fixed by recording)

Before: a corrupt `manifest.json` is quarantined and rebuilt from
disk (fallback holds: `entries returned: []`, quarantine file
created) — but the ledger is empty afterwards: `ledger sites after
corrupt-manifest recovery: []`. The recovery-path failure vanished,
against the pass-105 contract (fallback holds AND the failure is
recorded). Safe to record here: `_load_manifest` returns `[]`
early when the manifest file does not exist, so
`_recover_manifest` is only reached for a manifest that exists but
is unreadable — no false record on a healthy fresh install.

**Fix (production):** the handler now binds the exception and calls
`record_failure("backup.BackupManager._recover_manifest", exc)`
(`record_failure` was already imported in `backup.py`); execution
still falls through to quarantine + rebuild. After:
`ledger sites …: ['backup.BackupManager._recover_manifest']`.

### 2b. vectors.py:423 — fingerprint DB failure vanished silently (real defect, fixed by recording)

Before: with a dead DB, `_table_fingerprint` returns the fallback
`(2, 7)` (in-memory counts) — but the ledger is empty: the DB
failure that forced the degrade is invisible, so a dropped table
would silently degrade to stale counts with no trace.

**Fix (production):** `except Exception as exc:` +
`record_failure("vectors.VectorStore._table_fingerprint", exc)`
(`record_failure` already imported in `vectors.py`), then the same
fallback return. After:
`ledger sites …: ['vectors.VectorStore._table_fingerprint']`,
fallback still `(2, 7)`.

### 2c. db.py:324 — `fsync_dir` close leg failed durable writes (real defect, same class as slice 62)

Before (probe part C, failing ONLY `os.close` of the directory fd):
`write RAISED: OSError(close boom (dir fd))` while `payload on
disk: {"a": 1}` — `atomic_write_bytes` told its caller the write
failed when the payload was already durable. This is the same bug
slice 62 fixed in `nomorals/storage/atomic_write.py::fsync_dir`
(the close sat in an unwrapped `finally`); `db.py` carries a
duplicate `fsync_dir` with the same unwrapped close.

**Fix (production):** mirrored slice 62 exactly — the close is now
`with suppress(OSError): os.close(fd)` (`suppress` already imported
in `db.py`), and the docstring states every leg (open, fsync,
close) swallows OSError. After: `write returned: …/q.json`,
payload intact, no debris. The fsync leg itself stays best-effort
`pass` by design (its docstring contract: platforms that cannot
fsync a directory simply skip; the open leg already returns
silently the same way) — it now carries the scanner's reviewed
marker instead of being "fixed" by recording, which would have
fired a ledger write on every atomic write on any filesystem whose
dir-fsync fails.

### 2d. The three reviewed catches — marker, not restructure

- `blob.py:130` (`BlobStore._atomic_write`) and `db.py:348`
  (`atomic_write_bytes`): `except BaseException:` with cleanup
  (`unlink` the temp) then `raise`. The breadth is load-bearing — a
  write interrupted by `KeyboardInterrupt`/`SystemExit` must not
  leave a temp behind — and the re-raise makes the handler honest.
  Identical in kind to the two `SnapshotStore.create` handlers the
  test comment already adjudicates (`backup.py:381,390`) and to
  `db.py:1454/1492/1550` ("rollback, then re-raise").
- `backup.py:819` (`_break_stale_manifest_lock`): `os.kill(pid, 0)`
  raising `PermissionError`/`OSError` IS the liveness signal — the
  holder is alive (or its state is unknowable) — so not breaking
  the lock is the correct outcome, and recording it as a "failure"
  would log a false failure every time a live holder is correctly
  detected. A fake restructure (e.g. assigning a dummy value so
  the body is not just `pass`) would be gaming the scanner; the
  honest mechanism is the scanner's own reviewed-catch marker,
  which the test comment documents as the sanctioned path.

**Fix:** each carries `# noqa: BLE001 — …` on the handler line —
`cleanup partials, then re-raise` for the two `BaseException`
sites (same wording as the adjudicated `backup.py` sites), and a
reason stating the kill-probe semantics for `backup.py:819`. The
scanner (`nomorals/tools/error_scan.py`, `_NOQA_MAP`) suppresses
E101–E104 on a `BLE001`-marked handler line.

## Test numbers (baseline → after, pristine base f13012a)

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s63/tmp`. Counts from
`--junitxml`.

| Run | Collected | Baseline (f13012a) | After fix |
|---|---|---|---|
| `test_storage_failures.py` | 18 | 16 passed / 2 failed | **18 passed, exit 0** |
| Storage + failures neighbours (storage_round_c, storage, storage_failures, storage_cutover_failures, storage_audit_fixes, autonomy_unified_failures, agents_cognition/coremind/reasoning_failures) | 272 | — (slice 62: 157 passed / 2 failed on the 159-test storage subset) | **272 passed, 0 failed, exit 0** |
| Backup/vectors/blob/db neighbours (backup_verify, storage_round_a, storage_sweep, audit_fix_storage) | 152 | — | **152 passed, 0 failed, exit 0** |

Per-file neighbour totals (set 1): storage_round_c 19, storage 106,
storage_failures 18, storage_cutover_failures 6,
storage_audit_fixes 10, autonomy_unified_failures 7,
agents_cognition_failures 32, agents_coremind_failures 35,
agents_reasoning_failures 39 (272 total; the slice-62 storage subset
is 159 of these, now 159 passed). Set 2: backup_verify 14,
storage_round_a 19, storage_sweep 104, audit_fix_storage 15 — 152
total, all passing, so the new `record_failure` calls in manifest
recovery and fingerprinting break no existing backup/vector
expectation (no test asserts a zero ledger on those paths; the only
`failure_count() == 0` in the storage tests is the
frozen-migrations pin, untouched).

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s63/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s63/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s63/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0, ~4.3 min (log: logs/doctor.log)
```

Honest result: **exit 0**. Same known warnings as slice 62: no LLM
provider configured (scripted mock provider), native accelerators
fall back to pure-Python (not built yet), and the same unprovisioned
engines (php-web, temurin-jdk, ghidra-headless, unblob, binwalk,
tshark, frida, gdb — all "provisions on demand" / probe-only, not
boot failures). No scipy / voice-module registration failure
appears. **"Devon: ready" does NOT appear — `doctor` does not print
that line, so it is not claimed.**

## Leftovers

- `db.py::fsync_dir` and `atomic_write.py::fsync_dir` are duplicate
  implementations of the same best-effort directory fsync (this
  slice fixed the close leg in the `db.py` copy because the scan
  flagged it; slice 62 fixed the `atomic_write.py` copy). Merging
  them into one helper is a small consolidation, but it is outside
  this slice's two items and touches a durability path, so it is
  left for a later slice rather than snuck in here.
- Live verification still owed on the user's box (unchanged from
  prior slices): the `db.fsync_dir` close leg can only be exercised
  for real on a filesystem whose dir-close actually fails, which
  this cell's filesystems do not do; the corrupt-manifest and
  fingerprint recordings are proven by probe here but not yet
  observed in a live Devon run.
