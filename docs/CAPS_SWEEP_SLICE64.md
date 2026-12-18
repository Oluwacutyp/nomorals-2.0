# CAPS sweep — slice 64: merge the duplicate `fsync_dir` (slice-63 leftover)

Branch: `feat/games-classes-improve-slice64`, base `2dafe0b` (slice 63 head).
Worktree: `~/workspace/nomorals-2.0-gc-s64`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s64/`.

## Verdict at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `db.py::fsync_dir` vs `atomic_write.py::fsync_dir` duplicate | Merged — **one canonical implementation** in `nomorals/storage/atomic_write.py`; `db.py` keeps a thin re-export alias; all six storage call sites re-pointed. Behaviourally the copies were already identical on every leg (proven by probe on the pristine base); the merge ports the two genuine differences across — the wider `os.PathLike` signature and the scanner's reviewed-catch marker — and drops nothing. |
| 2 | Third copies / inline dir-fsync elsewhere | No third `fsync_dir` exists. Three inline dir-fsync sites exist **outside** the storage/db area (`agents/checkpoints.py`, `core/failure_store.py`, `scheduler/unified_scheduler.py`) — census verdicts below; two are deliberate divergences (they record the failure) and must NOT be silently re-pointed, one is a safe future join. None joined this slice, per the slice's storage/db scope. |

## 1. Census — the line-by-line diff

The two copies, before the merge:

- `nomorals/storage/atomic_write.py:62` — `def fsync_dir(path: str | Path) -> None`
- `nomorals/storage/db.py:312` — `def fsync_dir(path: str | os.PathLike[str]) -> None`

| Leg / aspect | `atomic_write.py` copy | `db.py` copy | Verdict |
|---|---|---|---|
| Open | `os.open(str(path), os.O_RDONLY)`, `except OSError: return` | identical | Identical. |
| Fsync | `os.fsync(fd)`, `except OSError: pass` (no marker) | identical, plus `# noqa: BLE001 — best-effort dir fsync; the write already landed` | Same behaviour; the marker is the scanner's reviewed-catch marker (slice 63). Ported to the canonical copy — harmless while `atomic_write.py` is unscanned, and it keeps the site clean if the scan list ever adds the file. |
| Close | `finally: with contextlib.suppress(OSError): os.close(fd)` | `finally: with suppress(OSError): os.close(fd)` (`suppress` imported from `contextlib`) | Identical behaviour (slice-62/63 close-leg fix, present in both). Canonical copy keeps `contextlib.suppress`, the local style in `atomic_write.py`. |
| Return value | `None` always (never raises for dir legs) | `None` always | Identical. |
| Signature | `str \| Path` | `str \| os.PathLike[str]` | **Real difference, db.py wider**: `Path` is a subclass of `os.PathLike[str]`, so db.py accepts any path-like. Ported: the canonical signature is now `str \| os.PathLike[str]`. At runtime both already accepted a custom `PathLike` (both call `str(path)`); the probe confirms it for both copies on the base and for the merged one. |
| Docstring promise | "Windows cannot open a directory this way, and some filesystems refuse — durability there rests on the file fsync." + "Every leg swallows OSError (open, fsync, and close)". | "platforms that cannot open/fsync a directory (Windows) simply skip — the file fsync + atomic replace still apply there." + same every-leg sentence. | Same promise, different words. Canonical docstring merges both: Windows/some filesystems refuse, durability rests on the file fsync + atomic replace, every leg swallows OSError. |
| `__all__` | listed in `atomic_write.__all__` | listed in `db.__all__` | Both kept: `atomic_write` as the home, `db` as the re-export alias. |

No behavioural difference was found that the merge drops: the probe
(`probes/probe_s64_baseline.py`, log `logs/probe_s64_baseline.log`)
ran both copies leg-by-leg on the pristine base — open/fsync/close
failure each returns normally with no fd left un-closed, both writers
keep the payload intact under dir-close failure, a replace failure
still surfaces from both writers, and a custom `PathLike` is accepted
by both. The same probe re-run after the merge
(log `logs/probe_s64_after_merge.log`) shows identical results with
`same object? True`.

### Call-site inventory (all re-pointed or alias-confirmed)

