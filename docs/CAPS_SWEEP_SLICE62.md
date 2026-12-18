# CAPS sweep — slice 62: slice-61 leftovers (two `atomic_write_json` failures)

Branch: `feat/games-classes-improve-slice62`, base `27febf9` (slice 61 head).
Worktree: `~/workspace/nomorals-2.0-gc-s62`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s62/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_122_cleanup_failure_never_masks_write_error` (no stranded temp file) | Fixed — **test-side, stale failure injection** (two stalenesses, both proven by probe). The production property already held: the cleanup's `contextlib.suppress` + re-raise reports the write error, never the cleanup error. |
| 2 | `test_130_dir_fsync_failure_leaves_payload_intact` (`OSError: no dir fsync on this filesystem` propagates) | Fixed — **test-side, over-broad failure injection** (proven by probe), **plus one genuine production gap found while tracing it**: `fsync_dir`'s `os.close(fd)` leg was unwrapped, so a close failure failed a write whose payload was already durable. That leg is now best-effort too, proven by probe. |

Both failures were reproduced on the pristine base first, exactly as
slice 61 left them. The common cause: the pins were written against
the OLD local `atomic_write_json` (temp named `.{name}.tmp-<pid>`,
cleanup via `Path.unlink`, temp opened with builtin `open`), but
`unified.atomic_write_json` now delegates to the shared
`nomorals/storage/atomic_write.py` helper (temp from
`tempfile.mkstemp`, name `<target>.<random>`; cleanup via
`os.unlink`; temp creation via `os.open`). The old shape still
exists in the tree — `nomorals/core/failure_store.py:300,326` uses
`.{name}.tmp-{pid}-{tid}-{n}` + `tmp.unlink(missing_ok=True)` —
which is where the pins' assumptions came from.

## 1. test_122 — the injection patched a function the code never calls

Baseline (pristine base, alone): **2 failed** in the file
(`test_122_cleanup_failure_never_masks_write_error`:
`assert 0 == 1` on the debris count at
`tests/test_autonomy_unified_failures.py:75`;
`test_130_…` — see item 2).
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s62/tmp ~/.venv-s10/bin/python -m pytest tests/test_autonomy_unified_failures.py -p no:cacheprovider`
(log `logs/baseline_unified_failures.log`).

Root cause, traced with a probe
(`~/workspace/cap-sweep-scratch/s62/probes/probe_122_unlink_path.py`,
log `logs/probe_122.log`) — recorders around `os.replace` /
`os.unlink` / `Path.unlink` while `os.replace` raises
`"replace boom"`:

- Surfaced error: `OSError('replace boom')` — the write error, as
  required. The masking property already holds in production: the
  shared helper's cleanup is `except BaseException: with
  contextlib.suppress(OSError): os.unlink(tmp); raise`.
- Calls in order: `os.replace(<tmp>, <target>)` (raises), then
  `os.unlink(<tmp>)` — the cleanup. **`Path.unlink` is never
  called on the queue temp**, so the test's `Path.unlink` patch
  was a no-op for the write path and the real `os.unlink` removed
  the temp: `files left in dir: []`. (The `Path.unlink` call in the
  probe log belongs to the failure ledger's own writer —
  `record_failure` → `failure_store.save` — which still uses the
  old `.tmp-<pid>` shape and `Path.unlink` cleanup. That is a
  different writer, not this write's cleanup.)
- The temp name was `q.json.n6ojlt7z` — `mkstemp` names are
  `<target>.<random>`, with **no `".tmp."` in the name**, so the
  test's debris filter (`".tmp." in p.name`) would miss a stranded
  temp even if the unlink had failed. Two stale assumptions in one
  pin.

**Fix (test-side):** patch `os.unlink` instead of `Path.unlink`,
failing only the queue temp (name starts with `q.json.`, so the
failure ledger's own tmp still unlinks normally), and match debris
by the mkstemp prefix (`p.name.startswith(target.name + ".")`).
Strengthened: also asserts the target was never created (the
replace never landed). The module docstring's 122 paragraph was
corrected to describe the delegated implementation, so the next
reader does not "fix" it back. No production change: the property
the test name states — cleanup failure never masks the write error
— was already true, and the fixed test now genuinely injects the
cleanup failure and proves it (`"replace boom"` surfaces, exactly
one temp stranded, no target).

## 2. test_130 — the injection broke temp creation, not the dir fsync

Baseline (pristine base, alone): **2 failed** in the file (same
run as item 1). The traceback already names the real breakage:
`tempfile.mkstemp` → `_mkstemp_inner` → `_os.open` raises
`OSError("no dir fsync on this filesystem")` — at
`nomorals/storage/atomic_write.py:236`, before any payload exists.

Root cause, traced with a probe
(`~/workspace/cap-sweep-scratch/s62/probes/probe_130_open_scope.py`,
log `logs/probe_130.log`):

- Part A (the test's blanket `os.open` patch): raises inside
  `tempfile.mkstemp`; `target_a exists: False`. The error message
  is misleading — it is temp *creation* failing, not the directory
  fsync. A write that cannot create its temp file must fail
  honestly; that failure says nothing about dir fsync.
- Part B (selective patch — only directory opens fail):
  `write returned: None`, `payload on disk: {'a': 1}`,
  `debris: []`. The write succeeds with the payload intact when
  the dir fsync genuinely fails.
- Part C (`fsync_dir` directly, `os.open` failing): returns
  quietly. `fsync_dir` already swallowed OSError from `os.open`
  and `os.fsync` — the best-effort contract held for those two
  legs.

**Genuine production gap found while tracing (third leg):**
`fsync_dir`'s `os.close(fd)` sat in an unwrapped `finally`.
Probed separately
(`probes/probe_130_close_leg.py`, log
`logs/probe_130_close_before.log`): failing ONLY the close of the
directory fd made the write raise `OSError('close boom (dir
fd)')` even though the payload was already durable on disk
(`payload on disk: {'a': 1}`) — the caller is told the write
failed when it did not. That is the same class of bug as the pin:
a best-effort leg that is not best-effort.

