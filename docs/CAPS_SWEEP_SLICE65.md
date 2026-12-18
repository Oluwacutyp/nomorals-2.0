# CAPS sweep — slice 65: join the `agents/checkpoints.py` inline dir-fsync (slice-64 leftover)

Branch: `feat/games-classes-improve-slice65`, base `5d2f15b` (slice 64 head).
Worktree: `~/workspace/nomorals-2.0-gc-s65`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s65/`.

## Verdict at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `agents/checkpoints.py::_atomic_write_json` inline dir-fsync vs canonical `nomorals/storage/atomic_write.py::fsync_dir` | **Joined** — one import + one call-site change. Behaviourally identical on every leg, proven by fault-injection probe on the pristine base and re-run after the join; nothing to port, nothing dropped. `checkpoints.fsync_dir is atomic_write.fsync_dir` is now `True`. |
| 2 | `core/failure_store.py` and `scheduler/unified_scheduler.py` | **Not touched** — deliberately record dir-fsync failures (`_note_error` / `record_failure`); re-pointing would delete that note. See slice 64 doc §2. |

## 1. Census — the line-by-line diff

The inline leg, before the join (`nomorals/agents/checkpoints.py:64-71`):

```python
os.replace(tmp, path)
try:
    dfd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)
except OSError:
    pass  # dir fsync unavailable on this platform; rename is enough
```

The canonical helper (`nomorals/storage/atomic_write.py:62-81`):

```python
def fsync_dir(path: str | os.PathLike[str]) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:  # noqa: BLE001 — best-effort dir fsync; the write already landed
        pass
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
```

| Leg / aspect | Inline copy | Canonical copy | Verdict |
|---|---|---|---|
| Open | `os.open(str(path.parent), os.O_RDONLY)`; failure reaches the outer `except OSError: pass` | identical flags; `except OSError: return` | **Identical** — silent return either way. |
| Fsync | `os.fsync(dfd)`; failure propagates out of the inner `try` (close still runs in `finally`) to the outer handler | `except OSError: pass` | **Identical** — silent either way; close still attempted in both. |
| Close | `os.close(dfd)` unwrapped in an inner `finally`; a close failure propagates to the outer `except OSError` and is swallowed there | `with contextlib.suppress(OSError): os.close(fd)` in `finally` | **Identical observable behaviour** — the outer handler is the guard that makes the unwrapped close safe (slice 64 §2 noted this shape "looks like the bug but is not one"). The canonical shape is the cleaner one (slice-62 close-leg fix); the join adopts it and drops nothing. |
| Return value | `None` always (never raises for dir legs) | `None` always | Identical. |
| Signature | no signature — inline, called with `path.parent` (a `Path`) | `str \| os.PathLike[str]` | No port needed: the call site passes a `Path`, which the canonical accepts; the canonical is wider. |
| Failure recording | **none** — bare `except OSError: pass`, no `_note_error`, no `record_failure`, no `_log.` call in `_atomic_write_json` (proven by source inspection in the probe) | none — silent best-effort by contract | **Identical, and this is what makes the join safe** — unlike `failure_store.py` / `unified_scheduler.py`, there is no recording to lose. Had the inline leg recorded failures, the join would have stopped here. |
| Comment / docstring | "dir fsync unavailable on this platform; rename is enough" | docstring: "Windows cannot open a directory this way, and some filesystems refuse — durability there rests on the file fsync + atomic replace. Every leg swallows OSError (open, fsync, and close)" | Same promise; the canonical docstring is the fuller statement. Nothing to port. |

**Nothing to port:** there is no behaviour the inline copy has that the
canonical lacks. The only differences are code shape (outer-handler
guard vs `suppress`, `return` vs fall-through `pass`) and the wider
canonical signature. No test was needed to preserve a dropped
difference, because there is none — the probe below proves each leg
before and after.

## 2. Import direction — evidence

`agents/checkpoints.py` already imports from `..core.*`; `agents/` as a
package already imports from `..storage.*` (`agents/context.py` imports
`..storage.db` at module level, `agents/cognition.py` imports
`..storage.kv`, etc.), so the direction `agents → storage` is
established. The reverse does not exist: no module under
`nomorals/storage/` imports `nomorals.agents` (grep: only docstring
mentions), and `atomic_write.py` imports stdlib only (`contextlib`,
`hashlib`, `json`, `os`, `tempfile`, `threading`, `time`,
`collections.abc`, `pathlib`, `typing`, plus guarded `fcntl`/`msvcrt`).

Probe `probes/probe_s65_import.py` (log `logs/probe_s65_import_after.log`),
fresh interpreter per order, after the join:

- Order A (checkpoints first): exit 0, `same object? True`.
- Order B (atomic_write first): exit 0, `same object? True`.
- Order C (checkpoints only): exit 0, `has fsync_dir? True`.

On the pristine base the same probe (log
`logs/probe_s65_import_before.log`) showed both imports succeeding in
both orders with `has fsync_dir? False` — i.e. the import itself was
already cycle-free before the join; only the attribute was missing.
No cycle in either direction, before or after.

## 3. Post-join proofs (fault injection)

Probe `probes/probe_s65_baseline.py` (same style as slices 62–64),
run on the pristine base (log `logs/probe_s65_baseline.log`) and
re-run after the join (log `logs/probe_s65_after_merge.log`):
identical results on every leg.

| Leg | Canonical `fsync_dir` | Inline leg (base) / joined writer (after) |
|---|---|---|
| open failure | returned normally, no fd left un-closed | returned normally, no fd left un-closed |
| fsync failure | returned normally, no fd left un-closed | returned normally, no fd left un-closed |
| close failure | returned normally, no fd left un-closed | returned normally, no fd left un-closed |
| healthy | returned normally | returned normally |
| dir-close failure, writer | payload intact, no debris | payload intact, no debris |
| replace failure | raises `OSError('replace boom')`, tmp cleaned up | raises `OSError('replace boom')`, tmp cleaned up |

Honest limit (unchanged from slices 62–64): a *real* dir-close
failure needs a filesystem whose `close(2)` on a directory fd
actually fails; this cell's filesystems do not do that, so the
close leg is proven only by fault injection (mocked `os.close`),
not by a real failing close. The fd accounting in the probe is a
proxy: it shows `os.close` was *attempted* on every opened dir fd.

## 4. Test numbers (baseline → after, pristine base 5d2f15b)

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s65/tmp`. Counts from
`--junitxml`.