| Call site | Before | After |
|---|---|---|
| `atomic_write.py:261` — `atomic_write_json` | own module's copy | canonical copy (same module) |
| `db.py:355` — `atomic_write_bytes` | own module's copy | imported canonical copy (module-level `from .atomic_write import fsync_dir`) |
| `backup.py:679, 1013` | `from .db import … fsync_dir` | `from .atomic_write import fsync_dir` |
| `blob.py:133, 349` | `from .db import … fsync_dir` | `from .atomic_write import fsync_dir` |
| `replication.py:206, 476` | `from .db import … fsync_dir` | `from .atomic_write import fsync_dir` |

No brain tool, CLI, or other module references `fsync_dir` outside
`nomorals/storage/` (grep over the whole repo: only the slice
62/63 docs and `tests/test_autonomy_unified_failures.py`, which
patches `os.open`/`os.close` globally, not either module's
`fsync_dir` — unaffected). `nomorals/storage/__init__.py` does not
export `fsync_dir`.

### Why `atomic_write.py` is the canonical home

- It is the lower-level module: it imports only the standard library,
  while `db.py` imports sqlite3 plus `..core.*` and `..storage.*`.
  `db.py` importing from it adds no new dependency direction and no
  cycle; the reverse (`atomic_write` importing `db`) would drag the
  whole SQLite substrate into every atomic JSON write.
- The direction is already established in-package:
  `nomorals/storage/schema.py` and `nomorals/storage/share.py`
  already import from `.atomic_write`, as do many modules outside
  storage (`autonomy/unified.py`, `books/novel_engine.py`, …).
- `fsync_dir` is part of the atomic-write discipline (tmp + flush +
  fsync + replace + dir fsync) that `atomic_write.py`'s module
  docstring states; `db.py`'s `atomic_write_bytes` is a consumer of
  that discipline, not its home.

### The alias kept, and why

`db.py` keeps `fsync_dir` as a thin re-export:
`from .atomic_write import fsync_dir` at the top (with a comment
naming the canonical home and the slice), and `"fsync_dir"` stays in
`db.__all__`. Kept because three sibling modules imported it from
`.db` until this slice, `db.__all__` has advertised it, and any
external caller (a brain tool, a user script, a future test) doing
`from nomorals.storage.db import fsync_dir` must keep working.
It is a plain import re-export, not a delegating wrapper — there is
exactly one function object now (`db.fsync_dir is
atomic_write.fsync_dir`, proven by probe). No `DeprecationWarning`
is emitted: a re-exported function object cannot warn on use
without a module-`__getattr__` shim, which would be machinery for
no benefit; the import comment says to import from
`nomorals.storage.atomic_write` in new code.

## 2. Third copies / inline dir-fsync elsewhere

Grep for `def fsync_dir` repo-wide: only the two merged copies. Grep
for `os.open(..., os.O_RDONLY)` repo-wide finds three inline
directory-fsync sites outside the storage/db area. None is a third
`fsync_dir`, and per this slice's storage/db scope none joined the
merge — but each was read and adjudicated, because two of them carry
the same unwrapped-close shape slice 62 fixed:

| Site | Shape | Verdict |
|---|---|---|
| `nomorals/agents/checkpoints.py:58` (`_atomic_write_json`) | `os.close(dfd)` unwrapped in an inner `finally`, inside an outer `try/except OSError: pass` | Behaviourally identical to canonical: a close failure is swallowed by the outer handler, so the write never fails on it. Safe future join — re-pointing its dir-fsync leg at the shared helper changes nothing observable. Left as a follow-up: it lives in `agents/`, and this slice stays inside storage/db. |
| `nomorals/core/failure_store.py:311` | same inner shape, outer `except OSError as _err: _note_error(_err)` | Deliberate divergence — must NOT be silently re-pointed. This is the failure ledger's own writer: a dir-fsync failure (including a close failure) is *noted* via `_note_error`, not swallowed silently. Re-pointing at the silent canonical helper would delete that note. |
| `nomorals/scheduler/unified_scheduler.py:518` | same inner shape, outer `except OSError as exc: record_failure("unified_scheduler.save", exc)` | Deliberate divergence — must NOT be silently re-pointed. Same reason: the scheduler records the failure in the ledger; the canonical helper's contract is silent best-effort. Porting "record on failure" into the shared helper would change the contract for every other caller. |

Note on the unwrapped close in all three: the close sits in a
`finally` inside a `try` whose `except OSError` catches the close
error too, so unlike the pre-slice-62 storage copies the close
failure cannot escape and fail the write. The shape looks like the
bug but is not one — the outer handler is the guard. (For
`failure_store`/`unified_scheduler` the outer handler additionally
records it.)

## 3. Post-merge proofs (fault injection)