**Fix (production, 2 lines):**
`nomorals/storage/atomic_write.py::fsync_dir` — the close is now
`with contextlib.suppress(OSError): os.close(fd)`, with the
docstring updated to state every leg (open, fsync, close) swallows
OSError. Behaviour on healthy filesystems is unchanged (close
succeeds); on a filesystem whose dir-close fails, the write now
succeeds instead of lying about a durable payload.
Proven after the fix (log `logs/probe_130_close_after.log`):
`write returned: None`, `payload on disk: {'a': 1}`, no leaked
dir fds. The open-scope probe was re-run after the fix (log
`logs/probe_130_after.log`): Part A still raises at mkstemp (correct
— temp creation is not the dir fsync), Parts B and C unchanged.

**Fix (test-side, matching):** the `os.open` patch now fails only
directory opens (`os.path.isdir(path)` → raise, else the real
`os.open`), which is the fsync_dir leg the pin means to pin; plus
an assertion the temp was renamed away (`["q.json"]`, nothing
stranded). The module docstring's 130 paragraph was corrected
likewise.

## Test numbers (baseline → after, pristine base 27febf9)

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s62/tmp`. Counts from
`--junitxml`. Pristine baseline for the suspect neighbours was taken
from a `git archive 27febf9` extraction in scratch (removed after;
no extra worktree or branch was created).

| Run | Collected | Baseline (27febf9) | After fix |
|---|---|---|---|
| `test_autonomy_unified_failures.py` | 7 | 5 passed / 2 failed | **7 passed, exit 0** |
| Unified-scheduler set (gapfix scheduler, gapfix missions, autonomy_unified_failures, scheduler_facade_parity, scheduler_root_round, scheduler_registrars) | 101 | — (slice 61: 99 passed / 2 failed — the same two) | **101 passed, exit 0** |
| Storage neighbours (storage_round_c, storage, storage_failures, storage_cutover_failures, storage_audit_fixes) | 159 | — | **157 passed / 2 failed**, exit 1 (both pre-existing, see below) |

Per-file neighbour totals: gapfix_unified_scheduler 10,
gapfix_unified_missions 14, autonomy_unified_failures 7,
scheduler_facade_parity 12, scheduler_root_round 24,
scheduler_registrars 34; storage_round_c 19, storage 106,
storage_failures 16 passed / 2 failed, storage_cutover_failures 6,
storage_audit_fixes 10.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s62/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s62/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s62/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log)
```

Honest result: **exit 0**. The doctor warns no LLM provider is
configured (scripted mock provider) and the same unprovisioned
engines as prior slices (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb — all "provisions on demand" /
probe-only, not boot failures). Native accelerators fall back to
pure-Python (not built yet). No scipy / voice-module registration
failure appears. **"Devon: ready" does NOT appear — `doctor` does
not print that line, so it is not claimed.**

## Leftovers

- **`tests/test_storage_failures.py` has 2 pre-existing failures**,
  verified failing identically on the pristine-base extraction
  (log `logs/pristine_suspects.log`): `test_ledger_bounded`
  (`len(recent_failures(1000)) == 250`, expected 200 — the storage
  failure ledger's ring cap) and
  `test_scan_storage_subsystem_clean` (6 extra scan findings,
  first `nomorals/storage/backup.py:670 [E103]`). Neither is
  reachable from this slice: the ledger test touches only
  `nomorals/storage/failures.py`, and the scan list does not even
  include `nomorals/storage/atomic_write.py` (the one production
  file touched here) — the extra findings are in `backup.py`,
  untouched. Both fail alone as well as in the set, so they are not
  order-dependent. Next slice's problem; out of scope here.
- Live verification still owed on the user's box (unchanged from
  prior slices): nothing in this slice needs a live run beyond the
  boot check — the durability properties are proven by the
  probes/tests above — but the `fsync_dir` close leg can only be
  exercised for real on a filesystem whose dir-close actually
  fails, which this cell's filesystems do not do.