| Run | Collected | Baseline (5d2f15b) | After join |
|---|---|---|---|
| Checkpoint files + storage/durability neighbours (`test_agents_checkpoints_failures`, `test_coding_checkpoints`, `test_agents_sweep`, `test_audit_fix_agents`, `test_storage_round_c`, `test_storage`, `test_storage_failures`, `test_storage_cutover_failures`, `test_storage_audit_fixes`, `test_autonomy_unified_failures`, `test_agents_cognition_failures`, `test_agents_coremind_failures`, `test_agents_reasoning_failures`) | 378 | **378 passed, 0 failed, 0 errors, 2 skipped, exit 0** | **378 passed, 0 failed, 0 errors, 2 skipped, exit 0** |

Total: **378 passed before, 378 passed after, 0 failures either way.**
The 2 skips are the same in both runs (pre-existing skips in the set).

## 5. Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s65/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s65/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s65/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0, ~4.5 min (log: logs/doctor.log)
```

Honest result: **exit 0**. Same known warnings as slices 62–64: no
LLM provider configured (scripted mock provider), native
accelerators fall back to pure-Python (not built yet), and the same
unprovisioned engines (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb — all "provisions on demand" /
probe-only, not boot failures). No storage/fsync error, no
traceback. **"Devon: ready" does NOT appear — `doctor` does not
print that line, so it is not claimed.**

## 6. Change summary (diff)

1 file, +8/−8:

- `nomorals/agents/checkpoints.py` — `from ..storage.atomic_write
  import fsync_dir` added at module level (with a comment naming the
  canonical home and this slice); the 7-line inline open/fsync/close
  block in `_atomic_write_json` replaced by one call,
  `fsync_dir(path.parent)`. The file fsync, tmp handling, replace,
  and tmp-cleanup paths are untouched; `os` is still used elsewhere
  in the module.

## Leftovers

- `core/failure_store.py` and `scheduler/unified_scheduler.py`
  deliberately record dir-fsync failures and must stay inline (or
  gain a recording variant) — do not "merge" them by re-pointing.
  (Unchanged from slice 64.)
- Live verification still owed on the user's box (unchanged from
  prior slices): a real dir-close failure needs a filesystem this
  cell does not have; the close leg is proven here only by fault
  injection.
- After this join, no inline dir-fsync remains outside the two
  deliberate divergences: grep for `os.open(..., os.O_RDONLY)` now
  finds only the canonical `fsync_dir` plus `failure_store.py` and
  `unified_scheduler.py`.