Probe `probes/probe_s64_baseline.py` re-run after the merge
(log `logs/probe_s64_after_merge.log`): every property holds on the
single implementation — payload durable after write, dir-fsync
failure best-effort, dir-fd close failure best-effort, write error
still surfaces, no dir fd left with close never attempted.

Probe `probes/probe_s64_callsites.py`
(log `logs/probe_s64_callsites.log`) proves the re-pointing itself:
`db.fsync_dir`, `backup.fsync_dir`, `blob.fsync_dir`, and
`replication.fsync_dir` are all the identical object as
`atomic_write.fsync_dir`, and a re-pointed call site end to end —
`BlobStore._atomic_write` under dir-close failure — returns
`size=5`, payload `b'hello'` on disk, no fd left open.

Honest limit (unchanged from slices 62/63): a *real* dir-close
failure needs a filesystem whose `close(2)` on a directory fd
actually fails; this cell's filesystems do not do that, so the
close leg is proven only by fault injection (mocked `os.close`),
not by a real failing close. The fd accounting in the probes is a
proxy: it shows `os.close` was *attempted* on every opened dir fd;
what the kernel does with a fd whose close itself errors is not
observable from here.

## 4. Test numbers (baseline → after, pristine base 2dafe0b)

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s64/tmp`. Counts from
`--junitxml`.

| Run | Collected | Baseline (2dafe0b) | After merge |
|---|---|---|---|
| Set 1 — storage + failures neighbours (storage_round_c, storage, storage_failures, storage_cutover_failures, storage_audit_fixes, autonomy_unified_failures, agents_cognition/coremind/reasoning_failures) | 272 | **272 passed, 0 failed, exit 0** | **272 passed, 0 failed, exit 0** |
| Set 2 — backup/blob/replication + storage neighbours (backup_verify, storage_round_a, storage_sweep, audit_fix_storage, universal_storage_replication, universal_storage_backup_offsite, backup_pass19, gapfix_s3blob, storage_rowstore_failures, storage_persistence_d, universal_storage_s3, storage_round_b) | 261 | **261 passed, 0 failed, exit 0** | **261 passed, 0 failed, exit 0** |

Total: **533 passed before, 533 passed after, 0 failures either way.**
Slice 63's numbers were 272 + 152 on a narrower set 2; set 2 here
is wider (261) because it also covers the blob/backup/replication
call-site files.

Excluded, pre-existing and unrelated: `tests/test_storage_docstore_failures.py`
fails *collection* on this box (`ModuleNotFoundError: No module
named 'pymongo'`) — an environment gap, not a merge effect; it was
excluded from set 2 in both the baseline and after runs. It does not
touch `fsync_dir`.

## 5. Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s64/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s64/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s64/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0, ~4 min (log: logs/doctor.log)
```

Honest result: **exit 0**. Same known warnings as slices 62/63: no
LLM provider configured (scripted mock provider), native
accelerators fall back to pure-Python (not built yet), and the same
unprovisioned engines (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb — all "provisions on demand" /
probe-only, not boot failures). No storage/fsync error, no
traceback. **"Devon: ready" does NOT appear — `doctor` does not
print that line, so it is not claimed.**

## 6. Change summary (diff)

5 files, +17/−29:

- `nomorals/storage/atomic_write.py` — canonical `fsync_dir`: wider
  `str | os.PathLike[str]` signature, merged docstring, scanner
  marker carried over.
- `nomorals/storage/db.py` — duplicate `def fsync_dir` deleted (−20
  lines); `from .atomic_write import fsync_dir` re-export added;
  `"fsync_dir"` kept in `__all__`; `atomic_write_bytes` unchanged
  apart from resolving the name through the import.
- `nomorals/storage/backup.py`, `blob.py`, `replication.py` —
  `fsync_dir` imported from `.atomic_write` instead of `.db`
  (one import line each); call sites untouched.

## Leftovers

- `agents/checkpoints.py::_atomic_write_json`'s inline dir-fsync leg
  is behaviourally identical to the canonical helper and a safe
  join for a later slice (one import + one call-site change; it
  would need its own probe + the agents checkpoint tests).
- `core/failure_store.py` and `scheduler/unified_scheduler.py`
  deliberately record dir-fsync failures and must stay inline (or
  gain a recording variant) — do not "merge" them by re-pointing.
- Live verification still owed on the user's box (unchanged from
  prior slices): a real dir-close failure needs a filesystem this
  cell does not have; the close leg is proven here only by fault
  injection.
